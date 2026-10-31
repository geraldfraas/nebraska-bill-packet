import asyncio
import io

import pytest
from pypdf import PdfReader

from backend.app.service import ApiError, PacketService
from backend.app.services.fetcher import RetrievalError
from backend.app.settings import ServiceSettings
from backend.app.store import ResultStore, StoreError

ALL = ["introduced", "statement_of_intent", "committee_statement", "fiscal_note"]


class Clock:
    def __init__(self):
        self.now = 1000.0

    def __call__(self):
        return self.now


def make_service(site, clock=None, **overrides):
    settings = ServiceSettings(**overrides)
    store = ResultStore(settings, clock) if clock else ResultStore(settings)
    return PacketService(settings, store, site.factory())


def run(coro):
    return asyncio.run(coro)


def inspect_and_build(service, url, selected, ack):
    async def go():
        info = await service.inspect(url)
        return info, await service.build(info["result_id"], selected, ack)

    return run(go())


def test_inspect_reports_identity_and_four_ordered_statuses(site):
    info = run(make_service(site).inspect(site.bill_url))
    assert info["bill"]["bill_number"] == "LB966"
    assert info["bill"]["legislature"] == "109"
    assert [d["kind"] for d in info["documents"]] == ALL
    status = {d["kind"]: d["status_label"] for d in info["documents"]}
    assert status == {
        "introduced": "Ready",
        "statement_of_intent": "Ready",
        "committee_statement": "Not available",
        "fiscal_note": "Ready",
    }
    cs = info["documents"][2]
    assert "does not exist" in cs["reason"] and cs["selectable"] is False
    assert info["introduced_ready"] is True
    assert info["documents"][0]["required"] is True


def test_bill_number_is_not_assumed_to_equal_document_id():
    from conftest import FakeSite

    other = FakeSite(document_id="61234", bill="LB650", leg="109")
    info = run(make_service(other).inspect(other.bill_url))
    assert info["bill"]["document_id"] == "61234"
    assert info["bill"]["bill_number"] == "LB650"


def test_newest_fiscal_note_only_and_older_never_requested(site):
    info = run(make_service(site).inspect(site.bill_url))
    assert info["documents"][3]["source_url"].endswith("LB966_20260409-091211.pdf")
    assert site.count("20260213-132956") == 0


def test_failed_newest_fiscal_note_is_not_replaced_by_older(site):
    import httpx

    newest = site.path("FN", "LB966_20260409-091211.pdf")
    site.overrides[newest] = httpx.Response(500, text="boom")
    service = make_service(site)

    async def go():
        info = await service.inspect(site.bill_url)
        fiscal = info["documents"][3]
        assert fiscal["status"] == "could_not_verify" and fiscal["selectable"] is False
        with pytest.raises(ApiError) as err:
            await service.build(info["result_id"], ["introduced", "fiscal_note"], True)
        assert err.value.code == "document_not_ready"

    run(go())
    assert site.count("20260213-132956") == 0


@pytest.mark.parametrize(
    "url",
    [
        "",
        "http://nebraskalegislature.gov/bills/view_bill.php?DocumentID=1",
        "https://example.com/bills/view_bill.php?DocumentID=1",
        "https://nebraskalegislature.gov/FloorDocs/109/PDF/Intro/LB966.pdf",
        "file:///etc/passwd",
        "javascript:alert(1)",
        "https://nebraskalegislature.gov/bills/view_bill.php?DocumentID=abc",
        "https://nebraskalegislature.gov/bills/view_bill.php?DocumentID=1&x=2",
        "https://nebraskalegislature.gov/bills/view_bill.php?DocumentID=" + "1" * 3000,
    ],
)
def test_invalid_urls_rejected_without_network(site, url):
    with pytest.raises(ApiError) as err:
        run(make_service(site).inspect(url))
    assert err.value.status == 400 and err.value.code == "invalid_url"
    assert site.requests == []


def test_bill_page_failure_is_reported_and_nothing_stored(site):
    import httpx

    site.overrides["/bills/view_bill.php"] = httpx.Response(503, text="down")
    service = make_service(site)
    with pytest.raises(ApiError) as err:
        run(service.inspect(site.bill_url))
    assert err.value.status == 502 and err.value.code == "http_error"
    assert len(service.store) == 0 and service.active_inspections == 0


def test_packet_order_filename_and_no_refetch(site, helpers):
    service = make_service(site)
    info, (name, data, kinds, pages) = inspect_and_build(
        service, site.bill_url, ["fiscal_note", "introduced", "statement_of_intent"], True
    )
    assert name == "LB966_109th-Legislature_packet.pdf"
    assert kinds == ["introduced", "statement_of_intent", "fiscal_note"]
    assert helpers.page_widths(data) == [101, 202, 404] and pages == 3
    titles = [item.title for item in PdfReader(io.BytesIO(data)).outline]
    assert titles == ["Introduced bill", "Statement of intent", "Fiscal note (newest)"]
    before = len(site.requests)
    run(service.build(info["result_id"], ["introduced"], True))
    assert len(site.requests) == before
    assert site.count("20260213-132956") == 0


def test_packet_uses_exact_retained_bytes_even_if_source_changes(site, helpers):
    service = make_service(site)

    async def go():
        info = await service.inspect(site.bill_url)
        path = site.path("Intro")
        site.pdfs[path] = helpers.make_pdf([777])
        return await service.build(info["result_id"], ["introduced"], True)

    _, data, _, _ = run(go())
    assert helpers.page_widths(data) == [101]


def test_complete_packet_needs_no_acknowledgment(site, helpers):
    site.pdfs[site.path("CS")] = helpers.make_pdf([303])
    service = make_service(site)
    _, (_, data, kinds, _) = inspect_and_build(service, site.bill_url, ALL, False)
    assert kinds == ALL and helpers.page_widths(data) == [101, 202, 303, 404]


def test_partial_packet_requires_acknowledgment(site):
    service = make_service(site)

    async def go():
        info = await service.inspect(site.bill_url)
        with pytest.raises(ApiError) as err:
            await service.build(info["result_id"], ["introduced"], False)
        assert err.value.status == 409 and err.value.code == "acknowledgment_required"
        assert "Committee statement" in err.value.message
        return await service.build(info["result_id"], ["introduced"], True)

    assert run(go())[2] == ["introduced"]


@pytest.mark.parametrize(
    ("selected", "code", "status"),
    [
        ([], "introduced_required", 400),
        (["statement_of_intent"], "introduced_required", 400),
        (["introduced", "bogus"], "invalid_selection", 400),
        (["introduced", "introduced"], "invalid_selection", 400),
        (["introduced", "committee_statement"], "document_not_ready", 409),
    ],
)
def test_invalid_selections(site, selected, code, status):
    service = make_service(site)

    async def go():
        info = await service.inspect(site.bill_url)
        with pytest.raises(ApiError) as err:
            await service.build(info["result_id"], selected, True)
        return err.value

    error = run(go())
    assert (error.code, error.status) == (code, status)


def test_missing_introduced_bill_blocks_packet(site):
    service = make_service(site)
    del site.pdfs[site.path("Intro")]

    async def go():
        info = await service.inspect(site.bill_url)
        assert info["introduced_ready"] is False
        assert info["documents"][0]["status"] == "not_available"
        for selection in (["introduced"], ["statement_of_intent"]):
            with pytest.raises(ApiError) as err:
                await service.build(info["result_id"], selection, True)
            assert err.value.code in ("document_not_ready", "introduced_required")

    run(go())


def test_expired_and_unknown_results(site):
    clock = Clock()
    service = make_service(site, clock, result_ttl_seconds=60)

    async def go():
        info = await service.inspect(site.bill_url)
        assert info["expires_in_seconds"] == 60
        clock.now += 61
        with pytest.raises(ApiError) as err:
            await service.build(info["result_id"], ["introduced"], True)
        assert err.value.status == 404 and err.value.code == "result_not_found"
        with pytest.raises(ApiError):
            await service.build("A" * 32, ["introduced"], True)

    run(go())
    assert len(service.store) == 0 and service.store.retained_bytes == 0


def test_store_count_bound_evicts_oldest(site):
    service = make_service(site, max_results=2)

    async def go():
        return [(await service.inspect(site.bill_url))["result_id"] for _ in range(3)]

    ids = run(go())
    assert len(service.store) == 2
    assert service.store.get(ids[0]) is None and service.store.get(ids[2]) is not None


def test_store_byte_bound_evicts_and_rejects_oversize(site):
    probe = make_service(site)
    run(probe.inspect(site.bill_url))
    one = probe.store.retained_bytes
    service = make_service(site, max_retained_bytes=one + one // 2)
    ids = run(_two(service, site))
    assert service.store.get(ids[0]) is None and service.store.get(ids[1]) is not None
    assert service.store.retained_bytes <= one + one // 2
    tiny = make_service(site, max_retained_bytes=10)
    with pytest.raises(ApiError) as err:
        run(tiny.inspect(site.bill_url))
    assert err.value.status == 507 and len(tiny.store) == 0


async def _two(service, site):
    return [(await service.inspect(site.bill_url))["result_id"] for _ in range(2)]


def test_store_add_raises_for_oversize(site):
    retrieval = run(_retrieve(site))
    store = ResultStore(ServiceSettings(max_retained_bytes=5))
    with pytest.raises(StoreError):
        store.add(retrieval, site.bill_url)
    assert len(store) == 0 and store.retained_bytes == 0


async def _retrieve(site):
    async with site.factory()() as fetcher:
        return await fetcher.retrieve_bill(site.bill_url)


def test_active_inspection_limit_and_cleanup(site):
    gate = {}

    class Blocking:
        async def __aenter__(self):
            return self

        async def __aexit__(self, *args):
            return False

        async def retrieve_bill(self, url):
            await gate["event"].wait()
            raise RetrievalError("timeout", "Source request timed out")

    settings = ServiceSettings(max_active_inspections=1)
    service = PacketService(settings, ResultStore(settings), Blocking)

    async def go():
        gate["event"] = asyncio.Event()
        first = asyncio.create_task(service.inspect(site.bill_url))
        for _ in range(20):
            await asyncio.sleep(0)
        assert service.active_inspections == 1
        with pytest.raises(ApiError) as busy:
            await service.inspect(site.bill_url)
        assert busy.value.status == 429
        gate["event"].set()
        with pytest.raises(ApiError) as failed:
            await first
        assert failed.value.status == 504
        assert service.active_inspections == 0

    run(go())


def test_merge_failure_is_actionable(site):
    from dataclasses import replace

    service = make_service(site)

    async def go():
        info = await service.inspect(site.bill_url)
        stored = service.store.get(info["result_id"])
        docs = list(stored.retrieval.documents)
        docs[1] = replace(docs[1], data=b"%PDF-1.4 not really a pdf\n%%EOF")
        object.__setattr__(stored.retrieval, "documents", tuple(docs))
        with pytest.raises(ApiError) as err:
            await service.build(info["result_id"], ["introduced", "statement_of_intent"], True)
        return err.value

    error = run(go())
    assert error.status == 500 and error.code == "merge_failed"
    assert "statement of intent" in error.message


@pytest.mark.parametrize(
    ("leg", "name"),
    [("101", "101st"), ("102", "102nd"), ("103", "103rd"), ("109", "109th"), ("111", "111th")],
)
def test_filename_ordinals(leg, name):
    from backend.app.models import BillIdentity
    from backend.app.packet import packet_filename

    assert packet_filename(BillIdentity("1", leg, "LB5")) == f"LB5_{name}-Legislature_packet.pdf"
