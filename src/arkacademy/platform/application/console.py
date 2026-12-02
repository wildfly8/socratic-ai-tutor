"""The teacher console, hosted: authentication, scope and the commands' hand-over to `011` (specs/009-platform FR-PLT-18, PLT-D27, T064;
contracts/teacher-console.md; `004` FAM-D31, FAM-Q14).

`ConsoleHost.handle` is the whole of what the platform does for one request, in no framework: it routes (`domain.console.ROUTES`, every
route
classified), authenticates the operator by their session token (`OperatorAuthenticator`, a port with a fake that a production profile
refuses),
narrows the operator to a `ClassScope` for a class route and **refuses a class that is not theirs as it refuses an unknown one** (404,
never 403: a
teacher cannot tell another teacher's class from none), asks for the `Idempotency-Key` of a command and for a closed JSON body, hands the
command to
`011`'s `ConsoleBackend` and turns what comes back into a status and a code from the closed lists. Whatever the backend raises is
`internal`: no stack
trace and no child's data leave. The ASGI layer (`adapters.http_console`) adds the transport's guards (headers, origin, CSRF, body limit,
access log).

The operator's scope is a class's or an operator's: it reaches no child's record, household, contact, consent evidence, ledger or progress.
"""

from __future__ import annotations

from collections.abc import AsyncIterator, Mapping
from dataclasses import dataclass, field
from typing import Final, Protocol

from arkacademy.shared.ids import ClassId
from arkacademy.shared.scope import ClassScope, OperatorScope

from ..domain.console import (
    FACILITATION_CODES,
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
)
from ..domain.production import Environment
from ..domain.telemetry import Level
from .telemetry import Telemetry

__all__ = [
    "ConsoleBackend", "ConsoleCommand", "ConsoleConfigError", "ConsoleHost", "ConsoleReply", "ConsoleRequest", "ConsoleResponse",
    "ConsoleStream", "OperatorAuthenticator", "require_authenticator",
]

STATUSES: Final = frozenset({200, 201, 204, 400, 404, 409})
"""What a command may answer: success, no content, a refusal by `decide` (409), a malformed or unknown request."""


class OperatorAuthenticator(Protocol):
    """Who an operator is (`004` FAM-Q14: how a teacher signs in is the owner's and `004`'s; the console takes their session token).
    A development fake exists and a production profile refuses it."""

    async def authenticate(self, token: str) -> OperatorScope | None:
        """The operator a session token names, or None for an unknown, expired or revoked one."""

    async def owns(self, operator: OperatorScope, class_id: str) -> bool:
        """Whether the operator runs this class: a teacher reaches only their own classes."""

    async def classes_of(self, operator: OperatorScope) -> frozenset[str]:
        """The classes the operator runs."""


@dataclass(frozen=True)
class ConsoleCommand:
    """What `011` is asked to do: a route's command name (`console.start`), under the operator's scope (a class's, or an operator's for
    `open_class`),
    with the path's other parameters (`room_id`, `participant_id`), the closed JSON body and the command's cause, the idempotency key
    (FAC-D15)."""

    name: str
    scope: ClassScope | OperatorScope
    params: Mapping[str, str]
    body: Mapping[str, object]
    idempotency_key: str


@dataclass(frozen=True)
class ConsoleReply:
    """What `011` answers: a status from `STATUSES`; a refusal carries a code from `011`'s closed list; a success may carry a body
    (`class_id`)."""

    status: int
    body: Mapping[str, object] | None = None
    code: str | None = None

    def __post_init__(self) -> None:
        if self.status not in STATUSES:
            raise ValueError("a reply has a status of the console API")
        if (self.status >= 400) != (self.code is not None):
            raise ValueError("a refusal carries a code and a success does not")
        if self.status == 204 and self.body is not None:
            raise ValueError("a reply with no content has no body")


class ConsoleBackend(Protocol):
    """`011`'s side of the console: the commands and the view (a class's roster, floors, Lumi's state, the plan and the alerts, as
    events)."""

    async def handle(self, command: ConsoleCommand) -> ConsoleReply: ...

    def view(self, scope: ClassScope) -> AsyncIterator[Mapping[str, object]]: ...


@dataclass(frozen=True)
class ConsoleRequest:
    method: str
    path: str
    session_token: str | None = None
    idempotency_key: str | None = None
    body: bytes = b""


@dataclass(frozen=True)
class ConsoleResponse:
    status: int
    body: Mapping[str, object] | None = None
    route: str = "console.unmatched"  # the route's name, for the access log and telemetry: never the path


@dataclass(frozen=True)
class ConsoleStream:
    """An accepted view stream: `events` is the backend's, and ends when the console goes away."""

    events: AsyncIterator[Mapping[str, object]]
    route: str = "console.view"
    status: int = field(default=200, init=False)


class ConsoleConfigError(Exception):
    """The console is configured in a way that production refuses."""


def require_authenticator(environment: Environment, authenticator: OperatorAuthenticator) -> None:
    """A production profile refuses the development fake, as the portal does (`004` FAM-D20). Staging and the pilot are production; an
    environment that is not named is the pilot (`environment_of`)."""
    if environment.is_production and getattr(authenticator, "is_fake", False):
        raise ConsoleConfigError("a production profile refuses the development operator authenticator")


def _refusal(status: int, code: str, route: str) -> ConsoleResponse:
    return ConsoleResponse(status, error_body(code), route)


class ConsoleHost:
    def __init__(
        self,
        authenticator: OperatorAuthenticator,
        backend: ConsoleBackend,
        *,
        telemetry: Telemetry | None = None,
        backend_codes: frozenset[str] = FACILITATION_CODES,
    ) -> None:
        self._auth, self._backend, self._telemetry, self._codes = authenticator, backend, telemetry, backend_codes

    async def handle(self, request: ConsoleRequest) -> ConsoleResponse | ConsoleStream:
        matched = match_route(request.method, request.path)
        if matched is None:
            known_elsewhere = any(match_route(method, request.path) for method in ("GET", "POST"))
            return self._done(_refusal(405 if known_elsewhere else 404, "method_not_allowed" if known_elsewhere else "not_found",
            "console.unmatched"))
        route, params = matched
        if route.scope is ScopeKind.PUBLIC:
            return self._done(ConsoleResponse(200, {"status": "ok"}, route.name))
        operator = None if not request.session_token else await self._auth.authenticate(request.session_token)
        if operator is None:
            return self._done(_refusal(401, "unauthenticated", route.name))
        scope: ClassScope | OperatorScope = operator
        if route.scope is ScopeKind.CLASS:
            class_id = params["class_id"]
            if not await self._auth.owns(operator, class_id):  # the same answer as for a class that does not exist
                return self._done(_refusal(404, "not_found", route.name))
            scope = ClassScope(ClassId(class_id), operator.operator_id)
        if route.name == "console.me":
            return self._done(ConsoleResponse(200, {"operator_id": operator.operator_id, "classes": sorted(await
            self._auth.classes_of(operator))}, route.name))
        if route.kind is RouteKind.STREAM:
            assert isinstance(scope, ClassScope)
            self._count(route, Outcome.OK)
            return ConsoleStream(self._backend.view(scope), route.name)
        return self._done(await self._command(route, scope, params, request))

    async def _command(
        self, route: Route, scope: ClassScope | OperatorScope, params: Mapping[str, str], request: ConsoleRequest
    ) -> ConsoleResponse:
        if not is_idempotency_key(request.idempotency_key):
            return _refusal(400, "idempotency_key_required", route.name)
        assert request.idempotency_key is not None
        try:
            body = parse_body(request.body)
        except BodyRefused:
            return _refusal(400, "invalid_request", route.name)
        others = {name: value for name, value in params.items() if name != "class_id"}
        try:
            reply = await self._backend.handle(ConsoleCommand(route.name, scope, others, body, request.idempotency_key))
        except Exception as error:  # noqa: BLE001  (whatever the backend raised: no stack trace and no child's data leave; the type is logged)
            if self._telemetry is not None:
                self._telemetry.log(Level.ERROR, "unhandled.error", error=error, node=route.name)
            return _refusal(500, "internal", route.name)
        if reply.code is not None and not known_code(reply.code, self._codes):
            return _refusal(500, "internal", route.name)  # a code outside the closed lists is the backend's mistake, never forwarded
        if reply.code is not None:
            return ConsoleResponse(reply.status, {"error": reply.code}, route.name)
        return ConsoleResponse(reply.status, reply.body, route.name)

    def _done(self, response: ConsoleResponse) -> ConsoleResponse:
        outcome = Outcome.OK if response.status < 400 else Outcome.FAILED if response.status >= 500 else Outcome.REFUSED
        if self._telemetry is not None and response.route != "console.unmatched":
            t = self._telemetry
            t.count("console.requests", t.attrs(route=response.route, outcome=outcome))
        return response

    def _count(self, route: Route, outcome: Outcome) -> None:
        if self._telemetry is not None:
            self._telemetry.count("console.requests", self._telemetry.attrs(route=route.name, outcome=outcome))
