"""Test doubles of the platform's ports, shared by the unit, property and integration tests. Synthetic data only."""

from __future__ import annotations

from collections.abc import AsyncIterator, Callable, Collection, Mapping, Sequence
from contextlib import asynccontextmanager
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any

from socratic_ai_tutor.platform.application.deadletters import DeadLetter
from socratic_ai_tutor.platform.application.relay import HandlerState
from socratic_ai_tutor.platform.application.telemetry import Record
from socratic_ai_tutor.platform.contracts.outbox import OutboxRow
from socratic_ai_tutor.platform.domain.migrations import Applied, MigrationFile
from socratic_ai_tutor.platform.domain.outbox import OutboxSource
from socratic_ai_tutor.platform.domain.rls import TableFacts
from socratic_ai_tutor.platform.domain.roles import RoleFacts


class FailingExporter:
    """An exporter that always fails: telemetry must count it and say nothing to the caller."""

    def __init__(self) -> None:
        self.calls = 0

    def export(self, record: Record) -> None:
        self.calls += 1
        raise RuntimeError("the backend is away")


class MemoryTx:
    def __init__(self, store: MemoryMigrationStore) -> None:
        self._store = store
        self.executed: list[str] = []
        self.recorded: list[MigrationFile] = []

    async def execute(self, sql: str) -> None:
        self.executed.append(sql)
        self._store.events.append("execute")

    async def record(self, migration: MigrationFile) -> None:
        self.recorded.append(migration)

    async def tables(self) -> Sequence[TableFacts]:
        return self._store.facts_after(self.executed)


class MemoryRoleStore:
    """The cluster's roles in memory: what a role has is what `RoleFacts` says, and a created role has none of the powers."""

    def __init__(self, roles: dict[str, RoleFacts] | None = None) -> None:
        self.roles: dict[str, RoleFacts] = dict(roles or {})
        self.created: list[str] = []

    async def role_facts(self, names: Sequence[str]) -> list[RoleFacts]:
        return [self.roles[name] for name in names if name in self.roles]

    async def create_role(self, name: str) -> None:
        self.created.append(name)
        self.roles[name] = RoleFacts(name)


class MemoryMigrationStore(MemoryRoleStore):
    """A migration store in memory: a transaction's execution and history row take effect together when it ends normally and
    not at all when it raises, as in PostgreSQL. `facts_after` says what the catalog would show after the statements ran."""

    def __init__(
        self, history: Sequence[Applied] = (), facts: Callable[[list[str]], Sequence[TableFacts]] | None = None,
        roles: dict[str, RoleFacts] | None = None,
    ) -> None:
        super().__init__(roles)
        self.history = list(history)
        self.executed: list[str] = []  # the SQL of committed migrations
        self.events: list[str] = []
        self._facts = facts or (lambda executed: [])

    def facts_after(self, executed: list[str]) -> Sequence[TableFacts]:
        return self._facts([*self.executed, *executed])

    @asynccontextmanager
    async def exclusive(self) -> AsyncIterator[None]:
        self.events.append("lock")
        try:
            yield
        finally:
            self.events.append("unlock")

    async def applied(self) -> list[Applied]:
        return list(self.history)

    @asynccontextmanager
    async def transaction(self) -> AsyncIterator[MemoryTx]:
        tx = MemoryTx(self)
        self.events.append("begin")
        try:
            yield tx
        except BaseException:
            self.events.append("rollback")
            raise
        self.executed.extend(tx.executed)
        self.history.extend(Applied(m.context, m.version, m.name, m.checksum) for m in tx.recorded)
        self.events.append("commit")


class FakeConnection:
    """The part of an asyncpg connection that `scoped_transaction` and `assert_rls_enforced` use, recording what it is asked."""

    def __init__(self, role: dict[str, Any] | None = None) -> None:
        self.log: list[tuple[Any, ...]] = []
        self.role = role
        self.open = False
        self.outcome: str | None = None

    def transaction(self) -> FakeConnection:
        return self

    async def __aenter__(self) -> FakeConnection:
        self.open = True
        self.log.append(("begin",))
        return self

    async def __aexit__(self, exc_type: object, exc: object, tb: object) -> None:
        self.open = False
        self.outcome = "commit" if exc_type is None else "rollback"
        self.log.append((self.outcome,))

    async def execute(self, query: str, *args: Any) -> None:
        assert self.open or "begin" not in {entry[0] for entry in self.log}, "a statement outside the transaction"
        self.log.append(("execute", query, *args))

    async def fetchrow(self, query: str, *args: Any) -> Any:
        self.log.append(("fetchrow", query, *args))
        return self.role


# --- the outbox relay's store ----------------------------------------------------------------------------------------------

@dataclass
class MemoryOutboxRow:
    id: int
    topic: str
    payload: Any = field(repr=False)
    done: bool = False


class MemoryClaim:
    def __init__(self, source: str, row: MemoryOutboxRow, states: dict[str, HandlerState]) -> None:
        self._source, self._row = source, row
        self._states = states
        self.marks: list[tuple[str, HandlerState, str | None]] = []
        self.finished = False

    @property
    def row(self) -> OutboxRow:
        return OutboxRow(self._source, str(self._row.id), self._row.topic, self._row.payload)

    @property
    def states(self) -> Mapping[str, HandlerState]:
        return dict(self._states)

    async def mark(self, handler: str, state: HandlerState, code: str | None) -> None:
        self.marks.append((handler, state, code))

    async def finish(self) -> None:
        self.finished = True


class MemoryRelayStore:
    """An outbox store in memory with the behaviour the relay relies on: a claimed row is locked against other claims, a row waits
    for its retry time, and what the claim recorded takes effect together when its block ends normally and not at all when it raises."""

    def __init__(self) -> None:
        self.tables: dict[str, list[MemoryOutboxRow]] = {}
        self.states: dict[tuple[str, str, str], HandlerState] = {}
        self.dead_letters: list[tuple[str, str, str, str, int, str | None]] = []
        self.codes: dict[tuple[str, str, str], str | None] = {}
        self._locked: set[tuple[str, int]] = set()
        self._next = 1

    def add(self, source: str, topic: str, payload: Any) -> str:
        row = MemoryOutboxRow(self._next, topic, payload)
        self._next += 1
        self.tables.setdefault(source, []).append(row)
        return str(row.id)

    def done(self, source: str) -> list[str]:
        return [str(row.id) for row in self.tables.get(source, []) if row.done]

    def _states_of(self, source: str, row_id: str) -> dict[str, HandlerState]:
        return {handler: state for (src, rid, handler), state in self.states.items() if (src, rid) == (source, row_id)}

    def _eligible(self, source: str, row: MemoryOutboxRow, now: datetime) -> bool:
        states = self._states_of(source, str(row.id))
        return not states or any(s.status == "pending" and s.next_attempt_at is not None and s.next_attempt_at <= now for s in states.values())

    @asynccontextmanager
    async def claim(self, source: OutboxSource, topics: Collection[str], now: datetime) -> AsyncIterator[MemoryClaim | None]:
        name = source.name
        row = next(
            (r for r in sorted(self.tables.get(name, []), key=lambda r: r.id)
             if not r.done and r.topic in topics and (name, r.id) not in self._locked and self._eligible(name, r, now)),
            None,
        )
        if row is None:
            yield None
            return
        self._locked.add((name, row.id))
        claim = MemoryClaim(name, row, self._states_of(name, str(row.id)))
        try:
            yield claim
        except BaseException:
            raise
        else:
            for handler, state, code in claim.marks:
                self.states[(name, str(row.id), handler)] = state
                self.codes[(name, str(row.id), handler)] = code
                if state.status == "dead":
                    self.dead_letters.append((name, str(row.id), handler, row.topic, state.attempts, code))
            if claim.finished:
                row.done = True
        finally:
            self._locked.discard((name, row.id))


class MemoryDeadLetters:
    """The dead letters over the relay's in-memory store, reading and putting back as PostgreSQL's do (`adapters.pg_deadletters`): what is
    dead now is a delivery whose state is `dead`, shown with its latest burial; putting it back makes it pending and due with one attempt,
    and opens the context's row again."""

    BURIED_AT = datetime(2027, 1, 18, 3, 0, tzinfo=UTC)

    def __init__(self, relay: MemoryRelayStore) -> None:
        self._relay = relay
        self.requeued: list[tuple[int, datetime]] = []

    async def dead(self, source: str | None) -> list[DeadLetter]:
        latest: dict[tuple[str, str, str], DeadLetter] = {}
        for number, (src, row_id, handler, topic, attempts, code) in enumerate(self._relay.dead_letters, 1):
            state = self._relay.states.get((src, row_id, handler))
            if state is not None and state.status == "dead" and (source is None or src == source):
                latest[(src, row_id, handler)] = DeadLetter(number, src, row_id, handler, topic, attempts, code or "unknown", self.BURIED_AT)
        return sorted(latest.values(), key=lambda letter: letter.id)

    async def requeue(self, letter: DeadLetter, now: datetime) -> bool:
        key = (letter.source, letter.row_id, letter.handler)
        row = next((r for r in self._relay.tables.get(letter.source, []) if str(r.id) == letter.row_id), None)
        state = self._relay.states.get(key)
        if row is None or state is None or state.status != "dead":
            return False
        self._relay.states[key] = HandlerState("pending", 1, now)
        row.done = False
        self.requeued.append((letter.id, now))
        return True
