"""`ClassCommitter`: decide inside the transaction, adopt, read back (specs/011-facilitation FAC-D19, FAC-D22).

The store decides in the appending transaction on the state rehydrated at the version the caller read; a lost race is a
`VersionConflict` and the committer reads the class again and builds the command again (a stale `basis` is safe, FAC-D5); a command id
that was applied is adopted (C1: the events stored under it); a refusal is returned, never raised. The class gate's refusal of a child
the command names (A3) is returned as a `Rejection("gate_refused")`. Alerts (hand-back, safety hold, lost breakout) are sent after the
commit that wrote their outbox rows, at least once.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass

from arkacademy.facilitation.domain import ClassSession, Command, Event
from arkacademy.facilitation.domain.events import BreakoutClosed, HandedBack, SafetyHoldRaised
from arkacademy.facilitation.domain.values import BreakoutCloseReason
from arkacademy.shared.result import Rejection

from .ports import ClassStore, GateRefused, TeacherAlert, TeacherAlerts, VersionConflict


@dataclass(frozen=True)
class Committed:
    events: tuple[Event, ...]
    adopted: bool
    state: ClassSession  # the class after the commit, read back


class ClassCommitter:
    def __init__(self, store: ClassStore, alerts: TeacherAlerts | None = None, *, retries: int = 4) -> None:
        self._store, self._alerts, self._retries = store, alerts, retries

    def commit(self, class_id: str, build: Callable[[ClassSession | None], Command | None]) -> Committed | Rejection | None:
        """Build a command from the state read, commit it at that version; `None` when `build` has nothing to do."""
        for _ in range(self._retries):
            state = self._store.load(class_id)
            command = build(state)  # `None` state: the class has not opened (only `OpenClass` is accepted)
            if command is None:
                return None
            try:
                result = self._store.execute(class_id, command, expected_version=0 if state is None else state.version)
            except VersionConflict:
                continue
            except GateRefused:
                return Rejection("gate_refused", "the class gate refused a child the command names")
            if isinstance(result, Rejection):
                return result
            after = self._store.load(class_id)
            assert after is not None
            if not result.adopted:
                self._alert(class_id, result.events, after)
            return Committed(result.events, result.adopted, after)
        return Rejection("conflict", "the class kept moving: decide again")

    def apply(self, class_id: str, command: Command) -> Committed | Rejection:
        """Commit a command that does not depend on the state read (a timer, a teacher's command, an observation)."""
        outcome = self.commit(class_id, lambda _state: command)
        assert outcome is not None
        return outcome

    def _alert(self, class_id: str, events: tuple[Event, ...], state: ClassSession) -> None:
        if self._alerts is None:
            return
        for e in events:
            kind = None
            if isinstance(e, HandedBack):
                kind = "HandedBack"
            elif isinstance(e, SafetyHoldRaised):
                kind = "SafetyHoldRaised"
            elif isinstance(e, BreakoutClosed) and e.reason is BreakoutCloseReason.ACK_LOST:
                kind = "BreakoutAckLost"
            if kind is not None:
                room = getattr(e, "room", "main")
                self._alerts.send(TeacherAlert(class_id, room, kind, None, "category-general", e.at))
