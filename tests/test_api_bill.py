import pytest
from fastapi.testclient import TestClient

from backend.app.main import create_app
from backend.app.settings import ServiceSettings

ORIGIN = "http://127.0.0.1:8123"
HEADERS = {"Origin": ORIGIN}


@pytest.fixture
def calls():
    return []


@pytest.fixture
def client(site, calls):
    async def resolver(bill):
        calls.append(bill)
        return site.bill_url

    app = create_app(
        ServiceSettings(port=8123), fetcher_factory=site.factory(), resolver=resolver
    )
    with TestClient(app, base_url=ORIGIN) as test_client:
        yield test_client


def test_typed_bill_number_returns_the_four_documents(client, calls):
    response = client.post("/api/inspect", json={"bill": "966"}, headers=HEADERS)
    assert response.status_code == 200
    info = response.json()
    assert calls == ["LB966"]
    assert info["bill"]["bill_number"] == "LB966"
    assert len(info["documents"]) == 4


@pytest.mark.parametrize("bill", ["abc", "LR", "LB9A", "LB9CA", ""])
def test_bad_bill_numbers_get_a_readable_400(client, calls, bill):
    response = client.post("/api/inspect", json={"bill": bill}, headers=HEADERS)
    assert response.status_code == 400
    assert response.json()["error"]["message"]
    assert calls == []


@pytest.mark.parametrize(
    ("typed", "canonical"), [("LR5", "LR5"), ("lr 19 ca", "LR19CA"), ("19CA", "LR19CA")]
)
def test_resolutions_and_amendments_are_looked_up_by_number(client, calls, typed, canonical):
    response = client.post("/api/inspect", json={"bill": typed}, headers=HEADERS)
    assert response.status_code == 200
    assert calls == [canonical]


def test_exactly_one_of_bill_or_url_is_required(client, site, calls):
    both = {"bill": "966", "url": site.bill_url}
    assert client.post("/api/inspect", json=both, headers=HEADERS).status_code == 422
    assert client.post("/api/inspect", json={}, headers=HEADERS).status_code == 422
    assert calls == [] and site.requests == []


def test_url_input_still_works_without_lookup(client, site, calls):
    response = client.post("/api/inspect", json={"url": site.bill_url}, headers=HEADERS)
    assert response.status_code == 200
    assert calls == []


def test_page_shows_the_bill_number_form(client):
    page = client.get("/").text
    assert "Bill number" in page and "PDF Packet Generator" in page
