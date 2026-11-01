"""Read the Legislature's daily hearing schedule (calendar/hearings.php).

Each committee hearing is a card with a header (name, room, time) and a table of items.
Bills (LB), resolutions (LR) and constitutional amendments (LR...CA) link to their own page
by internal DocumentID, so no number lookup is needed. Anything that is not a verified
bill link (appointments, odd rows) is kept as an "other" item so it can be disclosed rather
than silently dropped.
"""

import re
from dataclasses import dataclass
from datetime import date
from urllib.parse import urljoin

from bs4 import BeautifulSoup

from backend.app.services.security import BASE_URL, BILL_NUMBER, UnsafeUrlError, validate_bill_url

HEARINGS_PATH = "/calendar/hearings.php"
_DAY = re.compile(r"[0-9]{4}-[0-9]{2}-[0-9]{2}\Z")
_LEGISLATURE = re.compile(r"\b([1-9][0-9]*)(?:st|nd|rd|th) Legislature\b")
_PLACE = re.compile(r"Location:\s*(?P<place>.*?)\s*Time:\s*(?P<time>.*)\Z", re.S)


class ScheduleError(Exception):
    def __init__(self, code: str, message: str):
        super().__init__(message)
        self.code = code
        self.message = message


@dataclass(frozen=True)
class HearingItem:
    label: str
    introducer: str
    description: str
    note: str
    document_id: str | None = None

    @property
    def is_bill(self) -> bool:
        return self.document_id is not None


@dataclass(frozen=True)
class HearingBlock:
    index: int
    committee: str
    location: str
    time: str
    items: tuple[HearingItem, ...]

    @property
    def bills(self) -> tuple[HearingItem, ...]:
        return tuple(item for item in self.items if item.is_bill)


@dataclass(frozen=True)
class HearingDay:
    day: str
    legislature: str | None
    blocks: tuple[HearingBlock, ...]


def validate_day(day: str) -> str:
    if not isinstance(day, str) or not _DAY.fullmatch(day):
        raise ScheduleError("invalid_day", "Enter a date such as 2026-01-29.")
    try:
        parsed = date.fromisoformat(day)
    except ValueError as exc:
        raise ScheduleError("invalid_day", "That is not a real calendar date.") from exc
    if not 2007 <= parsed.year <= 2100:
        raise ScheduleError("invalid_day", "Enter a date between 2007 and 2100.")
    return day


def hearings_url(day: str) -> str:
    return f"{BASE_URL}{HEARINGS_PATH}?day={validate_day(day)}"


def _clean(text: str) -> str:
    return re.sub(r"\s+", " ", text).strip()


def _parse_item(td) -> HearingItem:
    for span in td.select("span.d-md-none"):
        span.decompose()  # mobile-only "Document:" captions
    for form in td.find_all("form"):
        form.decompose()  # comment-submission forms are not content
    row = td.select_one("div.row")
    cols = row.find_all("div", recursive=False) if row is not None else []
    if len(cols) < 3:
        return HearingItem("Unrecognized item", "", _clean(td.get_text(" ")), "")
    label_cell, introducer_cell, description_cell = cols[:3]
    label = _clean(label_cell.get_text(" "))
    document_id = None
    link = label_cell.find("a", href=True)
    if link is not None and BILL_NUMBER.fullmatch(_clean(link.get_text())):
        try:
            request = validate_bill_url(urljoin(BASE_URL + HEARINGS_PATH, link["href"]))
        except UnsafeUrlError:
            request = None
        # The link must be a plain bill page for the very bill it is labelled as.
        if request is not None and request.bill_number in (None, label):
            document_id = request.document_id
    description = _clean(description_cell.get_text(" "))
    introducer = _clean(introducer_cell.get_text(" "))
    row.decompose()
    return HearingItem(label, introducer, description, _clean(td.get_text(" ")), document_id)


def parse_hearing_page(html: str, day: str) -> HearingDay:
    validate_day(day)
    soup = BeautifulSoup(html, "html.parser")
    legislature_match = _LEGISLATURE.search(soup.get_text(" "))
    blocks = []
    for card in soup.select("div.card"):
        header = card.select_one(".leg-header")
        if header is None:
            continue
        name_cell = header.select_one("div.row > div")
        committee = _clean(name_cell.get_text(" ")) if name_cell is not None else ""
        if not committee:
            raise ScheduleError(
                "unexpected_page",
                "A hearing on that page has no committee name, so the page was not used.",
            )
        small = header.find("small")
        place = _PLACE.search(_clean(small.get_text(" "))) if small is not None else None
        items = tuple(
            _parse_item(td)
            for row in card.select("table tr")
            if (td := row.find("td")) is not None
        )
        blocks.append(
            HearingBlock(
                len(blocks),
                committee,
                place.group("place") if place else "",
                place.group("time") if place else "",
                items,
            )
        )
    if not blocks:
        raise ScheduleError(
            "no_hearings",
            "No hearings were found on that page. There may be none on that date.",
        )
    return HearingDay(
        day, legislature_match.group(1) if legislature_match else None, tuple(blocks)
    )
