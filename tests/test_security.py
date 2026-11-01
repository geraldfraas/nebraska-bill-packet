import pytest

from backend.app.services.security import (
    UnsafeUrlError,
    resolve_link,
    validate_bill_url,
    validate_fiscal_url,
    validate_pdf_url,
)

BASE = "https://nebraskalegislature.gov"
BILL = BASE + "/bills/view_bill.php?DocumentID=63160"


@pytest.mark.parametrize(
    "url",
    [
        "http://nebraskalegislature.gov/bills/view_bill.php?DocumentID=63160",
        "https://evil.example/bills/view_bill.php?DocumentID=63160",
        "https://nebraskalegislature.gov.evil.example/bills/view_bill.php?DocumentID=63160",
        "https://user@nebraskalegislature.gov/bills/view_bill.php?DocumentID=63160",
        "https://nebraskalegislature.gov:444/bills/view_bill.php?DocumentID=63160",
        "https://nebraskalegislature.gov:bad/bills/view_bill.php?DocumentID=63160",
        "https://127.0.0.1/bills/view_bill.php?DocumentID=63160",
        "file:///etc/passwd",
        BILL + "#fragment",
        BILL + "\n",
        BILL + "&DocumentID=99",
        BILL + "&next=https://evil.example",
        BILL + "&docnum=LR1A",
        BILL + "&docnum=LR1CAX",
        BILL + "&docnum=LR0",
        BILL + "&docnum=lr1",
        BILL + "&docnum=LB966A",
        BILL + "&docnum=LB966CA",
        BILL + "&docnum=lb966",
        BILL + "&leg=109s1",
        BILL + "&leg=",
        BASE + "/bills/view_bill.php",
        BASE + "/bills/view_bill.php?DocumentID=0",
        BASE + "/bills/view_bill.php?DocumentID=-1",
        BASE + "/bills/view_bill.php?DocumentID=abc",
        BASE + "/bills/view_bill.php?DocumentID=63160&broken",
        BASE + "/bills/%76iew_bill.php?DocumentID=63160",
        BASE + "/bills//view_bill.php?DocumentID=63160",
        BASE + "/bills/../bills/view_bill.php?DocumentID=63160",
        "https://nebraskalegislature.gov\\@evil.example/bills/view_bill.php?DocumentID=63160",
        "",
    ],
)
def test_bill_url_rejects_unsafe_or_unsupported_inputs(url):
    with pytest.raises(UnsafeUrlError):
        validate_bill_url(url)


@pytest.mark.parametrize("number", ["LB966", "LR1", "LR102", "LR19CA"])
def test_bill_url_accepts_bills_resolutions_and_amendments(number):
    request = validate_bill_url(BILL + f"&docnum={number}&leg=109")
    assert request.bill_number == number and request.legislature == "109"


def test_accepts_explicit_default_tls_port_and_normalizes():
    assert validate_bill_url(BILL.replace(".gov/", ".gov:443/")).url == BILL


@pytest.mark.parametrize(
    "path",
    [
        "/FloorDocs/109/PDF/Intro/LB966.pdf",
        "/FloorDocs/109/PDF/SI/LB966.pdf",
        "/FloorDocs/109/PDF/CS/LB966.pdf",
        "/FloorDocs/109/PDF/FN/LB966_20260409-091211.pdf",
        "/FloorDocs/109/PDF/Intro/LR102.pdf",
        "/FloorDocs/109/PDF/Intro/LR19CA.pdf",
        "/FloorDocs/109/PDF/SI/LR22CA.pdf",
        "/FloorDocs/109/PDF/CS/LR19CA.pdf",
        "/FloorDocs/109/PDF/FN/LR19CA_20260409-091211.pdf",
    ],
)
def test_pdf_allowlist(path):
    assert validate_pdf_url(BASE + path) == BASE + path


@pytest.mark.parametrize(
    "suffix",
    [
        "/FloorDocs/109/PDF/Intro/LB966.pdf?next=1",
        "/FloorDocs/109/PDF/Intro/LB966.pdf#page=1",
        "/FloorDocs/109/PDF/AM/AM123.pdf",
        "/FloorDocs/109/PDF/Intro/../../secret.pdf",
        "/FloorDocs/109/PDF/Intro/%4cB966.pdf",
        "/FloorDocs/109/PDF/Intro/LB966.pdf.exe",
        "/FloorDocs/109/PDF/Intro/LR0.pdf",
        "/FloorDocs/109/PDF/Intro/LB19CA.pdf",
        "/FloorDocs/109/PDF/Intro/LR19CAX.pdf",
        # Special-session file names are not supported yet.
        "/FloorDocs/108/PDF/Intro/LR6CA_S1.pdf",
    ],
)
def test_pdf_rejects_other_resources(suffix):
    with pytest.raises(UnsafeUrlError):
        validate_pdf_url(BASE + suffix)


def test_fiscal_listing_id_is_checked():
    with pytest.raises(UnsafeUrlError):
        validate_fiscal_url(BASE + "/bills/view_fiscal.php?DocumentID=99", "63160")


def test_relative_source_link():
    assert resolve_link(BILL, "../FloorDocs/109/PDF/Intro/LB966.pdf") == (
        BASE + "/FloorDocs/109/PDF/Intro/LB966.pdf"
    )


@pytest.mark.parametrize(
    "href", ["javascript:alert(1)", "//evil.example/file.pdf", "", "a\nb"]
)
def test_resolve_rejects_unsafe_links(href):
    with pytest.raises(UnsafeUrlError):
        resolve_link(BILL, href)
