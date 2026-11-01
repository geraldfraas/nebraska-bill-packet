import io

from fastapi.testclient import TestClient
from pypdf import PdfReader, PdfWriter

from backend.app.hearing import HearingError
from backend.app.main import create_app
from backend.app.models import BillIdentity, DocumentKind
from backend.app.schedule import HearingBlock, HearingDay, HearingItem
from backend.app.services.fetcher import Availability, DocumentResult, PacketRetrieval
from backend.app.services.security import validate_bill_url

DAY = "2026-01-29"
ORIGIN = "http://127.0.0.1:8000"
READY, MISSING = Availability.READY, Availability.NOT_AVAILABLE


def pdf(width):
    writer = PdfWriter()
    writer.add_blank_page(width=width, height=792)
    out = io.BytesIO()
    writer.write(out)
    return out.getvalue()


def retrieval_for(label, doc_id, base):
    statuses = (READY, READY, MISSING, READY)
    docs = tuple(
        DocumentResult(
            kind,
            f"https://nebraskalegislature.gov/x/{label}/{kind.value}",
            status,
            "ready" if status == READY else "x",
            "ok" if status == READY else "not there",
            pdf(base + index) if status == READY else None,
        )
        for index, (kind, status) in enumerate(zip(DocumentKind, statuses, strict=True))
    )
    return PacketRetrieval(BillIdentity(doc_id, "109", label), docs)


class FakeFetcher:
    def __init__(self, table):
        self.table = table

    def factory(self):
        return self

    async def __aenter__(self):
        return self

    async def __aexit__(self, *args):
        return False

    async def retrieve_bill(self, url):
        return self.table[validate_bill_url(url).document_id]


def hearing_day():
    items = (
        HearingItem("LB985", "Smith", "About LB985", "", "1"),
        HearingItem("Appointment", "", "Cassels, Scott", ""),
        HearingItem("LB984", "DeBoer", "About LB984", "", "2"),
    )
    judiciary = HearingBlock(0, "Judiciary", "Room 1525", "1:30 PM", items)
    revenue = HearingBlock(
        1, "Revenue", "Room 1524", "1:30 PM", (HearingItem("LB756", "Lee", "Tax", "", "10"),)
    )
    return HearingDay(DAY, "109", (judiciary, revenue))


def make_client():
    table = {"1": retrieval_for("LB985", "1", 100), "2": retrieval_for("LB984", "2", 200)}

    async def schedule(day):
        if day != DAY:
            raise HearingError("no_hearings", "No hearings were found on that page.", 404)
        return hearing_day()

    app = create_app(
        fetcher_factory=FakeFetcher(table).factory, schedule_fetcher=schedule, hearing_pause=0
    )
    return TestClient(app, base_url=ORIGIN, headers={"Origin": ORIGIN})


def collect(client, committee="Judiciary", index=0):
    return client.post(
        "/api/hearings/collect", json={"day": DAY, "block_index": index, "committee": committee}
    )


def everything(body):
    return {
        item["document_id"]: [d["kind"] for d in item["documents"] if d["selectable"]]
        for item in body["items"]
        if item["is_bill"]
    }


def test_schedule_lists_each_committee_with_its_bill_count():
    response = make_client().post("/api/hearings/schedule", json={"day": DAY})
    assert response.status_code == 200
    body = response.json()
    assert body["legislature"] == "109"
    assert [(h["committee"], h["bill_count"], h["other_count"]) for h in body["hearings"]] == [
        ("Judiciary", 2, 1),
        ("Revenue", 1, 0),
    ]


def test_schedule_errors_use_the_standard_error_shape():
    response = make_client().post("/api/hearings/schedule", json={"day": "2026-02-01"})
    assert response.status_code == 404
    assert response.json()["error"]["code"] == "no_hearings"


def test_collect_then_build_a_packet():
    client = make_client()
    response = collect(client)
    assert response.status_code == 200
    body = response.json()
    assert [item["label"] for item in body["items"]] == ["LB985", "Appointment", "LB984"]
    assert body["items"][1]["documents"] == []
    built = client.post(
        f"/api/hearing-results/{body['result_id']}/packet",
        json={"selected": everything(body), "acknowledge_partial": False},
    )
    assert built.status_code == 200
    assert built.headers["content-type"] == "application/pdf"
    assert built.headers["x-packet-pages"] == "7" and built.headers["x-packet-bills"] == "2"
    assert built.headers["x-packet-filename"] == "Judiciary_2026-01-29_hearing-packet.pdf"
    assert len(PdfReader(io.BytesIO(built.content)).pages) == 7


def test_partial_packet_needs_acknowledgment():
    client = make_client()
    body = collect(client).json()
    chosen = everything(body)
    chosen["1"] = ["introduced"]
    url = f"/api/hearing-results/{body['result_id']}/packet"
    refused = client.post(url, json={"selected": chosen})
    assert refused.status_code == 409
    assert refused.json()["error"]["code"] == "acknowledgment_required"
    allowed = client.post(url, json={"selected": chosen, "acknowledge_partial": True})
    assert allowed.status_code == 200


def test_changed_schedule_is_refused():
    response = collect(make_client(), committee="Revenue", index=0)
    assert response.status_code == 409
    assert response.json()["error"]["code"] == "schedule_changed"


def test_hearing_results_are_not_usable_as_single_bill_results():
    client = make_client()
    result_id = collect(client).json()["result_id"]
    response = client.post(f"/api/results/{result_id}/packet", json={"selected": ["introduced"]})
    assert response.status_code == 404
    assert response.json()["error"]["code"] == "result_not_found"


def test_malformed_requests_are_rejected():
    client = make_client()
    odd_body = {"day": DAY, "block_index": True, "committee": "Judiciary"}
    assert client.post("/api/hearings/collect", json=odd_body).status_code == 422
    assert client.post("/api/hearings/schedule", json={"day": DAY, "x": 1}).status_code == 422
    result_id = collect(client).json()["result_id"]
    bad = client.post(
        f"/api/hearing-results/{result_id}/packet", json={"selected": {"../x": ["introduced"]}}
    )
    assert bad.status_code == 422
    short = client.post("/api/hearing-results/short/packet", json={"selected": {}})
    assert short.status_code == 404


def test_hearing_routes_still_require_the_local_origin():
    client = make_client()
    response = client.post("/api/hearings/schedule", json={"day": DAY}, headers={"Origin": "http://evil.example"})
    assert response.status_code == 403
