"""Framework-free inspection and packet workflow used by the HTTP routes."""

import asyncio
import logging
from collections.abc import Awaitable, Callable

from backend.app.config import FetchLimits
from backend.app.lookup import BillLookupError, parse_bill_number, resolve_bill_url
from backend.app.models import DocumentKind
from backend.app.packet import (
    KIND_LABELS,
    PacketError,
    build_packet,
    packet_filename,
    plan_packet,
)
from backend.app.services.fetcher import (
    Availability,
    DocumentFetcher,
    DocumentResult,
    RetrievalError,
)
from backend.app.services.security import UnsafeUrlError, validate_bill_url
from backend.app.settings import ServiceSettings
from backend.app.store import ResultStore, StoreError

log = logging.getLogger(__name__)

STATUS_LABELS = {
    Availability.READY: "Ready",
    Availability.NOT_AVAILABLE: "Not available",
    Availability.COULD_NOT_VERIFY: "Could not verify",
}
_UNCONFIRMED = " This does not mean the document is missing."
_FAILURE_TEXT = {
    "missing": "The Legislature's site reports that this document does not exist.",
    "timeout": "The Legislature's site did not respond in time." + _UNCONFIRMED,
    "validation_timeout": "Checking the PDF took too long, so it was not trusted.",
    "validator_error": "The PDF checker could not run, so the file was not trusted.",
    "network_error": "The connection to the Legislature's site failed." + _UNCONFIRMED,
    "http_error": "The Legislature's site returned an error, so availability could not be "
    "confirmed.",
    "invalid_pdf": "A file was downloaded but it is not a readable, unencrypted PDF.",
    "too_large": "The file is larger than the per-document size limit.",
    "packet_too_large": "Adding this file would exceed the packet download size limit.",
    "unsafe_url": "A link or redirect did not match the expected bill document, so it was "
    "not followed.",
    "unverified_source": "The fiscal-note listing could not be confirmed, so the newest note "
    "is unknown. An older note is never substituted.",
    "invalid_source": "The Legislature's page was not in the expected format.",
    "content_type": "The site returned something other than a PDF.",
}
_LOOKUP_STATUS = {"not_found": 404, "timeout": 504}


class ApiError(Exception):
    def __init__(self, status: int, code: str, message: str):
        super().__init__(message)
        self.status = status
        self.code = code
        self.message = message


def friendly_reason(doc: DocumentResult) -> str:
    if doc.status == Availability.READY:
        return f"Readable PDF checked ({len(doc.data or b'') / 1024:.0f} KB)."
    return _FAILURE_TEXT.get(doc.code, "Availability could not be confirmed." + _UNCONFIRMED)


def describe_document(doc: DocumentResult) -> dict:
    ready = doc.status == Availability.READY
    return {
        "kind": doc.kind.value,
        "label": KIND_LABELS[doc.kind],
        "status": doc.status.value,
        "status_label": STATUS_LABELS[doc.status],
        "reason": friendly_reason(doc),
        "detail": None if ready else doc.reason,
        "source_url": doc.url,
        "size_bytes": len(doc.data) if doc.data is not None else None,
        "selectable": ready,
        "required": doc.kind == DocumentKind.INTRODUCED,
    }


class PacketService:
    def __init__(
        self,
        settings: ServiceSettings,
        store: ResultStore,
        fetcher_factory: Callable[[], DocumentFetcher] | None = None,
        resolver: Callable[[str], Awaitable[str]] | None = None,
    ):
        self.settings = settings
        self.store = store
        self._factory = fetcher_factory or (lambda: DocumentFetcher(FetchLimits()))
        self._resolver = resolver or resolve_bill_url
        self._active = 0
        self._merge_gate = asyncio.Semaphore(1)

    @property
    def active_inspections(self) -> int:
        return self._active

    async def inspect_bill_number(self, text: str) -> dict:
        """Typed bill number -> bill-page URL (asked of the Legislature) -> normal inspection."""
        try:
            bill = parse_bill_number(text)
        except BillLookupError as exc:
            raise ApiError(400, exc.code, exc.message) from exc
        if self._active >= self.settings.max_active_inspections:
            raise ApiError(429, "busy", "Another bill is still being checked. Wait and retry.")
        self._active += 1
        try:
            url = await self._resolver(bill)
        except BillLookupError as exc:
            raise ApiError(_LOOKUP_STATUS.get(exc.code, 502), exc.code, exc.message) from exc
        finally:
            self._active -= 1
        return await self.inspect(url)

    async def inspect(self, url: str) -> dict:
        if len(url) > self.settings.max_url_length:
            raise ApiError(400, "invalid_url", "That URL is too long.")
        try:
            request = validate_bill_url(url.strip())
        except UnsafeUrlError as exc:
            raise ApiError(
                400,
                "invalid_url",
                "Paste a full Nebraska Legislature bill-page URL, such as "
                f"https://nebraskalegislature.gov/bills/view_bill.php?DocumentID=63160 ({exc}).",
            ) from exc
        if self._active >= self.settings.max_active_inspections:
            raise ApiError(429, "busy", "Another bill is still being checked. Wait and retry.")
        self._active += 1
        try:
            async with self._factory() as fetcher:
                retrieval = await fetcher.retrieve_bill(request.url)
        except RetrievalError as exc:
            raise ApiError(
                504 if exc.code == "timeout" else 502,
                exc.code,
                f"Could not read the bill page from the Legislature's site: {exc}. "
                "Nothing was concluded about document availability.",
            ) from exc
        except Exception as exc:
            log.exception("Unexpected inspection failure")
            raise ApiError(
                500, "internal_error", "Unexpected error while checking the bill."
            ) from exc
        finally:
            self._active -= 1
        try:
            stored = self.store.add(retrieval, request.url)
        except StoreError as exc:
            raise ApiError(507, "too_large", str(exc)) from exc
        bill = retrieval.bill
        return {
            "result_id": stored.result_id,
            "expires_in_seconds": self.store.remaining_seconds(stored),
            "bill": {
                "bill_number": bill.bill_number,
                "legislature": bill.legislature,
                "document_id": bill.document_id,
                "source_url": request.url,
            },
            "introduced_ready": retrieval.introduced_ready,
            "documents": [describe_document(doc) for doc in retrieval.documents],
        }

    async def build(
        self, result_id: str, selected: list[str], acknowledge_partial: bool
    ) -> tuple[str, bytes, list[str], int]:
        """Uses only retained bytes; the fetcher is never touched."""
        stored = self.store.get(result_id)
        if stored is None:
            raise ApiError(
                404,
                "result_not_found",
                "These results expired or were cleared. Check the bill again.",
            )
        try:
            docs = plan_packet(stored.retrieval.documents, selected, acknowledge_partial)
            async with self._merge_gate:
                data, pages = await asyncio.to_thread(build_packet, stored.retrieval.bill, docs)
        except PacketError as exc:
            raise ApiError(exc.http_status, exc.code, exc.message) from exc
        return (
            packet_filename(stored.retrieval.bill),
            data,
            [doc.kind.value for doc in docs],
            pages,
        )
