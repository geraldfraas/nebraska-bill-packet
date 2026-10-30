"""Offline regressions; generated range cases do not certify live-site coverage."""

from pathlib import Path

import pytest

from backend.app.models import PACKET_ORDER, BillIdentity
from backend.app.services.legislature import DiscoveryError, parse_bill_page
from backend.app.services.security import validate_bill_url, validate_pdf_url

BILL_URL = "https://nebraskalegislature.gov/bills/view_bill.php?DocumentID=59281"
FISCAL_URL = "https://nebraskalegislature.gov/bills/view_fiscal.php?DocumentID=59281"
BILL = BillIdentity("59281", "109", "LB650")
FIXTURE = Path(__file__).parent / "fixtures" / "bill_page_lb650_history.html"


def bill_html():
    return FIXTURE.read_text(encoding="utf-8")


def history(links, classes="history"):
    return f'<table class="{classes}"><tr><td>{links}</td></tr></table>'


def test_lb650_related_bill_history_does_not_make_identity_ambiguous():
    result = parse_bill_page(bill_html(), BILL_URL)
    assert result.bill == BILL
    assert tuple(doc.kind for doc in result.documents) == PACKET_ORDER[:3]
    assert all(doc.url.endswith("/LB650.pdf") for doc in result.documents)
    assert result.fiscal_listing_url == FISCAL_URL


@pytest.mark.parametrize("classes", ["history", "table history", "history striped"])
def test_history_tables_with_multiple_classes_are_ignored(classes):
    html = bill_html().replace('class="table history"', f'class="{classes}"')
    assert parse_bill_page(html, BILL_URL).bill == BILL


def test_multiple_history_tables_and_foreign_fiscal_listing_are_ignored():
    extra = history(
        '<a href="/FloorDocs/108/PDF/Intro/LB650.pdf">Prior legislature</a>'
        '<a href="/bills/view_fiscal.php?DocumentID=999">Other fiscal listing</a>'
    )
    result = parse_bill_page(bill_html() + extra, BILL_URL)
    assert result.bill == BILL
    assert result.fiscal_listing_url == FISCAL_URL


def test_history_only_documents_cannot_establish_identity():
    html = history('<a href="/FloorDocs/109/PDF/Intro/LB650.pdf">LB650</a>')
    with pytest.raises(DiscoveryError, match="unique bill identity"):
        parse_bill_page(html, BILL_URL)


def test_missing_intro_still_uses_nonhistory_optional_links():
    html = bill_html().replace("../FloorDocs/109/PDF/Intro/", "../Unknown/")
    result = parse_bill_page(html, BILL_URL)
    assert result.bill == BILL
    assert tuple(doc.kind for doc in result.documents) == PACKET_ORDER[1:3]


def test_history_does_not_supply_missing_optional_documents_or_listing():
    html = '<a href="/FloorDocs/109/PDF/Intro/LB650.pdf">Introduced</a>'
    html += history(
        '<a href="/FloorDocs/109/PDF/SI/LB650.pdf">Historical SI</a>'
        '<a href="/FloorDocs/109/PDF/CS/LB650.pdf">Historical CS</a>'
        '<a href="/bills/view_fiscal.php?DocumentID=59281">Historical fiscal</a>'
    )
    result = parse_bill_page(html, BILL_URL)
    assert tuple(doc.kind for doc in result.documents) == PACKET_ORDER[:1]
    assert result.fiscal_listing_url is None


@pytest.mark.parametrize("container", ["", '<div class="history">{}</div>', '<table>{}</table>'])
def test_conflicting_intro_outside_history_table_is_still_rejected(container):
    link = '<a href="/FloorDocs/109/PDF/Intro/LB547.pdf">Other bill</a>'
    extra = container.format(link) if container else link
    with pytest.raises(DiscoveryError, match="unique bill identity"):
        parse_bill_page(bill_html() + extra, BILL_URL)


@pytest.mark.parametrize("hint", ["&docnum=LB547", "&leg=108"])
def test_history_fix_does_not_bypass_query_identity_constraints(hint):
    with pytest.raises(DiscoveryError, match="does not match"):
        parse_bill_page(bill_html(), BILL_URL + hint)


def test_foreign_fiscal_listing_outside_history_is_still_rejected():
    extra = '<a href="/bills/view_fiscal.php?DocumentID=999">Other fiscal</a>'
    with pytest.raises(DiscoveryError, match="mismatched fiscal"):
        parse_bill_page(bill_html() + extra, BILL_URL)


def test_generated_bill_numbers_1_through_2000_are_not_hardcoded():
    # Synthetic pages exercise number handling, not actual live bill existence.
    template = bill_html()
    for number in range(1, 2001):
        bill_number = f"LB{number}"
        html = template.replace("LB650", bill_number)
        request = validate_bill_url(BILL_URL + f"&docnum={bill_number}&leg=109")
        result = parse_bill_page(html, request.url)
        assert result.bill == BillIdentity("59281", "109", bill_number)
        assert tuple(doc.kind for doc in result.documents) == PACKET_ORDER[:3]
        for doc in result.documents:
            assert doc.url.endswith(f"/{bill_number}.pdf")
            assert validate_pdf_url(doc.url) == doc.url
        assert result.fiscal_listing_url == FISCAL_URL
