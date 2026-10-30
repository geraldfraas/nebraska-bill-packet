from dataclasses import FrozenInstanceError
from pathlib import Path

import pytest

from backend.app.models import PACKET_ORDER, BillIdentity, DocumentKind
from backend.app.services.legislature import (
    DiscoveryError,
    parse_bill_page,
    parse_fiscal_page,
)

FIXTURES = Path(__file__).parent / "fixtures"
BILL_URL = "https://nebraskalegislature.gov/bills/view_bill.php?DocumentID=63160"
FISCAL_URL = "https://nebraskalegislature.gov/bills/view_fiscal.php?DocumentID=63160"
BILL = BillIdentity("63160", "109", "LB966")


def bill_html():
    return (FIXTURES / "bill_page.html").read_text(encoding="utf-8")


def fiscal_html():
    return (FIXTURES / "fiscal_notes.html").read_text(encoding="utf-8")


def test_identity_without_query_hints():
    assert parse_bill_page(bill_html(), BILL_URL).bill == BILL


def test_identity_with_query_hints():
    assert parse_bill_page(bill_html(), BILL_URL + "&docnum=LB966&leg=109").bill == BILL


def test_packet_order_and_duplicates():
    result = parse_bill_page(bill_html(), BILL_URL)
    assert tuple(doc.kind for doc in result.documents) == PACKET_ORDER[:3]
    assert len({doc.url for doc in result.documents}) == 3


def test_relative_urls_are_resolved():
    assert parse_bill_page(bill_html(), BILL_URL).documents[0].url == (
        "https://nebraskalegislature.gov/FloorDocs/109/PDF/Intro/LB966.pdf"
    )


def test_fiscal_listing():
    assert parse_bill_page(bill_html(), BILL_URL).fiscal_listing_url == FISCAL_URL


def test_missing_optional_link_is_not_invented():
    html = bill_html().replace("/SI/", "/Unknown/")
    assert DocumentKind.STATEMENT_OF_INTENT not in {
        doc.kind for doc in parse_bill_page(html, BILL_URL).documents
    }


def test_missing_intro_can_resolve_identity_from_other_fixed_links():
    result = parse_bill_page(bill_html().replace("/Intro/", "/Unknown/"), BILL_URL)
    assert result.bill == BILL
    assert DocumentKind.INTRODUCED not in {doc.kind for doc in result.documents}


def test_missing_fiscal_listing_is_not_invented():
    html = bill_html().replace("view_fiscal.php", "not_fiscal.php")
    assert parse_bill_page(html, BILL_URL).fiscal_listing_url is None


@pytest.mark.parametrize("hint", ["&leg=108", "&docnum=LB967"])
def test_query_identity_mismatch(hint):
    with pytest.raises(DiscoveryError):
        parse_bill_page(bill_html(), BILL_URL + hint)


@pytest.mark.parametrize(
    "html", ["", "<html>Access denied</html>", "<a href='/help'>Help</a>"]
)
def test_unexpected_pages_are_not_absence(html):
    with pytest.raises(DiscoveryError):
        parse_bill_page(html, BILL_URL)


def test_ambiguous_intro_identity():
    html = bill_html() + "<a href='/FloorDocs/109/PDF/Intro/LB967.pdf'>Other</a>"
    with pytest.raises(DiscoveryError):
        parse_bill_page(html, BILL_URL)


def test_mismatched_fiscal_listing():
    with pytest.raises(DiscoveryError):
        parse_bill_page(
            bill_html().replace("DocumentID=63160", "DocumentID=999"), BILL_URL
        )


def test_unsafe_extra_links_are_ignored():
    html = (
        bill_html()
        + "<a href='https://evil.example/FloorDocs/109/PDF/Intro/LB1.pdf'>Bad</a>"
    )
    assert parse_bill_page(html, BILL_URL).bill == BILL


def test_no_availability_status_is_claimed():
    result = parse_bill_page(bill_html(), BILL_URL)
    assert not hasattr(result.documents[0], "status")
    with pytest.raises(FrozenInstanceError):
        result.bill = BILL


def test_latest_timestamp_and_deduplication():
    result = parse_fiscal_page(fiscal_html(), FISCAL_URL, BILL)
    assert len(result.notes) == 2
    assert result.latest.url.endswith("LB966_20260409-091211.pdf")
    assert result.latest.timestamp.isoformat() == "2026-04-09T09:12:11"
    assert result.latest.timestamp.tzinfo is None


def test_fiscal_sort_does_not_depend_on_listing_order():
    html = "".join(reversed(fiscal_html().splitlines()))
    assert parse_fiscal_page(html, FISCAL_URL, BILL).latest.url.endswith(
        "20260409-091211.pdf"
    )


@pytest.mark.parametrize(
    "path",
    [
        "/FloorDocs/109/PDF/FN/LB967_20270101-010101.pdf",
        "/FloorDocs/108/PDF/FN/LB966_20270101-010101.pdf",
        "/FloorDocs/109/PDF/FN/LB9661_20270101-010101.pdf",
    ],
)
def test_unrelated_fiscal_notes_are_excluded(path):
    html = fiscal_html() + f"<a href='{path}'>Other</a>"
    assert len(parse_fiscal_page(html, FISCAL_URL, BILL).notes) == 2


@pytest.mark.parametrize(
    "stamp",
    [
        "20261301-010101",
        "20260230-010101",
        "20260409-251211",
        "20260409-091260",
        "bad",
        "2026049-091211",
    ],
)
def test_bad_timestamp_does_not_silently_fall_back(stamp):
    html = fiscal_html() + f"<a href='/FloorDocs/109/PDF/FN/LB966_{stamp}.pdf'>Bad</a>"
    with pytest.raises(DiscoveryError):
        parse_fiscal_page(html, FISCAL_URL, BILL)


def test_no_fiscal_links_is_only_a_discovery_result():
    result = parse_fiscal_page("<html></html>", FISCAL_URL, BILL)
    assert result.notes == ()
    assert result.latest is None


def test_fiscal_page_document_id_must_match():
    with pytest.raises(ValueError):
        parse_fiscal_page(fiscal_html(), FISCAL_URL.replace("63160", "999"), BILL)
