"""The in-memory reference of the ports of the application layer (specs/011-facilitation FAC-D19): what unit, integration and mutation
runs use, with the repository's guarantees: the stream is append-only and stored through the published codec; `decide` runs in the
appending transaction on the state rehydrated at the version the caller read, with an expected-version check; `(class_id, cmd_id)` is
unique (the second insert reads the events stored under the first); every child a command names is checked against the class gate in
the same transaction; the outbox rows and each room's timer are written with the events."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime

from arkacademy.facilitation.application.ports import CommitResult, GateRefused, VersionConflict
from arkacademy.facilitation.application.stored import StoredEvent
from arkacademy.facilitation.contracts import Encoded, decode_event, encode_event, topics_of
from arkacademy.facilitation.domain import ClassSession, Command, Event, decide, evolve
from arkacademy.facilitation.domain.events import ChildCredited, MoveCommitted, TurnOpened
from arkacademy.shared.result import Rejection


@dataclass
class FakeGate:
    """`004`'s class gate as the store needs it: the children whose consent was revoked (the share lock is the call itself)."""

    revoked: set[str] = field(default_factory=set)

    def check_for_class(self, child_id: str) -> bool:
        return child_id not in self.revoked


@dataclass
class InMemoryClassStore:
    gate: FakeGate = field(default_factory=FakeGate)
    rows: dict[str, list[tuple[str, Encoded]]] = field(default_factory=dict)
    outbox: list[tuple[str, str, Encoded]] = field(default_factory=list)  # (topic, class_id, row)
    timers: dict[tuple[str, str], datetime | None] = field(default_factory=dict)  # (class_id, room) -> the armed deadline
    commits: int = 0
    _decoded: dict[str, list[Event]] = field(default_factory=dict)  # the stream decoded once from its rows (a cache of the rows)
    _state: dict[str, ClassSession | None] = field(default_factory=dict)
    after_append: object = None  # a test's hook between the append and the end of the transaction

    def _events(self, class_id: str) -> list[Event]:
        """The decoded events of a class; rows appended since the last call are decoded (through the published codec) and folded once."""
        events = self._decoded.setdefault(class_id, [])
        rows = self.rows.get(class_id, [])
        if len(events) < len(rows):
            state = self._state.get(class_id)
            for _, row in rows[len(events):]:
                decoded = decode_event(row.type_ref, row.cmd_id, row.at, row.payload)
                assert isinstance(decoded, Event), "an undecodable row in the store"
                events.append(decoded)
                state = evolve(state, decoded)
            self._state[class_id] = state
        return events

    def load(self, class_id: str) -> ClassSession | None:
        self._events(class_id)
        return self._state.get(class_id)

    def stored(self, class_id: str) -> tuple[StoredEvent, ...]:
        return tuple(StoredEvent(class_id, i, e) for i, e in enumerate(self._events(class_id)))

    def execute(self, class_id: str, command: Command, *, expected_version: int | None = None) -> CommitResult | Rejection:
        state = self.load(class_id)
        under = [decode_event(r.type_ref, r.cmd_id, r.at, r.payload) for c, r in self.rows.get(class_id, []) if c == command.cmd_id]
        if under:  # A2: the second insert fails and the caller reads the events stored under the id
            return CommitResult(tuple(e for e in under if isinstance(e, Event)), True)
        if expected_version is not None and (state.version if state else 0) != expected_version:
            raise VersionConflict
        result = decide(state, command)
        if isinstance(result, Rejection):
            return result
        for e in result:  # A3: every child the event names is checked against the gate, in the transaction
            if isinstance(e, MoveCommitted | TurnOpened | ChildCredited):
                child = e.move.addressee if isinstance(e, MoveCommitted) else e.participant
                if child is not None and not self.gate.check_for_class(child):
                    raise GateRefused(child)
        rows = [(command.cmd_id, encode_event(e)) for e in result]
        self.rows.setdefault(class_id, []).extend(rows)
        self._timers_after(class_id)  # the timers are written in the transaction of the events that set them (S-P2.3)
        if callable(self.after_append):
            self.after_append(class_id)  # the process may die here: the rows and the timers are both there
        for _, row in rows:
            event = decode_event(row.type_ref, row.cmd_id, row.at, row.payload)
            assert isinstance(event, Event)
            self.outbox.extend((t, class_id, row) for t in topics_of(event))
        self.commits += 1
        return CommitResult(result, False)

    def _timers_after(self, class_id: str) -> None:
        after = self.load(class_id)
        assert after is not None
        for room, r in after.rooms.items():
            self.timers[(class_id, room)] = r.deadline
        for key in [k for k in self.timers if k[0] == class_id and k[1] not in after.rooms]:
            del self.timers[key]


@dataclass
class MemoryCheckpoints:
    """The runner's cache: replaced as a whole, lost with the process in a crash test only if the test drops it."""

    rows: dict[tuple[str, str], dict[str, object]] = field(default_factory=dict)

    def read(self, class_id: str, room: str) -> dict[str, object] | None:
        return self.rows.get((class_id, room))

    def write(self, class_id: str, room: str, state: dict[str, object]) -> None:
        self.rows[(class_id, room)] = dict(state)

    def delete(self, class_id: str, room: str) -> None:
        self.rows.pop((class_id, room), None)
