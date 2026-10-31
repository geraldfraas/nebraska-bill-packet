"""Committee-hearing packets: one PDF for the bills a committee hears on a given day.

Flow: read the day's hearing schedule, pick one committee's hearing, retrieve each of its
bills one at a time (reusing the single-bill retrieval, so every URL/redirect/PDF safeguard
still applies), then merge an agenda page plus each bill's chosen documents from the exact
retained bytes. Nothing is fetched again when the packet is built.
"""

import asyncio
import io
import re
from collections.abc import Callable
from dataclasses import dataclass
from datetime import date
from urllib.parse import urlencode

import httpx
from pypdf import PdfReader, PdfWriter

from backend.app.agenda import AgendaItem, build_agenda_pdf
from backend.app.models import PACKET_ORDER, DocumentKind
from backend.app.packet import KIND_LABELS, PacketError, parse_selection
from backend.app.schedule import (
    HearingBlock,
    HearingDay,
    HearingItem,
    ScheduleError,
    hearings_url,
    parse_hearing_page,
)
from backend.app.services.fetcher import (
    Availability,
    DocumentResult,
    PacketRetrieval,
    RetrievalError,
)
from backend.app.services.security import BASE_URL, UnsafeUrlError, validate_bill_url

MAX_BILLS = 25
MAX_RETAINED_BYTES = 192 * 1024 * 1024
RETRIEVAL_DEADLINE = 600.0
PAUSE_BETWEEN_BILLS = 0.25
MAX_SCHEDULE_BYTES = 2 * 1024 * 1024
_HTML_TYPES = {"text/html", "application/xhtml+xml"}


class HearingError(Exception):
    def __init__(self, code: str, message: str, status: int = 400):
        super().__init__(message)
        self.code = code
        self.message = message
        self.status = status


@dataclass(frozen=True)
class HearingEntry:
    item: HearingItem
    retrieval: PacketRetrieval | None = None
    problem: str = ""
    duplicate: bool = False

    @property
    def documents(self) -> tuple[DocumentResult, ...]:
        return self.retrieval.documents if self.retrieval is not None else ()


@dataclass(frozen=True)
class HearingRetrieval:
    day: str
    legislature: str | None
    block: HearingBlock
    entries: tuple[HearingEntry, ...]

    @property
    def documents(self) -> tuple[DocumentResult, ...]:
        """All retained documents; lets ResultStore account for memory without changes."""
        return tuple(doc for entry in self.entries for doc in entry.documents)


async def fetch_hearing_day(
    day: str, *, transport: httpx.AsyncBaseTransport | None = None, timeout: float = 30.0
) -> HearingDay:
    """Fetch and parse one day's hearing schedule from the Legislature's fixed URL."""
    try:
        url = hearings_url(day)
    except ScheduleError as exc:
        raise HearingError(exc.code, exc.message, 400) from exc
    data = bytearray()
    try:
        async with asyncio.timeout(timeout):
            async with httpx.AsyncClient(
                transport=transport,
                follow_redirects=False,
                trust_env=False,
                timeout=httpx.Timeout(10.0, connect=5.0),
                headers={
                    "Accept-Encoding": "identity",
                    "User-Agent": "nebraska-bill-packet/0.1 (user-initiated local retrieval)",
                },
            ) as client:
                async with client.stream("GET", url) as response:
                    if response.status_code != 200:
                        raise HearingError(
                            "schedule_unavailable",
                            "The Legislature's site answered HTTP "
                            f"{response.status_code} for that date's hearings.",
                            502,
                        )
                    media = response.headers.get("content-type", "").split(";", 1)[0]
                    if media.strip().lower() not in _HTML_TYPES:
                        raise HearingError(
                            "schedule_unavailable", "The hearings page was not a web page.", 502
                        )
                    if response.headers.get("content-encoding", "identity").lower() != "identity":
                        raise HearingError(
                            "schedule_unavailable", "The hearings page was compressed.", 502
                        )
                    async for chunk in response.aiter_bytes(chunk_size=64 * 1024):
                        data.extend(chunk)
                        if len(data) > MAX_SCHEDULE_BYTES:
                            raise HearingError(
                                "schedule_unavailable", "The hearings page was too large.", 502
                            )
    except (TimeoutError, httpx.TimeoutException) as exc:
        raise HearingError(
            "timeout", "The Legislature's site did not respond in time.", 504
        ) from exc
    except httpx.HTTPError as exc:
        raise HearingError(
            "network_error", f"Could not reach the Legislature's site ({type(exc).__name__}).", 502
        ) from exc
    try:
        return parse_hearing_page(bytes(data).decode("utf-8-sig"), day)
    except UnicodeError as exc:
        raise HearingError("unexpected_page", "The hearings page could not be read.", 502) from exc
    except ScheduleError as exc:
        status = 404 if exc.code == "no_hearings" else 502
        raise HearingError(exc.code, exc.message, status) from exc


def _bill_page_url(item: HearingItem, legislature: str | None) -> str:
    query = {"DocumentID": item.document_id, "docnum": item.label}
    if legislature:
        query["leg"] = legislature
    return validate_bill_url(f"{BASE_URL}/bills/view_bill.php?{urlencode(query)}").url


def _size(retrieval: PacketRetrieval) -> int:
    return sum(len(doc.data) for doc in retrieval.documents if doc.data is not None)


async def retrieve_hearing(
    day: HearingDay,
    block_index: int,
    committee: str,
    fetcher_factory: Callable,
    *,
    pause: float = PAUSE_BETWEEN_BILLS,
    deadline: float = RETRIEVAL_DEADLINE,
    max_bills: int = MAX_BILLS,
    max_bytes: int = MAX_RETAINED_BYTES,
    sleep: Callable = asyncio.sleep,
) -> HearingRetrieval:
    """Retrieve every bill of one hearing sequentially; one bad bill never aborts the rest."""
    if type(block_index) is not int or not 0 <= block_index < len(day.blocks):
        raise HearingError("unknown_committee", "That hearing is not on the page any more.", 404)
    block = day.blocks[block_index]
    if block.committee != committee:
        raise HearingError(
            "schedule_changed", "The schedule changed. Reload the date and choose again.", 409
        )
    unique = {item.document_id for item in block.bills}
    if not unique:
        raise HearingError("no_bills", "That hearing lists no bills to collect.", 422)
    if len(unique) > max_bills:
        raise HearingError(
            "too_many_bills",
            f"That hearing lists {len(unique)} bills; the limit is {max_bills}.",
            413,
        )
    entries: list[HearingEntry] = []
    seen: set[str] = set()
    total = 0
    try:
        async with asyncio.timeout(deadline):
            async with fetcher_factory() as fetcher:
                for item in block.items:
                    if not item.is_bill:
                        entries.append(HearingEntry(item))
                        continue
                    if item.document_id in seen:
                        entries.append(
                            HearingEntry(item, problem="Listed more than once.", duplicate=True)
                        )
                        continue
                    if seen and pause:
                        await sleep(pause)
                    seen.add(item.document_id)
                    try:
                        url = _bill_page_url(item, day.legislature)
                        retrieval = await fetcher.retrieve_bill(url)
                    except (UnsafeUrlError, RetrievalError) as exc:
                        problem = f"Could not read the bill: {exc}"
                        entries.append(HearingEntry(item, problem=problem))
                        continue
                    bill = retrieval.bill
                    if (bill.bill_number, bill.document_id) != (item.label, item.document_id):
                        entries.append(
                            HearingEntry(item, problem="The bill page did not match the schedule.")
                        )
                        continue
                    total += _size(retrieval)
                    if total > max_bytes:
                        raise HearingError(
                            "too_large",
                            "These bills together are larger than the memory limit. "
                            "Choose a smaller hearing.",
                            507,
                        )
                    entries.append(HearingEntry(item, retrieval))
    except TimeoutError as exc:
        raise HearingError(
            "timeout", "Collecting these bills took too long. Try again.", 504
        ) from exc
    return HearingRetrieval(day.day, day.legislature, block, tuple(entries))


@dataclass(frozen=True)
class PlannedBill:
    entry: HearingEntry
    documents: tuple[DocumentResult, ...]
    omitted: tuple[str, ...]


def _expected_absent(doc: DocumentResult) -> bool:
    """A committee statement is written after the hearing, so its absence is normal."""
    return doc.kind == DocumentKind.COMMITTEE_STATEMENT and doc.status == Availability.NOT_AVAILABLE


def _why_missing(doc: DocumentResult) -> str:
    if doc.status == Availability.READY:
        return "left out by choice"
    if doc.status == Availability.NOT_AVAILABLE:
        return "not available"
    return "could not be verified"


def plan_hearing(
    retrieval: HearingRetrieval, selection: dict[str, list[str]], acknowledge: bool
) -> list[PlannedBill]:
    """Validate the user's choices; raise HearingError unless the packet is allowed."""
    bills = [e for e in retrieval.entries if e.item.is_bill and not e.duplicate]
    known = {e.item.document_id for e in bills}
    if set(selection) - known:
        raise HearingError("invalid_selection", "The selection names a bill not in this hearing.")
    planned: list[PlannedBill] = []
    omissions: list[str] = []
    for entry in bills:
        label, doc_id = entry.item.label, entry.item.document_id
        chosen_names = selection.get(doc_id) or []
        if entry.retrieval is None:
            if chosen_names:
                raise HearingError(
                    "document_not_ready",
                    f"{label} could not be retrieved and cannot be included.",
                    409,
                )
            planned.append(PlannedBill(entry, (), (entry.problem,)))
            omissions.append(f"{label} (whole bill): {entry.problem}")
            continue
        if not chosen_names:
            planned.append(PlannedBill(entry, (), ("left out by choice",)))
            omissions.append(f"{label} (whole bill): left out by choice")
            continue
        try:
            chosen = parse_selection(chosen_names)
        except PacketError as exc:
            raise HearingError(exc.code, f"{label}: {exc.message}") from exc
        if DocumentKind.INTRODUCED not in chosen:
            raise HearingError(
                "introduced_required", f"{label}: the introduced bill is required in every packet."
            )
        by_kind = {doc.kind: doc for doc in entry.retrieval.documents}
        docs = []
        missing = []
        for kind in PACKET_ORDER:
            doc = by_kind[kind]
            if kind in chosen:
                if doc.status != Availability.READY:
                    raise HearingError(
                        "document_not_ready",
                        f"{label}: {KIND_LABELS[kind]} is not ready and cannot be included.",
                        409,
                    )
                docs.append(doc)
            elif not _expected_absent(doc):
                missing.append(f"{KIND_LABELS[kind]} ({_why_missing(doc)})")
        planned.append(PlannedBill(entry, tuple(docs), tuple(missing)))
        omissions.extend(f"{label}: {text}" for text in missing)
    if not any(plan.documents for plan in planned):
        raise HearingError("nothing_selected", "Choose at least one bill to include.")
    if omissions and not acknowledge:
        raise HearingError(
            "acknowledgment_required",
            "Partial packet not acknowledged. Omitted: " + "; ".join(omissions),
            409,
        )
    return planned


def _ordinal(number: str) -> str:
    n = int(number)
    suffix = "th" if 10 <= n % 100 <= 20 else {1: "st", 2: "nd", 3: "rd"}.get(n % 10, "th")
    return f"{n}{suffix}"


def hearing_filename(retrieval: HearingRetrieval) -> str:
    slug = re.sub(r"[^A-Za-z0-9]+", "-", retrieval.block.committee).strip("-")[:60] or "Committee"
    return f"{slug}_{retrieval.day}_hearing-packet.pdf"


def _agenda_items(retrieval: HearingRetrieval, planned: list[PlannedBill]) -> list[AgendaItem]:
    by_id = {plan.entry.item.document_id: plan for plan in planned}
    items = []
    for entry in retrieval.entries:
        item = entry.item
        if entry.duplicate:
            continue
        heading = f"{item.label} - {item.introducer}" if item.introducer else item.label
        notes: list[str] = []
        if not item.is_bill:
            notes.append("No documents: this item is not a bill.")
        else:
            plan = by_id[item.document_id]
            if plan.documents:
                notes.append("Included: " + ", ".join(KIND_LABELS[d.kind] for d in plan.documents))
            if plan.omitted:
                notes.append("Not included: " + "; ".join(plan.omitted))
        if item.note:
            notes.append(item.note)
        items.append(AgendaItem(heading, item.description, tuple(notes)))
    return items


def build_hearing_packet(
    retrieval: HearingRetrieval, planned: list[PlannedBill]
) -> tuple[bytes, int]:
    """Agenda page, then each planned bill's documents in schedule and packet order."""
    parsed = date.fromisoformat(retrieval.day)
    subtitle = [f"Public hearing - {parsed:%A}, {parsed:%B} {parsed.day}, {parsed.year}"]
    place = " - ".join(part for part in (retrieval.block.location, retrieval.block.time) if part)
    if place:
        subtitle.append(place)
    if retrieval.legislature:
        subtitle.append(f"{_ordinal(retrieval.legislature)} Legislature")
    agenda = build_agenda_pdf(
        retrieval.block.committee,
        subtitle,
        _agenda_items(retrieval, planned),
        "Compiled from the Legislature's hearing schedule for "
        f"{retrieval.day}. The listed order may not be the order bills are heard. "
        "Committee statements are not expected before a hearing.",
    )
    writer = PdfWriter()
    writer.append(PdfReader(io.BytesIO(agenda)), import_outline=False)
    bookmarks: list[tuple[str, int, list[tuple[str, int]]]] = [("Agenda", 0, [])]
    for plan in planned:
        if not plan.documents:
            continue
        item = plan.entry.item
        start = len(writer.pages)
        children = []
        for doc in plan.documents:
            children.append((KIND_LABELS[doc.kind], len(writer.pages)))
            try:
                reader = PdfReader(io.BytesIO(doc.data or b""), strict=True)
                writer.append(reader, import_outline=False)
            except Exception as exc:
                raise HearingError(
                    "merge_failed",
                    f"The {KIND_LABELS[doc.kind].lower()} PDF for {item.label} could not be "
                    f"combined ({type(exc).__name__}).",
                    500,
                ) from exc
        title = f"{item.label} - {item.introducer}" if item.introducer else item.label
        bookmarks.append((title, start, children))
    for title, page, children in bookmarks:
        parent = writer.add_outline_item(title, page)
        for child_title, child_page in children:
            writer.add_outline_item(child_title, child_page, parent=parent)
    writer.add_metadata({"/Title": f"{retrieval.block.committee} hearing, {retrieval.day}"})
    out = io.BytesIO()
    try:
        writer.write(out)
    except Exception as exc:
        raise HearingError(
            "merge_failed", f"The merged PDF could not be written ({type(exc).__name__})", 500
        ) from exc
    return out.getvalue(), len(writer.pages)
