"""Standalone text-recognition worker. Input/output are private in-memory pipes.

Executed with Python -I; this module does not import the web app or its DB.
It decodes one image (or renders the pages of one PDF) in memory and passes
pixels to the local Tesseract binary through a pipe. Nothing is written to
disk, fetched from the network, logged or kept after the process exits.
"""
from __future__ import annotations

import io
import json
import re
import subprocess
import sys

MAX_INPUT_BYTES = 8 * 1024 * 1024
MAX_PIXELS = 40_000_000           # decoded size of one picture
MAX_SIDE = 3200                   # what Tesseract is given
MIN_SIDE = 1400                   # small phone screenshots are enlarged once
MAX_PDF_PAGES = 10
MAX_TEXT_BYTES = 150 * 1024
PAGE_SECONDS = 25
_LANGS = re.compile(r"^[a-z_]{3,12}(\+[a-z_]{3,12}){0,3}$")
_MAGIC = ((b"\xff\xd8\xff", "JPEG"), (b"\x89PNG\r\n\x1a\n", "PNG"), (b"RIFF", "WEBP"))


def _limits() -> None:
    try:
        import resource
        resource.setrlimit(resource.RLIMIT_CPU, (90, 90))
        resource.setrlimit(resource.RLIMIT_CORE, (0, 0))
        resource.setrlimit(resource.RLIMIT_FSIZE, (0, 0))          # this process tree writes no files
    except (ImportError, ValueError, OSError):
        pass


def _prepare(image):  # noqa: ANN001, ANN202
    from PIL import Image, ImageOps

    image = ImageOps.exif_transpose(image)
    if image.mode in ("RGBA", "LA", "P"):                          # transparent tickets on white
        rgba = image.convert("RGBA")
        white = Image.new("RGBA", rgba.size, "white")
        white.alpha_composite(rgba)
        image = white
    image = ImageOps.autocontrast(image.convert("L"), cutoff=1)
    longest = max(image.size)
    if longest > MAX_SIDE:
        scale = MAX_SIDE / longest
    elif longest < MIN_SIDE:
        scale = min(2.0, MIN_SIDE / longest)
    else:
        scale = 1.0
    if scale != 1.0:
        image = image.resize((max(1, round(image.width * scale)), max(1, round(image.height * scale))),
                             Image.LANCZOS)
    return image


def _words(png: bytes, langs: str) -> list[tuple[tuple[int, int, int], tuple[int, int, int, int], str]]:
    """((block, paragraph, line), (left, top, right, bottom), word) for every recognised word."""
    done = subprocess.run(
        ["tesseract", "stdin", "stdout", "-l", langs, "--psm", "6", "--dpi", "300", "tsv"],
        input=png, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, timeout=PAGE_SECONDS, check=False)
    if done.returncode != 0:
        raise RuntimeError("tesseract")
    words = []
    for row in done.stdout.decode("utf-8", "replace").splitlines()[1:]:
        cells = row.split("\t")
        if len(cells) < 12 or cells[0] != "5" or not cells[11].strip():
            continue
        left, top, width, height = (int(c) for c in cells[6:10])
        words.append(((int(cells[2]), int(cells[3]), int(cells[4])), (left, top, left + width, top + height),
                      cells[11].strip()))
    return words


# A booking code printed in Latin letters inside Russian text is often read as look-alike
# Cyrillic ("KLMN7P" -> "КЕММ7Р"). Such a word - capitals and digits only, with both a digit
# and a Cyrillic capital - is read again by the Latin-only model and replaced only when that
# reading is a clean code at the same position. Ordinary words are never touched.
_SUSPECT = re.compile(r"^(?=.*\d)(?=.*[А-ЯЁ])[A-ZА-ЯЁ0-9-]{4,16}$")
_CODE = re.compile(r"^[A-Z0-9-]{4,16}$")


def _overlap(a: tuple[int, int, int, int], b: tuple[int, int, int, int]) -> float:
    width = min(a[2], b[2]) - max(a[0], b[0])
    height = min(a[3], b[3]) - max(a[1], b[1])
    if width <= 0 or height <= 0:
        return 0.0
    return width * height / max(1, (a[2] - a[0]) * (a[3] - a[1]))


def _recognise(image, langs: str) -> str:  # noqa: ANN001
    buffer = io.BytesIO()
    image.save(buffer, format="PNG")
    png = buffer.getvalue()
    words = _words(png, langs)
    parts = langs.split("+")
    if "eng" in parts and len(parts) > 1 and any(_SUSPECT.match(w[2].strip(".,;:()")) for w in words):
        latin = _words(png, "eng")
        for index, (line, box, word) in enumerate(words):
            core = word.strip(".,;:()")
            if not _SUSPECT.match(core):
                continue
            best = max(latin, key=lambda other: _overlap(box, other[1]), default=None)
            if best is not None and _overlap(box, best[1]) >= 0.7:
                other = best[2].strip(".,;:()")
                if _CODE.match(other) and len(other) == len(core):
                    words[index] = (line, box, word.replace(core, other))
    lines: list[str] = []
    current = None
    for line, _box, word in words:
        if line != current:
            lines.append(word)
            current = line
        else:
            lines[-1] += " " + word
    return "\n".join(lines)


def _image(data: bytes, langs: str) -> dict[str, str]:
    from PIL import Image

    kind = next((name for magic, name in _MAGIC if data.startswith(magic)), None)
    if kind is None or (kind == "WEBP" and data[8:12] != b"WEBP"):
        return {"error": "image_invalid"}
    Image.MAX_IMAGE_PIXELS = MAX_PIXELS
    with Image.open(io.BytesIO(data), formats=[kind]) as image:
        if image.width * image.height > MAX_PIXELS or getattr(image, "n_frames", 1) > 1:
            return {"error": "image_invalid"}
        image.load()
        text = _recognise(_prepare(image), langs)
    return {"text": text} if text.strip() else {"error": "ocr_no_text"}


def _pdf(data: bytes, langs: str) -> dict[str, str]:
    import pypdfium2 as pdfium

    if not data.startswith(b"%PDF-"):
        return {"error": "pdf_invalid"}
    document = pdfium.PdfDocument(data)
    try:
        if len(document) > MAX_PDF_PAGES:
            return {"error": "ocr_too_many_pages"}
        parts, size = [], 0
        for index in range(len(document)):
            page = document[index]
            width, height = page.get_size()                        # points, 1/72 inch
            if width <= 0 or height <= 0:
                return {"error": "pdf_invalid"}
            scale = min(300 / 72, MAX_SIDE / max(width, height))
            bitmap = page.render(scale=scale, grayscale=True, may_draw_forms=False)
            text = _recognise(_prepare(bitmap.to_pil()), langs)
            size += len(text.encode("utf-8")) + 1
            if size > MAX_TEXT_BYTES:
                return {"error": "pdf_too_much_text"}
            parts.append(text)
    finally:
        document.close()
    text = "\n".join(parts)
    return {"text": text} if text.strip() else {"error": "ocr_no_text"}


def main() -> None:
    mode = sys.argv[1] if len(sys.argv) > 1 else ""
    langs = sys.argv[2] if len(sys.argv) > 2 else ""
    try:
        if mode not in ("image", "pdf") or not _LANGS.match(langs):
            result = {"error": "ocr_failed"}
        else:
            _limits()
            data = sys.stdin.buffer.read(MAX_INPUT_BYTES + 1)
            if len(data) > MAX_INPUT_BYTES:
                result = {"error": "image_too_large" if mode == "image" else "pdf_too_large"}
            else:
                result = (_image if mode == "image" else _pdf)(data, langs)
    except subprocess.TimeoutExpired:
        result = {"error": "ocr_timeout"}
    except Exception:
        # Decoder exceptions can include source bytes. Only a fixed code leaves this worker.
        result = {"error": "image_invalid" if mode == "image" else "ocr_failed"}
    sys.stdout.write(json.dumps(result, ensure_ascii=False))


if __name__ == "__main__":
    main()
