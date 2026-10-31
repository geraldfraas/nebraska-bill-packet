"""A bill with one fiscal note: its listing page may redirect straight to the note's PDF."""

import asyncio

import httpx
import pytest

from backend.app.services.fetcher import Availability

NEWEST = "/FloorDocs/109/PDF/FN/LB966_20260409-091211.pdf"
OLDER = "/FloorDocs/109/PDF/FN/LB966_20260213-132956.pdf"


def retrieve(site):
    async def go():
        async with site.factory()() as fetcher:
            return await fetcher.retrieve_bill(site.bill_url)

    return asyncio.run(go())


def redirect_listing(site, location):
    site.overrides["/bills/view_fiscal.php"] = httpx.Response(302, headers={"location": location})


@pytest.mark.parametrize("location", [NEWEST, "../FloorDocs/109/PDF/FN/LB966_20260409-091211.pdf"])
def test_listing_that_redirects_to_the_only_note_is_ready(site, helpers, location):
    del site.pdfs[OLDER]
    redirect_listing(site, location)
    row = retrieve(site).documents[-1]
    assert row.status == Availability.READY
    assert row.url.endswith("LB966_20260409-091211.pdf")
    assert helpers.page_widths(row.data) == [404]
    assert site.count("view_fiscal.php") == 1
    assert site.count("/FN/") == 1


def test_a_failing_single_note_is_reported_not_replaced(site):
    del site.pdfs[OLDER]
    redirect_listing(site, NEWEST)
    site.overrides[NEWEST] = httpx.Response(500, text="boom")
    row = retrieve(site).documents[-1]
    assert row.status == Availability.COULD_NOT_VERIFY
    assert row.url.endswith("LB966_20260409-091211.pdf")
    assert site.count("20260213-132956") == 0


@pytest.mark.parametrize(
    "location",
    [
        "/FloorDocs/109/PDF/FN/LB111_20260409-091211.pdf",
        "/FloorDocs/108/PDF/FN/LB966_20260409-091211.pdf",
        "/FloorDocs/109/PDF/Intro/LB966.pdf",
        "/FloorDocs/109/PDF/FN/LB966_20261301-010101.pdf",
        NEWEST + "?download=1",
        "https://evil.example" + NEWEST,
        "/bills/view_bill.php?DocumentID=63160",
        "/bills/view_fiscal.php?DocumentID=99",
    ],
)
def test_other_redirect_destinations_are_still_refused(site, location):
    redirect_listing(site, location)
    row = retrieve(site).documents[-1]
    assert row.status == Availability.COULD_NOT_VERIFY
    assert row.code == "unsafe_url"
    assert site.count("/FN/") == 0


def test_refusal_names_the_unexpected_path_to_aid_diagnosis(site):
    redirect_listing(site, "/FloorDocs/109/PDF/Intro/LB966.pdf")
    row = retrieve(site).documents[-1]
    assert "redirect target: /FloorDocs/109/PDF/Intro/LB966.pdf" in row.reason


def test_ordinary_listing_still_picks_the_newest_note(site, helpers):
    row = retrieve(site).documents[-1]
    assert row.status == Availability.READY
    assert helpers.page_widths(row.data) == [404]
    assert site.count("20260213-132956") == 0
