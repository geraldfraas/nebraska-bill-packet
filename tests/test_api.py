import io

import pytest
from fastapi.testclient import TestClient
from pypdf import PdfReader

from backend.app.main import create_app
from backend.app.settings import ServiceSettings

ORIGIN = "http://127.0.0.1:8123"
POST_HEADERS = {"Origin": ORIGIN}
ALL = ["introduced", "statement_of_intent", "committee_statement", "fiscal_note"]


class Clock:
    def __init__(self):
        self.now = 500.0

    def __call__(self):
        return self.now


@pytest.fixture
def clock():
    return Clock()


@pytest.fixture
def client(site, clock):
    app = create_app(
        ServiceSettings(port=8123, result_ttl_seconds=60),
        fetcher_factory=site.factory(),
        clock=clock,
    )
    with TestClient(app, base_url=ORIGIN) as test_client:
        yield test_client


def inspect(client, url):
    return client.post("/api/inspect", json={"url": url}, headers=POST_HEADERS)


def widths(response):
    return [int(p.mediabox.width) for p in PdfReader(io.BytesIO(response.content)).pages]


def test_static_frontend_is_served_with_security_headers(client):
    page = client.get("/")
    assert page.status_code == 200 and "Nebraska Bill Packet" in page.text
    assert "frame-ancestors 'none'" in page.headers["content-security-policy"]
    for path, media in (("/app.js", "javascript"), ("/checklist.js", "javascript"),
                        ("/styles.css", "css")):
        response = client.get(path)
        assert response.status_code == 200 and media in response.headers["content-type"]


@pytest.mark.parametrize("path", ["/openapi.json", "/docs", "/README.md", "/../pyproject.toml",
                                  "/backend/app/main.py", "/api/inspect"])
def test_no_extra_files_or_documentation_endpoints(client, path):
    response = client.get(path)
    assert response.status_code in (404, 405)
    assert "dependencies" not in response.text and "def " not in response.text


def test_foreign_host_is_rejected(client):
    response = client.get("/", headers={"Host": "evil.example"})
    assert response.status_code == 403
    assert response.json()["error"]["code"] == "bad_host"


def test_foreign_origin_and_missing_origin_are_rejected(client, site):
    body = {"url": site.bill_url}
    evil = client.post("/api/inspect", json=body, headers={"Origin": "https://evil.example"})
    assert evil.status_code == 403 and "access-control-allow-origin" not in evil.headers
    assert client.post("/api/inspect", json=body).status_code == 403
    assert site.requests == []


def test_no_cors_preflight_support(client):
    response = client.options(
        "/api/inspect",
        headers={
            "Origin": "https://evil.example",
            "Access-Control-Request-Method": "POST",
        },
    )
    assert response.status_code == 403
    assert not any(name.startswith("access-control-") for name in response.headers)


def test_request_shape_validation(client, site):
    assert client.post("/api/inspect", json={}, headers=POST_HEADERS).status_code == 422
    extra = {"url": site.bill_url, "other": 1}
    assert client.post("/api/inspect", json=extra, headers=POST_HEADERS).status_code == 422
    plain = client.post("/api/inspect", content="url=x", headers={**POST_HEADERS,
                        "Content-Type": "text/plain"})
    assert plain.status_code == 415
    huge = client.post("/api/inspect", json={"url": "x" * 20000}, headers=POST_HEADERS)
    assert huge.status_code == 413
    bad = inspect(client, "https://example.com/bills/view_bill.php?DocumentID=1")
    assert bad.status_code == 400 and bad.json()["error"]["code"] == "invalid_url"
    assert site.requests == []


def test_inspect_response_shape(client, site):
    response = inspect(client, site.bill_url)
    assert response.status_code == 200
    assert response.headers["cache-control"] == "no-store"
    info = response.json()
    assert info["bill"] == {
        "bill_number": "LB966",
        "legislature": "109",
        "document_id": "63160",
        "source_url": site.bill_url,
    }
    assert [d["kind"] for d in info["documents"]] == ALL
    assert [d["status_label"] for d in info["documents"]] == [
        "Ready", "Ready", "Not available", "Ready"]
    assert len(info["result_id"]) >= 32
    assert all("data" not in d for d in info["documents"])


def test_full_workflow_downloads_ordered_packet_without_refetching(client, site):
    info = inspect(client, site.bill_url).json()
    before = len(site.requests)
    response = client.post(
        f"/api/results/{info['result_id']}/packet",
        json={"selected": ["fiscal_note", "statement_of_intent", "introduced"],
              "acknowledge_partial": True},
        headers=POST_HEADERS,
    )
    assert response.status_code == 200
    assert response.headers["content-type"] == "application/pdf"
    assert 'filename="LB966_109th-Legislature_packet.pdf"' in response.headers[
        "content-disposition"]
    assert response.headers["x-packet-contents"] == "introduced,statement_of_intent,fiscal_note"
    assert response.content.startswith(b"%PDF-")
    assert widths(response) == [101, 202, 404]
    assert len(site.requests) == before


def test_partial_packet_requires_acknowledgment_over_http(client, site):
    info = inspect(client, site.bill_url).json()
    url = f"/api/results/{info['result_id']}/packet"
    refused = client.post(url, json={"selected": ["introduced"]}, headers=POST_HEADERS)
    assert refused.status_code == 409
    assert refused.json()["error"]["code"] == "acknowledgment_required"
    no_intro = client.post(
        url, json={"selected": ["statement_of_intent"], "acknowledge_partial": True},
        headers=POST_HEADERS)
    assert no_intro.status_code == 400
    assert no_intro.json()["error"]["code"] == "introduced_required"
    unavailable = client.post(
        url, json={"selected": ["introduced", "committee_statement"], "acknowledge_partial": True},
        headers=POST_HEADERS)
    assert unavailable.status_code == 409


def test_unknown_malformed_and_expired_results(client, site, clock):
    body = {"selected": ["introduced"], "acknowledge_partial": True}
    for result_id in ("A" * 40, "short", "..%2f..%2fetc"):
        response = client.post(f"/api/results/{result_id}/packet", json=body, headers=POST_HEADERS)
        assert response.status_code == 404
    info = inspect(client, site.bill_url).json()
    clock.now += 61
    expired = client.post(
        f"/api/results/{info['result_id']}/packet", json=body, headers=POST_HEADERS)
    assert expired.status_code == 404
    assert expired.json()["error"]["code"] == "result_not_found"


def test_discard_removes_result(client, site):
    info = inspect(client, site.bill_url).json()
    url = f"/api/results/{info['result_id']}"
    assert client.delete(url, headers=POST_HEADERS).status_code == 204
    assert client.delete(url).status_code == 403
    body = {"selected": ["introduced"], "acknowledge_partial": True}
    gone = client.post(url + "/packet", json=body, headers=POST_HEADERS)
    assert gone.status_code == 404


def test_bill_page_failure_is_a_readable_error(client, site):
    import httpx

    site.overrides["/bills/view_bill.php"] = httpx.Response(503, text="down")
    response = inspect(client, site.bill_url)
    assert response.status_code == 502
    assert "Could not read the bill page" in response.json()["error"]["message"]
