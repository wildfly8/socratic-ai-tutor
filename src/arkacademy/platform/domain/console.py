"""The teacher console's routes, their classification and their errors (specs/009-platform FR-PLT-18, PLT-D27;
contracts/teacher-console.md).

The commands and what they mean belong to `011-facilitation` (`contracts/teacher-console-api.md`); this context hosts them. What it owns
is the table
of routes the console API has, **every route classified** by whose scope it needs (`ScopeKind`): `OPERATOR` for what an operator may do
before a class is
chosen (open a class, `/api/me`), `CLASS` for everything under a class (the path names the class, and the operator must own it), `PUBLIC`
for the health
check. A route that is not in this table is not mounted, and the route-classification test of the hosting fails on a mounted route that
is not in it.

Errors are `{"error": code}` from a closed set: the platform's own (`PLATFORM_CODES`) and `011`'s (`FACILITATION_CODES`). A code never
holds what a person
typed, and a reply from the backend with any other code is turned into `internal`.

A body is closed: a JSON object of at most `MAX_KEYS` keys whose values are short strings, numbers, booleans, null or lists of them,
nested at most
`MAX_DEPTH` deep; the byte limit (8 KiB) is the transport's.

Pure: the standard library and `shared`.
"""

from __future__ import annotations

import json
import math
import re
from collections.abc import Mapping
from dataclasses import dataclass
from enum import Enum
from typing import Final

from arkacademy.shared.ids import is_valid_id

__all__ = [
    "FACILITATION_CODES", "MAX_BODY_BYTES", "MAX_DEPTH", "MAX_KEYS", "MAX_TEXT", "PLATFORM_CODES", "ROUTES", "BodyRefused", "Outcome",
    "Route",
    "RouteKind", "ScopeKind", "error_body", "is_idempotency_key", "known_code", "match_route", "parse_body", "route_names", "sse_frame",
]

MAX_BODY_BYTES: Final = 8 * 1024
MAX_KEYS: Final = 32
MAX_DEPTH: Final = 3
MAX_TEXT: Final = 200


class ScopeKind(Enum):
    OPERATOR = "operator"
    CLASS = "class"
    PUBLIC = "public"


class Outcome(Enum):
    """How a request ended, for telemetry: answered, refused before the backend (authentication, scope, shape) or failed."""

    OK = "ok"
    REFUSED = "refused"
    FAILED = "failed"


class RouteKind(Enum):
    COMMAND = "command"  # a state-changing request: CSRF token twice and an Idempotency-Key
    READ = "read"  # a safe read
    STREAM = "stream"  # a server-sent-events stream


@dataclass(frozen=True)
class Route:
    method: str
    template: str  # `/api/classes/{class_id}/start`
    name: str  # a code name: `console.start`; the command `011` handles, and what telemetry says
    scope: ScopeKind
    kind: RouteKind

    def __post_init__(self) -> None:
        if not re.fullmatch(r"[a-z][a-z0-9]*(?:[._-][a-z0-9]+)+", self.name):
            raise ValueError("a route is named by a code name such as console.start")
        if (self.kind is RouteKind.COMMAND) != (self.method == "POST"):
            raise ValueError("a command is a POST and a POST is a command")
        if self.kind is not RouteKind.COMMAND and self.method != "GET":
            raise ValueError("a read and a stream are GETs")
        if self.scope is ScopeKind.CLASS and "{class_id}" not in self.template:
            raise ValueError("a class route names its class")
        if self.scope is not ScopeKind.CLASS and "{class_id}" in self.template:
            raise ValueError("only a class route names a class")

    @property
    def pattern(self) -> re.Pattern[str]:
        return re.compile("^" + re.sub(r"\{(\w+)\}", r"(?P<\1>[A-Za-z0-9_.:-]{1,100})", self.template) + "$")


def _command(template: str, name: str, scope: ScopeKind = ScopeKind.CLASS) -> Route:
    return Route("POST", template, f"console.{name}", scope, RouteKind.COMMAND)


ROUTES: Final[tuple[Route, ...]] = (
    Route("GET", "/healthz", "console.health", ScopeKind.PUBLIC, RouteKind.READ),
    Route("GET", "/api/me", "console.me", ScopeKind.OPERATOR, RouteKind.READ),
    _command("/api/classes", "open_class", ScopeKind.OPERATOR),
    _command("/api/classes/{class_id}/start", "start"),
    _command("/api/classes/{class_id}/pause", "pause"),
    _command("/api/classes/{class_id}/resume", "resume"),
    _command("/api/classes/{class_id}/skip", "skip"),
    _command("/api/classes/{class_id}/cue", "cue"),
    _command("/api/classes/{class_id}/end", "end"),
    _command("/api/classes/{class_id}/breakouts", "open_breakout"),
    _command("/api/classes/{class_id}/rooms/{room_id}/takeover", "takeover"),
    _command("/api/classes/{class_id}/rooms/{room_id}/release", "release"),
    _command("/api/classes/{class_id}/rooms/{room_id}/invite", "invite"),
    _command("/api/classes/{class_id}/rooms/{room_id}/ack", "ack"),
    _command("/api/classes/{class_id}/children/{participant_id}/remove", "remove_child"),
    Route("GET", "/api/classes/{class_id}/view", "console.view", ScopeKind.CLASS, RouteKind.STREAM),
)
"""Every route of the console API (`011`'s teacher-console-api.md) and the health check. Each state-changing route is a POST under
`/api/`."""

_PATTERNS: Final = tuple((route, route.pattern) for route in ROUTES)


def route_names() -> frozenset[str]:
    return frozenset(route.name for route in ROUTES)


def match_route(method: str, path: str) -> tuple[Route, Mapping[str, str]] | None:
    """The route a request is for and its path parameters, or None. The path is matched whole: a trailing slash or an extra segment is no
    route."""
    for route, pattern in _PATTERNS:
        if route.method != method:
            continue
        found = pattern.match(path)
        if found is not None:
            return route, found.groupdict()
    return None


# --- errors --------------------------------------------------------------------------------------------------------------------


PLATFORM_CODES: Final = frozenset({
    "unauthenticated", "forbidden_origin", "csrf", "payload_too_large", "unsupported_media_type", "invalid_request",
    "idempotency_key_required",
    "not_found", "method_not_allowed", "unavailable", "internal",
})
FACILITATION_CODES: Final = frozenset({"not-invitable", "no-acknowledgement", "class-ended", "stale"})
"""`011`'s closed list of the codes of a command that `decide` refused (teacher-console-api.md)."""


def known_code(code: object, backend_codes: frozenset[str] = FACILITATION_CODES) -> bool:
    return isinstance(code, str) and (code in PLATFORM_CODES or code in backend_codes)


def error_body(code: str) -> dict[str, str]:
    """`{"error": code}`: a code from the closed lists and nothing a person typed."""
    if not known_code(code):
        raise ValueError("an error is a code from the closed lists")
    return {"error": code}


def is_idempotency_key(value: object) -> bool:
    """The command's cause (`011` FAC-D15): the same shape as every id."""
    return isinstance(value, str) and is_valid_id(value)


# --- the body ------------------------------------------------------------------------------------------------------------------


class BodyRefused(ValueError):
    """The body is not a closed JSON object. The message never quotes it."""


def _check(value: object, depth: int) -> None:
    if value is None or isinstance(value, bool | int):
        return
    if isinstance(value, float):
        if not math.isfinite(value):
            raise BodyRefused("a number is finite")
        return
    if isinstance(value, str):
        if len(value) > MAX_TEXT:
            raise BodyRefused("a text is short")
        return
    if isinstance(value, list) and depth <= MAX_DEPTH:
        if len(value) > MAX_KEYS:
            raise BodyRefused("a list is short")
        for item in value:
            _check(item, depth + 1)
        return
    if isinstance(value, dict) and depth <= MAX_DEPTH:
        if len(value) > MAX_KEYS:
            raise BodyRefused("an object is small")
        for key, item in value.items():
            if not isinstance(key, str) or len(key) > 64:
                raise BodyRefused("a key is a short text")
            _check(item, depth + 1)
        return
    raise BodyRefused("a body is closed")


def parse_body(raw: bytes) -> dict[str, object]:
    """The JSON object a command carries; an empty body is `{}`. Anything else is refused: not UTF-8, not JSON, not an object, too large,
    too deep,
    not finite."""
    if not raw.strip():
        return {}
    if len(raw) > MAX_BODY_BYTES:
        raise BodyRefused("a body is small")
    try:
        value = json.loads(raw.decode("utf-8"), parse_constant=_refuse_constant)  # NaN and Infinity are not JSON
    except (UnicodeDecodeError, ValueError, RecursionError) as error:
        raise BodyRefused("a body is JSON") from error
    if not isinstance(value, dict):
        raise BodyRefused("a body is an object")
    _check(value, 1)
    return value


def _refuse_constant(_name: str) -> object:
    raise ValueError("a number is finite")


# --- the stream ----------------------------------------------------------------------------------------------------------------


def sse_frame(event: Mapping[str, object]) -> bytes:
    """One server-sent event: the console's view or its change as one line of compact JSON. JSON has no raw newline, so the frame is
    whole."""
    return b"data: " + json.dumps(event, separators=(",", ":"), ensure_ascii=True, allow_nan=False).encode("ascii") + b"\n\n"
