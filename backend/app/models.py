"""Discovery records; finding a link does not establish PDF availability."""

from dataclasses import dataclass
from datetime import datetime
from enum import Enum


class DocumentKind(str, Enum):
    INTRODUCED = "introduced"
    STATEMENT_OF_INTENT = "statement_of_intent"
    COMMITTEE_STATEMENT = "committee_statement"
    FISCAL_NOTE = "fiscal_note"


PACKET_ORDER = tuple(DocumentKind)


@dataclass(frozen=True)
class BillPageRequest:
    url: str
    document_id: str
    legislature: str | None = None
    bill_number: str | None = None


@dataclass(frozen=True)
class BillIdentity:
    document_id: str
    legislature: str
    bill_number: str


@dataclass(frozen=True)
class DocumentLink:
    kind: DocumentKind
    url: str
    timestamp: datetime | None = None


@dataclass(frozen=True)
class BillDiscovery:
    source_url: str
    bill: BillIdentity
    documents: tuple[DocumentLink, ...]
    fiscal_listing_url: str | None


@dataclass(frozen=True)
class FiscalDiscovery:
    source_url: str
    notes: tuple[DocumentLink, ...]

    @property
    def latest(self) -> DocumentLink | None:
        return self.notes[0] if self.notes else None
