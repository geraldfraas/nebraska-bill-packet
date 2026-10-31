"""Temporary, bounded, in-memory result retention. Nothing is written to disk."""

import secrets
import threading
import time
from collections import OrderedDict
from collections.abc import Callable
from dataclasses import dataclass

from backend.app.services.fetcher import PacketRetrieval
from backend.app.settings import ServiceSettings


class StoreError(Exception):
    """A result cannot be retained within the configured memory bound."""


@dataclass(frozen=True)
class StoredResult:
    result_id: str
    retrieval: PacketRetrieval
    source_url: str
    expires_at: float
    size_bytes: int


def retained_size(retrieval: PacketRetrieval) -> int:
    return sum(len(doc.data) for doc in retrieval.documents if doc.data is not None)


class ResultStore:
    """Opaque 192-bit identifiers; expired or evicted results are unrecoverable."""

    def __init__(self, settings: ServiceSettings, clock: Callable[[], float] = time.monotonic):
        self._settings = settings
        self._clock = clock
        self._items: OrderedDict[str, StoredResult] = OrderedDict()
        self._lock = threading.Lock()

    def __len__(self) -> int:
        with self._lock:
            self._purge_locked()
            return len(self._items)

    @property
    def retained_bytes(self) -> int:
        with self._lock:
            self._purge_locked()
            return sum(item.size_bytes for item in self._items.values())

    def _purge_locked(self) -> int:
        now = self._clock()
        expired = [key for key, item in self._items.items() if item.expires_at <= now]
        for key in expired:
            del self._items[key]
        return len(expired)

    def purge(self) -> int:
        with self._lock:
            return self._purge_locked()

    def add(self, retrieval: PacketRetrieval, source_url: str) -> StoredResult:
        size = retained_size(retrieval)
        if size > self._settings.max_retained_bytes:
            raise StoreError("Result is larger than the retained-memory limit")
        with self._lock:
            self._purge_locked()
            total = sum(item.size_bytes for item in self._items.values())
            # Oldest results make room; a new inspection never exceeds either bound.
            while self._items and (
                len(self._items) >= self._settings.max_results
                or total + size > self._settings.max_retained_bytes
            ):
                _, oldest = self._items.popitem(last=False)
                total -= oldest.size_bytes
            result_id = secrets.token_urlsafe(24)
            item = StoredResult(
                result_id,
                retrieval,
                source_url,
                self._clock() + self._settings.result_ttl_seconds,
                size,
            )
            self._items[result_id] = item
            return item

    def get(self, result_id: str) -> StoredResult | None:
        with self._lock:
            self._purge_locked()
            return self._items.get(result_id)

    def discard(self, result_id: str) -> bool:
        with self._lock:
            return self._items.pop(result_id, None) is not None

    def remaining_seconds(self, item: StoredResult) -> int:
        return max(0, int(item.expires_at - self._clock()))
