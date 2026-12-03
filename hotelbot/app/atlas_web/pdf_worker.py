"""Standalone extraction worker. Input/output are private in-memory pipes.

Executed with Python -I; this module does not import the web app or its DB.
No OCR, executable actions, URLs, attachments or images are processed.
"""
from __future__ import annotations

import io
import json
import logging
import sys


def extract(data: bytes) -> dict[str, str]:
    # Limits apply before loading the parsing library. Production is Linux;
    # the outer process also enforces a wall-clock timeout on every platform.
    try:
        import resource
        resource.setrlimit(resource.RLIMIT_AS, (512 * 1024 * 1024, 512 * 1024 * 1024))
        resource.setrlimit(resource.RLIMIT_CPU, (6, 6))
        resource.setrlimit(resource.RLIMIT_CORE, (0, 0))
    except ImportError:
        pass

    from pypdf import PdfReader, overwrite_configuration

    logging.disable(logging.CRITICAL)
    overwrite_configuration(
        zlib_maximum_output_length=4 * 1024 * 1024,
        lzw_maximum_output_length=4 * 1024 * 1024,
        run_length_maximum_output_length=4 * 1024 * 1024,
        brotli_maximum_output_length=4 * 1024 * 1024,
        maximum_declared_stream_length=5 * 1024 * 1024,
        array_based_stream_maximum_output_length=4 * 1024 * 1024,
        stream_decoding_work_maximum_length=16 * 1024 * 1024,
        page_tree_maximum_entries=1000,
        xform_maximum_invocations_per_extraction=100,
        jbig2dec_binary=None,
    )
    reader = PdfReader(io.BytesIO(data), strict=True, root_object_recovery_limit=1000, xref_stream_maximum_entries=100_000)
    if reader.is_encrypted:
        return {"error": "pdf_encrypted"}
    if len(reader.pages) > 20:
        return {"error": "pdf_too_many_pages"}
    parts = []
    size = 0
    for page in reader.pages:
        contents = page.get_contents()
        if contents is not None and len(contents.get_data()) > 4 * 1024 * 1024:
            return {"error": "pdf_invalid"}
        text = page.extract_text() or ""
        size += len(text.encode("utf-8")) + 1
        if size > 150 * 1024:
            return {"error": "pdf_too_much_text"}
        parts.append(text)
    text = "\n".join(parts)
    return {"text": text} if text.strip() else {"error": "pdf_no_text"}


def main() -> None:
    try:
        data = sys.stdin.buffer.read(5 * 1024 * 1024 + 1)
        if len(data) > 5 * 1024 * 1024:
            result = {"error": "pdf_too_large"}
        elif not data.startswith(b"%PDF-"):
            result = {"error": "pdf_invalid"}
        else:
            result = extract(data)
    except Exception:
        # Library exceptions/warnings can include source bytes. Only a fixed
        # error code leaves this worker; stderr is discarded by the parent.
        result = {"error": "pdf_invalid"}
    sys.stdout.write(json.dumps(result, ensure_ascii=False))


if __name__ == "__main__":
    main()
