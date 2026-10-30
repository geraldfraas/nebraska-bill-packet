"""Synthetic structural regressions; not a claim of live coverage of 2,000 bills."""

import pytest

from backend.app.models import PACKET_ORDER, BillIdentity, DocumentKind
from backend.app.services.legislature import (
    DiscoveryError,
    parse_bill_page,
    parse_fiscal_page,
)

BILL_URL = "https://nebraskalegislature.gov/bills/view_bill.php?DocumentID=59281"
FISCAL_URL = "https://nebraskalegislature.gov/bills/view_fiscal.php?DocumentID=59281"
BILL = BillIdentity("59281", "109", "LB650")


def documents(bill="LB650", folders=("Intro", "SI", "CS"), leg="109"):
    return "".join(
        f"<a href='../FloorDocs/{leg}/PDF/{folder}/{bill}.pdf'>{folder}</a>"
        for folder in folders
    )


def history(contents):
    return f'<table class="table history table-striped"><tr><td>{contents}</td></tr></table>'


def test_lb650_related_bill_links_do_not_change_primary_identity():
    # LB650's live history links to these bills incorporated by amendment.
    related = "".join(
        documents(bill, ("Intro",))
        for bill in ("LB547", "LB495", "LB494", "LB458", "LB270", "LB650")
    )
    html = documents() * 2 + history(related)
    html += "<a href='/bills/view_fiscal.php?DocumentID=59281'>Fiscal notes</a>"
    result = parse_bill_page(html, BILL_URL)
    assert result.bill == BILL
    assert tuple(doc.kind for doc in result.documents) == PACKET_ORDER[:3]
    assert all(doc.url.endswith("/LB650.pdf") for doc in result.documents)
    assert result.fiscal_listing_url == FISCAL_URL


@pytest.mark.parametrize("position", ["before", "after"])
def test_history_order_does_not_affect_identity(position):
    unrelated = history(documents("LB1", ("Intro",)))
    html = unrelated + documents() if position == "before" else documents() + unrelated
    assert parse_bill_page(html, BILL_URL).bill == BILL


def test_missing_intro_still_uses_primary_optional_links_not_history():
    html = documents(folders=("SI", "CS")) + history(documents("LB1"))
    result = parse_bill_page(html, BILL_URL)
    assert result.bill == BILL
    assert DocumentKind.INTRODUCED not in {doc.kind for doc in result.documents}


def test_history_cannot_supply_missing_primary_documents_or_fiscal_listing():
    html = documents(folders=("Intro",))
    html += history(
        documents(folders=("SI", "CS"))
        + "<a href='/bills/view_fiscal.php?DocumentID=999'>Other fiscal notes</a>"
    )
    result = parse_bill_page(html, BILL_URL)
    assert tuple(doc.kind for doc in result.documents) == (DocumentKind.INTRODUCED,)
    assert result.fiscal_listing_url is None


def test_history_only_page_cannot_establish_identity():
    with pytest.raises(DiscoveryError, match="unique bill identity"):
        parse_bill_page(history(documents()), BILL_URL)


def test_conflicting_primary_intro_links_still_fail_closed():
    with pytest.raises(DiscoveryError, match="unique bill identity"):
        parse_bill_page(documents() + documents("LB1") + history(documents()), BILL_URL)


def test_non_history_tables_are_not_silently_discarded():
    html = documents() + f'<table class="other-table"><tr><td>{documents("LB1")}</td></tr>'
    with pytest.raises(DiscoveryError, match="unique bill identity"):
        parse_bill_page(html + "</table>", BILL_URL)


@pytest.mark.parametrize("hint", ["&docnum=LB1", "&leg=108"])
def test_history_filter_cannot_bypass_url_identity_hints(hint):
    html = documents() + history(documents("LB1", leg="108"))
    with pytest.raises(DiscoveryError, match="does not match"):
        parse_bill_page(html, BILL_URL + hint)


def test_regular_bill_numbers_1_through_2000_with_related_history():
    for number in range(1, 2001):
        bill = f"LB{number}"
        other = "LB2" if number == 1 else "LB1"
        result = parse_bill_page(documents(bill) + history(documents(other)), BILL_URL)
        assert result.bill == BillIdentity("59281", "109", bill)
        assert len(result.documents) == 3
        assert all(doc.url.endswith(f"/{bill}.pdf") for doc in result.documents)


def test_fiscal_discovery_is_unchanged_even_for_a_table_with_history_class():
    html = history("<a href='../FloorDocs/109/PDF/FN/LB650_20250416-113806.pdf'>Note</a>")
    result = parse_fiscal_page(html, FISCAL_URL, BILL)
    assert len(result.notes) == 1
    assert result.latest.url.endswith("LB650_20250416-113806.pdf")
