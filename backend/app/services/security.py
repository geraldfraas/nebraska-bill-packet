"""Strict URL policy. A future fetcher must apply it to every redirect too."""

import re
from urllib.parse import parse_qs, urlencode, urljoin, urlsplit, urlunsplit

from backend.app.models import BillPageRequest

BASE_URL = "https://nebraskalegislature.gov"
BILL_NUMBER = re.compile(r"LB[1-9][0-9]*\Z")
POSITIVE_INTEGER = re.compile(r"[1-9][0-9]*\Z")
PDF_PATH = re.compile(
    r"/FloorDocs/[1-9][0-9]*/PDF/(?:Intro|SI|CS)/LB[1-9][0-9]*\.pdf\Z"
    r"|/FloorDocs/[1-9][0-9]*/PDF/FN/LB[1-9][0-9]*_[0-9]{8}-[0-9]{6}\.pdf\Z"
)


class UnsafeUrlError(ValueError):
    """A URL is outside the deliberately narrow phase-one allowlist."""


def _split(url: str):
    if not isinstance(url, str) or not url or re.search(r"[\s\\]", url):
        raise UnsafeUrlError("URL contains whitespace, backslashes, or is empty")
    try:
        parts = urlsplit(url)
        port = parts.port
    except ValueError as exc:
        raise UnsafeUrlError("Malformed URL") from exc
    if (
        parts.scheme != "https"
        or parts.hostname != "nebraskalegislature.gov"
        or parts.username is not None
        or parts.password is not None
        or port not in (None, 443)
    ):
        raise UnsafeUrlError("Only HTTPS URLs on nebraskalegislature.gov are supported")
    if parts.fragment or "%" in parts.path or "//" in parts.path:
        raise UnsafeUrlError("Fragments and encoded or ambiguous paths are unsupported")
    return parts


def _query(query: str, allowed: set[str]) -> dict[str, str]:
    try:
        parsed = parse_qs(query, keep_blank_values=True, strict_parsing=True)
    except ValueError as exc:
        raise UnsafeUrlError("Malformed query string") from exc
    if set(parsed) - allowed or any(len(v) != 1 or not v[0] for v in parsed.values()):
        raise UnsafeUrlError("Unexpected, repeated, or empty query parameter")
    return {key: values[0] for key, values in parsed.items()}


def _document_id(query: dict[str, str]) -> str:
    value = query.get("DocumentID", "")
    if not POSITIVE_INTEGER.fullmatch(value):
        raise UnsafeUrlError("A positive numeric DocumentID is required")
    return value


def validate_bill_url(url: str) -> BillPageRequest:
    """Accept DocumentID-only URLs and optional, validated bill/legislature hints."""
    parts = _split(url)
    if parts.path != "/bills/view_bill.php":
        raise UnsafeUrlError("Expected a Legislature bill-page URL")
    query = _query(parts.query, {"DocumentID", "docnum", "leg"})
    document_id = _document_id(query)
    leg, bill = query.get("leg"), query.get("docnum")
    if leg is not None and not POSITIVE_INTEGER.fullmatch(leg):
        raise UnsafeUrlError("Invalid legislature")
    if bill is not None and not BILL_NUMBER.fullmatch(bill):
        raise UnsafeUrlError("Phase one supports ordinary LB bill numbers only")
    canonical = BASE_URL + parts.path + "?" + urlencode(query)
    return BillPageRequest(canonical, document_id, leg, bill)


def validate_fiscal_url(url: str, document_id: str) -> str:
    parts = _split(url)
    if parts.path != "/bills/view_fiscal.php":
        raise UnsafeUrlError("Expected a fiscal-note listing URL")
    query = _query(parts.query, {"DocumentID"})
    if _document_id(query) != document_id:
        raise UnsafeUrlError("Fiscal-note listing has a different DocumentID")
    return BASE_URL + parts.path + "?" + urlencode(query)


def validate_pdf_url(url: str) -> str:
    parts = _split(url)
    if parts.query or not PDF_PATH.fullmatch(parts.path):
        raise UnsafeUrlError("Unsupported legislative PDF path")
    return urlunsplit(("https", "nebraskalegislature.gov", parts.path, "", ""))


def resolve_link(page_url: str, href: str) -> str:
    if not href or re.search(r"[\s\\]", href):
        raise UnsafeUrlError("Malformed link")
    # Resolve legitimate relative links, then enforce the host policy.
    absolute = urljoin(page_url, href)
    _split(absolute)
    return absolute
