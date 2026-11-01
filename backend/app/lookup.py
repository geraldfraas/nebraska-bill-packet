"""Bill-number lookup: ask the Legislature's own number-search form which page matches.

The site's "Search Current Bills" form POSTs Prefix/Number/Suffix to search_by_number.php.
The document ID cannot be computed from a bill number (LB123 -> 59272, LB451 -> 58803),
so the answer must come from the site. Only a redirect to a validated bill-page URL for
the same bill number is accepted; nothing else is followed or trusted.
"""

import asyncio
import re
from urllib.parse import urlencode

import httpx

from backend.app.config import FetchLimits
from backend.app.services.security import (
    BASE_URL,
    UnsafeUrlError,
    resolve_link,
    validate_bill_url,
)

SEARCH_URL = BASE_URL + "/bills/search_by_number.php"
_REDIRECTS = {301, 302, 303, 307, 308}
_BILL = re.compile(r"(?:LB)?([1-9][0-9]{0,5})")
_RESOLUTION = re.compile(r"LR([1-9][0-9]{0,5})(CA)?")
_BARE_AMENDMENT = re.compile(r"([1-9][0-9]{0,5})CA")
_PARTS = re.compile(r"(LB|LR)([1-9][0-9]*)(CA)?")
_EXAMPLES = "Enter a bill number such as 451, LB451 or LR19CA."


class BillLookupError(Exception):
    def __init__(self, code: str, message: str):
        super().__init__(message)
        self.code = code
        self.message = message


def parse_bill_number(text: str) -> str:
    """Accept '451', 'LB451', 'lb 451', 'LR102', 'LR19CA', '19CA'; return the canonical form.

    A bare number is an LB bill. Constitutional amendments are always LR numbers, so a bare
    '19CA' means LR19CA.
    """
    if not isinstance(text, str):
        raise BillLookupError("invalid_bill_number", _EXAMPLES)
    cleaned = re.sub(r"\s+", "", text).upper()
    resolution = _RESOLUTION.fullmatch(cleaned) or _BARE_AMENDMENT.fullmatch(cleaned)
    if resolution is not None:
        return "LR" + resolution.group(1) + ("CA" if cleaned.endswith("CA") else "")
    if re.fullmatch(r"(?:LB)?[0-9]{1,6}(?:A|CA)", cleaned):
        raise BillLookupError(
            "unsupported_bill",
            "Bills with an A suffix are not supported yet. "
            "Constitutional amendments are LR numbers such as LR19CA.",
        )
    match = _BILL.fullmatch(cleaned)
    if match is None:
        raise BillLookupError("invalid_bill_number", _EXAMPLES)
    return "LB" + match.group(1)


async def resolve_bill_url(
    bill_number: str,
    *,
    transport: httpx.AsyncBaseTransport | None = None,
    limits: FetchLimits | None = None,
) -> str:
    """Return the canonical bill-page URL for a canonical 'LB<digits>', 'LR<digits>' or
    'LR<digits>CA' number."""
    limits = limits or FetchLimits()
    parts = _PARTS.fullmatch(bill_number) if isinstance(bill_number, str) else None
    if parts is None or (parts.group(1) == "LB" and parts.group(3)):
        raise BillLookupError("invalid_bill_number", _EXAMPLES)
    form = {"Prefix": parts.group(1), "Number": parts.group(2), "Suffix": parts.group(3) or ""}
    try:
        async with asyncio.timeout(limits.request_timeout):
            async with httpx.AsyncClient(
                transport=transport,
                follow_redirects=False,
                trust_env=False,
                timeout=httpx.Timeout(limits.read_timeout, connect=limits.connect_timeout),
                headers={
                    "Accept-Encoding": "identity",
                    "User-Agent": "nebraska-bill-packet/0.1 (user-initiated local retrieval)",
                },
            ) as client:
                # The body is never read: only the status and Location matter.
                async with client.stream("POST", SEARCH_URL, data=form) as response:
                    status = response.status_code
                    locations = response.headers.get_list("location")
    except (TimeoutError, httpx.TimeoutException) as exc:
        raise BillLookupError("timeout", "The Legislature's site did not respond in time.") from exc
    except httpx.InvalidURL as exc:
        # The HTTP library rejects some malformed Location headers before we see them.
        raise BillLookupError(
            "lookup_failed",
            "The Legislature's site sent an unexpected address, so it was not followed.",
        ) from exc
    except httpx.HTTPError as exc:
        raise BillLookupError(
            "network_error", f"Could not reach the Legislature's site ({type(exc).__name__})."
        ) from exc
    if status not in _REDIRECTS:
        raise BillLookupError(
            "not_found",
            f"The Legislature's site did not point to a bill page for {bill_number} "
            f"(HTTP {status}). Check the number, or use a bill-page URL instead.",
        )
    if len(locations) != 1 or not locations[0]:
        raise BillLookupError("lookup_failed", "The Legislature's site gave an unclear answer.")
    try:
        target = validate_bill_url(resolve_link(SEARCH_URL, locations[0]))
    except UnsafeUrlError as exc:
        raise BillLookupError(
            "lookup_failed",
            "The Legislature's site sent an unexpected address, so it was not followed.",
        ) from exc
    if target.bill_number not in (None, bill_number):
        raise BillLookupError(
            "lookup_mismatch",
            f"The Legislature's site pointed to {target.bill_number}, not {bill_number}.",
        )
    # docnum is forced to the requested bill so the page fetch verifies the identity.
    query = {"DocumentID": target.document_id, "docnum": bill_number}
    if target.legislature is not None:
        query["leg"] = target.legislature
    return validate_bill_url(BASE_URL + "/bills/view_bill.php?" + urlencode(query)).url
