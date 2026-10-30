"""Explicit resource limits for user-initiated, one-bill retrieval."""

import math
from dataclasses import dataclass


@dataclass(frozen=True)
class FetchLimits:
    max_pdf_bytes: int = 15 * 1024 * 1024
    max_html_bytes: int = 2 * 1024 * 1024
    max_packet_bytes: int = 40 * 1024 * 1024
    max_redirects: int = 3
    concurrency: int = 2
    max_pdf_pages: int = 500
    max_pdf_decoded_bytes: int = 32 * 1024 * 1024
    max_parser_memory_bytes: int = 256 * 1024 * 1024
    connect_timeout: float = 5.0
    read_timeout: float = 10.0
    request_timeout: float = 30.0
    validation_timeout: float = 10.0

    def __post_init__(self):
        for name in (
            "max_pdf_bytes",
            "max_html_bytes",
            "max_packet_bytes",
            "concurrency",
            "max_pdf_pages",
            "max_pdf_decoded_bytes",
            "max_parser_memory_bytes",
            "max_redirects",
        ):
            value = getattr(self, name)
            if type(value) is not int or value < (0 if name == "max_redirects" else 1):
                raise ValueError(f"{name} must be a positive integer (redirects may be zero)")
        for name in (
            "connect_timeout",
            "read_timeout",
            "request_timeout",
            "validation_timeout",
        ):
            value = getattr(self, name)
            if isinstance(value, bool) or not math.isfinite(value) or value <= 0:
                raise ValueError(f"{name} must be finite and positive")
