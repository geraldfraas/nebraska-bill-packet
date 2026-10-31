"""Host/Origin protections for the loopback service (DNS rebinding and cross-site abuse).

No CORS headers are ever emitted: only the page served by this process may call the API.
"""

import json

from backend.app.settings import ServiceSettings

UNSAFE_METHODS = {"POST", "PUT", "PATCH", "DELETE"}
SECURITY_HEADERS = (
    (
        b"content-security-policy",
        b"default-src 'none'; script-src 'self'; style-src 'self'; connect-src 'self'; "
        b"base-uri 'none'; form-action 'none'; frame-ancestors 'none'",
    ),
    (b"x-content-type-options", b"nosniff"),
    (b"x-frame-options", b"DENY"),
    (b"referrer-policy", b"no-referrer"),
    (b"cross-origin-resource-policy", b"same-origin"),
)


def check_request(
    settings: ServiceSettings, method: str, path: str, headers: dict[str, str]
) -> tuple[int, str, str] | None:
    """Return (status, code, message) to reject a request, or None to allow it."""
    host = headers.get("host", "").lower()
    if host not in settings.allowed_hosts:
        return 403, "bad_host", "Requests must use the address the launcher printed."
    origin = headers.get("origin")
    if origin is not None and origin.lower() not in settings.allowed_origins:
        return 403, "bad_origin", "Cross-site requests are not allowed."
    is_api = path.startswith("/api/") or path == "/api"
    fetch_site = headers.get("sec-fetch-site")
    if is_api and fetch_site is not None and fetch_site not in ("same-origin", "none"):
        return 403, "bad_origin", "Cross-site requests are not allowed."
    if method in UNSAFE_METHODS:
        if origin is None:
            return 403, "origin_required", "Origin header is required for this request."
        length = headers.get("content-length")
        if length is not None:
            if not length.isascii() or not length.isdecimal():
                return 400, "invalid_request", "Invalid Content-Length."
            if int(length) > settings.max_request_bytes:
                return 413, "request_too_large", "Request body is too large."
        media = headers.get("content-type", "").split(";", 1)[0].strip().lower()
        if length not in (None, "0") and media != "application/json":
            return 415, "unsupported_media_type", "Requests must be application/json."
    return None


class LocalGuardMiddleware:
    """Pure ASGI middleware: reject unsafe requests, add security headers to responses."""

    def __init__(self, app, settings: ServiceSettings):
        self.app = app
        self.settings = settings

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            # No WebSocket endpoints exist; refuse rather than skip the checks.
            if scope["type"] == "websocket":
                await send({"type": "websocket.close", "code": 1008})
            else:
                await self.app(scope, receive, send)
            return
        headers = {k.decode("latin-1").lower(): v.decode("latin-1") for k, v in scope["headers"]}
        rejection = check_request(self.settings, scope["method"], scope["path"], headers)
        is_api = scope["path"].startswith("/api")

        async def send_with_headers(message):
            if message["type"] == "http.response.start":
                existing = {k.lower() for k, _ in message.get("headers", [])}
                extra = [(k, v) for k, v in SECURITY_HEADERS if k not in existing]
                if is_api:
                    extra.append((b"cache-control", b"no-store"))
                message = {**message, "headers": [*message.get("headers", []), *extra]}
            await send(message)

        if rejection is not None:
            status, code, text = rejection
            body = json.dumps({"error": {"code": code, "message": text}}).encode()
            await send_with_headers(
                {
                    "type": "http.response.start",
                    "status": status,
                    "headers": [
                        (b"content-type", b"application/json"),
                        (b"content-length", str(len(body)).encode()),
                    ],
                }
            )
            await send_with_headers({"type": "http.response.body", "body": body})
            return
        await self.app(scope, receive, send_with_headers)
