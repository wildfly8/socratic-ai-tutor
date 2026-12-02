"""The teacher console's HTTP layer: the guards of the parent portal on every route, the session and CSRF cookies, the closed errors, the server-sent
stream and the access log (specs/009-platform FR-PLT-18, PLT-D27, T064; `004` FAM-D21). Starlette's test client against the ASGI application; a fake
authenticator and backend; synthetic ids only."""

from __future__ import annotations

import asyncio
import json
import logging
from typing import Any

import pytest
from hypothesis import HealthCheck, given, settings
from hypothesis import strategies as st
from starlette.testclient import TestClient

from arkacademy.platform.adapters.fake_console import FakeConsoleBackend, FakeOperatorAuthenticator
from arkacademy.platform.adapters.http_console import ConsoleConfig, _frames, configuration_problems, create_console_app, profile_of
from arkacademy.platform.adapters.http_console_security import (
    CONTENT_SECURITY_POLICY,
    CSRF_COOKIE,
    SECURITY_HEADERS,
    SESSION_COOKIE,
    BodyLimitMiddleware,
    ConsoleMetrics,
    GuardMiddleware,
    csrf_token_for,
    csrf_valid,
)
from arkacademy.platform.application.console import ConsoleHost, ConsoleReply
from arkacademy.platform.domain.console import PLATFORM_CODES, ROUTES, RouteKind, ScopeKind
from arkacademy.platform.domain.production import Environment
from arkacademy.shared.scope import ClassScope

KEY = b"k" * 32
ORIGIN = "https://testserver"


class Rig:
    def __init__(self, **backend: Any) -> None:
        self.auth = FakeOperatorAuthenticator()
        self.backend = FakeConsoleBackend(**backend)
        self.metrics = ConsoleMetrics()
        self.logger = logging.getLogger("test.console")
        self.app = create_console_app(
            ConsoleHost(self.auth, self.backend), ConsoleConfig(Environment.TEST, frozenset({ORIGIN}), KEY), metrics=self.metrics, logger=self.logger)
        self.client = TestClient(self.app, base_url=ORIGIN)
        self.token = self.auth.issue("op-1", ["class-1", "class-2"])
        self.other = self.auth.issue("op-2", ["class-9"])

    def headers(self, token: str | None = None, *, csrf: str | None = "", origin: str | None = ORIGIN, key: str | None = "cause-1", **more: str) -> dict[str, str]:
        token = self.token if token is None else token
        csrf = csrf_token_for(KEY, token) if csrf == "" else csrf
        headers = {"content-type": "application/json", "cookie": f"{SESSION_COOKIE}={token}" + (f"; {CSRF_COOKIE}={csrf}" if csrf else "")}
        if csrf:
            headers["x-csrf-token"] = csrf
        if origin:
            headers["origin"] = origin
        if key:
            headers["idempotency-key"] = key
        return {**headers, **more}

    def post(self, path: str = "/api/classes/class-1/pause", body: bytes | str = b"", **options: Any) -> Any:
        return self.client.post(path, content=body, headers=self.headers(**options))


# --- every response ------------------------------------------------------------------------------------------------------------------


@pytest.mark.parametrize(
    "request_of",
    [lambda r: r.client.get("/healthz"), lambda r: r.client.get("/nope"), lambda r: r.client.get("/api/me"), lambda r: r.post(),
     lambda r: r.post(csrf="wrong"), lambda r: r.client.get("/api/me", headers=r.headers()),
     lambda r: r.client.post("/api/classes/class-1/pause", content=b"x" * 9000, headers=r.headers())],
    ids=["health", "unknown", "unauthenticated", "ok", "csrf", "me", "too-large"],
)
def test_every_response_carries_the_security_headers_and_is_not_cached(request_of: Any) -> None:
    response = request_of(Rig())
    for name, value in SECURITY_HEADERS:
        assert response.headers[name] == value
    assert response.headers["cache-control"] == "no-store" and "script-src 'self'" in CONTENT_SECURITY_POLICY and "'unsafe-inline'" not in CONTENT_SECURITY_POLICY
    assert response.headers["permissions-policy"] == "microphone=(), camera=(), geolocation=()"


def test_the_health_check_is_shared_and_public() -> None:
    response = Rig().client.get("/healthz")
    assert response.status_code == 200 and response.json() == {"status": "ok"}


# --- the session and the CSRF cookie ---------------------------------------------------------------------------------------------------


def test_the_session_is_a_host_prefixed_cookie_and_me_issues_the_csrf_cookie_bound_to_it() -> None:
    rig = Rig()
    response = rig.client.get("/api/me", headers={"cookie": f"{SESSION_COOKIE}={rig.token}"})
    assert response.status_code == 200 and response.json() == {"operator_id": "op-1", "classes": ["class-1", "class-2"]}
    cookie = response.headers["set-cookie"]
    assert cookie.startswith(f"{CSRF_COOKIE}={csrf_token_for(KEY, rig.token)}") and "Secure" in cookie and "SameSite=strict" in cookie and "Path=/" in cookie
    assert "HttpOnly" not in cookie  # the screen reads it to send it back in a header
    assert SESSION_COOKIE.startswith("__Host-") and CSRF_COOKIE.startswith("__Host-")
    assert "set-cookie" not in Rig().client.get("/api/me").headers  # no session, no token issued


def test_a_csrf_token_follows_its_session_and_only_that_session() -> None:
    assert csrf_token_for(KEY, "s-1") == csrf_token_for(KEY, "s-1") != csrf_token_for(KEY, "s-2") != csrf_token_for(b"j" * 32, "s-2")
    token = csrf_token_for(KEY, "s-1")
    assert csrf_valid(KEY, "s-1", token, token)
    assert not csrf_valid(KEY, "s-2", token, token) and not csrf_valid(KEY, "s-1", token, token + "x") and not csrf_valid(KEY, "s-1", token + "x", token)
    for session, cookie, header in ((None, token, token), ("", token, token), ("s-1", None, token), ("s-1", token, None), ("s-1", "", ""), ("s-1", "dröp", "dröp")):
        assert not csrf_valid(KEY, session, cookie, header)


# --- the guards on every state-changing route ----------------------------------------------------------------------------------------------


@pytest.mark.parametrize("route", [r for r in ROUTES if r.kind is RouteKind.COMMAND], ids=lambda r: r.name)
def test_every_command_needs_the_csrf_token_twice_a_listed_origin_and_json(route: Any) -> None:
    rig = Rig()
    path = route.template.format(class_id="class-1", room_id="room-1", participant_id="child-a1")
    good = rig.client.post(path, content=b"{}", headers=rig.headers())
    assert good.status_code in (200, 204)
    base = rig.headers()
    for name, headers, status, code in (
        ("no csrf at all", rig.headers(csrf=None), 403, "csrf"),
        ("csrf header only", {k: v for k, v in base.items() if k != "cookie"} | {"cookie": f"{SESSION_COOKIE}={rig.token}"}, 403, "csrf"),
        ("csrf cookie only", {k: v for k, v in base.items() if k != "x-csrf-token"}, 403, "csrf"),
        ("csrf of another session", rig.headers(csrf=csrf_token_for(KEY, rig.other)), 403, "csrf"),
        ("csrf planted: equal but unbound", rig.headers(csrf="planted"), 403, "csrf"),
        ("foreign origin", rig.headers(origin="https://evil.example"), 403, "forbidden_origin"),
        ("no origin", rig.headers(origin=None), 403, "forbidden_origin"),
        ("null origin", rig.headers(origin="null"), 403, "forbidden_origin"),
        ("cross-site fetch", rig.headers(**{"sec-fetch-site": "cross-site"}), 403, "forbidden_origin"),
        ("same-site fetch", rig.headers(**{"sec-fetch-site": "same-site"}), 403, "forbidden_origin"),
        ("not json", rig.headers(**{"content-type": "text/plain"}), 415, "unsupported_media_type"),
        ("a form", rig.headers(**{"content-type": "application/x-www-form-urlencoded"}), 415, "unsupported_media_type"),
    ):
        response = rig.client.post(path, content=b"{}", headers=headers)
        assert (response.status_code, response.json()) == (status, {"error": code}), name
    assert len(rig.backend.commands) == 1  # only the good one reached it


def test_a_json_content_type_with_a_charset_is_json_and_a_bodyless_command_needs_no_content_type() -> None:
    rig = Rig()
    assert rig.post(body=b"{}", **{"content-type": "application/json; charset=utf-8"}).status_code == 204
    headers = rig.headers(key="cause-2")
    del headers["content-type"]
    assert rig.client.post("/api/classes/class-1/pause", headers=headers).status_code == 204


def test_a_safe_request_needs_no_csrf_token() -> None:
    rig = Rig(view=[{"a": 1}])
    assert rig.client.get("/api/me", headers={"cookie": f"{SESSION_COOKIE}={rig.token}"}).status_code == 200
    assert rig.client.get("/api/classes/class-1/view", headers={"cookie": f"{SESSION_COOKIE}={rig.token}"}).status_code == 200


def test_the_idempotency_key_is_a_header_and_a_command_without_one_is_refused() -> None:
    rig = Rig()
    assert rig.post(key=None).json() == {"error": "idempotency_key_required"}
    assert rig.post(key="has space").status_code == 400 and rig.backend.commands == []
    assert rig.post(key="cause-5").status_code == 204 and rig.backend.commands[0].idempotency_key == "cause-5"


def test_a_session_for_a_class_that_is_not_theirs_is_not_found_and_a_missing_session_is_unauthenticated() -> None:
    rig = Rig()
    assert rig.post("/api/classes/class-9/pause").json() == {"error": "not_found"} and rig.post("/api/classes/class-404/pause").status_code == 404
    forged = rig.client.post("/api/classes/class-1/pause", content=b"", headers=rig.headers(token="forged-token"))
    assert (forged.status_code, forged.json()) == (401, {"error": "unauthenticated"})
    assert rig.backend.commands == []


# --- bodies --------------------------------------------------------------------------------------------------------------------------


def test_a_body_is_refused_before_a_route_reads_it_when_it_is_larger_than_eight_kib() -> None:
    rig = Rig()
    big = rig.client.post("/api/classes/class-1/cue", content=b'{"a": "' + b"x" * 9000 + b'"}', headers=rig.headers())
    assert (big.status_code, big.json()) == (413, {"error": "payload_too_large"})
    edge = rig.client.post("/api/classes/class-1/cue", content=b'{"a": "x"}' + b" " * (8192 - 10), headers=rig.headers())
    assert edge.status_code == 204  # exactly 8 KiB is accepted
    chunks = (b'{"a": "' + b"x" * 100 + b'"' + b" " * 4000 for _ in range(3))
    assert rig.client.post("/api/classes/class-1/cue", content=chunks, headers=rig.headers(key="cause-9")).status_code == 413  # no declared length
    assert len(rig.backend.commands) == 1


def test_a_malformed_content_length_and_a_body_that_is_not_closed_are_refused_in_the_closed_form() -> None:
    rig = Rig()
    assert rig.client.post("/api/classes/class-1/cue", content=b"{}", headers=rig.headers() | {"content-length": "abc"}).status_code in (400, 422)
    refused = rig.post("/api/classes/class-1/cue", b"[1, 2]")
    assert (refused.status_code, refused.json()) == (400, {"error": "invalid_request"})
    assert rig.post("/api/classes/class-1/cue", b'{"kind": "TeacherCue", "n": 2}', key="cause-3").status_code == 204
    assert rig.backend.commands[-1].body == {"kind": "TeacherCue", "n": 2}


# --- errors --------------------------------------------------------------------------------------------------------------------------


def test_a_refusal_by_decide_and_a_failure_are_closed_codes_and_never_a_stack_trace() -> None:
    rig = Rig(replies={"console.invite": ConsoleReply(409, code="not-invitable")})
    refused = rig.post("/api/classes/class-1/rooms/room-1/invite")
    assert (refused.status_code, refused.json()) == (409, {"error": "not-invitable"})
    rig.backend.raises = RuntimeError("Traceback: the child Ji-woo")
    failed = rig.post("/api/classes/class-1/end", key="cause-2")
    assert (failed.status_code, failed.json()) == (500, {"error": "internal"}) and "Ji-woo" not in failed.text and "Traceback" not in failed.text
    unknown = Rig().client.get("/api/elsewhere/Ji-woo")
    assert (unknown.status_code, unknown.json()) == (404, {"error": "not_found"}) and "Ji-woo" not in unknown.text
    wrong_rig = Rig()
    wrong = wrong_rig.client.put("/api/me", headers=wrong_rig.headers())
    assert (wrong.status_code, wrong.json()) == (405, {"error": "method_not_allowed"})


@given(st.text(alphabet="abcXYZ/-_.:%0123456789 ", max_size=40), st.sampled_from(["GET", "POST", "PUT", "DELETE", "PATCH", "OPTIONS"]))
@settings(max_examples=60, deadline=None, suppress_health_check=[HealthCheck.function_scoped_fixture])
def test_no_request_reaches_the_backend_without_a_session_and_every_error_is_a_closed_code(path: str, method: str) -> None:
    rig = Rig()
    response = rig.client.request(method, "/api/" + path.lstrip("/"), headers={"origin": ORIGIN})
    assert response.status_code < 500 and rig.backend.commands == [] and rig.backend.views == []
    if response.status_code >= 400 and response.headers.get("content-type", "").startswith("application/json"):
        assert set(response.json()) == {"error"} and response.json()["error"] in PLATFORM_CODES


# --- the stream ----------------------------------------------------------------------------------------------------------------------


def test_the_view_is_a_server_sent_event_stream_of_the_backends_events_and_the_backend_is_closed_after() -> None:
    events = [{"class": {"status": "Running", "remaining_s": 1480}}, {"rooms": [{"id": "main", "members": [{"nickname": "Ji-woo", "present": True}]}]}]
    rig = Rig(view=events)
    with rig.client.stream("GET", "/api/classes/class-1/view", headers={"cookie": f"{SESSION_COOKIE}={rig.token}"}) as response:
        assert response.status_code == 200 and response.headers["content-type"].startswith("text/event-stream")
        assert response.headers["cache-control"] == "no-store" and response.headers["x-accel-buffering"] == "no"
        assert response.headers["content-security-policy"] == CONTENT_SECURITY_POLICY
        body = b"".join(response.iter_bytes())
    lines = [line for line in body.decode().split("\n\n") if line]
    assert [json.loads(line.removeprefix("data: ")) for line in lines] == events and body.count(b"\n\n") == 2
    assert rig.backend.views[0].class_id == "class-1" and rig.backend.view_closed == 1


def test_a_stream_of_a_class_that_is_not_the_operators_is_not_found_and_unauthenticated_is_refused() -> None:
    rig = Rig(view=[{"a": 1}])
    assert rig.client.get("/api/classes/class-9/view", headers={"cookie": f"{SESSION_COOKIE}={rig.token}"}).json() == {"error": "not_found"}
    assert rig.client.get("/api/classes/class-1/view").json() == {"error": "unauthenticated"} and rig.backend.views == []


def test_a_quiet_stream_says_it_is_alive_and_closes_the_backend_however_it_ends() -> None:
    async def scenario() -> tuple[list[bytes], int]:
        rig = Rig(view=[{"first": 1}], hold_view=True)
        frames = _frames(rig.backend.view(ClassScope("class-1", "op-1")), 0.05)  # type: ignore[arg-type]
        got = [await anext(frames), await anext(frames), await anext(frames)]
        await frames.aclose()
        await asyncio.sleep(0)
        return got, rig.backend.view_closed

    got, closed = asyncio.run(scenario())
    assert got == [b'data: {"first":1}\n\n', b": keepalive\n\n", b": keepalive\n\n"] and closed == 1


# --- the access log ------------------------------------------------------------------------------------------------------------------


def test_one_counts_only_line_per_request_never_the_path_the_query_a_header_or_a_body(caplog: pytest.LogCaptureFixture) -> None:
    rig = Rig()
    with caplog.at_level(logging.INFO, logger="test.console"):
        rig.client.post("/api/classes/class-1/rooms/room-1/invite?nick=Ji-woo", content=b'{"participant": "Ji-woo"}', headers=rig.headers())
        rig.client.get("/api/me?x=1", headers={"cookie": f"{SESSION_COOKIE}={rig.token}"})
        rig.client.get("/secret/Ji-woo")
    lines = [r.getMessage() for r in caplog.records if r.name == "test.console"]
    assert len(lines) == 3
    assert lines[0].startswith("console.request method=POST route=/api/classes/{class_id}/rooms/{room_id}/invite status=204 ms=")
    assert lines[1].startswith("console.request method=GET route=/api/me status=200 ms=")
    assert lines[2].startswith("console.request method=GET route=unmatched status=404 ms=")
    everything = "\n".join(lines)
    assert not any(secret in everything for secret in ("Ji-woo", "class-1", "room-1", rig.token, "nick", "participant"))
    assert rig.metrics.count("POST", "/api/classes/{class_id}/rooms/{room_id}/invite", 204) == 1 and rig.metrics.count(status=404) == 1
    assert rig.metrics.count("GET") == 2 and rig.metrics.count(route="/api/me") == 1 and sum(rig.metrics.snapshot().values()) == 3


# --- what is mounted -----------------------------------------------------------------------------------------------------------------


@pytest.mark.parametrize("route", ROUTES, ids=lambda r: r.name)
def test_every_route_of_the_table_is_mounted_and_nothing_else_is(route: Any) -> None:
    rig = Rig(view=[{"a": 1}])
    path = route.template.format(class_id="class-1", room_id="room-1", participant_id="child-a1")
    response = rig.client.request(route.method, path, content=b"{}" if route.method == "POST" else None, headers=rig.headers())
    assert response.status_code in (200, 204), (route.name, response.status_code)
    other = "GET" if route.method == "POST" else "POST"
    assert rig.client.request(other, path, headers=rig.headers()).status_code in (404, 405, 403)  # no route answers for the other method


def test_a_route_that_is_not_in_the_table_is_not_found_whoever_asks() -> None:
    rig = Rig()
    for path in ("/api/classes/class-1", "/api/classes/class-1/rooms", "/api/children/child-a1", "/api/households/x", "/api/guardians", "/api/session", "/", "/api"):
        for method in ("GET", "POST"):
            assert rig.client.request(method, path, headers=rig.headers()).status_code in (404, 405), (method, path)
    assert rig.backend.commands == []


def test_the_table_classifies_every_route_and_the_console_reaches_no_household_or_child_route() -> None:
    assert {r.scope for r in ROUTES} == {ScopeKind.PUBLIC, ScopeKind.OPERATOR, ScopeKind.CLASS}
    assert not [r.template for r in ROUTES if any(word in r.template for word in ("child_id", "household", "guardian", "consent", "ledger", "progress", "report"))]


# --- the configuration ---------------------------------------------------------------------------------------------------------------


def test_a_production_profile_refuses_the_development_authenticator_and_origins_that_are_not_named_and_secure() -> None:
    secure = ConsoleConfig(Environment.PILOT, frozenset({"https://console.example.test"}), KEY)
    assert configuration_problems(secure, False) == ()
    assert configuration_problems(secure, True) == ("development-authenticator",)
    assert configuration_problems(ConsoleConfig(Environment.STAGING, frozenset(), KEY), False) == ("origins-not-secure",)
    assert configuration_problems(ConsoleConfig(Environment.PILOT, frozenset({"http://console.example.test"}), KEY), True) == (
        "development-authenticator", "origins-not-secure")
    assert configuration_problems(ConsoleConfig(Environment.PILOT), True) == ("development-authenticator", "origins-not-secure")  # the default is production
    for environment in (Environment.DEVELOPMENT, Environment.TEST):
        assert configuration_problems(ConsoleConfig(environment), True) == ()
    assert ConsoleConfig().environment is Environment.PILOT and ConsoleConfig().keepalive_s == 15.0 and ConsoleConfig().max_body_bytes == 8192
    assert profile_of({}) is Environment.PILOT and profile_of({"ARKACADEMY_ENV": "test"}) is Environment.TEST and profile_of({"ARKACADEMY_ENV": "x"}) is Environment.PILOT


def test_a_production_console_needs_its_csrf_key_and_a_development_one_makes_its_own() -> None:
    auth, backend = FakeOperatorAuthenticator(), FakeConsoleBackend()
    host = ConsoleHost(auth, backend)
    with pytest.raises(ValueError, match="^a production console has a CSRF key of at least 16 bytes$"):
        create_console_app(host, ConsoleConfig(Environment.PILOT))
    with pytest.raises(ValueError, match="^a production console has a CSRF key of at least 16 bytes$"):
        create_console_app(host, ConsoleConfig(Environment.TEST, csrf_key=b"short"))
    assert TestClient(create_console_app(host, ConsoleConfig(Environment.DEVELOPMENT))).get("/healthz").status_code == 200
    with pytest.raises(ValueError, match="^a CSRF key is at least 16 bytes$"):
        GuardMiddleware(lambda *a: None, csrf_key=b"short")  # type: ignore[arg-type, return-value]
    with pytest.raises(ValueError, match="^a body limit is a positive number of bytes$"):
        BodyLimitMiddleware(lambda *a: None, 0)  # type: ignore[arg-type, return-value]
