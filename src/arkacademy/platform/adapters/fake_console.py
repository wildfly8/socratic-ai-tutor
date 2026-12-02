"""The teacher console's fakes (specs/009-platform FR-PLT-18, PLT-D27, T064): an operator authenticator and a backend that stand in for
`004`'s and
`011`'s, so that the hosting is tested and a development run works before either exists. Synthetic data only.

`FakeOperatorAuthenticator` (`is_fake`, which a production profile refuses): `issue(operator_id, classes)` gives a session token; it
knows which classes
each operator runs. `FakeConsoleBackend` records the commands it is given, answers each by its name from a table (a success by default),
is idempotent by
(class, key) as `011`'s commands are (the first reply is returned again), and streams a scripted view.
"""

from __future__ import annotations

import asyncio
from collections.abc import AsyncIterator, Mapping, Sequence

from arkacademy.shared.ids import OperatorId
from arkacademy.shared.scope import ClassScope, OperatorScope

from ..application.console import ConsoleCommand, ConsoleReply

__all__ = ["FakeConsoleBackend", "FakeOperatorAuthenticator"]


class FakeOperatorAuthenticator:
    is_fake = True

    def __init__(self) -> None:
        self._sessions: dict[str, OperatorScope] = {}
        self._classes: dict[str, frozenset[str]] = {}
        self._serial = 0

    def issue(self, operator_id: str, classes: Sequence[str]) -> str:
        self._serial += 1
        token = f"fake-session-{self._serial}"
        self._sessions[token] = OperatorScope(OperatorId(operator_id))
        self._classes[operator_id] = frozenset(classes)
        return token

    def revoke(self, token: str) -> None:
        self._sessions.pop(token, None)

    async def authenticate(self, token: str) -> OperatorScope | None:
        return self._sessions.get(token)

    async def owns(self, operator: OperatorScope, class_id: str) -> bool:
        return class_id in self._classes.get(operator.operator_id, frozenset())

    async def classes_of(self, operator: OperatorScope) -> frozenset[str]:
        return self._classes.get(operator.operator_id, frozenset())


class FakeConsoleBackend:
    def __init__(
        self, replies: Mapping[str, ConsoleReply] | None = None, view: Sequence[Mapping[str, object]] = (), *, hold_view: bool = False
    ) -> None:
        self.replies = dict(replies or {})
        self.commands: list[ConsoleCommand] = []
        self.views: list[ClassScope] = []
        self.view_closed = 0
        self._script, self._hold = list(view), hold_view
        self._first: dict[tuple[str, str], ConsoleReply] = {}
        self.raises: BaseException | None = None

    async def handle(self, command: ConsoleCommand) -> ConsoleReply:
        if self.raises is not None:
            raise self.raises
        class_id = command.scope.class_id if isinstance(command.scope, ClassScope) else command.scope.operator_id
        known = self._first.get((class_id, command.idempotency_key))
        if known is not None:
            return known  # a command with a known key returns the first reply: nothing is applied twice
        self.commands.append(command)
        default = ConsoleReply(200, {"class_id": "class-1"}) if command.name == "console.open_class" else ConsoleReply(204)
        reply = self.replies.get(command.name, default)
        self._first[(class_id, command.idempotency_key)] = reply
        return reply

    async def view(self, scope: ClassScope) -> AsyncIterator[Mapping[str, object]]:
        self.views.append(scope)
        try:
            for event in self._script:
                yield event
            if self._hold:
                await asyncio.Event().wait()
        finally:
            self.view_closed += 1
