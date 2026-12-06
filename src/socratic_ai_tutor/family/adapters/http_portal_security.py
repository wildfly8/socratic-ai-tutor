"""What the parent portal's HTTP layer guarantees before any route runs (specs/004-family; constitution I and VIII).

Pure ASGI middleware, so that no route can forget a guard:

- `SecurityHeadersMiddleware`: on every response, `Content-Security-Policy` (no inline script, `connect-src 'self'`),
  `Permissions-Policy: microphone=(), camera=(), geolocation=()`, `X-Content-Type-Options: nosniff`, `Referrer-Policy:
  no-referrer`, `Cross-Origin-Opener-Policy`, `Cross-Origin-Resource-Policy`, `Strict-Transport-Security`, and `Cache-Control:
  no-store` unless a handler named its own (only the hashed assets of the built client do).
- `BodyLimitMiddleware`: a JSON body is at most `max_bytes`; a longer one is refused before a route reads it, with the
  `Content-Length` it declares or with the bytes that arrive.
- `GuardMiddleware`: a state-changing request (POST, PUT, PATCH, DELETE under `/api/`) must come from this site (an `Origin`
  header that is on the list, and no `Sec-Fetch-Site` that says otherwise), must carry JSON when it carries a body, and must
  carry the CSRF token twice: the cookie and the `X-CSRF-Token` header, equal, and the token must be the one made for this
  session (the double-submit cookie, bound to the session so that a cookie planted from a sibling domain does not pass).
  The cookies are `__Host-` prefixed, `Secure`, `HttpOnly` and `SameSite=Strict`.
- `AccessLogMiddleware`: one counts-only line per request: the method, the route's template, the status, the milliseconds.
  Never the path (it holds a learner's id), the query, a header or a body.

Errors are `{"error": <code>}` (and a `detail` from a closed set): the code is the program's, never the request's, so nothing a
person typed comes back.
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import logging
import threading
import time
from collections import Counter
from collections.abc import MutableMapping
from typing import Any

from starlette.datastructures import Headers, MutableHeaders
from starlette.requests import Request
from starlette.responses import JSONResponse
from starlette.types import ASGIApp, Message, Receive, Scope, Send

SESSION_COOKIE = "__Host-ark_portal_session"
CSRF_COOKIE = "__Host-ark_portal_csrf"
CSRF_HEADER = "x-csrf-token"
UNSAFE_METHODS = frozenset({"POST", "PUT", "PATCH", "DELETE"})
# Sign-ins and enrolments have no session yet: the origin and the content type still apply.
CSRF_EXEMPT = frozenset({("POST", "/api/session"), ("POST", "/api/self/session"), ("POST", "/api/self/session/invitation"),
                         ("POST", "/api/enrol/adult"), ("POST", "/api/enrol/household")})
MAX_BODY_BYTES = 8 * 1024

CONTENT_SECURITY_POLICY = "; ".join(
    (
        "default-src 'none'",
        "script-src 'self'",
        "style-src 'self'",
        "img-src 'self'",
        "connect-src 'self'",
        "base-uri 'none'",
        "form-action 'none'",
        "frame-ancestors 'none'",
        "object-src 'none'",
    )
)
PERMISSIONS_POLICY = "microphone=(), camera=(), geolocation=()"  # the portal never asks for any of them
SECURITY_HEADERS: tuple[tuple[str, str], ...] = (
    ("Content-Security-Policy", CONTENT_SECURITY_POLICY),
    ("Permissions-Policy", PERMISSIONS_POLICY),
    ("X-Content-Type-Options", "nosniff"),
    ("Referrer-Policy", "no-referrer"),
    ("Cross-Origin-Opener-Policy", "same-origin"),
    ("Cross-Origin-Resource-Policy", "same-origin"),
    ("Strict-Transport-Security", "max-age=63072000; includeSubDomains"),
)
NO_STORE = "no-store"


class PortalError(Exception):
    """An answer the portal gives on purpose: a status, a code from a closed set and, optionally, a detail from a closed set."""

    def __init__(self, status: int, code: str, detail: str | None = None) -> None:
        super().__init__(code)
        self.status = status
        self.code = code
        self.detail = detail


def error_body(code: str, detail: str | None = None) -> dict[str, str]:
    return {"error": code} if detail is None else {"error": code, "detail": detail}


def error_response(error: PortalError) -> JSONResponse:
    return JSONResponse(error_body(error.code, error.detail), status_code=error.status)


# --- the CSRF token -------------------------------------------------------------------------------------------------------


def csrf_token_for(key: bytes, session_token: str) -> str:
    """The token made for a session: an HMAC of the session cookie's value, so that it follows the session and nothing else."""
    digest = hmac.new(key, b"csrf|" + session_token.encode("utf-8"), hashlib.sha256).digest()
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
    """Exact match with a listed origin; with none listed (development), the origin that the request itself came to. No origin at all and
    the `null` of a sandboxed page are neither: they match nothing."""
    if allowed:
        return origin in allowed
    host = Headers(scope=scope).get("host")
    return origin is not None and host is not None and origin == f"{scope.get('scheme', 'http')}://{host}"


# --- metrics --------------------------------------------------------------------------------------------------------------


class PortalMetrics:
    """Counts of requests by method, route template and status: nothing that names a person or a learner."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._counts: Counter[tuple[str, str, int]] = Counter()
        self.unhandled = 0

    def record(self, method: str, route: str, status: int) -> None:
        with self._lock:
            self._counts[(method, route, status)] += 1

    def count(self, method: str | None = None, route: str | None = None, status: int | None = None) -> int:
        with self._lock:
            return sum(n for (m, r, s), n in self._counts.items()
                       if (method is None or m == method) and (route is None or r == route) and (status is None or s == status))

    def snapshot(self) -> dict[tuple[str, str, int], int]:
        with self._lock:
            return dict(self._counts)


# --- the middleware -------------------------------------------------------------------------------------------------------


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
                if "cache-control" not in headers:
                    headers["Cache-Control"] = NO_STORE
            await send(message)

        await self.app(scope, receive, sending)


class BodyLimitMiddleware:
    def __init__(self, app: ASGIApp, max_bytes: int = MAX_BODY_BYTES) -> None:
        if max_bytes <= 0:
            raise ValueError("a body limit is a positive number of bytes")
        self.app = app
        self.max_bytes = max_bytes

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        declared = Headers(scope=scope).get("content-length")
        if declared is not None:
            try:
                too_large = int(declared) > self.max_bytes
            except ValueError:
                await error_response(PortalError(400, "invalid_request"))(scope, receive, send)
                return
            if too_large:
                await error_response(PortalError(413, "payload_too_large"))(scope, receive, send)
                return
        # The body is read here, up to the limit, and handed on whole: a limit that the application's own body reader had to
        # enforce could be swallowed by it (FastAPI turns an exception raised while it reads into a 400), and a body that
        # arrives in pieces would then be refused with the wrong word.
        chunks: list[bytes] = []
        received = 0
        more = True
        while more:
            message = await receive()
            if message["type"] != "http.request":  # the client went away before it finished: nobody is left to answer
                return
            body = message.get("body", b"")
            received += len(body)
            if received > self.max_bytes:
                await error_response(PortalError(413, "payload_too_large"))(scope, receive, send)
                return
            chunks.append(body)
            more = bool(message.get("more_body", False))
        whole = b"".join(chunks)
        handed = False

        async def replay() -> Message:
            nonlocal handed
            if not handed:
                handed = True
                return {"type": "http.request", "body": whole, "more_body": False}
            return await receive()  # what is left to hear from the server is a disconnect

        await self.app(scope, replay, send)


class GuardMiddleware:
    """Origin, content type and the CSRF token of every state-changing request to the API."""

    def __init__(self, app: ASGIApp, *, csrf_key: bytes, allowed_origins: frozenset[str] = frozenset()) -> None:
        self.app = app
        self._key = csrf_key
        self._origins = allowed_origins

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http" or scope["method"] not in UNSAFE_METHODS or not scope["path"].startswith("/api/"):
            await self.app(scope, receive, send)
            return
        refusal = self._refusal(scope)
        if refusal is not None:
            await error_response(refusal)(scope, receive, send)
            return
        await self.app(scope, receive, send)

    def _refusal(self, scope: Scope) -> PortalError | None:
        headers = Headers(scope=scope)
        if headers.get("sec-fetch-site", "same-origin") not in ("same-origin", "none"):
            return PortalError(403, "forbidden_origin")
        if not origin_allowed(headers.get("origin"), self._origins, scope):
            return PortalError(403, "forbidden_origin")
        has_body = headers.get("transfer-encoding") is not None or headers.get("content-length", "0") not in ("", "0")
        if has_body and headers.get("content-type", "").split(";")[0].strip().lower() != "application/json":
            return PortalError(415, "unsupported_media_type")
        if (scope["method"], scope["path"]) in CSRF_EXEMPT:
            return None
        request = Request(scope)
        if not csrf_valid(self._key, request.cookies.get(SESSION_COOKIE), request.cookies.get(CSRF_COOKIE), headers.get(CSRF_HEADER)):
            return PortalError(403, "csrf")
        return None


class AccessLogMiddleware:
    def __init__(self, app: ASGIApp, *, metrics: PortalMetrics, logger: logging.Logger) -> None:
        self.app = app
        self._metrics = metrics
        self._logger = logger

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        status = 500
        started = time.monotonic()

        async def sending(message: Message) -> None:
            nonlocal status
            if message["type"] == "http.response.start":
                status = int(message["status"])
            await send(message)

        try:
            await self.app(scope, receive, sending)
        finally:
            route = _route_label(scope)
            self._metrics.record(scope["method"], route, status)
            self._logger.info("portal.request method=%s route=%s status=%d ms=%d", scope["method"], route, status,
                              int((time.monotonic() - started) * 1000))


def _route_label(scope: MutableMapping[str, Any]) -> str:
    """The template of the route that answered (`/api/learners/{learner_id}`), never the path: a path holds a learner's id."""
    route = scope.get("route")
    template = getattr(route, "path_format", None)
    if isinstance(template, str):
        return template
    return "static" if not str(scope.get("path", "")).startswith("/api/") else "unmatched"
