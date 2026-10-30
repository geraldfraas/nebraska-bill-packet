"""Bounded subprocess PDF parsing; no PDF is persisted to disk.

This is structural/content-stream validation, not a renderer or malware scanner.
"""

import io
import os
import sys

from pypdf import PdfReader, filters


def validate_pdf(data: bytes, max_pages: int, max_decoded_bytes: int) -> None:
    # pypdf's per-filter caps stop compressed stream expansion before allocation.
    for name in (
        "ZLIB_MAX_OUTPUT_LENGTH",
        "LZW_MAX_OUTPUT_LENGTH",
        "RUN_LENGTH_MAX_OUTPUT_LENGTH",
        "JBIG2_MAX_OUTPUT_LENGTH",
    ):
        setattr(filters, name, max_decoded_bytes)
    if not data.startswith(b"%PDF-") or not data.rstrip().endswith(b"%%EOF"):
        raise ValueError("Missing PDF header or final EOF marker")
    reader = PdfReader(io.BytesIO(data), strict=True)
    if reader.is_encrypted:
        raise ValueError("Encrypted PDFs are unsupported")
    if not 0 < len(reader.pages) <= max_pages:
        raise ValueError("PDF is empty or exceeds the page limit")
    decoded_total = 0
    for page in reader.pages:
        # Resolve page geometry, resources and parsed operators, not just page count.
        if page.mediabox.width <= 0 or page.mediabox.height <= 0:
            raise ValueError("Invalid PDF page dimensions")
        resources = page.get("/Resources")
        if resources is not None:
            resources.get_object()
        contents = page.get_contents()
        if contents is not None:
            decoded_total += len(contents.get_data())
            if decoded_total > max_decoded_bytes:
                raise ValueError("PDF content streams exceed the decoded-byte limit")
            for operands, operator in contents.operations:
                if not isinstance(operator, bytes):
                    raise ValueError("Invalid PDF content operator")


def main() -> int:
    try:
        if os.name == "posix":
            import resource

            memory_limit = int(sys.argv[3])
            resource.setrlimit(resource.RLIMIT_AS, (memory_limit, memory_limit))
        validate_pdf(sys.stdin.buffer.read(), int(sys.argv[1]), int(sys.argv[2]))
    except Exception as exc:
        # Fixed-size, no document bytes or traceback in the parent error message.
        sys.stderr.write(f"{type(exc).__name__}: unreadable or unsupported PDF"[:200])
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
