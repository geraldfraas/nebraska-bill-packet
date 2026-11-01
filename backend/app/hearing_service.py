"""Framework-free committee-hearing workflow used by the HTTP routes."""

import asyncio
import logging
from collections.abc import Awaitable, Callable

from backend.app.config import FetchLimits
from backend.app.hearing import (
    MAX_RETAINED_BYTES,
    PAUSE_BETWEEN_BILLS,
    HearingEntry,
    HearingError,
    HearingRetrieval,
    build_hearing_packet,
    fetch_hearing_day,
    hearing_filename,
    plan_hearing,
    retrieve_hearing,
)
from backend.app.schedule import HearingBlock, HearingDay, hearings_url
from backend.app.service import ApiError, describe_document
from backend.app.services.fetcher import DocumentFetcher
from backend.app.settings import ServiceSettings
from backend.app.store import ResultStore, StoreError

log = logging.getLogger(__name__)


def _api_error(exc: HearingError) -> ApiError:
    return ApiError(exc.status, exc.code, exc.message)


def _describe_block(block: HearingBlock) -> dict:
    return {
        "index": block.index,
        "committee": block.committee,
        "location": block.location,
        "time": block.time,
        "bill_count": len({item.document_id for item in block.bills}),
        "other_count": len(block.items) - len(block.bills),
    }


def _describe_entry(entry: HearingEntry) -> dict:
    item = entry.item
    return {
        "label": item.label,
        "introducer": item.introducer,
        "description": item.description,
        "note": item.note,
        "document_id": item.document_id,
        "is_bill": item.is_bill,
        "duplicate": entry.duplicate,
        "retrieved": entry.retrieval is not None,
        "problem": entry.problem,
        "documents": [describe_document(doc) for doc in entry.documents],
    }


class HearingService:
    def __init__(
        self,
        settings: ServiceSettings,
        store: ResultStore,
        fetcher_factory: Callable[[], DocumentFetcher] | None = None,
        schedule_fetcher: Callable[[str], Awaitable[HearingDay]] | None = None,
        pause: float = PAUSE_BETWEEN_BILLS,
    ):
        self.settings = settings
        self.store = store
        self._factory = fetcher_factory or (lambda: DocumentFetcher(FetchLimits()))
        self._schedule = schedule_fetcher or fetch_hearing_day
        self._pause = pause
        self._collecting = False
        self._merge_gate = asyncio.Semaphore(1)

    async def _load(self, day: str) -> HearingDay:
        try:
            return await self._schedule(day)
        except HearingError as exc:
            raise _api_error(exc) from exc

    async def schedule(self, day: str) -> dict:
        loaded = await self._load(day)
        return {
            "day": loaded.day,
            "legislature": loaded.legislature,
            "hearings": [_describe_block(block) for block in loaded.blocks],
        }

    async def collect(self, day: str, block_index: int, committee: str) -> dict:
        """Re-read the schedule, then collect one hearing's bills; one hearing at a time."""
        if self._collecting:
            raise ApiError(429, "busy", "Another hearing is still being collected. Wait and retry.")
        self._collecting = True
        try:
            loaded = await self._load(day)
            try:
                retrieval = await retrieve_hearing(
                    loaded,
                    block_index,
                    committee,
                    self._factory,
                    pause=self._pause,
                    max_bytes=min(MAX_RETAINED_BYTES, self.settings.max_retained_bytes),
                )
            except HearingError as exc:
                raise _api_error(exc) from exc
            except Exception as exc:
                log.exception("Unexpected hearing collection failure")
                raise ApiError(
                    500, "internal_error", "Unexpected error while collecting the bills."
                ) from exc
        finally:
            self._collecting = False
        try:
            stored = self.store.add(retrieval, hearings_url(day))
        except StoreError as exc:
            raise ApiError(507, "too_large", str(exc)) from exc
        block = retrieval.block
        return {
            "result_id": stored.result_id,
            "expires_in_seconds": self.store.remaining_seconds(stored),
            "day": retrieval.day,
            "legislature": retrieval.legislature,
            "hearing": _describe_block(block),
            "items": [_describe_entry(entry) for entry in retrieval.entries],
        }

    async def build(
        self, result_id: str, selected: dict[str, list[str]], acknowledge_partial: bool
    ) -> tuple[str, bytes, int, int]:
        """Uses only retained bytes; nothing is fetched when the packet is built."""
        stored = self.store.get(result_id)
        if stored is None or not isinstance(stored.retrieval, HearingRetrieval):
            raise ApiError(
                404,
                "result_not_found",
                "These results expired or were cleared. Collect the hearing again.",
            )
        retrieval = stored.retrieval
        try:
            planned = plan_hearing(retrieval, selected, acknowledge_partial)
            async with self._merge_gate:
                data, pages = await asyncio.to_thread(build_hearing_packet, retrieval, planned)
        except HearingError as exc:
            raise _api_error(exc) from exc
        included = sum(1 for plan in planned if plan.documents)
        return hearing_filename(retrieval), data, pages, included
