import pytest

from backend.app.schedule import (
    ScheduleError,
    hearings_url,
    parse_hearing_page,
    validate_day,
)

DAY = "2026-01-29"
ANNOTATION = "This item will operate under annotated committee guidelines"

# Both cards are copied from the Legislature's hearings page for 2026-01-29 (Government,
# Military and Veterans Affairs: LB829, LB869; Natural Resources: two appointments, LB1127).
# Only the annotation note (test_assumed_annotation_markup...) uses ASSUMED markup.
HEAD = """<html><head><title>January 29th, 2026</title></head><body>
<h1>Hearings for January 29th, 2026</h1>
<h2>109th Legislature, 2nd Regular Session - Day 16</h2>
"""
GMVA = """<div class="card mb-4">
<div class="card-header leg-header">
<div class="row">
<div class="col-6">
Government, Military and Veterans Affairs
</div>
<div class="col-6 text-end">
</div>
</div>
<small>
Location: Room 1507<br />Time: 1:30 PM</small>
</div>
<table class="table table-condensed table-striped mb-0">
<tr class="bg-white d-none d-md-table-row">
<th>
<div class="row g-0">
<div class="col-md-2">Document</div>
<div class="col-md-2">Introducer</div>
<div class="col-md-8">Description</div>
</div>
</th>
</tr>
<tr>
<td>
<div class="row g-0 pb-1">
<div class="col-md-2">
<span class="d-md-none"><b>Document: </b></span>
<a href="/bills/view_bill.php?DocumentID=62944"
data-bs-toggle="popover" data-bs-content="View details about LB829">LB829</a>
</div>
<div class="col-md-2">
<span class="d-md-none"><b>Introducer: </b></span>
<a href="/bills/search_by_introducer.php?Introducer=218">Lonowski</a>
</div>
<div class="col-md-8">
<span class="d-md-none"><b>Description: </b></span>
Change provisions relating to audit examinations by the Auditor of Public Accounts
</div>
</div>
<div class="row g-2 justify-content-center">
<div class="col-md-4 pb-lg-0 pb-1">
<form action="/bills/add_statement.php" method="post">
<input type="hidden" name="doc_id" value="62944" />
<input type="hidden" name="doc_desc" value="LB829" />
<input type="hidden" name="hearing" value="7513" />
<input type="hidden" name="doc_type" value="bill" />
<input type="submit" value="Submit Comment Online" class="add-comment" />
</form>
</div>
</div>
</td>
</tr>
<tr>
<td>
<div class="row g-0 pb-1">
<div class="col-md-2">
<span class="d-md-none"><b>Document: </b></span>
<a href="/bills/view_bill.php?DocumentID=63171"
data-bs-toggle="popover" data-bs-content="View details about LB869">LB869</a>
</div>
<div class="col-md-2">
<span class="d-md-none"><b>Introducer: </b></span>
<a href="/bills/search_by_introducer.php?Introducer=198">DeKay</a>
</div>
<div class="col-md-8">
<span class="d-md-none"><b>Description: </b></span>
Change provisions relating to notice requirements for property presumed abandoned
</div>
</div>
</td>
</tr>
</table>
</div>
"""
NATURAL_RESOURCES = """<div class="card mb-4">
<div class="card-header leg-header">
<div class="row">
<div class="col-6">
Natural Resources
</div>
<div class="col-6 text-end">
</div>
</div>
<small>
Location: Room 1023<br />Time: 1:30 PM</small>
</div>
<table class="table table-condensed table-striped mb-0">
<tr class="bg-white d-none d-md-table-row">
<th>
<div class="row g-0">
<div class="col-md-2">Document</div>
<div class="col-md-2">Introducer</div>
<div class="col-md-8">Description</div>
</div>
</th>
</tr>
<tr>
<td>
<div class="row g-0 pb-1">
<div class="col-md-2">
<span class="d-md-none"><b>Document: </b></span>
Appointment
</div>
<div class="col-md-2">
<span class="d-md-none"><b>Introducer: </b></span>
</div>
<div class="col-md-8">
<span class="d-md-none"><b>Description: </b></span>
Cassels, Scott - Nebraska Game and Parks Commission
</div>
</div>
<div class="row g-2 justify-content-center">
<div class="col-md-4 pb-lg-0 pb-1">
<form action="/bills/add_statement.php" method="post">
<input type="hidden" name="doc_id" value="1856" />
<input type="hidden" name="doc_desc" value="Natural Resources hearing for Cassels, Scott " />
<input type="hidden" name="hearing" value="7527" />
<input type="hidden" name="doc_type" value="appoint" />
<input type="submit" value="Submit Comment Online" class="add-comment" />
</form>
</div>
</div>
</td>
</tr>
<tr>
<td>
<div class="row g-0 pb-1">
<div class="col-md-2">
<span class="d-md-none"><b>Document: </b></span>
Appointment
</div>
<div class="col-md-2">
<span class="d-md-none"><b>Introducer: </b></span>
</div>
<div class="col-md-8">
<span class="d-md-none"><b>Description: </b></span>
Dicke, Scott - Nebraska Natural Resources Commission
</div>
</div>
</td>
</tr>
<tr>
<td>
<div class="row g-0 pb-1">
<div class="col-md-2">
<span class="d-md-none"><b>Document: </b></span>
<a href="/bills/view_bill.php?DocumentID=63721"
data-bs-toggle="popover" data-bs-content="View details about LB1127">LB1127</a>
</div>
<div class="col-md-2">
<span class="d-md-none"><b>Introducer: </b></span>
<a href="/bills/search_by_introducer.php?Introducer=189">Dover</a>
</div>
<div class="col-md-8">
<span class="d-md-none"><b>Description: </b></span>
Provide for hangtag permits for motor vehicles under the Game Law
</div>
</div>
<div class="row g-2 justify-content-center">
<div class="col-md-4 pb-lg-0 pb-1">
<form action="/bills/add_statement.php" method="post">
<input type="hidden" name="doc_id" value="63721" />
<input type="hidden" name="doc_desc" value="LB1127" />
<input type="hidden" name="hearing" value="7527" />
<input type="hidden" name="doc_type" value="bill" />
<input type="submit" value="Submit Comment Online" class="add-comment" />
</form>
</div>
</div>
</td>
</tr>
</table>
</div>
"""
PAGE = HEAD + GMVA + NATURAL_RESOURCES + "</body></html>"


def parsed():
    return parse_hearing_page(PAGE, DAY)


def test_committee_blocks_with_room_time_and_legislature():
    day = parsed()
    assert day.legislature == "109" and day.day == DAY
    first, second = day.blocks
    assert (first.index, first.committee) == (0, "Government, Military and Veterans Affairs")
    assert (first.location, first.time) == ("Room 1507", "1:30 PM")
    assert (second.index, second.committee) == (1, "Natural Resources")
    assert (second.location, second.time) == ("Room 1023", "1:30 PM")


def test_bills_keep_page_order_ids_introducers_and_descriptions():
    bills = parsed().blocks[0].bills
    assert [(b.label, b.document_id) for b in bills] == [("LB829", "62944"), ("LB869", "63171")]
    assert bills[0].introducer == "Lonowski"
    assert bills[0].description == (
        "Change provisions relating to audit examinations by the Auditor of Public Accounts"
    )


def test_form_fields_and_mobile_captions_do_not_leak_into_text():
    for block in parsed().blocks:
        for item in block.items:
            text = " ".join([item.label, item.introducer, item.description, item.note])
            assert "Submit Comment" not in text and "add_statement" not in text
            assert "Document:" not in text and "Introducer:" not in text
            assert "hearing for" not in text and item.note == ""


def test_appointments_are_kept_as_non_bill_items():
    appointment, second, bill = parsed().blocks[1].items
    assert not appointment.is_bill and appointment.label == "Appointment"
    assert appointment.introducer == "" and appointment.note == ""
    assert appointment.description == "Cassels, Scott - Nebraska Game and Parks Commission"
    assert not second.is_bill and second.description.startswith("Dicke, Scott")
    assert bill.is_bill and (bill.label, bill.document_id) == ("LB1127", "63721")
    assert bill.introducer == "Dover"
    assert [b.label for b in parsed().blocks[1].bills] == ["LB1127"]


def test_assumed_annotation_markup_is_carried_as_a_note():
    # ASSUMED: the page text shows this line, but its HTML has not been seen.
    ending = "</td>\n</tr>\n</table>"
    nr = NATURAL_RESOURCES.replace(ending, f"<div>{ANNOTATION}</div>{ending}")
    last = parse_hearing_page(HEAD + nr + "</body></html>", DAY).blocks[0].items[-1]
    assert last.label == "LB1127" and last.note == ANNOTATION


def test_unrecognized_rows_are_shown_not_dropped():
    nr = NATURAL_RESOURCES.replace(
        "</table>", "<tr><td><p>Something the page has never shown before</p></td></tr></table>"
    )
    odd = parse_hearing_page(HEAD + nr + "</body></html>", DAY).blocks[0].items[-1]
    assert not odd.is_bill and odd.label == "Unrecognized item"
    assert "never shown before" in odd.description


@pytest.mark.parametrize(
    "href",
    [
        "https://evil.example/bills/view_bill.php?DocumentID=5",
        "http://nebraskalegislature.gov/bills/view_bill.php?DocumentID=5",
        "javascript:alert(1)",
        "/bills/view_bill.php?DocumentID=5&docnum=LB111",
        "/bills/view_bill.php?DocumentID=abc",
        "/bills/view_bill.php?DocumentID=5&extra=1",
        "/bills/view_actions.php?DocumentID=5",
        "/FloorDocs/109/PDF/Intro/LB829.pdf",
    ],
)
def test_only_plain_bill_page_links_for_the_labelled_bill_count(href):
    page = PAGE.replace("/bills/view_bill.php?DocumentID=62944", href)
    first = parse_hearing_page(page, DAY).blocks[0].items[0]
    assert first.label == "LB829" and first.document_id is None


def test_a_link_with_matching_hints_is_accepted():
    href = "/bills/view_bill.php?DocumentID=62944&docnum=LB829&leg=109"
    page = PAGE.replace("/bills/view_bill.php?DocumentID=62944", href)
    assert parse_hearing_page(page, DAY).blocks[0].items[0].document_id == "62944"


def test_pages_without_hearings_or_names_are_reported():
    with pytest.raises(ScheduleError) as err:
        parse_hearing_page("<html><body><p>Nothing today</p></body></html>", DAY)
    assert err.value.code == "no_hearings"
    nameless = PAGE.replace("Government, Military and Veterans Affairs", " ")
    with pytest.raises(ScheduleError) as err:
        parse_hearing_page(nameless, DAY)
    assert err.value.code == "unexpected_page"


def test_missing_room_or_time_is_left_empty_not_invented():
    page = PAGE.replace("Location: Room 1507<br />Time: 1:30 PM", "")
    block = parse_hearing_page(page, DAY).blocks[0]
    assert (block.location, block.time) == ("", "")


def test_day_validation_and_url():
    expected = "https://nebraskalegislature.gov/calendar/hearings.php?day=2026-01-29"
    assert hearings_url(DAY) == expected
    for bad in ("", "2026-13-01", "2026-1-1", "20260129", "2026-01-29\n", "1999-01-01", None):
        with pytest.raises(ScheduleError):
            validate_day(bad)
    with pytest.raises(ScheduleError):
        parse_hearing_page(PAGE, "not-a-day")
