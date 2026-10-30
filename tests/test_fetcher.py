"""Offline HTTP transport tests; PDFs are generated in memory, never downloaded."""

import asyncio
import io
from dataclasses import FrozenInstanceError
from pathlib import Path

import httpx
import pytest
from pypdf import PdfWriter
from pypdf.generic import DecodedStreamObject, NameObject

from backend.app.config import FetchLimits
from backend.app.models import PACKET_ORDER, BillIdentity, DocumentKind, DocumentLink
from backend.app.services.fetcher import (
    Availability,
    DocumentFetcher,
    RetrievalError,
)

BASE = "https://nebraskalegislature.gov"
BILL_URL = BASE + "/bills/view_bill.php?DocumentID=63160"
FISCAL_URL = BASE + "/bills/view_fiscal.php?DocumentID=63160"
INTRO = BASE + "/FloorDocs/109/PDF/Intro/LB966.pdf"
NEWEST = BASE + "/FloorDocs/109/PDF/FN/LB966_20260409-091211.pdf"
OLDER = BASE + "/FloorDocs/109/PDF/FN/LB966_20260213-132956.pdf"
BILL = BillIdentity("63160", "109", "LB966")
LINK = DocumentLink(DocumentKind.INTRODUCED, INTRO)


def make_pdf(*, pages=1, encrypted=False, content=None):
    writer = PdfWriter()
    for _ in range(pages):
        page = writer.add_blank_page(width=612, height=792)
        if content is not None:
            stream = DecodedStreamObject()
            stream.set_data(content)
            page[NameObject("/Contents")] = writer._add_object(stream)
    if encrypted:
        writer.encrypt("test-password")
    target = io.BytesIO()
    writer.write(target)
    return target.getvalue()


PDF = make_pdf(content=b"q Q\n")


def download(handler, *, limits=None, link=LINK):
    async def run():
        async with DocumentFetcher(limits, transport=httpx.MockTransport(handler)) as fetcher:
            return await fetcher.fetch_pdf(link, BILL)

    return asyncio.run(run())


def packet(handler, *, limits=None):
    async def run():
        async with DocumentFetcher(limits, transport=httpx.MockTransport(handler)) as fetcher:
            return await fetcher.retrieve_bill(BILL_URL)

    return asyncio.run(run())


def fixture(name):
    return (Path(__file__).parent / "fixtures" / name).read_text(encoding="utf-8")


def packet_handler(request, *, bill_html=None, fiscal_html=None, latest_status=200):
    if request.url.path == "/bills/view_bill.php":
        return httpx.Response(
            200, text=bill_html or fixture("bill_page.html"), headers={"content-type": "text/html"}
        )
    if request.url.path == "/bills/view_fiscal.php":
        return httpx.Response(
            200,
            text=(fixture("fiscal_notes.html") if fiscal_html is None else fiscal_html),
            headers={"content-type": "text/html"},
        )
    if str(request.url) == NEWEST and latest_status != 200:
        return httpx.Response(latest_status)
    return httpx.Response(200, content=PDF, headers={"Content-Type": "application/pdf"})


@pytest.mark.parametrize("media", ["application/pdf", "application/octet-stream", None])
def test_readable_pdf_preserves_exact_bytes(media):
    headers = {} if media is None else {"content-type": media}
    result = download(lambda _: httpx.Response(200, content=PDF, headers=headers))
    assert result.status == Availability.READY
    assert result.data == PDF
    assert result.final_url == INTRO
    assert result.http_status == 200
    assert "data=" not in repr(result)
    with pytest.raises(FrozenInstanceError):
        result.data = b"changed"


@pytest.mark.parametrize("status", [404, 410])
def test_definitive_missing_pdf(status):
    result = download(lambda _: httpx.Response(status))
    assert result.status == Availability.NOT_AVAILABLE
    assert result.http_status == status
    assert result.data is None


@pytest.mark.parametrize("status", [204, 206, 301, 304, 400, 401, 403, 408, 429, 500, 503])
def test_other_statuses_are_failures_not_absence(status):
    result = download(lambda _: httpx.Response(status))
    assert result.status == Availability.COULD_NOT_VERIFY
    assert result.data is None


@pytest.mark.parametrize("body", [b"", b"<html>Access denied</html>", b"%PDF-1.7\n%%EOF"])
def test_unreadable_pdf_not_ready(body):
    result = download(lambda _: httpx.Response(200, content=body))
    assert result.code == "invalid_pdf"
    assert result.status == Availability.COULD_NOT_VERIFY


@pytest.mark.parametrize(
    "body",
    [
        PDF[:-6],
        make_pdf(pages=0),
        make_pdf(encrypted=True),
        make_pdf(content=b"(unterminated string"),
    ],
)
def test_truncated_empty_encrypted_or_corrupt_content_rejected(body):
    assert download(lambda _: httpx.Response(200, content=body)).code == "invalid_pdf"


def test_page_limit():
    result = download(
        lambda _: httpx.Response(200, content=make_pdf(pages=2)),
        limits=FetchLimits(max_pdf_pages=1),
    )
    assert result.code == "invalid_pdf"


def test_html_content_type_even_with_valid_pdf_is_failure():
    result = download(
        lambda _: httpx.Response(
            200,
            content=PDF,
            headers={
                "content-type": "text/html",
            },
        )
    )
    assert result.code == "content_type"


@pytest.mark.parametrize(
    "location",
    [
        "https://evil.example/file.pdf",
        "//evil.example/file.pdf",
        "http://nebraskalegislature.gov/",
        BASE + "/FloorDocs/109/PDF/Intro/LB967.pdf",
        BASE + "/FloorDocs/108/PDF/Intro/LB966.pdf",
        BASE + "/FloorDocs/109/PDF/SI/LB966.pdf",
        BILL_URL,
        INTRO + "?next=1",
        INTRO + "#page=1",
        "https://user@nebraskalegislature.gov/",
        BASE + "/FloorDocs/109/PDF/Intro/%4cB966.pdf",
        BASE + ":444/FloorDocs/109/PDF/Intro/LB966.pdf",
    ],
)
@pytest.mark.parametrize("status", [301, 302, 303, 307, 308])
def test_redirect_target_rejected_before_request(location, status):
    calls = []

    def handler(request):
        calls.append(str(request.url))
        return httpx.Response(status, headers={"location": location})

    result = download(handler)
    assert result.code == "unsafe_url"
    assert calls == [INTRO]


@pytest.mark.parametrize(
    "headers",
    [
        {},
        {"location": ""},
        [
            ("location", INTRO),
            ("location", INTRO),
        ],
    ],
)
def test_redirect_location_must_be_unambiguous(headers):
    assert download(lambda _: httpx.Response(302, headers=headers)).code == "invalid_redirect"


def test_redirect_loop_is_failure():
    calls = []

    def handler(request):
        calls.append(str(request.url))
        return httpx.Response(302, headers={"location": "/FloorDocs/109/PDF/Intro/LB966.pdf"})

    assert download(handler).code == "redirect_loop"
    assert calls == [INTRO]


@pytest.mark.parametrize("exc", [httpx.ConnectTimeout, httpx.ReadTimeout, httpx.PoolTimeout])
def test_http_timeouts_are_failures(exc):
    def handler(request):
        raise exc("test timeout", request=request)

    assert download(handler).code == "timeout"


def test_network_failure():
    def handler(request):
        raise httpx.ConnectError("offline", request=request)

    assert download(handler).code == "network_error"


class Chunks(httpx.AsyncByteStream):
    def __init__(self, chunks, delay=0):
        self.chunks = chunks
        self.delay = delay
        self.closed = False

    async def __aiter__(self):
        for chunk in self.chunks:
            await asyncio.sleep(self.delay)
            yield chunk

    async def aclose(self):
        self.closed = True


@pytest.mark.parametrize(
    "headers",
    [
        {},
        {"content-length": "1"},
        {"content-length": "1000000"},
    ],
)
def test_size_limit_applies_to_declared_and_streamed_bytes(headers):
    stream = Chunks([b"x" * 32, b"y" * 32])
    result = download(
        lambda _: httpx.Response(200, stream=stream, headers=headers),
        limits=FetchLimits(max_pdf_bytes=50),
    )
    assert result.code == "too_large"
    assert stream.closed


@pytest.mark.parametrize("length", ["bad", "-1", "1, 1", "1.0"])
def test_invalid_content_length(length):
    result = download(
        lambda _: httpx.Response(
            200,
            content=PDF,
            headers={
                "content-length": length,
            },
        )
    )
    assert result.code == "content_length"


def test_incomplete_body():
    result = download(
        lambda _: httpx.Response(
            200,
            content=PDF,
            headers={
                "content-length": str(len(PDF) + 1),
            },
        )
    )
    assert result.code == "incomplete_response"


def test_compressed_http_response_rejected_without_decoding_body():
    stream = Chunks([b"not even gzip"])
    result = download(
        lambda _: httpx.Response(
            200,
            stream=stream,
            headers={
                "content-encoding": "gzip",
            },
        )
    )
    assert result.code == "content_encoding"
    assert stream.closed


def test_total_timeout_stops_trickle_stream_and_closes_it():
    stream = Chunks([b"x"] * 20, delay=0.01)
    result = download(
        lambda _: httpx.Response(200, stream=stream),
        limits=FetchLimits(request_timeout=0.04),
    )
    assert result.code == "timeout"
    assert stream.closed


def test_pdf_validation_timeout_kills_child():
    result = download(
        lambda _: httpx.Response(200, content=PDF),
        limits=FetchLimits(validation_timeout=0.000001),
    )
    assert result.code == "validation_timeout"
    assert result.data is None


def test_invalid_initial_pdf_not_requested():
    calls = []
    result = download(
        lambda req: calls.append(req),
        link=DocumentLink(
            DocumentKind.INTRODUCED,
            BASE + "/FloorDocs/109/PDF/SI/LB966.pdf",
        ),
    )
    assert result.code == "unsafe_url"
    assert calls == []


def test_full_packet_order_and_cached_bytes():
    result = packet(packet_handler)
    assert tuple(row.kind for row in result.documents) == PACKET_ORDER
    assert all(row.status == Availability.READY for row in result.documents)
    assert all(row.data == PDF for row in result.documents)
    assert result.introduced_ready
    assert result.documents[-1].url == NEWEST


@pytest.mark.parametrize("status", [404, 410, 403, 429, 500])
def test_newest_failure_never_requests_older_note(status):
    calls = []

    def handler(request):
        calls.append(str(request.url))
        return packet_handler(request, latest_status=status)

    result = packet(handler).documents[-1]
    assert result.url == NEWEST
    assert result.status == (
        Availability.NOT_AVAILABLE if status in (404, 410) else Availability.COULD_NOT_VERIFY
    )
    assert OLDER not in calls
    assert calls.count(NEWEST) == 1


@pytest.mark.parametrize("mode", ["invalid_pdf", "timeout", "redirect"])
def test_newest_validation_timeout_and_redirect_never_use_older(mode):
    calls = []

    def handler(request):
        calls.append(str(request.url))
        if str(request.url) == NEWEST:
            if mode == "timeout":
                raise httpx.ReadTimeout("test", request=request)
            if mode == "redirect":
                return httpx.Response(302, headers={"location": OLDER})
            return httpx.Response(200, content=b"%PDF-broken")
        return packet_handler(request)

    row = packet(handler).documents[-1]
    assert row.status == Availability.COULD_NOT_VERIFY
    assert row.url == NEWEST
    assert OLDER not in calls


@pytest.mark.parametrize("html", ["", "<html>Access denied</html>", "<html></html>"])
def test_empty_or_unexpected_fiscal_source_is_not_missing(html):
    result = packet(lambda req: packet_handler(req, fiscal_html=html))
    assert result.documents[-1].status == Availability.COULD_NOT_VERIFY
    assert result.documents[-1].code == "unverified_source"


@pytest.mark.parametrize("status", [404, 403, 429, 503])
def test_fiscal_source_failure_does_not_probe_any_fiscal_pdf(status):
    calls = []

    def handler(request):
        calls.append(str(request.url))
        if request.url.path == "/bills/view_fiscal.php":
            return httpx.Response(status)
        return packet_handler(request)

    row = packet(handler).documents[-1]
    assert row.status == Availability.COULD_NOT_VERIFY
    assert not any("/FN/" in url for url in calls)


def test_malformed_newer_timestamp_prevents_older_download():
    calls = []

    def handler(request):
        calls.append(str(request.url))
        return packet_handler(
            request,
            fiscal_html=(
                fixture("fiscal_notes.html")
                + "<a href='/FloorDocs/109/PDF/FN/LB966_20261301-010101.pdf'>Bad</a>"
            ),
        )

    assert packet(handler).documents[-1].code == "invalid_source"
    assert not any("/FN/" in url for url in calls)


def test_fixed_missing_link_probed_only_after_valid_bill_page():
    calls = []

    def handler(request):
        calls.append(str(request.url))
        if "/SI/" in request.url.path:
            return httpx.Response(404)
        return packet_handler(request, bill_html=fixture("bill_page.html").replace("/SI/", "/X/"))

    row = packet(handler).documents[1]
    assert row.status == Availability.NOT_AVAILABLE
    assert row.url == BASE + "/FloorDocs/109/PDF/SI/LB966.pdf"
    assert calls[0] == BILL_URL


def test_missing_introduced_blocks_readiness():
    def handler(request):
        if "/Intro/" in request.url.path:
            return httpx.Response(404)
        return packet_handler(request)

    result = packet(handler)
    assert not result.introduced_ready


@pytest.mark.parametrize("status", [404, 429, 500])
def test_bill_source_failure_does_not_trigger_fallbacks(status):
    calls = []

    def handler(request):
        calls.append(str(request.url))
        return httpx.Response(status)

    with pytest.raises(RetrievalError) as caught:
        packet(handler)
    assert caught.value.code == "http_error"
    assert calls == [BILL_URL]


def test_bad_bill_page_shape_does_not_trigger_fallbacks():
    with pytest.raises(RetrievalError, match="Cannot verify"):
        packet(
            lambda _: httpx.Response(
                200, text="<html>Access denied</html>", headers={"content-type": "text/html"}
            )
        )


def test_html_size_limit():
    with pytest.raises(RetrievalError) as caught:
        packet(
            lambda _: httpx.Response(200, text="x" * 20, headers={"content-type": "text/html"}),
            limits=FetchLimits(max_html_bytes=10),
        )
    assert caught.value.code == "too_large"


def test_packet_budget_and_concurrency_bound():
    active = peak = 0

    async def handler(request):
        nonlocal active, peak
        active += 1
        peak = max(peak, active)
        try:
            await asyncio.sleep(0.005)
            return packet_handler(request)
        finally:
            active -= 1

    result = packet(handler, limits=FetchLimits(max_packet_bytes=len(PDF) * 2, concurrency=2))
    assert peak <= 2
    ready = [row for row in result.documents if row.status == Availability.READY]
    assert sum(len(row.data) for row in ready) <= len(PDF) * 2
    assert any(row.code == "packet_too_large" for row in result.documents)


def test_bill_redirect_same_identity_is_followed_with_shared_deadline():
    calls = []

    def handler(request):
        calls.append(str(request.url))
        if str(request.url) == BILL_URL:
            return httpx.Response(302, headers={"location": BILL_URL + "&docnum=LB966&leg=109"})
        return packet_handler(request)

    assert packet(handler).bill == BILL
    assert len(calls) == 7


@pytest.mark.parametrize(
    "location",
    [
        BILL_URL.replace("63160", "99"),
        FISCAL_URL,
        "https://evil.example/bill",
    ],
)
def test_bill_redirect_identity_checked_before_request(location):
    calls = []

    def handler(request):
        calls.append(str(request.url))
        return httpx.Response(302, headers={"location": location})

    with pytest.raises(RetrievalError) as caught:
        packet(handler)
    assert caught.value.code == "unsafe_url"
    assert calls == [BILL_URL]


def test_bill_redirect_limit():
    def handler(request):
        return httpx.Response(302, headers={"location": BILL_URL + "&leg=109"})

    with pytest.raises(RetrievalError) as caught:
        packet(handler, limits=FetchLimits(max_redirects=0))
    assert caught.value.code == "redirect_limit"


def test_fiscal_redirect_cannot_change_document_id():
    calls = []

    def handler(request):
        calls.append(str(request.url))
        if str(request.url) == FISCAL_URL:
            return httpx.Response(302, headers={"location": FISCAL_URL.replace("63160", "99")})
        return packet_handler(request)

    assert packet(handler).documents[-1].code == "unsafe_url"
    assert not any("DocumentID=99" in url for url in calls)


def test_original_bill_hints_survive_redirect_removal():
    async def run():
        def handler(request):
            if "docnum" in request.url.params:
                return httpx.Response(302, headers={"location": BILL_URL})
            return httpx.Response(
                200, text=fixture("bill_page.html"), headers={"content-type": "text/html"}
            )

        async with DocumentFetcher(transport=httpx.MockTransport(handler)) as fetcher:
            return await fetcher.fetch_bill_page(BILL_URL + "&docnum=LB967")

    with pytest.raises(RetrievalError) as caught:
        asyncio.run(run())
    assert caught.value.code == "invalid_source"


@pytest.mark.parametrize(
    "setting",
    [
        {"max_pdf_bytes": 0},
        {"concurrency": 0},
        {"max_redirects": -1},
        {"read_timeout": 0},
        {"request_timeout": float("inf")},
        {"validation_timeout": float("nan")},
        {"max_packet_bytes": True},
    ],
)
def test_bad_limits_fail_early(setting):
    with pytest.raises(ValueError):
        FetchLimits(**setting)


@pytest.mark.parametrize(
    "href",
    [
        "https://evil.example/FloorDocs/109/PDF/FN/LB966_20261030-120000.pdf",
        "https://nebraskalegislature.gov:bad/FloorDocs/109/PDF/FN/LB966_20261030-120000.pdf",
        "/FloorDocs/109/PDF/FN/LB966_20261030-120000.pdf?download=1",
    ],
)
def test_unsafe_matching_fiscal_link_never_masks_newer_note(href):
    calls = []

    def handler(request):
        calls.append(str(request.url))
        return packet_handler(
            request,
            fiscal_html=(fixture("fiscal_notes.html") + f"<a href='{href}'>Potentially newer</a>"),
        )

    assert packet(handler).documents[-1].code == "invalid_source"
    assert not any("/FN/" in url for url in calls)


def test_huge_decimal_content_length_is_a_reported_failure():
    result = download(
        lambda _: httpx.Response(
            200,
            content=PDF,
            headers={
                "content-length": "9" * 5000,
            },
        )
    )
    assert result.code == "content_length"


def test_decoded_content_limit():
    result = download(
        lambda _: httpx.Response(200, content=make_pdf(content=b"q Q\n" * 1000)),
        limits=FetchLimits(max_pdf_decoded_bytes=100),
    )
    assert result.code == "invalid_pdf"


def test_cancelled_request_closes_stream_and_propagates():
    stream = Chunks([b"x"] * 20, delay=0.05)

    async def run():
        async with DocumentFetcher(
            transport=httpx.MockTransport(lambda _: httpx.Response(200, stream=stream))
        ) as fetcher:
            task = asyncio.create_task(fetcher.fetch_pdf(LINK, BILL))
            await asyncio.sleep(0.01)
            task.cancel()
            with pytest.raises(asyncio.CancelledError):
                await task

    asyncio.run(run())
    assert stream.closed


def test_relative_fiscal_redirect_is_followed_without_version_change():
    calls = []

    async def run():
        def handler(request):
            calls.append(str(request.url))
            if str(request.url) == BILL_URL:
                return httpx.Response(
                    302, headers={"location": "view_bill.php?DocumentID=63160&leg=109"}
                )
            return packet_handler(request)

        async with DocumentFetcher(transport=httpx.MockTransport(handler)) as fetcher:
            return await fetcher.retrieve_bill(BILL_URL)

    assert asyncio.run(run()).introduced_ready
    assert calls[:2] == [BILL_URL, BILL_URL + "&leg=109"]


def test_missing_fiscal_listing_does_not_invent_a_timestamp():
    calls = []

    def handler(request):
        calls.append(str(request.url))
        return packet_handler(
            request, bill_html=fixture("bill_page.html").replace("view_fiscal.php", "unrelated.php")
        )

    row = packet(handler).documents[-1]
    assert row.code == "unverified_source"
    assert row.url is None
    assert not any("view_fiscal.php" in url or "/FN/" in url for url in calls)


def test_validator_timeout_kills_and_reaps_process(monkeypatch):
    class HungProcess:
        returncode = None
        killed = False
        reaped = False

        async def communicate(self, data):
            await asyncio.sleep(10)

        def kill(self):
            self.killed = True
            self.returncode = -9

        async def wait(self):
            self.reaped = True
            return self.returncode

    process = HungProcess()

    async def spawn(*args, **kwargs):
        return process

    monkeypatch.setattr(asyncio, "create_subprocess_exec", spawn)
    result = download(
        lambda _: httpx.Response(200, content=PDF),
        limits=FetchLimits(validation_timeout=0.01),
    )
    assert result.code == "validation_timeout"
    assert process.killed and process.reaped


def test_validator_cancellation_kills_and_reaps_process(monkeypatch):
    started = asyncio.Event()

    class HungProcess:
        returncode = None
        killed = False
        reaped = False

        async def communicate(self, data):
            started.set()
            await asyncio.sleep(10)

        def kill(self):
            self.killed = True
            self.returncode = -9

        async def wait(self):
            self.reaped = True
            return self.returncode

    process = HungProcess()

    async def spawn(*args, **kwargs):
        return process

    monkeypatch.setattr(asyncio, "create_subprocess_exec", spawn)

    async def run():
        async with DocumentFetcher(
            transport=httpx.MockTransport(lambda _: httpx.Response(200, content=PDF))
        ) as fetcher:
            task = asyncio.create_task(fetcher.fetch_pdf(LINK, BILL))
            await started.wait()
            task.cancel()
            with pytest.raises(asyncio.CancelledError):
                await task

    asyncio.run(run())
    assert process.killed and process.reaped


def test_redirect_hops_share_a_total_deadline():
    async def handler(request):
        await asyncio.sleep(0.03)
        if str(request.url) == BILL_URL:
            return httpx.Response(302, headers={"location": BILL_URL + "&leg=109"})
        return packet_handler(request)

    with pytest.raises(RetrievalError) as caught:
        packet(handler, limits=FetchLimits(request_timeout=0.05))
    assert caught.value.code == "timeout"


def test_parser_launch_failure_is_not_missing(monkeypatch):
    async def fail(*args, **kwargs):
        raise OSError("test unavailable executable")

    monkeypatch.setattr(asyncio, "create_subprocess_exec", fail)
    row = download(lambda _: httpx.Response(200, content=PDF))
    assert row.code == "validator_error"
    assert row.status == Availability.COULD_NOT_VERIFY


def test_client_disables_automatic_redirects_and_proxy_environment(monkeypatch):
    monkeypatch.setenv("HTTPS_PROXY", "http://127.0.0.1:1")

    async def run():
        async with DocumentFetcher(
            transport=httpx.MockTransport(lambda _: httpx.Response(200, content=PDF))
        ) as fetcher:
            assert not fetcher._client.follow_redirects
            assert not fetcher._client.trust_env
            return await fetcher.fetch_pdf(LINK, BILL)

    assert asyncio.run(run()).status == Availability.READY
