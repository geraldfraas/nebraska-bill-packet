import asyncio
import json

import pytest

from backend.app.guard import LocalGuardMiddleware, check_request
from backend.app.settings import ServiceSettings

S = ServiceSettings(port=8123)
GOOD = {"host": "127.0.0.1:8123", "origin": "http://127.0.0.1:8123"}


def post(**extra):
    return {**GOOD, "content-type": "application/json", "content-length": "10", **extra}


def test_allows_same_origin_requests():
    assert check_request(S, "GET", "/", {"host": "127.0.0.1:8123"}) is None
    assert check_request(S, "GET", "/", {"host": "localhost:8123"}) is None
    assert check_request(S, "POST", "/api/inspect", post()) is None
    same = post(**{"sec-fetch-site": "same-origin"})
    assert check_request(S, "POST", "/api/inspect", same) is None


@pytest.mark.parametrize(
    "host", ["evil.example:8123", "127.0.0.1:9999", "127.0.0.1", "", "127.0.0.1:8123.evil.com"]
)
def test_bad_host_rejected_for_dns_rebinding(host):
    assert check_request(S, "GET", "/", {"host": host})[1] == "bad_host"


@pytest.mark.parametrize(
    "origin", ["https://evil.example", "http://127.0.0.1:9999", "null", "http://localhost"]
)
def test_foreign_origin_rejected_even_for_get(origin):
    headers = {"host": "127.0.0.1:8123", "origin": origin}
    assert check_request(S, "GET", "/api/x", headers)[1] == "bad_origin"
    assert check_request(S, "POST", "/api/inspect", post(origin=origin))[1] == "bad_origin"


def test_post_without_origin_and_cross_site_fetch_metadata_rejected():
    headers = {"host": "127.0.0.1:8123", "content-type": "application/json"}
    assert check_request(S, "POST", "/api/inspect", headers)[1] == "origin_required"
    cross = post(**{"sec-fetch-site": "cross-site"})
    assert check_request(S, "POST", "/api/inspect", cross)[1] == "bad_origin"
    assert check_request(S, "GET", "/api/x", {**GOOD, "sec-fetch-site": "same-site"})[0] == 403


def test_body_type_and_size_limits():
    plain = post(**{"content-type": "text/plain"})
    assert check_request(S, "POST", "/api/inspect", plain)[0] == 415
    big = post(**{"content-length": str(S.max_request_bytes + 1)})
    assert check_request(S, "POST", "/api/inspect", big)[0] == 413
    assert check_request(S, "POST", "/api/inspect", post(**{"content-length": "-1"}))[0] == 400


def call(path="/", method="GET", headers=None, scope_type="http"):
    sent = []

    async def app(scope, receive, send):
        await send({"type": "http.response.start", "status": 200, "headers": []})
        await send({"type": "http.response.body", "body": b"ok"})

    async def send(message):
        sent.append(message)

    raw = [(k.encode(), v.encode()) for k, v in (headers or {}).items()]
    scope = {"type": scope_type, "method": method, "path": path, "headers": raw}
    asyncio.run(LocalGuardMiddleware(app, S)(scope, None, send))
    return sent


def header_map(sent):
    return {k.decode(): v.decode() for k, v in sent[0]["headers"]}


def test_middleware_adds_security_headers_and_never_cors():
    sent = call("/api/x", headers={"host": "127.0.0.1:8123"})
    headers = header_map(sent)
    assert sent[0]["status"] == 200 and headers["cache-control"] == "no-store"
    assert "frame-ancestors 'none'" in headers["content-security-policy"]
    assert headers["x-content-type-options"] == "nosniff"
    assert not any(name.startswith("access-control-") for name in headers)


def test_middleware_rejections_are_json_without_cors():
    sent = call("/api/inspect", "POST", {"host": "evil.test", "origin": "https://evil.test"})
    assert sent[0]["status"] == 403
    assert json.loads(sent[1]["body"])["error"]["code"] == "bad_host"
    assert not any(name.startswith("access-control-") for name in header_map(sent))
    preflight = call("/api/inspect", "OPTIONS", {**GOOD, "access-control-request-method": "POST"})
    assert not any(name.startswith("access-control-") for name in header_map(preflight))


def test_websocket_connections_are_closed():
    assert call(scope_type="websocket")[0]["type"] == "websocket.close"


def test_settings_validation():
    for bad in ({"port": 0}, {"max_results": 0}, {"result_ttl_seconds": float("nan")}):
        with pytest.raises(ValueError):
            ServiceSettings(**bad)
