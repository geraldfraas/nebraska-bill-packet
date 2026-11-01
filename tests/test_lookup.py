import asyncio

import httpx
import pytest

from backend.app.lookup import (
    SEARCH_URL,
    BillLookupError,
    parse_bill_number,
    resolve_bill_url,
)

BILL_PAGE = "https://nebraskalegislature.gov/bills/view_bill.php"


def run(coro):
    return asyncio.run(coro)


def transport(handler, seen=None):
    def wrapped(request):
        if seen is not None:
            seen.append(request)
        return handler(request)

    return httpx.MockTransport(wrapped)


def redirect(location):
    return lambda request: httpx.Response(302, headers={"location": location})


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("451", "LB451"),
        ("LB451", "LB451"),
        ("lb451", "LB451"),
        (" LB 451 ", "LB451"),
        ("966", "LB966"),
        ("1", "LB1"),
        ("123456", "LB123456"),
        ("LR12", "LR12"),
        ("lr 102", "LR102"),
        ("LR19CA", "LR19CA"),
        (" lr 19 ca ", "LR19CA"),
        ("19CA", "LR19CA"),
        ("451CA", "LR451CA"),
    ],
)
def test_parse_accepts_common_forms(text, expected):
    assert parse_bill_number(text) == expected


@pytest.mark.parametrize(
    ("text", "code"),
    [
        ("", "invalid_bill_number"),
        ("   ", "invalid_bill_number"),
        ("0", "invalid_bill_number"),
        ("0451", "invalid_bill_number"),
        ("-5", "invalid_bill_number"),
        ("45.1", "invalid_bill_number"),
        ("LB", "invalid_bill_number"),
        ("LR", "invalid_bill_number"),
        ("LR0", "invalid_bill_number"),
        ("LR19CAX", "invalid_bill_number"),
        ("CA", "invalid_bill_number"),
        ("1234567", "invalid_bill_number"),
        ("LB451; DROP", "invalid_bill_number"),
        ("../../x", "invalid_bill_number"),
        ("\uff14\uff15\uff11", "invalid_bill_number"),
        ("LB451A", "unsupported_bill"),
        ("451A", "unsupported_bill"),
        ("LB451CA", "unsupported_bill"),
    ],
)
def test_parse_rejects_bad_input(text, code):
    with pytest.raises(BillLookupError) as err:
        parse_bill_number(text)
    assert err.value.code == code


def test_parse_rejects_non_strings():
    with pytest.raises(BillLookupError):
        parse_bill_number(None)


def test_posts_the_sites_own_form_fields_and_accepts_its_redirect():
    seen = []
    location = "/bills/view_bill.php?DocumentID=58803&docnum=LB451&leg=109"
    url = run(resolve_bill_url("LB451", transport=transport(redirect(location), seen)))
    assert url == f"{BILL_PAGE}?DocumentID=58803&docnum=LB451&leg=109"
    assert len(seen) == 1
    request = seen[0]
    assert request.method == "POST" and str(request.url) == SEARCH_URL
    body = request.content.decode()
    assert "Prefix=LB" in body and "Number=451" in body and "Suffix=" in body


def test_amendments_post_the_lr_prefix_and_ca_suffix():
    seen = []
    location = "/bills/view_bill.php?DocumentID=59458&docnum=LR19CA&leg=109"
    url = run(resolve_bill_url("LR19CA", transport=transport(redirect(location), seen)))
    assert url == f"{BILL_PAGE}?DocumentID=59458&docnum=LR19CA&leg=109"
    body = seen[0].content.decode()
    assert "Prefix=LR" in body and "Number=19" in body and "Suffix=CA" in body


def test_plain_resolutions_post_an_empty_suffix():
    seen = []
    location = "/bills/view_bill.php?DocumentID=44600&docnum=LR102&leg=107"
    url = run(resolve_bill_url("LR102", transport=transport(redirect(location), seen)))
    assert url == f"{BILL_PAGE}?DocumentID=44600&docnum=LR102&leg=107"
    body = seen[0].content.decode()
    assert "Prefix=LR" in body and "Number=102" in body and "CA" not in body


def test_a_redirect_to_a_different_resolution_is_rejected():
    location = f"{BILL_PAGE}?DocumentID=1&docnum=LR19&leg=109"
    with pytest.raises(BillLookupError) as err:
        run(resolve_bill_url("LR19CA", transport=transport(redirect(location))))
    assert err.value.code == "lookup_mismatch"


@pytest.mark.parametrize("number", ["19CA", "LB451CA", "LR", "", None])
def test_resolve_refuses_non_canonical_numbers_without_any_request(number):
    seen = []
    with pytest.raises(BillLookupError) as err:
        run(resolve_bill_url(number, transport=transport(redirect("/x"), seen)))
    assert err.value.code == "invalid_bill_number" and seen == []


@pytest.mark.parametrize(
    ("bill", "doc_id"), [("LB123", "59272"), ("LB451", "58803"), ("LB966", "63160")]
)
def test_document_id_comes_from_the_site_not_the_number(bill, doc_id):
    location = f"{BILL_PAGE}?DocumentID={doc_id}&docnum={bill}&leg=109"
    url = run(resolve_bill_url(bill, transport=transport(redirect(location))))
    assert f"DocumentID={doc_id}" in url and f"docnum={bill}" in url


def test_redirect_without_hints_still_pins_the_requested_bill():
    location = f"{BILL_PAGE}?DocumentID=63160"
    url = run(resolve_bill_url("LB966", transport=transport(redirect(location))))
    assert url == f"{BILL_PAGE}?DocumentID=63160&docnum=LB966"


def test_redirect_to_a_different_bill_is_rejected():
    location = f"{BILL_PAGE}?DocumentID=1&docnum=LB999&leg=109"
    with pytest.raises(BillLookupError) as err:
        run(resolve_bill_url("LB451", transport=transport(redirect(location))))
    assert err.value.code == "lookup_mismatch"


@pytest.mark.parametrize(
    "location",
    [
        "https://evil.example/bills/view_bill.php?DocumentID=1&docnum=LB451",
        "http://nebraskalegislature.gov/bills/view_bill.php?DocumentID=1",
        "/FloorDocs/109/PDF/Intro/LB451.pdf",
        f"{BILL_PAGE}?DocumentID=abc",
        f"{BILL_PAGE}?DocumentID=1&extra=2",
        "javascript:alert(1)",
        "/bills/view_bill.php?DocumentID=1 2",
    ],
)
def test_unsafe_or_unexpected_redirect_targets_are_not_followed(location):
    seen = []
    with pytest.raises(BillLookupError) as err:
        run(resolve_bill_url("LB451", transport=transport(redirect(location), seen)))
    assert err.value.code == "lookup_failed"
    assert len(seen) == 1


def test_non_redirect_answers_are_reported_with_status():
    def page(request):
        return httpx.Response(200, text="<html>No results</html>")

    with pytest.raises(BillLookupError) as err:
        run(resolve_bill_url("LB451", transport=transport(page)))
    assert err.value.code == "not_found" and "HTTP 200" in err.value.message

    def down(request):
        return httpx.Response(503, text="busy")

    with pytest.raises(BillLookupError) as err:
        run(resolve_bill_url("LB451", transport=transport(down)))
    assert "HTTP 503" in err.value.message


def test_missing_or_duplicate_location_is_unclear():
    def none(request):
        return httpx.Response(302)

    def two(request):
        return httpx.Response(
            302, headers=[("location", "/bills/view_bill.php?DocumentID=1"), ("location", "/x")]
        )

    for handler in (none, two):
        with pytest.raises(BillLookupError) as err:
            run(resolve_bill_url("LB451", transport=transport(handler)))
        assert err.value.code == "lookup_failed"


def test_network_and_timeout_failures_are_distinguished():
    def refuse(request):
        raise httpx.ConnectError("no route")

    def slow(request):
        raise httpx.ReadTimeout("slow")

    with pytest.raises(BillLookupError) as err:
        run(resolve_bill_url("LB451", transport=transport(refuse)))
    assert err.value.code == "network_error"
    with pytest.raises(BillLookupError) as err:
        run(resolve_bill_url("LB451", transport=transport(slow)))
    assert err.value.code == "timeout"
