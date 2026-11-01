"""Packet selection rules and PDF merging from exact retained, already-validated bytes."""

import io

from pypdf import PdfReader, PdfWriter

from backend.app.models import PACKET_ORDER, BillIdentity, DocumentKind
from backend.app.services.fetcher import Availability, DocumentResult

KIND_LABELS = {
    DocumentKind.INTRODUCED: "Introduced bill",
    DocumentKind.STATEMENT_OF_INTENT: "Statement of intent",
    DocumentKind.COMMITTEE_STATEMENT: "Committee statement",
    DocumentKind.FISCAL_NOTE: "Fiscal note (newest)",
}


class PacketError(Exception):
    def __init__(self, code: str, message: str, http_status: int = 400):
        super().__init__(message)
        self.code = code
        self.message = message
        self.http_status = http_status


def parse_selection(selected: list[str]) -> set[DocumentKind]:
    kinds: set[DocumentKind] = set()
    for value in selected:
        try:
            kind = DocumentKind(value)
        except ValueError:
            raise PacketError("invalid_selection", "Unknown document type in selection") from None
        if kind in kinds:
            raise PacketError("invalid_selection", "A document was selected more than once")
        kinds.add(kind)
    return kinds


def plan_packet(
    documents: tuple[DocumentResult, ...], selected: list[str], acknowledge_partial: bool
) -> list[DocumentResult]:
    """Return documents to merge in fixed order, or raise PacketError.

    A kind with no row at all (a fiscal note for a resolution whose page links none) cannot
    be chosen and is not an omission.
    """
    chosen = parse_selection(selected)
    by_kind = {doc.kind: doc for doc in documents}
    if DocumentKind.INTRODUCED not in chosen:
        raise PacketError("introduced_required", "The introduced bill is required in every packet")
    for kind in PACKET_ORDER:
        unusable = kind not in by_kind or by_kind[kind].status != Availability.READY
        if kind in chosen and unusable:
            raise PacketError(
                "document_not_ready",
                f"{KIND_LABELS[kind]} is not ready and cannot be included",
                409,
            )
    omitted = [
        KIND_LABELS[kind] for kind in PACKET_ORDER if kind in by_kind and kind not in chosen
    ]
    if omitted and not acknowledge_partial:
        raise PacketError(
            "acknowledgment_required",
            "Partial packet not acknowledged. Omitted: " + ", ".join(omitted),
            409,
        )
    return [by_kind[kind] for kind in PACKET_ORDER if kind in chosen]


def _ordinal(number: str) -> str:
    n = int(number)
    suffix = "th" if 10 <= n % 100 <= 20 else {1: "st", 2: "nd", 3: "rd"}.get(n % 10, "th")
    return f"{n}{suffix}"


def packet_filename(bill: BillIdentity) -> str:
    # Both parts were validated by the URL policy (bill number pattern, positive integer).
    return f"{bill.bill_number}_{_ordinal(bill.legislature)}-Legislature_packet.pdf"


def build_packet(bill: BillIdentity, documents: list[DocumentResult]) -> tuple[bytes, int]:
    """Merge exact retained bytes. Each document is a separate reader, so source
    basenames (e.g. LB966.pdf in Intro/SI/CS) never collide. Returns (bytes, pages)."""
    writer = PdfWriter()
    for doc in documents:
        label = KIND_LABELS[doc.kind]
        if doc.data is None:
            raise PacketError("merge_failed", f"{label} has no retained data", 500)
        try:
            reader = PdfReader(io.BytesIO(doc.data), strict=True)
            writer.append(reader, outline_item=label, import_outline=False)
        except Exception as exc:
            raise PacketError(
                "merge_failed",
                f"The {label.lower()} PDF could not be combined ({type(exc).__name__}). "
                "Download it from the Legislature's site and try the other documents.",
                500,
            ) from exc
    writer.add_metadata({"/Title": f"{bill.bill_number}, {_ordinal(bill.legislature)} Legislature"})
    try:
        out = io.BytesIO()
        writer.write(out)
    except Exception as exc:
        raise PacketError(
            "merge_failed", f"The merged PDF could not be written ({type(exc).__name__})", 500
        ) from exc
    return out.getvalue(), len(writer.pages)
