"""What the teacher console's HTTP layer guarantees before any route runs (specs/009-platform FR-PLT-18, PLT-D27; `004` FAM-D21, which it
follows).

The console is a staff-facing web surface and must not be weaker than the parent portal, whose conventions these are. Pure ASGI
middleware, so that no
route can forget a guard:

- `SecurityHeadersMiddleware`: on every response `Content-Security-Policy` (no inline script, `connect-src 'self'`), `Permissions-Policy`
  (the console
  asks for no microphone, camera or location: it is audio-free), `X-Content-Type-Options`, `Referrer-Policy`, the cross-origin policies,
  HSTS and
  `Cache-Control: no-store`.
- `BodyLimitMiddleware`: a body is at most 8 KiB, refused before a route reads it.
- `GuardMiddleware`: a state-changing request (POST under `/api/`) must come from this site (an `Origin` on the list, no `Sec-Fetch-Site`
  that says
  otherwise), carry JSON when it carries a body, and carry the CSRF token twice, the cookie and the `X-CSRF-Token` header, equal and made
  for this
  session (double submit, bound to the session so that a cookie planted from a sibling domain does not pass). Cookies are `__Host-`
  prefixed.
- `AccessLogMiddleware`: one counts-only line per request: the method, the route's template, the status, the milliseconds. Never the path
  (it holds a
  class id), the query, a header or a body.

Errors are `{"error": code}` from the closed lists of `domain.console`, so nothing a person typed comes back.
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import logging
import time
from collections import Counter
from collections.abc import Mapping
from typing import Final

from starlette.datastructures import Headers, MutableHeaders
from starlette.requests import Request
from starlette.responses import JSONResponse
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from ..domain.console import MAX_BODY_BYTES, error_body

__all__ = [
    "CONTENT_SECURITY_POLICY", "CSRF_COOKIE", "CSRF_HEADER", "SECURITY_HEADERS", "SESSION_COOKIE", "AccessLogMiddleware",
    "BodyLimitMiddleware", "ConsoleMetrics", "GuardMiddleware", "SecurityHeadersMiddleware", "csrf_token_for", "csrf_valid",
    "origin_allowed",
]

SESSION_COOKIE: Final = "__Host-ark_console_session"
CSRF_COOKIE: Final = "__Host-ark_console_csrf"
CSRF_HEADER: Final = "x-csrf-token"
UNSAFE_METHODS: Final = frozenset({"POST", "PUT", "PATCH", "DELETE"})
CONTENT_SECURITY_POLICY: Final = "; ".join((
    "default-src 'none'", "script-src 'self'", "style-src 'self'", "img-src 'self'", "connect-src 'self'", "base-uri 'none'",
    "form-action 'none'", "frame-ancestors 'none'", "object-src 'none'",
))
SECURITY_HEADERS: Final[tuple[tuple[str, str], ...]] = (
    ("Content-Security-Policy", CONTENT_SECURITY_POLICY),
    ("Permissions-Policy", "microphone=(), camera=(), geolocation=()"),
    ("X-Content-Type-Options", "nosniff"),
    ("Referrer-Policy", "no-referrer"),
    ("Cross-Origin-Opener-Policy", "same-origin"),
    ("Cross-Origin-Resource-Policy", "same-origin"),
    ("Strict-Transport-Security", "max-age=63072000; includeSubDomains"),
    ("Cache-Control", "no-store"),
)


def _refusal(status: int, code: str) -> JSONResponse:
    return JSONResponse(error_body(code), status_code=status)


def csrf_token_for(key: bytes, session_token: str) -> str:
    """The token made for a session: an HMAC of the session cookie's value, so that it follows the session and nothing else."""
    digest = hmac.new(key, b"console-csrf|" + session_token.encode("utf-8"), hashlib.sha256).digest()
    return base64.urlsafe_b64encode(digest).rstrip(b"=").decode("ascii")


def csrf_valid(key: bytes, session_token: str | None, cookie: str | None, header: str | None) -> bool:
    if not session_token or not cookie or not header:
        return False
    wanted = csrf_token_for(key, session_token).encode("ascii")
    try:
        return hmac.compare_digest(cookie.encode("ascii"), header.encode("ascii")) and hmac.compare_digest(header.encode("ascii"), wanted)
    except UnicodeEncodeError:
        return False


def origin_allowed(origin: str | None, allowed: frozenset[str], scope: Scope) -> bool:
    """Exact match with a listed origin; with none listed (development), the origin the request itself came to. No origin and `null`
    match nothing."""
    if allowed:
        return origin in allowed
    host = Headers(scope=scope).get("host")
    return origin is not None and host is not None and origin == f"{scope.get('scheme', 'http')}://{host}"


class ConsoleMetrics:
    """Counts of requests by method, route template and status: nothing that names a person or a class."""

    def __init__(self) -> None:
        self._counts: Counter[tuple[str, str, int]] = Counter()

    def record(self, method: str, route: str, status: int) -> None:
        self._counts[(method, route, status)] += 1

    def count(self, method: str | None = None, route: str | None = None, status: int | None = None) -> int:
        return sum(n for (m, r, s), n in self._counts.items()
                   if (method is None or m == method) and (route is None or r == route) and (status is None or s == status))

    def snapshot(self) -> Mapping[tuple[str, str, int], int]:
        return dict(self._counts)


class SecurityHeadersMiddleware:
    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        async def sending(message: Message) -> None:
            if message["type"] == "http.response.start":
                headers = MutableHeaders(scope=message)
                for name, value in SECURITY_HEADERS:
                    headers[name] = value
            await send(message)

        await self.app(scope, receive, sending)


class BodyLimitMiddleware:
    def __init__(self, app: ASGIApp, max_bytes: int = MAX_BODY_BYTES) -> None:
        if max_bytes <= 0:
            raise ValueError("a body limit is a positive number of bytes")
        self.app, self.max_bytes = app, max_bytes

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        declared = Headers(scope=scope).get("content-length")
        if declared is not None:
            try:
                too_large = int(declared) > self.max_bytes
            except ValueError:
                await _refusal(400, "invalid_request")(scope, receive, send)
                return
            if too_large:
                await _refusal(413, "payload_too_large")(scope, receive, send)
                return
        chunks: list[bytes] = []
        received, more = 0, True
        while more:
            message = await receive()
            if message["type"] != "http.request":  # the client went away before it finished: nobody is left to answer
                return
            body = message.get("body", b"")
            received += len(body)
            if received > self.max_bytes:
                await _refusal(413, "payload_too_large")(scope, receive, send)
                return
            chunks.append(body)
            more = bool(message.get("more_body", False))
        whole, handed = b"".join(chunks), False

        async def replay() -> Message:
            nonlocal handed
            if not handed:
                handed = True
                return {"type": "http.request", "body": whole, "more_body": False}
            return await receive()

        await self.app(scope, replay, send)


class GuardMiddleware:
    """Origin, content type and the CSRF token of every state-changing request to the API."""

    def __init__(self, app: ASGIApp, *, csrf_key: bytes, allowed_origins: frozenset[str] = frozenset()) -> None:
        if len(csrf_key) < 16:
            raise ValueError("a CSRF key is at least 16 bytes")
        self.app, self._key, self._origins = app, csrf_key, allowed_origins

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http" or scope["method"] not in UNSAFE_METHODS or not scope["path"].startswith("/api/"):
            await self.app(scope, receive, send)
            return
        refusal = self._refusal(scope)
        if refusal is not None:
            await refusal(scope, receive, send)
            return
        await self.app(scope, receive, send)

    def _refusal(self, scope: Scope) -> JSONResponse | None:
        headers = Headers(scope=scope)
        if headers.get("sec-fetch-site", "same-origin") not in ("same-origin", "none"):
            return _refusal(403, "forbidden_origin")
        if not origin_allowed(headers.get("origin"), self._origins, scope):
            return _refusal(403, "forbidden_origin")
        has_body = headers.get("transfer-encoding") is not None or headers.get("content-length", "0") not in ("", "0")
        if has_body and headers.get("content-type", "").split(";")[0].strip().lower() != "application/json":
            return _refusal(415, "unsupported_media_type")
        request = Request(scope)
        if not csrf_valid(self._key, request.cookies.get(SESSION_COOKIE), request.cookies.get(CSRF_COOKIE), headers.get(CSRF_HEADER)):
            return _refusal(403, "csrf")
        return None


class AccessLogMiddleware:
    """One counts-only line per request. The route's template is what the application wrote into the scope (`ark_route`)."""

    def __init__(self, app: ASGIApp, *, metrics: ConsoleMetrics, logger: logging.Logger) -> None:
        self.app, self._metrics, self._logger = app, metrics, logger

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        status, started = 500, time.monotonic()

        async def sending(message: Message) -> None:
            nonlocal status
            if message["type"] == "http.response.start":
                status = int(message["status"])
            await send(message)

        try:
            await self.app(scope, receive, sending)
        finally:
            route = str(scope.get("ark_route", "unmatched"))
            self._metrics.record(scope["method"], route, status)
            elapsed_ms = int((time.monotonic() - started) * 1000)
            self._logger.info("console.request method=%s route=%s status=%d ms=%d", scope["method"], route, status, elapsed_ms)
