"""The teacher console as `011-facilitation` and `004-family` use it (specs/009-platform FR-PLT-18, PLT-D27; contracts/teacher-console.md).

`011` implements `ConsoleBackend` (the commands of its `teacher-console-api.md` and the view stream) and receives `ConsoleCommand`s under
a `ClassScope`
(an `OperatorScope` for opening a class); it answers `ConsoleReply` with a code from its closed list. `004` or the deployment implements
`OperatorAuthenticator` (FAM-Q14). The platform hosts both (`adapters.http_console`) and owns the routes' classification (`ROUTES`).
"""

from arkacademy.platform.application.console import (
    ConsoleBackend,
    ConsoleCommand,
    ConsoleReply,
    OperatorAuthenticator,
)
from arkacademy.platform.domain.console import FACILITATION_CODES, PLATFORM_CODES, ROUTES, Route, RouteKind, ScopeKind

__all__ = [
    "FACILITATION_CODES", "PLATFORM_CODES", "ROUTES", "ConsoleBackend", "ConsoleCommand", "ConsoleReply", "OperatorAuthenticator", "Route",
    "RouteKind", "ScopeKind",
]
