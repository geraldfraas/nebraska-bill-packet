import pytest

from backend.app.models import BillIdentity, DocumentKind
from backend.app.packet import PacketError, plan_packet
from backend.app.schedule import parse_hearing_page
from backend.app.services.fetcher import Availability, DocumentResult
from backend.app.services.legislature import (
    DiscoveryError,
    parse_bill_page,
    parse_fiscal_page,
)

BASE = "https://nebraskalegislature.gov"
BILL_URL = BASE + "/bills/view_bill.php?DocumentID=59458&docnum=LR19CA&leg=109"
FISCAL_URL = BASE + "/bills/view_fiscal.php?DocumentID=59458"
BILL = BillIdentity("59458", "109", "LR19CA")
INTRO = '<a href="/FloorDocs/109/PDF/Intro/LR19CA.pdf">Introduced</a>'
SI = '<a href="/FloorDocs/109/PDF/SI/LR19CA.pdf">Statement of intent</a>'
CS = '<a href="/FloorDocs/109/PDF/CS/LR19CA.pdf">Committee statement</a>'
FISCAL_LISTING = '<a href="/bills/view_fiscal.php?DocumentID=59458">Fiscal notes</a>'
DAY = "2026-01-29"


def test_an_amendment_page_without_a_fiscal_listing_has_no_fiscal_link():
    result = parse_bill_page(INTRO + SI, BILL_URL)
    assert result.bill == BILL
    assert [doc.kind for doc in result.documents] == [
        DocumentKind.INTRODUCED,
        DocumentKind.STATEMENT_OF_INTENT,
    ]
    assert result.fiscal_listing_url is None


def test_a_committee_statement_link_is_picked_up():
    result = parse_bill_page(INTRO + SI + CS, BILL_URL)
    assert DocumentKind.COMMITTEE_STATEMENT in {doc.kind for doc in result.documents}


def test_a_fiscal_listing_is_reported_only_when_the_page_links_one():
    result = parse_bill_page(INTRO + SI + FISCAL_LISTING, BILL_URL)
    assert result.fiscal_listing_url == FISCAL_URL


def test_fiscal_notes_for_a_resolution_parse_when_listed():
    link = '<a href="/FloorDocs/109/PDF/FN/LR19CA_20260409-091211.pdf">Fiscal note</a>'
    notes = parse_fiscal_page(link, FISCAL_URL, BILL)
    assert notes.latest.timestamp.isoformat() == "2026-04-09T09:12:11"


@pytest.mark.parametrize(
    "html",
    [
        INTRO + '<a href="/FloorDocs/109/PDF/Intro/LB19.pdf">Other</a>',
        INTRO + '<a href="/FloorDocs/109/PDF/Intro/LR19.pdf">Other</a>',
    ],
)
def test_mixed_identities_on_one_page_are_refused(html):
    with pytest.raises(DiscoveryError):
        parse_bill_page(html, BILL_URL)


def test_a_url_hint_for_a_different_resolution_is_refused():
    with pytest.raises(DiscoveryError):
        parse_bill_page(INTRO + SI, BILL_URL.replace("LR19CA", "LR19"))


def doc(kind, status=Availability.READY):
    ready = status == Availability.READY
    return DocumentResult(kind, BASE + "/x", status, "c", "r", b"%PDF" if ready else None)


THREE = (
    doc(DocumentKind.INTRODUCED),
    doc(DocumentKind.STATEMENT_OF_INTENT),
    doc(DocumentKind.COMMITTEE_STATEMENT),
)


def test_a_missing_fiscal_row_is_not_an_omission():
    chosen = ["introduced", "statement_of_intent", "committee_statement"]
    planned = plan_packet(THREE, chosen, False)
    assert [d.kind for d in planned] == [
        DocumentKind.INTRODUCED,
        DocumentKind.STATEMENT_OF_INTENT,
        DocumentKind.COMMITTEE_STATEMENT,
    ]


def test_choosing_a_document_that_has_no_row_is_refused():
    with pytest.raises(PacketError) as err:
        plan_packet(THREE, ["introduced", "fiscal_note"], True)
    assert err.value.code == "document_not_ready"


def test_leaving_out_a_present_document_still_needs_acknowledgment():
    with pytest.raises(PacketError) as err:
        plan_packet(THREE, ["introduced"], False)
    assert err.value.code == "acknowledgment_required"
    assert "Statement of intent" in err.value.message and "Fiscal" not in err.value.message


def item(label, doc_id):
    return (
        '<div class="row"><div class="col-md-2">'
        f'<a href="/bills/view_bill.php?DocumentID={doc_id}">{label}</a></div>'
        '<div class="col-md-2">Hansen</div>'
        '<div class="col-md-8">About it</div></div>'
    )


def hearing_page(*items):
    rows = "".join(f"<tr><td>{entry}</td></tr>" for entry in items)
    return (
        "<h2>109th Legislature, 1st Regular Session</h2>"
        '<div class="card"><div class="card-header leg-header">'
        '<div class="row"><div class="col-6">Executive Board</div></div>'
        "<small>Location: Room 2102<br />Time: 12:00 PM</small></div>"
        f"<table>{rows}</table></div>"
    )


def test_resolutions_and_amendments_on_a_hearing_page_are_collected():
    page = hearing_page(item("LR19CA", "59458"), item("LR102", "44600"), item("LB1", "1"))
    items = parse_hearing_page(page, DAY).blocks[0].items
    assert [(i.label, i.document_id) for i in items] == [
        ("LR19CA", "59458"),
        ("LR102", "44600"),
        ("LB1", "1"),
    ]
    assert all(i.is_bill for i in items)


def test_a_resolution_link_pointing_at_another_number_is_not_trusted():
    page = hearing_page(item("LR19CA", "59458")).replace(
        "DocumentID=59458", "DocumentID=59458&docnum=LR19"
    )
    assert parse_hearing_page(page, DAY).blocks[0].items[0].document_id is None
