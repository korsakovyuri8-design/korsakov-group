"""Text recognition for photos, screenshots and scanned PDFs - on Atlas's own server.

The picture is decoded and read by the local Tesseract engine in a short-lived
isolated process (ocr_worker.py). It is not sent to any third party, not written
to disk and not kept: only the recognised text continues, through exactly the
same checks as pasted text. Recognised text is noisier than a text layer, so a
document Atlas reads this way is always labelled for the traveller to verify.
"""

from __future__ import annotations

import asyncio
import json
import re
import shutil
import sys
from pathlib import Path

MAX_IMAGE_BYTES = 8 * 1024 * 1024
MAX_TEXT_BYTES = 150 * 1024
IMAGE_TYPES = ("image/jpeg", "image/png", "image/webp")
WORKER = Path(__file__).with_name("ocr_worker.py")
_LANGS = re.compile(r"^[a-z_]{3,12}(\+[a-z_]{3,12}){0,3}$")
MESSAGES = {
    "image_invalid": (422, "Atlas could not open this picture. Send a JPEG, PNG or WebP photo of the booking."),
    "image_too_large": (413, "The picture is too large (limit 8 MB)."),
    "pdf_invalid": (422, "Atlas could not safely read this PDF. Paste its booking text instead."),
    "pdf_too_large": (413, "The PDF is too large (limit 5 MB)."),
    "pdf_too_much_text": (413, "The PDF contains too much text (limit 150 KB)."),
    "ocr_too_many_pages": (413, "A scanned PDF can have at most 10 pages."),
    "ocr_no_text": (422, "Atlas found no readable text in this picture. Try a sharper, well-lit photo."),
    "ocr_timeout": (422, "Text recognition took too long. Try a smaller or sharper picture."),
    "ocr_busy": (503, "Text recognition is busy. Please try again shortly."),
    "ocr_unavailable": (503, "Text recognition is not available on this server."),
    "ocr_failed": (422, "Atlas could not recognise the text in this document."),
}


class OCRError(ValueError):
    def __init__(self, code: str) -> None:
        self.code = code if code in MESSAGES else "ocr_failed"
        self.status, self.message = MESSAGES[self.code]
        super().__init__(self.code)


class OCRExtractor:
    def __init__(self, *, languages: str = "rus+eng", enabled: bool = True, concurrency: int = 1,
                 timeout: float = 60.0) -> None:
        if not _LANGS.match(languages):
            raise ValueError("OCR languages must look like 'rus+eng'")
        self.languages = languages
        self.timeout = timeout
        self._slots = asyncio.Semaphore(concurrency)
        self._binary = shutil.which("tesseract") if enabled else None

    @property
    def available(self) -> bool:
        return self._binary is not None

    async def image(self, content: bytes) -> str:
        if len(content) > MAX_IMAGE_BYTES:
            raise OCRError("image_too_large")
        return await self._run("image", content)

    async def pdf(self, content: bytes) -> str:
        return await self._run("pdf", content)

    async def _run(self, mode: str, content: bytes) -> str:
        if self._binary is None:
            raise OCRError("ocr_unavailable")
        try:
            await asyncio.wait_for(self._slots.acquire(), timeout=2.0)
        except TimeoutError:
            raise OCRError("ocr_busy") from None
        process = None
        try:
            # No file name, bearer token, document text or environment secret enters the
            # command line or the worker's environment. One thread: predictable CPU use.
            process = await asyncio.create_subprocess_exec(
                sys.executable, "-I", str(WORKER), mode, self.languages,
                stdin=asyncio.subprocess.PIPE, stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.DEVNULL,
                env={"LANG": "C.UTF-8", "PATH": str(Path(self._binary).parent) + ":/usr/bin:/bin",
                     "OMP_THREAD_LIMIT": "1"},
            )
            try:
                output, _ = await asyncio.wait_for(process.communicate(content), timeout=self.timeout)
            except TimeoutError:
                raise OCRError("ocr_timeout") from None
            if process.returncode != 0 or len(output) > MAX_TEXT_BYTES * 6 + 1024:
                raise OCRError("ocr_failed")
            try:
                result = json.loads(output)
            except (ValueError, UnicodeError):
                raise OCRError("ocr_failed") from None
            if not isinstance(result, dict):
                raise OCRError("ocr_failed")
            if result.get("error"):
                raise OCRError(str(result["error"]))
            text = result.get("text")
            if not isinstance(text, str) or not text.strip():
                raise OCRError("ocr_no_text")
            if len(text.encode("utf-8")) > MAX_TEXT_BYTES:
                raise OCRError("pdf_too_much_text")
            return text
        except OSError:
            raise OCRError("ocr_failed") from None
        finally:
            if process is not None and process.returncode is None:
                try:
                    process.kill()
                except ProcessLookupError:
                    pass
                await process.communicate()
            self._slots.release()
