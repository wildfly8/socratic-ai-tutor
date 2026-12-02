"""The teacher console's routes, errors and bodies, as data (specs/009-platform FR-PLT-18, PLT-D27; contracts/teacher-console.md): every route is
classified, the table is the one `011`'s contract names, errors are a closed list and a body is closed. Synthetic data only."""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any

import pytest

from arkacademy.platform.domain.console import (
    FACILITATION_CODES,
    MAX_BODY_BYTES,
    MAX_DEPTH,
    MAX_KEYS,
    MAX_TEXT,
    PLATFORM_CODES,
    ROUTES,
    BodyRefused,
    Outcome,
    Route,
    RouteKind,
    ScopeKind,
    error_body,
    is_idempotency_key,
    known_code,
    match_route,
    parse_body,
    route_names,
    sse_frame,
)

CONTRACT = Path(__file__).resolve().parents[3] / "specs/011-facilitation/contracts/teacher-console-api.md"


def refused(build: Any, message: str) -> None:
    with pytest.raises(ValueError, match=message):
        build()


# --- the table -------------------------------------------------------------------------------------------------------------------------


def test_every_route_is_classified_by_whose_scope_it_needs_and_is_under_api_except_the_health_check() -> None:
    assert len(ROUTES) == 16 and len({(r.method, r.template) for r in ROUTES}) == 16 and len(route_names()) == 16
    for route in ROUTES:
        assert isinstance(route.scope, ScopeKind) and isinstance(route.kind, RouteKind)
        assert route.template.startswith("/api/") or route.template == "/healthz"
        assert (route.scope is ScopeKind.CLASS) == ("{class_id}" in route.template)
        assert (route.kind is RouteKind.COMMAND) == (route.method == "POST")
    assert [r.template for r in ROUTES if r.scope is ScopeKind.PUBLIC] == ["/healthz"]
    assert sorted(r.template for r in ROUTES if r.scope is ScopeKind.OPERATOR) == ["/api/classes", "/api/me"]
    assert [r.template for r in ROUTES if r.kind is RouteKind.STREAM] == ["/api/classes/{class_id}/view"]
    assert all(re.fullmatch(r"console\.[a-z_]+", r.name) for r in ROUTES)


def test_the_table_is_the_one_the_facilitation_contract_names() -> None:
    if not CONTRACT.exists():
        pytest.skip("the specs are not in this copy of the tree (a mutation run's)")
    text = CONTRACT.read_text(encoding="utf-8")
    contract = {
        ("POST" if method == "POST" else "GET", "/api" + re.sub(r"\{(\w+)\}", lambda m: "{" + {"id": "class_id", "room": "room_id", "p": "participant_id"}[m.group(1)] + "}", path))
        for method, path in re.findall(r"`(POST|GET) (/classes[^`]*)`", text)
    }
    assert ("POST", "/api/classes") in contract and ("GET", "/api/classes/{class_id}/view") in contract
    mounted = {(r.method, r.template) for r in ROUTES if r.template.startswith("/api/classes")}
    assert contract <= mounted, (contract - mounted)  # every route the contract spells out is mounted (some rows list a second path after a dot)
    for route in ROUTES:
        if route.template.startswith("/api/classes"):
            last = route.template.rsplit("/", 1)[1]
            assert last in ("{class_id}", "classes") or f"/{last}" in text, route.template  # and every mounted route is named by it


def test_a_route_is_a_named_get_or_post_of_the_right_kind() -> None:
    refused(lambda: Route("POST", "/api/classes", "start", ScopeKind.OPERATOR, RouteKind.COMMAND), "^a route is named by a code name such as console.start$")
    refused(lambda: Route("GET", "/api/classes", "console.x", ScopeKind.OPERATOR, RouteKind.COMMAND), "^a command is a POST and a POST is a command$")
    refused(lambda: Route("POST", "/api/classes", "console.x", ScopeKind.OPERATOR, RouteKind.READ), "^a command is a POST and a POST is a command$")
    refused(lambda: Route("DELETE", "/api/classes", "console.x", ScopeKind.OPERATOR, RouteKind.READ), "^a read and a stream are GETs$")
    refused(lambda: Route("GET", "/api/x", "console.x", ScopeKind.CLASS, RouteKind.READ), "^a class route names its class$")
    refused(lambda: Route("GET", "/api/{class_id}/x", "console.x", ScopeKind.OPERATOR, RouteKind.READ), "^only a class route names a class$")
    assert Route("GET", "/api/{class_id}/x", "console.x", ScopeKind.CLASS, RouteKind.STREAM).kind is RouteKind.STREAM


def test_a_request_matches_a_route_whole_and_gives_its_parameters() -> None:
    route, params = match_route("POST", "/api/classes/class-1/rooms/room-2/invite")  # type: ignore[misc]
    assert route.name == "console.invite" and params == {"class_id": "class-1", "room_id": "room-2"}
    route, params = match_route("POST", "/api/classes/class-1/children/child-a1/remove")  # type: ignore[misc]
    assert route.name == "console.remove_child" and params == {"class_id": "class-1", "participant_id": "child-a1"}
    assert match_route("GET", "/api/classes/class-1/view")[0].name == "console.view"  # type: ignore[index]
    assert match_route("GET", "/healthz")[1] == {}  # type: ignore[index]
    for method, path in (
        ("GET", "/api/classes/class-1/start"), ("POST", "/api/classes/class-1/view"), ("POST", "/api/classes/class-1/start/"),
        ("POST", "/api/classes/class-1/start/extra"), ("POST", "/api/classes//start"), ("POST", "/api/classes/class 1/start"),
        ("POST", "/api/classes/class-1/rooms/room-2/rooms/x/invite"), ("DELETE", "/api/classes"), ("GET", "/api/classes"), ("POST", "/api/me"),
        ("POST", "/api/classes/" + "x" * 101 + "/start"), ("GET", "/api/classes/class-1/children/child-a1/remove"),
    ):
        assert match_route(method, path) is None, (method, path)
    assert match_route("POST", "/api/classes/" + "x" * 100 + "/start") is not None


# --- errors ----------------------------------------------------------------------------------------------------------------------------


def test_errors_are_a_code_from_the_closed_lists() -> None:
    assert {"not-invitable", "no-acknowledgement", "class-ended", "stale"} == FACILITATION_CODES
    assert {"unauthenticated", "forbidden_origin", "csrf", "payload_too_large", "unsupported_media_type", "invalid_request", "idempotency_key_required",
            "not_found", "method_not_allowed", "unavailable", "internal"} == PLATFORM_CODES
    assert error_body("not-invitable") == {"error": "not-invitable"} and error_body("csrf") == {"error": "csrf"}
    refused(lambda: error_body("a child said hello"), "^an error is a code from the closed lists$")
    assert known_code("stale") and known_code("internal") and not known_code("x") and not known_code(None) and not known_code(404)
    assert known_code("custom-code", frozenset({"custom-code"})) and not known_code("custom-code")
    assert {o.value for o in Outcome} == {"ok", "refused", "failed"}


def test_an_idempotency_key_is_an_id() -> None:
    assert is_idempotency_key("cmd-1") and is_idempotency_key("a" * 100) and is_idempotency_key("0b0e1c2a-1111-4222-8333-444455556666")
    for bad in ("", "a" * 101, "has space", None, 5, "dröp"):
        assert not is_idempotency_key(bad)


# --- the body --------------------------------------------------------------------------------------------------------------------------


def test_a_body_is_a_small_closed_json_object_and_an_empty_one_is_empty() -> None:
    assert parse_body(b"") == {} and parse_body(b"  \n") == {}
    assert parse_body(b'{"kind": "TeacherCue", "n": 3, "x": 1.5, "ok": true, "none": null, "list": [1, "a", [2], {"k": "v"}]}') == {
        "kind": "TeacherCue", "n": 3, "x": 1.5, "ok": True, "none": None, "list": [1, "a", [2], {"k": "v"}]}
    assert parse_body('{"nickname": "지우"}'.encode()) == {"nickname": "지우"}
    assert parse_body(b'{"a": {"b": {"c": 1}}}') == {"a": {"b": {"c": 1}}}
    assert (MAX_BODY_BYTES, MAX_KEYS, MAX_DEPTH, MAX_TEXT) == (8192, 32, 3, 200)


@pytest.mark.parametrize(
    ("raw", "message"),
    [
        (b"[1]", "a body is an object"), (b'"x"', "a body is an object"), (b"1", "a body is an object"), (b"null", "a body is an object"),
        (b"{nope", "a body is JSON"), (b"\xff\xfe", "a body is JSON"), (b'{"a": NaN}', "a body is JSON"), (b'{"a": Infinity}', "a body is JSON"),
        (b'{"a": -Infinity}', "a body is JSON"), (b'{"a": 1e999}', "a number is finite"),
        (b'{"a": {"b": {"c": {"d": 1}}}}', "a body is closed"), (b'{"a": [[[[1]]]]}', "a body is closed"),
        (("{\"a\": \"" + "x" * 201 + "\"}").encode(), "a text is short"),
        (("{" + ",".join(f'"k{n}": 1' for n in range(33)) + "}").encode(), "an object is small"),
        (("{\"a\": [" + ",".join("1" for _ in range(33)) + "]}").encode(), "a list is short"),
        (('{"' + "k" * 65 + '": 1}').encode(), "a key is a short text"),
        (b'{"a": ' + b"[" * 2000 + b"]" * 2000 + b"}", "a body is closed"),
        (b'{"a": "' + b"x" * MAX_BODY_BYTES + b'"}', "a body is small"),
    ],
)
def test_a_body_that_is_not_closed_is_refused_without_quoting_it(raw: bytes, message: str) -> None:
    with pytest.raises(BodyRefused) as raised:
        parse_body(raw)
    assert str(raised.value) == message and "x" * 20 not in str(raised.value)


def test_a_body_at_the_limits_is_accepted() -> None:
    assert len(parse_body(("{" + ",".join(f'"k{n}": 1' for n in range(32)) + "}").encode())) == 32
    assert parse_body(('{"a": "' + "x" * 200 + '"}').encode()) == {"a": "x" * 200}
    assert parse_body(('{"' + "k" * 64 + '": 1}').encode()) == {"k" * 64: 1}
    assert len(parse_body(("{\"a\": [" + ",".join("1" for _ in range(32)) + "]}").encode())["a"]) == 32  # type: ignore[arg-type]


def test_a_view_event_is_one_whole_line_of_compact_ascii_json() -> None:
    frame = sse_frame({"class": {"status": "Running"}, "nick": "지우\nline"})
    assert frame.startswith(b"data: ") and frame.endswith(b"\n\n") and frame.count(b"\n") == 2 and frame.isascii()
    assert json.loads(frame[len(b"data: "):]) == {"class": {"status": "Running"}, "nick": "지우\nline"}
    assert sse_frame({"a": 1}) == b'data: {"a":1}\n\n'
    with pytest.raises(ValueError, match="Out of range float"):
        sse_frame({"a": float("nan")})


def test_a_body_of_exactly_the_limit_is_read_and_one_byte_more_is_not() -> None:
    body = b'{"a": "x"}' + b" " * (MAX_BODY_BYTES - 10)
    assert len(body) == MAX_BODY_BYTES and parse_body(body) == {"a": "x"}
    with pytest.raises(BodyRefused) as raised:
        parse_body(body + b"x")
    assert str(raised.value) == "a body is small"
