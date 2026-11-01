import asyncio

import pytest

from backend.app.lookup import BillLookupError
from backend.app.service import ApiError, PacketService
from backend.app.settings import ServiceSettings
from backend.app.store import ResultStore


class Resolver:
    def __init__(self, result=None, error=None):
        self.result, self.error, self.calls = result, error, []

    async def __call__(self, bill):
        self.calls.append(bill)
        if self.error is not None:
            raise self.error
        return self.result


def make_service(site, resolver, **overrides):
    settings = ServiceSettings(**overrides)
    return PacketService(settings, ResultStore(settings), site.factory(), resolver)


def run(coro):
    return asyncio.run(coro)


def test_bill_number_is_resolved_then_inspected(site):
    resolver = Resolver(site.bill_url)
    info = run(make_service(site, resolver).inspect_bill_number(" lb 966 "))
    assert resolver.calls == ["LB966"]
    assert info["bill"]["bill_number"] == "LB966"
    assert [d["kind"] for d in info["documents"]][0] == "introduced"
    assert site.count("view_bill.php") == 1


@pytest.mark.parametrize("text", ["", "abc", "LR", "LB9A", "LB9CA", "0", "1; rm"])
def test_bad_input_is_rejected_before_any_network_use(site, text):
    resolver = Resolver(site.bill_url)
    with pytest.raises(ApiError) as err:
        run(make_service(site, resolver).inspect_bill_number(text))
    assert err.value.status == 400
    assert resolver.calls == [] and site.requests == []


@pytest.mark.parametrize(
    ("code", "status"),
    [
        ("not_found", 404),
        ("timeout", 504),
        ("network_error", 502),
        ("lookup_failed", 502),
        ("lookup_mismatch", 502),
    ],
)
def test_lookup_failures_map_to_clear_errors(site, code, status):
    resolver = Resolver(error=BillLookupError(code, "explained"))
    service = make_service(site, resolver)
    with pytest.raises(ApiError) as err:
        run(service.inspect_bill_number("451"))
    assert (err.value.status, err.value.code, err.value.message) == (status, code, "explained")
    assert service.active_inspections == 0 and site.requests == []


def test_a_resolved_page_for_the_wrong_bill_is_not_trusted(site):
    wrong = site.bill_url + "&docnum=LB111&leg=109"
    service = make_service(site, Resolver(wrong))
    with pytest.raises(ApiError) as err:
        run(service.inspect_bill_number("111"))
    assert err.value.code == "invalid_source"
    assert len(service.store) == 0


def test_lookup_counts_toward_the_active_limit(site):
    gate = {}

    async def resolver(bill):
        await gate["event"].wait()
        return site.bill_url

    service = make_service(site, resolver, max_active_inspections=1)

    async def go():
        gate["event"] = asyncio.Event()
        first = asyncio.create_task(service.inspect_bill_number("966"))
        for _ in range(20):
            await asyncio.sleep(0)
        assert service.active_inspections == 1
        with pytest.raises(ApiError) as busy:
            await service.inspect_bill_number("451")
        assert busy.value.status == 429
        gate["event"].set()
        info = await first
        assert info["bill"]["bill_number"] == "LB966"
        assert service.active_inspections == 0

    run(go())
