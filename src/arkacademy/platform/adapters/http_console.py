"""The teacher console's HTTP application (specs/009-platform FR-PLT-18, PLT-D27, T064; contracts/teacher-console.md): `011`'s console
API over a
`ConsoleHost`, on the portal's guards (`http_console_security`), as plain ASGI.

`create_console_app(host, config)` returns an ASGI application. Every route is one of `domain.console.ROUTES` (an unclassified route
cannot be
mounted: there is no other way to add one), under `/api/` except `/healthz`. The operator's session token is the
`__Host-ark_console_session` cookie,
`Idempotency-Key` is a header, and a state-changing request carries the CSRF token twice. `GET /api/me` (re)issues the CSRF cookie bound
to the
session. `GET /api/classes/{id}/view` is a server-sent-events stream: one `data:` line of compact JSON per view or change from `011`, a
comment line
as a keepalive, ended when the console disconnects. Errors are `{"error": code}`.

The configuration is checked when the application is made (`configuration_problems`): a production profile refuses the development
authenticator
and an origin that is not named and secure; a profile that is not named is production. A development or test profile is served.
Run it behind TLS and without a server access log (a path holds a class id): `uvicorn --no-access-log`.
"""

from __future__ import annotations

import asyncio
import contextlib
import logging
import secrets
from collections.abc import AsyncIterator, Mapping
from dataclasses import dataclass

from starlette.requests import Request
from starlette.responses import JSONResponse, Response, StreamingResponse
from starlette.types import ASGIApp, Receive, Scope, Send

from ..application.console import ConsoleHost, ConsoleRequest, ConsoleResponse, ConsoleStream
from ..domain.console import MAX_BODY_BYTES, match_route, sse_frame
from ..domain.production import Environment, environment_of
from .http_console_security import (
    CSRF_COOKIE,
    SESSION_COOKIE,
    AccessLogMiddleware,
    BodyLimitMiddleware,
    ConsoleMetrics,
    GuardMiddleware,
    SecurityHeadersMiddleware,
    csrf_token_for,
)

__all__ = ["ConsoleConfig", "configuration_problems", "create_console_app", "profile_of"]

KEEPALIVE = b": keepalive\n\n"


def profile_of(environ: Mapping[str, str]) -> Environment:
    """The environment the process says it runs in; anything unknown is the pilot (`domain.production.environment_of`)."""
    return environment_of(environ)


@dataclass(frozen=True)
class ConsoleConfig:
    environment: Environment = Environment.PILOT  # fail closed
    allowed_origins: frozenset[str] = frozenset()
    csrf_key: bytes = b""
    keepalive_s: float = 15.0
    max_body_bytes: int = MAX_BODY_BYTES


def configuration_problems(config: ConsoleConfig, authenticator_is_fake: bool) -> tuple[str, ...]:
    """What production refuses (empty outside production): the development authenticator, origins not named and secure, a missing CSRF
    key."""
    if not config.environment.is_production:
        return ()
    found: list[str] = []
    if authenticator_is_fake:
        found.append("development-authenticator")
    if not config.allowed_origins or not all(origin.startswith("https://") for origin in config.allowed_origins):
        found.append("origins-not-secure")
    return tuple(found)


async def _frames(events: AsyncIterator[Mapping[str, object]], keepalive_s: float) -> AsyncIterator[bytes]:
    """The stream's bytes: a frame per event and a keepalive comment while the backend is quiet; the backend's iterator is closed however
    this ends."""
    pending: asyncio.Future[Mapping[str, object]] | None = None
    try:
        while True:
            pending = asyncio.ensure_future(events.__anext__())
            while True:
                done, _ = await asyncio.wait({pending}, timeout=keepalive_s)
                if done:
                    break
                yield KEEPALIVE
            try:
                event = pending.result()
            except StopAsyncIteration:
                return
            pending = None
            yield sse_frame(event)
    finally:
        if pending is not None:
            pending.cancel()
            with contextlib.suppress(asyncio.CancelledError, StopAsyncIteration, Exception):
                await pending
        aclose = getattr(events, "aclose", None)
        if aclose is not None:
            with contextlib.suppress(Exception):
                await aclose()


def create_console_app(
    host: ConsoleHost, config: ConsoleConfig, *, metrics: ConsoleMetrics | None = None, logger: logging.Logger | None = None
) -> ASGIApp:
    key = config.csrf_key or (secrets.token_bytes(32) if not config.environment.is_production else b"")
    if len(key) < 16:
        raise ValueError("a production console has a CSRF key of at least 16 bytes")
    metrics = metrics if metrics is not None else ConsoleMetrics()

    async def app(scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            return
        request = Request(scope, receive)
        matched = match_route(scope["method"], scope["path"])
        scope["ark_route"] = matched[0].template if matched else "unmatched"
        token = request.cookies.get(SESSION_COOKIE)
        answer = await host.handle(ConsoleRequest(
            scope["method"], scope["path"], token, request.headers.get("idempotency-key"), await request.body()))
        response: Response
        if isinstance(answer, ConsoleStream):
            response = StreamingResponse(
                _frames(answer.events, config.keepalive_s), media_type="text/event-stream", headers={"X-Accel-Buffering": "no"})
        else:
            response = _json(answer)
            if matched is not None and matched[0].name == "console.me" and answer.status == 200 and token:
                response.set_cookie(
                    CSRF_COOKIE, csrf_token_for(key, token), secure=True, httponly=False, samesite="strict", path="/")
        await response(scope, receive, send)

    guarded: ASGIApp = GuardMiddleware(app, csrf_key=key, allowed_origins=config.allowed_origins)
    guarded = BodyLimitMiddleware(guarded, config.max_body_bytes)
    guarded = AccessLogMiddleware(guarded, metrics=metrics, logger=logger or logging.getLogger("arkacademy.console"))
    return SecurityHeadersMiddleware(guarded)


def _json(answer: ConsoleResponse) -> Response:
    if answer.status == 204:
        return Response(status_code=204)
    return JSONResponse(answer.body if answer.body is not None else {}, status_code=answer.status)
