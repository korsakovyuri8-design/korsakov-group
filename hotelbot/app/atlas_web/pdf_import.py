"""Bounded PDF text extraction in an isolated, short-lived local process."""

from __future__ import annotations

import asyncio
import json
import sys
from pathlib import Path

MAX_PDF_BYTES = 5 * 1024 * 1024
MAX_PDF_PAGES = 20
MAX_TEXT_BYTES = 150 * 1024
WORKER = Path(__file__).with_name("pdf_worker.py")
MESSAGES = {
    "pdf_invalid": (422, "Atlas could not safely read this PDF. Paste its booking text instead."),
    "pdf_too_large": (413, "The PDF is too large (limit 5 MB)."),
    "pdf_too_many_pages": (413, "The PDF has too many pages (limit 20)."),
    "pdf_encrypted": (422, "Password-protected PDFs are not supported. Paste the booking text instead."),
    "pdf_no_text": (422, "This PDF has no readable text. Scans and photos need text recognition first."),
    "pdf_too_much_text": (413, "The PDF contains too much text (limit 150 KB)."),
    "pdf_timeout": (422, "PDF processing took too long. Paste the booking text instead."),
    "pdf_busy": (503, "PDF processing is busy. Please try again shortly."),
}


class PDFError(ValueError):
    def __init__(self, code: str) -> None:
        self.code = code if code in MESSAGES else "pdf_invalid"
        self.status, self.message = MESSAGES[self.code]
        super().__init__(self.code)


class PDFExtractor:
    def __init__(self, *, concurrency: int = 2, timeout: float = 8.0) -> None:
        self._slots = asyncio.Semaphore(concurrency)
        self.timeout = timeout

    async def extract(self, content: bytes) -> str:
        if len(content) > MAX_PDF_BYTES:
            raise PDFError("pdf_too_large")
        if not content.startswith(b"%PDF-"):
            raise PDFError("pdf_invalid")
        try:
            await asyncio.wait_for(self._slots.acquire(), timeout=1.0)
        except TimeoutError:
            raise PDFError("pdf_busy") from None
        process = None
        try:
            # No PDF filename, bearer token, raw text, or environment secrets
            # enter command arguments or diagnostics. Worker uses memory only.
            process = await asyncio.create_subprocess_exec(
                sys.executable, "-I", str(WORKER),
                stdin=asyncio.subprocess.PIPE,
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.DEVNULL,
                env={"LANG": "C.UTF-8"},
            )
            try:
                output, _ = await asyncio.wait_for(process.communicate(content), timeout=self.timeout)
            except TimeoutError:
                raise PDFError("pdf_timeout") from None
            if process.returncode != 0 or len(output) > MAX_TEXT_BYTES * 6 + 1024:
                raise PDFError("pdf_invalid")
            try:
                result = json.loads(output)
            except (ValueError, UnicodeError):
                raise PDFError("pdf_invalid") from None
            if not isinstance(result, dict):
                raise PDFError("pdf_invalid")
            if result.get("error"):
                raise PDFError(result["error"])
            text = result.get("text")
            if not isinstance(text, str) or not text.strip():
                raise PDFError("pdf_no_text")
            if len(text.encode("utf-8")) > MAX_TEXT_BYTES:
                raise PDFError("pdf_too_much_text")
            return text
        except OSError:
            raise PDFError("pdf_invalid") from None
        finally:
            if process is not None and process.returncode is None:
                try:
                    process.kill()
                except ProcessLookupError:
                    pass
                await process.communicate()
            self._slots.release()
