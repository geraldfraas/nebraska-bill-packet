"""Pure HTML discovery. No network requests and no claims that a PDF is ready."""

import re
from datetime import datetime
from urllib.parse import urlsplit

from bs4 import BeautifulSoup

from backend.app.models import (
    PACKET_ORDER,
    BillDiscovery,
    BillIdentity,
    DocumentKind,
    DocumentLink,
    FiscalDiscovery,
)
from backend.app.services.security import (
    BILL_NUMBER_PATTERN,
    UnsafeUrlError,
    resolve_link,
    validate_bill_url,
    validate_fiscal_url,
    validate_pdf_url,
)

FIXED_PATH = re.compile(
    r"/FloorDocs/(?P<leg>[1-9][0-9]*)/PDF/(?P<folder>Intro|SI|CS)/"
    r"(?P<bill>" + BILL_NUMBER_PATTERN + r")\.pdf\Z"
)
FOLDERS = {
    "Intro": DocumentKind.INTRODUCED,
    "SI": DocumentKind.STATEMENT_OF_INTENT,
    "CS": DocumentKind.COMMITTEE_STATEMENT,
}


class DiscoveryError(ValueError):
    """Unexpected page identity or ambiguous links; not proof of absence."""


def _links(html: str, page_url: str) -> set[str]:
    soup = BeautifulSoup(html, "html.parser")
    links = set()
    for anchor in soup.find_all("a", href=True):
        try:
            links.add(resolve_link(page_url, anchor["href"]))
        except UnsafeUrlError:
            continue
    return links


def parse_bill_page(html: str, page_url: str) -> BillDiscovery:
    request = validate_bill_url(page_url)
    # Bill history can link to other bills and their fiscal listings.
    # Those links are context, not evidence of this page's document identity.
    soup = BeautifulSoup(html, "html.parser")
    for history_table in soup.select("table.history"):
        history_table.decompose()
    links = _links(str(soup), request.url)
    fixed = []
    for link in sorted(links):
        match = FIXED_PATH.fullmatch(urlsplit(link).path)
        if match:
            try:
                canonical = validate_pdf_url(link)
            except UnsafeUrlError:
                continue
            fixed.append(
                (
                    match.group("leg"),
                    match.group("bill"),
                    FOLDERS[match.group("folder")],
                    canonical,
                )
            )
    # The introduced-text link is the primary identity evidence, not the query hints.
    identities = {
        (leg, bill) for leg, bill, kind, _ in fixed if kind == DocumentKind.INTRODUCED
    }
    if not identities:
        identities = {(leg, bill) for leg, bill, _, _ in fixed}
    if len(identities) != 1:
        raise DiscoveryError(
            "Cannot resolve a unique bill identity from document links"
        )
    leg, bill = identities.pop()
    if request.legislature is not None and request.legislature != leg:
        raise DiscoveryError("Page legislature does not match the URL hint")
    if request.bill_number is not None and request.bill_number != bill:
        raise DiscoveryError("Page bill number does not match the URL hint")
    documents = {
        kind: DocumentLink(kind, link)
        for link_leg, link_bill, kind, link in fixed
        if (link_leg, link_bill) == (leg, bill)
    }
    listings = set()
    for link in links:
        if urlsplit(link).path == "/bills/view_fiscal.php":
            try:
                listings.add(validate_fiscal_url(link, request.document_id))
            except UnsafeUrlError as exc:
                raise DiscoveryError(
                    "Invalid or mismatched fiscal-note listing"
                ) from exc
    return BillDiscovery(
        request.url,
        BillIdentity(request.document_id, leg, bill),
        tuple(documents[kind] for kind in PACKET_ORDER if kind in documents),
        next(iter(listings)) if listings else None,
    )


def parse_fiscal_page(html: str, page_url: str, bill: BillIdentity) -> FiscalDiscovery:
    source_url = validate_fiscal_url(page_url, bill.document_id)
    prefix = f"/FloorDocs/{bill.legislature}/PDF/FN/{bill.bill_number}_"
    notes = {}
    for link in sorted(_links(html, source_url)):
        path = urlsplit(link).path
        if not path.startswith(prefix):
            continue
        try:
            canonical = validate_pdf_url(link)
        except UnsafeUrlError as exc:
            # A bad timestamp for this bill must not cause silent fallback to an older note.
            raise DiscoveryError(
                "Malformed fiscal-note URL for the requested bill"
            ) from exc
        stamp = path[len(prefix) : -4]
        try:
            timestamp = datetime.strptime(stamp, "%Y%m%d-%H%M%S")
        except ValueError as exc:
            raise DiscoveryError("Invalid fiscal-note filename timestamp") from exc
        if timestamp.strftime("%Y%m%d-%H%M%S") != stamp:
            raise DiscoveryError("Noncanonical fiscal-note timestamp")
        notes[canonical] = DocumentLink(DocumentKind.FISCAL_NOTE, canonical, timestamp)
    ordered = sorted(
        notes.values(), key=lambda note: (note.timestamp, note.url), reverse=True
    )
    return FiscalDiscovery(source_url, tuple(ordered))
