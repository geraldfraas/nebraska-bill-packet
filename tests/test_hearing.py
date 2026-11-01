import asyncio
import io

import httpx
import pytest
from pypdf import PdfReader, PdfWriter

from backend.app.hearing import (
    HearingError,
    build_hearing_packet,
    fetch_hearing_day,
    hearing_filename,
    plan_hearing,
    retrieve_hearing,
)
from backend.app.models import BillIdentity, DocumentKind
from backend.app.schedule import HearingBlock, HearingDay, HearingItem
from backend.app.services.fetcher import (
    Availability,
    DocumentResult,
    PacketRetrieval,
    RetrievalError,
)
from backend.app.services.security import validate_bill_url

DAY = "2026-01-29"
KINDS = list(DocumentKind)
READY, MISSING, UNVERIFIED = (
    Availability.READY,
    Availability.NOT_AVAILABLE,
    Availability.COULD_NOT_VERIFY,
)


def pdf(width):
    writer = PdfWriter()
    writer.add_blank_page(width=width, height=792)
    out = io.BytesIO()
    writer.write(out)
    return out.getvalue()


def widths(data):
    return [int(p.mediabox.width) for p in PdfReader(io.BytesIO(data)).pages]


def retrieval_for(label, doc_id, base, statuses=(READY, READY, MISSING, READY)):
    """Four rows; ready rows are blank pages of width base+0..3 so order is observable."""
    docs = tuple(
        DocumentResult(
            kind,
            f"https://nebraskalegislature.gov/x/{label}/{kind.value}",
            status,
            "ready" if status == READY else "x",
            "ok" if status == READY else "not there",
            pdf(base + index) if status == READY else None,
        )
        for index, (kind, status) in enumerate(zip(KINDS, statuses, strict=True))
    )
    return PacketRetrieval(BillIdentity(doc_id, "109", label), docs)


def bill(label, doc_id, introducer="Smith"):
    return HearingItem(label, introducer, f"About {label}", "", doc_id)


APPOINTMENT = HearingItem("Appointment", "", "Cassels, Scott - Game and Parks", "")


def day_with(*items, committee="Judiciary"):
    block = HearingBlock(0, committee, "Room 1525", "1:30 PM", tuple(items))
    other = HearingBlock(1, "Revenue", "Room 1524", "1:30 PM", (bill("LB756", "10"),))
    return HearingDay(DAY, "109", (block, other))


class FakeFetcher:
    def __init__(self, table):
        self.table, self.calls = table, []

    def factory(self):
        return self

    async def __aenter__(self):
        return self

    async def __aexit__(self, *args):
        return False

    async def retrieve_bill(self, url):
        request = validate_bill_url(url)
        self.calls.append(request)
        result = self.table[request.document_id]
        if isinstance(result, Exception):
            raise result
        if callable(result):
            return await result()
        return result


def run(coro):
    return asyncio.run(coro)


async def no_sleep(_):
    return None


def retrieve(day, fetcher, index=0, committee="Judiciary", **kwargs):
    kwargs.setdefault("sleep", no_sleep)
    return run(retrieve_hearing(day, index, committee, fetcher.factory, **kwargs))


def standard():
    day = day_with(bill("LB985", "1"), APPOINTMENT, bill("LB984", "2", "DeBoer"))
    table = {"1": retrieval_for("LB985", "1", 100), "2": retrieval_for("LB984", "2", 200)}
    return day, FakeFetcher(table)


# ---------------------------------------------------------------- retrieval


def test_bills_are_fetched_one_at_a_time_in_page_order_with_identity_hints():
    day, fetcher = standard()
    result = retrieve(day, fetcher)
    assert [(c.document_id, c.bill_number, c.legislature) for c in fetcher.calls] == [
        ("1", "LB985", "109"),
        ("2", "LB984", "109"),
    ]
    assert [e.item.label for e in result.entries] == ["LB985", "Appointment", "LB984"]
    assert result.entries[1].retrieval is None and result.entries[1].problem == ""
    assert result.legislature == "109" and result.block.committee == "Judiciary"


def test_pause_between_bills_but_not_before_the_first():
    day, fetcher = standard()
    pauses = []

    async def record(seconds):
        pauses.append(seconds)

    run(retrieve_hearing(day, 0, "Judiciary", fetcher.factory, pause=0.5, sleep=record))
    assert pauses == [0.5]


def test_one_failing_bill_does_not_abort_the_others():
    day, fetcher = standard()
    fetcher.table["1"] = RetrievalError("http_error", "Source returned HTTP 503", 503)
    result = retrieve(day, fetcher)
    first, _, last = result.entries
    assert first.retrieval is None and "HTTP 503" in first.problem
    assert last.retrieval is not None and len(fetcher.calls) == 2


def test_a_page_for_a_different_bill_is_not_trusted():
    day, fetcher = standard()
    fetcher.table["1"] = retrieval_for("LB111", "1", 100)
    entry = retrieve(day, fetcher).entries[0]
    assert entry.retrieval is None and "did not match" in entry.problem


def test_duplicate_listings_are_fetched_once():
    day = day_with(bill("LB985", "1"), bill("LB985", "1"))
    fetcher = FakeFetcher({"1": retrieval_for("LB985", "1", 100)})
    result = retrieve(day, fetcher)
    assert len(fetcher.calls) == 1
    assert [e.duplicate for e in result.entries] == [False, True]
    assert len(result.documents) == 4


@pytest.mark.parametrize(
    ("index", "committee", "code", "status"),
    [(5, "Judiciary", "unknown_committee", 404), (-1, "Judiciary", "unknown_committee", 404),
     (0, "Revenue", "schedule_changed", 409)],
)
def test_wrong_committee_or_index_is_refused_before_any_fetch(index, committee, code, status):
    day, fetcher = standard()
    with pytest.raises(HearingError) as err:
        retrieve(day, fetcher, index=index, committee=committee)
    assert (err.value.code, err.value.status) == (code, status)
    assert fetcher.calls == []


def test_hearings_without_bills_or_with_too_many_are_refused():
    only_appointments = day_with(APPOINTMENT)
    with pytest.raises(HearingError) as err:
        retrieve(only_appointments, FakeFetcher({}))
    assert err.value.code == "no_bills"
    many = day_with(*(bill(f"LB{n}", str(n)) for n in range(1, 6)))
    fetcher = FakeFetcher({})
    with pytest.raises(HearingError) as err:
        retrieve(many, fetcher, max_bills=4)
    assert err.value.code == "too_many_bills" and fetcher.calls == []


def test_memory_limit_stops_the_collection_with_a_clear_error():
    day, fetcher = standard()
    one = sum(len(d.data) for d in fetcher.table["1"].documents if d.data)
    with pytest.raises(HearingError) as err:
        retrieve(day, fetcher, max_bytes=one + 1)
    assert err.value.code == "too_large" and err.value.status == 507


def test_overall_deadline_applies():
    day, fetcher = standard()

    async def slow():
        await asyncio.sleep(5)

    fetcher.table["1"] = slow
    with pytest.raises(HearingError) as err:
        retrieve(day, fetcher, deadline=0.05)
    assert err.value.code == "timeout" and err.value.status == 504


# ---------------------------------------------------------- schedule fetching


def schedule_transport(handler):
    return httpx.MockTransport(handler)


def test_schedule_is_read_from_the_fixed_hearings_url():
    page = (
        '<h2>109th Legislature</h2><div class="card"><div class="card-header leg-header">'
        '<div class="row"><div class="col-6">Revenue</div></div>'
        "<small>Location: Room 1<br />Time: 1:30 PM</small></div>"
        '<table><tr><td><div class="row"><div class="col-md-2">'
        '<a href="/bills/view_bill.php?DocumentID=9">LB9</a></div>'
        '<div class="col-md-2">X</div><div class="col-md-8">Y</div></div></td></tr></table></div>'
    )
    seen = []

    def handler(request):
        seen.append(str(request.url))
        return httpx.Response(200, text=page, headers={"content-type": "text/html"})

    result = run(fetch_hearing_day(DAY, transport=schedule_transport(handler)))
    assert seen == ["https://nebraskalegislature.gov/calendar/hearings.php?day=2026-01-29"]
    assert result.blocks[0].bills[0].document_id == "9"


REDIRECT = httpx.Response(302, headers={"location": "https://evil.example/"})
NOT_FOUND = httpx.Response(404, text="no")
WRONG_TYPE = httpx.Response(200, content=b"%PDF", headers={"content-type": "application/pdf"})
EMPTY_PAGE = httpx.Response(200, text="<p>x</p>", headers={"content-type": "text/html"})


@pytest.mark.parametrize(
    ("response", "code"),
    [
        (REDIRECT, "schedule_unavailable"),
        (NOT_FOUND, "schedule_unavailable"),
        (WRONG_TYPE, "schedule_unavailable"),
        (EMPTY_PAGE, "no_hearings"),
    ],
)
def test_odd_schedule_answers_are_refused_without_following_redirects(response, code):
    calls = []

    def handler(request):
        calls.append(str(request.url))
        return response

    with pytest.raises(HearingError) as err:
        run(fetch_hearing_day(DAY, transport=schedule_transport(handler)))
    assert err.value.code == code and len(calls) == 1


def test_schedule_size_limit_and_bad_dates():
    big = httpx.Response(200, content=b"x" * (2 * 1024 * 1024 + 10),
                         headers={"content-type": "text/html"})
    with pytest.raises(HearingError) as err:
        run(fetch_hearing_day(DAY, transport=schedule_transport(lambda r: big)))
    assert err.value.code == "schedule_unavailable"
    with pytest.raises(HearingError) as err:
        run(fetch_hearing_day("2026-13-40"))
    assert err.value.code == "invalid_day" and err.value.status == 400


def test_schedule_network_failures_are_reported():
    def refuse(request):
        raise httpx.ConnectError("down")

    def slow(request):
        raise httpx.ReadTimeout("slow")

    with pytest.raises(HearingError) as err:
        run(fetch_hearing_day(DAY, transport=schedule_transport(refuse)))
    assert err.value.code == "network_error"
    with pytest.raises(HearingError) as err:
        run(fetch_hearing_day(DAY, transport=schedule_transport(slow)))
    assert err.value.code == "timeout"


# ------------------------------------------------------------------ planning


def everything(result):
    """Select every ready document of every retrieved bill."""
    return {
        e.item.document_id: [d.kind.value for d in e.documents if d.status == READY]
        for e in result.entries
        if e.retrieval is not None
    }


def test_all_ready_documents_need_no_acknowledgment_even_without_committee_statements():
    day, fetcher = standard()
    result = retrieve(day, fetcher)
    planned = plan_hearing(result, everything(result), acknowledge=False)
    assert [len(p.documents) for p in planned] == [3, 3]
    assert all(p.omitted == () for p in planned)


def test_unverified_fiscal_note_needs_acknowledgment():
    day, fetcher = standard()
    fetcher.table["2"] = retrieval_for("LB984", "2", 200, (READY, READY, MISSING, UNVERIFIED))
    result = retrieve(day, fetcher)
    with pytest.raises(HearingError) as err:
        plan_hearing(result, everything(result), acknowledge=False)
    assert err.value.code == "acknowledgment_required"
    assert "LB984" in err.value.message and "Fiscal note" in err.value.message
    planned = plan_hearing(result, everything(result), acknowledge=True)
    assert planned[1].omitted == ("Fiscal note (newest) (could not be verified)",)


def test_leaving_out_a_ready_document_or_a_whole_bill_needs_acknowledgment():
    day, fetcher = standard()
    result = retrieve(day, fetcher)
    chosen = everything(result)
    chosen["1"] = ["introduced"]
    with pytest.raises(HearingError) as err:
        plan_hearing(result, chosen, acknowledge=False)
    assert err.value.code == "acknowledgment_required"
    chosen = everything(result)
    del chosen["2"]
    with pytest.raises(HearingError) as err:
        plan_hearing(result, chosen, acknowledge=False)
    assert "LB984 (whole bill)" in err.value.message
    assert [len(p.documents) for p in plan_hearing(result, chosen, True)] == [3, 0]


def test_a_committee_statement_that_exists_is_offered_and_leaving_it_out_is_an_omission():
    day, fetcher = standard()
    fetcher.table["1"] = retrieval_for("LB985", "1", 100, (READY, READY, READY, READY))
    result = retrieve(day, fetcher)
    chosen = everything(result)
    assert "committee_statement" in chosen["1"]
    chosen["1"].remove("committee_statement")
    with pytest.raises(HearingError):
        plan_hearing(result, chosen, acknowledge=False)


def test_failed_bills_are_omitted_with_their_reason_and_cannot_be_selected():
    day, fetcher = standard()
    fetcher.table["1"] = RetrievalError("http_error", "Source returned HTTP 503", 503)
    result = retrieve(day, fetcher)
    chosen = everything(result)
    with pytest.raises(HearingError) as err:
        plan_hearing(result, chosen, acknowledge=False)
    assert "LB985 (whole bill)" in err.value.message and "HTTP 503" in err.value.message
    with pytest.raises(HearingError) as err:
        plan_hearing(result, {**chosen, "1": ["introduced"]}, acknowledge=True)
    assert err.value.code == "document_not_ready"


@pytest.mark.parametrize(
    ("change", "code"),
    [
        ({"1": ["statement_of_intent"]}, "introduced_required"),
        ({"1": ["introduced", "bogus"]}, "invalid_selection"),
        ({"1": ["introduced", "introduced"]}, "invalid_selection"),
        ({"1": ["introduced", "committee_statement"]}, "document_not_ready"),
        ({"999": ["introduced"]}, "invalid_selection"),
    ],
)
def test_invalid_selections_are_rejected(change, code):
    day, fetcher = standard()
    result = retrieve(day, fetcher)
    with pytest.raises(HearingError) as err:
        plan_hearing(result, {**everything(result), **change}, acknowledge=True)
    assert err.value.code == code


def test_nothing_selected_is_an_error():
    day, fetcher = standard()
    with pytest.raises(HearingError) as err:
        plan_hearing(retrieve(day, fetcher), {}, acknowledge=True)
    assert err.value.code == "nothing_selected"


# ------------------------------------------------------------------- building


def built():
    day, fetcher = standard()
    result = retrieve(day, fetcher)
    planned = plan_hearing(result, everything(result), acknowledge=False)
    return result, planned, build_hearing_packet(result, planned)


def test_agenda_first_then_each_bill_in_schedule_and_packet_order():
    result, planned, (data, pages) = built()
    # agenda (1 page, width 612), LB985: 100,101,103 ; LB984: 200,201,203
    assert widths(data) == [612, 100, 101, 103, 200, 201, 203] and pages == 7
    assert data.startswith(b"%PDF-")


def test_agenda_text_lists_every_item_with_included_documents_and_disclosures():
    day, fetcher = standard()
    fetcher.table["2"] = retrieval_for("LB984", "2", 200, (READY, READY, MISSING, UNVERIFIED))
    result = retrieve(day, fetcher)
    planned = plan_hearing(result, everything(result), acknowledge=True)
    data, _ = build_hearing_packet(result, planned)
    text = PdfReader(io.BytesIO(data)).pages[0].extract_text()
    for part in (
        "Judiciary",
        "Thursday, January 29, 2026",
        "Room 1525 - 1:30 PM",
        "109th Legislature",
        "1. LB985 - Smith",
        "2. Appointment",
        "No documents: this item is not a bill.",
        "3. LB984 - DeBoer",
        "Included: Introduced bill, Statement of intent, Fiscal note (newest)",
        "Not included: Fiscal note (newest) (could not be verified)",
    ):
        assert part in text.replace("\n", " ") or part in text, part
    assert "Committee statements are not expected before a hearing" in text.replace("\n", " ")


def test_bookmarks_nest_documents_under_each_bill():
    _, _, (data, _) = built()
    outline = PdfReader(io.BytesIO(data)).outline
    titles = [item.title for item in outline if not isinstance(item, list)]
    assert titles == ["Agenda", "LB985 - Smith", "LB984 - DeBoer"]
    children = [[c.title for c in item] for item in outline if isinstance(item, list)]
    assert children == [
        ["Introduced bill", "Statement of intent", "Fiscal note (newest)"],
        ["Introduced bill", "Statement of intent", "Fiscal note (newest)"],
    ]


def test_omitted_whole_bill_appears_on_the_agenda_but_not_in_the_body():
    day, fetcher = standard()
    result = retrieve(day, fetcher)
    chosen = everything(result)
    del chosen["2"]
    planned = plan_hearing(result, chosen, acknowledge=True)
    data, pages = build_hearing_packet(result, planned)
    assert widths(data) == [612, 100, 101, 103] and pages == 4
    text = PdfReader(io.BytesIO(data)).pages[0].extract_text().replace("\n", " ")
    assert "LB984 - DeBoer" in text and "Not included: left out by choice" in text


def test_a_corrupt_retained_document_gives_an_actionable_error():
    day, fetcher = standard()
    result = retrieve(day, fetcher)
    planned = plan_hearing(result, everything(result), acknowledge=False)
    broken = DocumentResult(
        DocumentKind.INTRODUCED, "u", READY, "ready", "ok", b"%PDF-1.4 not really\n%%EOF"
    )
    planned[0] = type(planned[0])(planned[0].entry, (broken,), ())
    with pytest.raises(HearingError) as err:
        build_hearing_packet(result, planned)
    assert err.value.code == "merge_failed" and "LB985" in err.value.message


@pytest.mark.parametrize(
    ("committee", "expected"),
    [
        ("Judiciary", "Judiciary_2026-01-29_hearing-packet.pdf"),
        ("Government, Military and Veterans Affairs",
         "Government-Military-and-Veterans-Affairs_2026-01-29_hearing-packet.pdf"),
        ("../../etc/passwd", "etc-passwd_2026-01-29_hearing-packet.pdf"),
        ("???", "Committee_2026-01-29_hearing-packet.pdf"),
    ],
)
def test_filename_is_a_safe_slug(committee, expected):
    day = day_with(bill("LB1", "1"), committee=committee)
    result = run(retrieve_hearing(
        day, 0, committee, FakeFetcher({"1": retrieval_for("LB1", "1", 100)}).factory,
        pause=0, sleep=no_sleep,
    ))
    assert hearing_filename(result) == expected
