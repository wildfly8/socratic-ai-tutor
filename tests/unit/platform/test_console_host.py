"""The teacher console's host: routing, authentication, the narrowing of an operator to a class, the commands' hand-over and the closed errors, with no
framework (specs/009-platform FR-PLT-18, PLT-D27, T064; contracts/teacher-console.md). A fake authenticator and a fake backend; synthetic ids only."""

from __future__ import annotations

import asyncio
from typing import Any

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

from arkacademy.platform.adapters.exporters import InMemoryExporter
from arkacademy.platform.adapters.fake_console import FakeConsoleBackend, FakeOperatorAuthenticator
from arkacademy.platform.application.console import (
    ConsoleCommand,
    ConsoleConfigError,
    ConsoleHost,
    ConsoleReply,
    ConsoleRequest,
    ConsoleResponse,
    ConsoleStream,
    require_authenticator,
)
from arkacademy.platform.application.telemetry import Telemetry
from arkacademy.platform.domain.console import ROUTES, RouteKind, ScopeKind
from arkacademy.platform.domain.production import Environment
from arkacademy.platform.domain.telemetry import LogRecord, MetricRecord, exported_form
from arkacademy.shared.clock import ManualClock
from arkacademy.shared.scope import ClassScope, OperatorScope


def run(coroutine: Any) -> Any:
    return asyncio.run(coroutine)


class Setup:
    def __init__(self, **backend: Any) -> None:
        self.auth = FakeOperatorAuthenticator()
        self.backend = FakeConsoleBackend(**backend)
        self.exporter = InMemoryExporter()
        self.host = ConsoleHost(self.auth, self.backend, telemetry=Telemetry(self.exporter, ManualClock(), strict=True))
        self.mine = self.auth.issue("op-1", ["class-1", "class-2"])
        self.theirs = self.auth.issue("op-2", ["class-9"])

    def call(self, method: str, path: str, token: str | None = None, key: str | None = None, body: bytes = b"") -> Any:
        return run(self.host.handle(ConsoleRequest(method, path, token, key, body)))

    def command(self, path: str, body: bytes = b"", key: str = "cmd-1", token: str | None = "") -> ConsoleResponse:
        return self.call("POST", path, self.mine if token == "" else token, key, body)  # type: ignore[no-any-return]


def metrics(s: Setup) -> list[tuple[str, dict[str, Any]]]:
    return [(r.name, exported_form(r)["attributes"]) for r in s.exporter.records if isinstance(r, MetricRecord)]  # type: ignore[misc]


# --- routing -------------------------------------------------------------------------------------------------------------------------


def test_the_health_check_is_public_and_an_unknown_path_or_method_is_refused_in_the_closed_form() -> None:
    s = Setup()
    assert s.call("GET", "/healthz") == ConsoleResponse(200, {"status": "ok"}, "console.health")
    assert s.call("GET", "/nope") == ConsoleResponse(404, {"error": "not_found"}, "console.unmatched")
    assert s.call("GET", "/api/classes/class-1/start", s.mine) == ConsoleResponse(405, {"error": "method_not_allowed"}, "console.unmatched")
    assert s.call("POST", "/api/me", s.mine) == ConsoleResponse(405, {"error": "method_not_allowed"}, "console.unmatched")
    assert s.call("DELETE", "/api/classes", s.mine).status == 405 and s.call("DELETE", "/api/zzz", s.mine).status == 404
    assert metrics(s) == [("console.requests", {"route": "console.health", "outcome": "ok"})]  # an unmatched path is no route to count


@pytest.mark.parametrize("route", [r for r in ROUTES if r.scope is not ScopeKind.PUBLIC], ids=lambda r: r.name)
def test_every_route_that_is_not_public_needs_a_session_that_names_an_operator(route: Any) -> None:
    s = Setup()
    path = route.template.format(class_id="class-1", room_id="room-1", participant_id="child-a1")
    s.auth.revoke(s.theirs)
    for token in (None, "", "no-such-session", s.theirs):
        answer = s.call(route.method, path, token, "cmd-1")
        assert answer == ConsoleResponse(401, {"error": "unauthenticated"}, route.name)
    assert s.backend.commands == [] and s.backend.views == []
    assert metrics(s) == [("console.requests", {"route": route.name, "outcome": "refused"})] * 4


# --- scope ---------------------------------------------------------------------------------------------------------------------------


def test_a_class_that_is_not_the_operators_is_refused_exactly_as_one_that_does_not_exist() -> None:
    s = Setup()
    others = s.call("POST", "/api/classes/class-9/start", s.mine, "cmd-1")  # class-9 is op-2's
    unknown = s.call("POST", "/api/classes/class-404/start", s.mine, "cmd-1")
    assert others == unknown == ConsoleResponse(404, {"error": "not_found"}, "console.start")
    assert s.call("GET", "/api/classes/class-9/view", s.mine) == ConsoleResponse(404, {"error": "not_found"}, "console.view")
    assert s.call("POST", "/api/classes/class-1/start", s.theirs, "cmd-1").status == 404  # and the other way round
    assert s.backend.commands == [] and s.backend.views == []


def test_a_command_reaches_the_backend_under_the_operators_class_scope_with_its_parameters_body_and_cause() -> None:
    s = Setup()
    answer = s.command("/api/classes/class-1/rooms/room-2/invite", b'{"participant": "child-a1"}', "cause-77")
    assert answer == ConsoleResponse(204, None, "console.invite")
    assert s.backend.commands == [ConsoleCommand(
        "console.invite", ClassScope("class-1", "op-1"), {"room_id": "room-2"}, {"participant": "child-a1"}, "cause-77")]  # type: ignore[arg-type]
    s.command("/api/classes/class-2/children/child-b1/remove", key="cause-78")
    assert s.backend.commands[-1] == ConsoleCommand(
        "console.remove_child", ClassScope("class-2", "op-1"), {"participant_id": "child-b1"}, {}, "cause-78")  # type: ignore[arg-type]
    assert isinstance(s.backend.commands[-1].scope, ClassScope)


def test_opening_a_class_is_made_under_the_operators_scope_for_there_is_no_class_yet() -> None:
    s = Setup()
    answer = s.command("/api/classes", b'{"plan_ref": "plan-7", "roster": ["child-a1"]}')
    assert answer == ConsoleResponse(200, {"class_id": "class-1"}, "console.open_class")
    command = s.backend.commands[0]
    assert command.scope == OperatorScope("op-1") and not isinstance(command.scope, ClassScope) and command.params == {}  # type: ignore[arg-type]
    assert command.body == {"plan_ref": "plan-7", "roster": ["child-a1"]}


def test_the_operator_reads_only_their_own_classes_and_nothing_else_about_themselves() -> None:
    s = Setup()
    assert s.call("GET", "/api/me", s.mine) == ConsoleResponse(200, {"operator_id": "op-1", "classes": ["class-1", "class-2"]}, "console.me")
    assert s.call("GET", "/api/me", s.theirs).body == {"operator_id": "op-2", "classes": ["class-9"]}


@given(
    st.lists(st.tuples(st.sampled_from(["op-1", "op-2", "op-3"]), st.sampled_from(["class-1", "class-2", "class-9", "class-x"]),
                       st.sampled_from([r for r in ROUTES if r.kind is RouteKind.COMMAND and r.scope is ScopeKind.CLASS])), min_size=1, max_size=12))
@settings(max_examples=60, deadline=None)
def test_no_operator_ever_commands_a_class_they_do_not_run(calls: list[tuple[str, str, Any]]) -> None:
    s = Setup()
    runs = {"op-1": {"class-1", "class-2"}, "op-2": {"class-9"}, "op-3": set()}
    tokens = {"op-1": s.mine, "op-2": s.theirs, "op-3": s.auth.issue("op-3", [])}
    for operator, class_id, route in calls:
        s.call("POST", route.template.format(class_id=class_id, room_id="room-1", participant_id="child-a1"), tokens[operator], f"cmd-{len(s.backend.commands)}")
    for command in s.backend.commands:
        assert isinstance(command.scope, ClassScope) and command.scope.class_id in runs[command.scope.operator_id]


# --- the command ---------------------------------------------------------------------------------------------------------------------


@pytest.mark.parametrize("key", [None, "", "has space", "a" * 101, "dröp"])
def test_a_command_without_a_usable_idempotency_key_is_refused_before_the_backend(key: str | None) -> None:
    s = Setup()
    assert s.call("POST", "/api/classes/class-1/pause", s.mine, key) == ConsoleResponse(400, {"error": "idempotency_key_required"}, "console.pause")
    assert s.backend.commands == []


@pytest.mark.parametrize("body", [b"[1]", b"{nope", b'{"a": {"b": {"c": {"d": 1}}}}', b"\xff", b'{"a": "' + b"x" * 300 + b'"}'])
def test_a_body_that_is_not_closed_is_refused_before_the_backend_and_never_quoted(body: bytes) -> None:
    s = Setup()
    assert s.command("/api/classes/class-1/cue", body) == ConsoleResponse(400, {"error": "invalid_request"}, "console.cue")
    assert s.backend.commands == []


def test_a_command_with_a_known_key_returns_the_first_reply_and_applies_nothing_twice() -> None:
    s = Setup(replies={"console.invite": ConsoleReply(409, code="not-invitable")})
    first = s.command("/api/classes/class-1/rooms/room-1/invite", key="cause-1")
    again = s.command("/api/classes/class-1/rooms/room-1/invite", key="cause-1")
    assert first == again == ConsoleResponse(409, {"error": "not-invitable"}, "console.invite") and len(s.backend.commands) == 1
    s.command("/api/classes/class-1/rooms/room-1/invite", key="cause-2")
    assert len(s.backend.commands) == 2


@pytest.mark.parametrize("code", ["not-invitable", "no-acknowledgement", "class-ended", "stale"])
def test_a_refusal_by_decide_is_a_409_with_a_code_from_the_closed_list(code: str) -> None:
    s = Setup(replies={"console.end": ConsoleReply(409, code=code)})
    assert s.command("/api/classes/class-1/end") == ConsoleResponse(409, {"error": code}, "console.end")


def test_a_reply_with_a_code_outside_the_closed_lists_is_the_backends_mistake_and_is_never_forwarded() -> None:
    s = Setup(replies={"console.end": ConsoleReply(409, code="Ji-woo has not answered")})
    assert s.command("/api/classes/class-1/end") == ConsoleResponse(500, {"error": "internal"}, "console.end")
    custom = ConsoleHost(s.auth, FakeConsoleBackend(replies={"console.end": ConsoleReply(409, code="my-code")}), backend_codes=frozenset({"my-code"}))
    assert run(custom.handle(ConsoleRequest("POST", "/api/classes/class-1/end", s.mine, "cmd-1"))).body == {"error": "my-code"}


def test_a_backend_that_raises_is_an_internal_error_with_no_stack_trace_and_no_message_anywhere() -> None:
    s = Setup()
    s.backend.raises = RuntimeError("the roster says Ji-woo struggles with 'brave'")
    answer = s.command("/api/classes/class-1/start")
    assert answer == ConsoleResponse(500, {"error": "internal"}, "console.start")
    assert "Ji-woo" not in s.exporter.text() and "brave" not in s.exporter.text()
    logs = [r for r in s.exporter.records if isinstance(r, LogRecord)]
    assert [(r.event, r.error.type_name if r.error else None) for r in logs] == [("unhandled.error", "RuntimeError")]
    assert metrics(s) == [("console.requests", {"route": "console.start", "outcome": "failed"})]


def test_the_host_runs_without_telemetry() -> None:
    s = Setup()
    quiet = ConsoleHost(s.auth, s.backend)
    assert run(quiet.handle(ConsoleRequest("POST", "/api/classes/class-1/start", s.mine, "cmd-1"))).status == 204
    s.backend.raises = ValueError("x")
    assert run(quiet.handle(ConsoleRequest("POST", "/api/classes/class-1/end", s.mine, "cmd-2"))).status == 500
    assert run(quiet.handle(ConsoleRequest("GET", "/api/classes/class-1/view", s.mine))).route == "console.view"


def test_every_success_and_refusal_is_counted_by_route_name_and_outcome() -> None:
    s = Setup(replies={"console.end": ConsoleReply(409, code="class-ended")})
    s.command("/api/classes/class-1/start", key="cause-1")
    s.command("/api/classes/class-1/end", key="cause-2")
    s.call("POST", "/api/classes/class-1/start", None, "cmd-1")
    assert metrics(s) == [
        ("console.requests", {"route": "console.start", "outcome": "ok"}),
        ("console.requests", {"route": "console.end", "outcome": "refused"}),
        ("console.requests", {"route": "console.start", "outcome": "refused"}),
    ]


# --- the stream ----------------------------------------------------------------------------------------------------------------------


def test_the_view_stream_is_the_backends_under_the_class_scope() -> None:
    events = [{"class": {"status": "Running"}}, {"alerts": []}]
    s = Setup(view=events)
    answer = s.call("GET", "/api/classes/class-2/view", s.mine)
    assert isinstance(answer, ConsoleStream) and answer.route == "console.view" and answer.status == 200

    async def collect() -> list[Any]:
        return [event async for event in answer.events]

    assert run(collect()) == events and s.backend.views == [ClassScope("class-2", "op-1")]  # type: ignore[arg-type]
    assert metrics(s) == [("console.requests", {"route": "console.view", "outcome": "ok"})]


# --- the replies and the profile -----------------------------------------------------------------------------------------------------


def test_a_reply_has_a_status_of_the_console_api_a_code_exactly_when_it_refuses_and_no_body_without_content() -> None:
    assert ConsoleReply(204).status == 204 and ConsoleReply(200, {"a": 1}).body == {"a": 1} and ConsoleReply(409, code="stale").code == "stale"
    for status in (200, 201, 204):
        ConsoleReply(status)
    for status in (400, 404, 409):
        ConsoleReply(status, code="stale")
    for bad_status in (100, 202, 301, 403, 500, 0):
        with pytest.raises(ValueError, match="^a reply has a status of the console API$"):
            ConsoleReply(bad_status, code="stale")
    with pytest.raises(ValueError, match="^a refusal carries a code and a success does not$"):
        ConsoleReply(409)
    with pytest.raises(ValueError, match="^a refusal carries a code and a success does not$"):
        ConsoleReply(200, code="stale")
    with pytest.raises(ValueError, match="^a reply with no content has no body$"):
        ConsoleReply(204, {"a": 1})


@pytest.mark.parametrize("environment", [Environment.STAGING, Environment.PILOT])
def test_a_production_profile_refuses_the_development_authenticator(environment: Environment) -> None:
    class Real(FakeOperatorAuthenticator):
        is_fake = False

    with pytest.raises(ConsoleConfigError, match="^a production profile refuses the development operator authenticator$"):
        require_authenticator(environment, FakeOperatorAuthenticator())
    require_authenticator(environment, Real())


@pytest.mark.parametrize("environment", [Environment.DEVELOPMENT, Environment.TEST])
def test_a_development_or_test_profile_is_served_with_the_fake(environment: Environment) -> None:
    require_authenticator(environment, FakeOperatorAuthenticator())


def test_a_session_that_is_revoked_stops_working_at_once() -> None:
    s = Setup()
    assert s.call("GET", "/api/me", s.mine).status == 200
    s.auth.revoke(s.mine)
    assert s.call("GET", "/api/me", s.mine).status == 401
    assert run(s.auth.classes_of(OperatorScope("nobody"))) == frozenset()  # type: ignore[arg-type]
