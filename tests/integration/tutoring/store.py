"""An in-memory event store with the properties the proofs of 001-tutoring assume of the repository (invariants.md, A1 and A2): rows are
append-only, written only through `decide` inside the appending call on the state rehydrated at the current version, with an
expected-version check; `(session_id, cmd_id)` is unique; a payload is JSON text, so every event goes through the published codec.

It stands for the PostgreSQL repository (`adapters/pg_event_store.py`, part B of the build) and is what the integration tests of the
aggregate use until that exists. A hook runs inside the appending call, before the rows are written, as the learner gate's co-transaction
does (FAM-D3): if it raises, nothing is written."""

from __future__ import annotations

import json
from collections.abc import Callable
from dataclasses import dataclass, field

from socratic_ai_tutor.shared.result import Rejection
from socratic_ai_tutor.tutoring.contracts import Undecodable, decode_event, encode_event
from socratic_ai_tutor.tutoring.domain import Event, LessonSession, SessionClosed, decide, rehydrate


class VersionConflict(Exception):
    """The stream moved since it was read, or the command id is already stored (A1, A2)."""


@dataclass(frozen=True)
class Row:
    session_id: str
    version: int
    cmd_id: str
    type_ref: str
    at: object
    payload: str  # JSON text


@dataclass(frozen=True)
class CommitResult:
    events: tuple[Event, ...]
    adopted: bool  # the id was already applied: these are the events first stored under it (TUT-D3)
    rejection: Rejection | None = None


@dataclass
class MemoryEventStore:
    rows: dict[str, list[Row]] = field(default_factory=dict)

    def load(self, session_id: str) -> list[Event]:
        events = []
        for row in self.rows.get(session_id, []):
            event = decode_event(row.type_ref, row.cmd_id, row.at, json.loads(row.payload))
            assert not isinstance(event, Undecodable), event
            events.append(event)
        return events

    def append(self, session_id: str, expected_version: int, events: tuple[Event, ...], hook: Callable[[tuple[Event, ...]], None] | None = None) -> None:
        stored = self.rows.setdefault(session_id, [])
        if len(stored) != expected_version:
            raise VersionConflict("the stream moved")
        if {e.cmd_id for e in events} & {r.cmd_id for r in stored}:
            raise VersionConflict("the command id is already stored")
        if stored and stored[-1].type_ref == SessionClosed.type_ref:
            raise VersionConflict("nothing follows SessionClosed")
        if hook is not None:
            hook(events)  # a failure here leaves the stream as it was
        for number, event in enumerate(events, start=expected_version + 1):
            enc = encode_event(event)
            stored.append(Row(session_id, number, enc.cmd_id, enc.type_ref, enc.at, json.dumps(enc.payload)))

    def execute(self, session_id: str, command, *, hook: Callable[[tuple[Event, ...]], None] | None = None,
                between: Callable[[], None] | None = None, attempts: int = 5) -> CommitResult:
        """Decide-in-transaction: load, rehydrate, decide, append at the version read; a conflict is retried on fresh state."""
        for _ in range(attempts):
            log = self.load(session_id)
            state = rehydrate(log)
            outcome = decide(state, command)
            if isinstance(outcome, Rejection):
                return CommitResult((), False, outcome)
            if outcome == ():
                return CommitResult(tuple(e for e in log if e.cmd_id == command.cmd_id), True)
            if between is not None:
                between()  # a concurrent writer gets in here
                between = None
            try:
                self.append(session_id, len(log), outcome, hook)
                return CommitResult(outcome, False)
            except VersionConflict:
                continue
        raise AssertionError("no commit within the attempts")

    def state(self, session_id: str) -> LessonSession | None:
        return rehydrate(self.load(session_id))
