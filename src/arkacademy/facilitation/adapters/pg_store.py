"""The class store over PostgreSQL (specs/011-facilitation FAC-D19, FAC-D21, T042; assumptions A1 to A3 of invariants.md).

`PgClassStore` implements `ClassStore` over asyncpg behind synchronous calls (a private event loop thread, as the family's database
does). `execute` decides in the transaction: it takes the class's advisory lock (one decider per class), rehydrates the class from its
stream, adopts the command if its id is already stored (A2: `events_one_command_once`), checks the expected version (A1), decides, appends
the events (`(class_id, version)` is the key: gapless, unique), the outbox rows, the class index row and the rooms' timers
(`PgTimerStore.arm_in`, FAC-D21), all in one transaction in which `app.class_id` is set, so row-level security shows this class
and no other.

When the events name a child (a move's addressee, a turn, a credit) the transaction is `004`'s class audio gate's: it holds the share lock
of every named child's gate row in ascending id order and yields a token per child, and each token must permit the class's scope under the
consent epoch the child joined under (A3: a revocation that committed first refuses the write; nothing is written, `GateRefused`). The
transaction is the gate's own, so the token is the transaction's (a foreign or expired token is refused by the token itself, FAM-D29). When
no child is named a transaction of the store's own is enough.

The class store never sees a household, a consent record or a guardian: the gate answers with a token. Nothing here logs a payload.
"""

from __future__ import annotations

import asyncio
import json
import threading
from collections.abc import Awaitable, Callable, Iterable, Sequence
from contextlib import AbstractContextManager
from datetime import datetime
from typing import Any, Protocol, TypeVar

import asyncpg

from arkacademy.facilitation.application.ports import CommitResult, GateRefused, VersionConflict
from arkacademy.facilitation.application.stored import StoredEvent
from arkacademy.facilitation.contracts import decode_event, encode_event, session_payload, topics_of
from arkacademy.facilitation.domain import ClassSession, Command, Event, decide, evolve
from arkacademy.facilitation.domain.events import ChildCredited, MoveCommitted, TurnOpened
from arkacademy.platform.contracts.class_timers import Timer, TimerKind
from arkacademy.shared.result import Rejection

T = TypeVar("T")

APP_ROLE = "arkacademy_app"
CLASS_SCOPE = "group_session"  # the consent scope a class write needs (FAM-D27)
_ONCE = "events_one_command_once"


class GateTokenLike(Protocol):
    """What the store needs of `004`'s `GateToken`: its child, its transaction, and the guard of a write (`GateRefusal | None`)."""

    child_id: str | None
    tx: Any

    def refusal(
        self, *, tx: Any = None, child_id: str | None = None, scope: str | None = None, epoch: int | None = None
    ) -> object | None: ...


class ClassAudioGate(Protocol):
    """`004`'s `GateService.class_audio_gate()`: one transaction holding every named child's gate row share-locked in ascending id order."""

    def transaction(self, child_ids: Iterable[str]) -> AbstractContextManager[tuple[Any, ...]]: ...


ArmIn = Callable[[Any, Timer], Awaitable[bool]]


class _Widen(Exception):
    """The decision in the transaction names children the gate did not lock: take their locks too and decide again."""

    def __init__(self, children: frozenset[str]) -> None:
        self.children = children


class _Loop:
    def __init__(self, dsn: str, pool_size: int) -> None:
        self.loop = asyncio.new_event_loop()
        self._thread = threading.Thread(target=self.loop.run_forever, name="facilitation-postgres", daemon=True)
        self._thread.start()
        self.pool: asyncpg.Pool = self.run(self._create(dsn, pool_size))  # made on the loop it is used on

    @staticmethod
    async def _create(dsn: str, pool_size: int) -> asyncpg.Pool:
        return await asyncpg.create_pool(dsn, min_size=1, max_size=pool_size)

    def run(self, awaitable: Awaitable[T]) -> T:
        async def wait() -> T:
            return await awaitable

        return asyncio.run_coroutine_threadsafe(wait(), self.loop).result()

    def close(self) -> None:
        asyncio.run_coroutine_threadsafe(self.pool.close(), self.loop).result(10)
        self.loop.call_soon_threadsafe(self.loop.stop)
        self._thread.join(10)


class _OwnTx:
    """A transaction of the store's own: the application's role and one class's scope, for the reads and for a write that names no child."""

    def __init__(self, loop: _Loop, class_id: str) -> None:
        self._loop = loop
        self._connection: asyncpg.Connection = loop.run(loop.pool.acquire())
        self._transaction = self._connection.transaction()
        self.is_open = True
        try:
            loop.run(self._transaction.start())
            loop.run(self._connection.execute(f"SET LOCAL ROLE {APP_ROLE}"))
            loop.run(self._connection.execute("SELECT set_config('app.class_id', $1, true)", class_id))
        except BaseException:
            self.rollback()
            raise

    def execute(self, sql: str, *args: Any) -> str:
        return self._loop.run(self._connection.execute(sql, *args))

    def fetch(self, sql: str, *args: Any) -> list[asyncpg.Record]:
        return self._loop.run(self._connection.fetch(sql, *args))

    def fetchrow(self, sql: str, *args: Any) -> asyncpg.Record | None:
        return self._loop.run(self._connection.fetchrow(sql, *args))

    def commit(self) -> None:
        self.is_open = False
        try:
            self._loop.run(self._transaction.commit())
        finally:
            self._release()

    def rollback(self) -> None:
        if not self.is_open:
            return
        self.is_open = False
        try:
            self._loop.run(self._transaction.rollback())
        finally:
            self._release()

    def _release(self) -> None:
        connection, self._connection = self._connection, None
        if connection is not None:
            self._loop.run(self._loop.pool.release(connection))


class _Shim:
    """The one-method connection `PgTimerStore.arm_in` takes, over a transaction that is already open (the call never waits)."""

    def __init__(self, tx: Any) -> None:
        self._tx = tx

    async def execute(self, sql: str, *args: Any) -> str:
        return str(self._tx.execute(sql, *args))


def _drive(coroutine: Any) -> Any:
    try:
        coroutine.send(None)
    except StopIteration as done:
        return done.value
    raise RuntimeError("the timer insert waited")  # the shim answers at once; a wait is a bug, not a case


_ROWS = (
    "SELECT version, cmd_id, cmd_seq, type_ref, at, payload::text AS payload FROM facilitation.events "
    "WHERE class_id = $1 AND version > $2 ORDER BY version"
)


class PgClassStore:
    """`ClassStore` over PostgreSQL. `dsn` is the application's login (a member of the application's role, no superuser)."""

    def __init__(self, dsn: str, gate: ClassAudioGate, arm_in: ArmIn, *, pool_size: int = 4) -> None:
        self._arm_in = arm_in  # `PgTimerStore.arm_in`, given by the composition root (contexts reach `platform` through its contracts)
        self._loop = _Loop(dsn, pool_size)
        self._gate = gate
        self._events: dict[str, list[Event]] = {}  # the stream decoded once; the log is append-only, so a prefix never changes
        self._ids: dict[str, list[str]] = {}
        self._state: dict[str, ClassSession | None] = {}
        self._cache_lock = threading.Lock()

    def close(self) -> None:
        self._loop.close()

    # -- reads --------------------------------------------------------------------------------------------------------------------

    def _fold(self, tx: Any, class_id: str) -> tuple[list[Event], ClassSession | None]:
        """The class's stream, read from the cache's end and decoded through the published codec."""
        with self._cache_lock:
            events = self._events.setdefault(class_id, [])
            ids = self._ids.setdefault(class_id, [])
            state = self._state.get(class_id)
            for row in tx.fetch(_ROWS, class_id, len(events)):
                event = decode_event(row["type_ref"], row["cmd_id"], row["at"], json.loads(row["payload"]))
                assert isinstance(event, Event), "an undecodable row in the store"
                events.append(event)
                ids.append(row["cmd_id"])
                state = evolve(state, event)
            self._state[class_id] = state
            return list(events), state

    def load(self, class_id: str) -> ClassSession | None:
        tx = _OwnTx(self._loop, class_id)
        try:
            return self._fold(tx, class_id)[1]
        finally:
            tx.rollback()

    def stored(self, class_id: str) -> tuple[StoredEvent, ...]:
        tx = _OwnTx(self._loop, class_id)
        try:
            events, _ = self._fold(tx, class_id)
        finally:
            tx.rollback()
        return tuple(StoredEvent(class_id, i, e) for i, e in enumerate(events))

    # -- the write ----------------------------------------------------------------------------------------------------------------

    def execute(self, class_id: str, command: Command, *, expected_version: int | None = None) -> CommitResult | Rejection:
        children: frozenset[str] = frozenset()
        for _ in range(4):
            try:
                return self._attempt(class_id, command, expected_version, children)
            except _Widen as wider:
                children = children | wider.children
            except asyncpg.UniqueViolationError as error:
                if error.constraint_name == _ONCE:  # A2: another writer applied this command first; its events are the answer
                    return self._adopted(class_id, command.cmd_id)
                raise VersionConflict from error  # A1: another writer appended at this version
        raise VersionConflict

    def _adopted(self, class_id: str, cmd_id: str) -> CommitResult:
        tx = _OwnTx(self._loop, class_id)
        try:
            self._fold(tx, class_id)
            rows = tx.fetch(
                "SELECT version FROM facilitation.events WHERE class_id = $1 AND cmd_id = $2 ORDER BY version", class_id, cmd_id
            )
            with self._cache_lock:
                events = tuple(self._events[class_id][r["version"] - 1] for r in rows)
        finally:
            tx.rollback()
        return CommitResult(events, True)

    def _attempt(self, class_id: str, command: Command, expected: int | None, locked: frozenset[str]) -> CommitResult | Rejection:
        if not locked:
            tx = _OwnTx(self._loop, class_id)
            try:
                outcome = self._decide_and_write(tx, class_id, command, expected, (), locked)
                tx.commit()
                return outcome
            except BaseException:
                tx.rollback()
                raise
        with self._gate.transaction(sorted(locked)) as tokens:
            tx = tokens[0].tx
            tx.execute(f"SET LOCAL ROLE {APP_ROLE}")
            return self._decide_and_write(tx, class_id, command, expected, tokens, locked)

    def _decide_and_write(
        self, tx: Any, class_id: str, command: Command, expected: int | None, tokens: Sequence[Any], locked: frozenset[str]
    ) -> CommitResult | Rejection:
        tx.execute("SELECT set_config('app.class_id', $1, true)", class_id)
        tx.execute("SELECT pg_advisory_xact_lock(hashtext($1))", class_id)  # one decider per class
        events, state = self._fold(tx, class_id)
        mine = tx.fetch(
            "SELECT version FROM facilitation.events WHERE class_id = $1 AND cmd_id = $2 ORDER BY version", class_id, command.cmd_id
        )
        if mine:  # A2: the command was applied; its events are the answer
            return CommitResult(tuple(events[r["version"] - 1] for r in mine), True)
        version = 0 if state is None else state.version
        if expected is not None and version != expected:
            raise VersionConflict
        decided = decide(state, command)
        if isinstance(decided, Rejection):
            return decided
        named = {c for c in (_child_of(e) for e in decided) if c is not None}
        if not named <= locked:
            raise _Widen(frozenset(named))  # the gate's locks come first: nothing was written
        after = state
        for e in decided:
            after = evolve(after, e)
        assert after is not None
        by_child = {t.child_id: t for t in tokens}
        for child in sorted(named):
            participant = after.participants.get(child)
            epoch = None if participant is None else participant.epoch_at_join
            if by_child[child].refusal(tx=tx, child_id=child, scope=CLASS_SCOPE, epoch=epoch) is not None:
                raise GateRefused(child)  # A3: a revocation that committed first; nothing is written
        for offset, e in enumerate(decided):
            row = encode_event(e)
            number = version + offset + 1
            tx.execute(
                "INSERT INTO facilitation.events (class_id, version, event_id, cmd_id, cmd_seq, type_ref, at, payload) "
                "VALUES ($1, $2, $3, $4, $5, $6, $7, $8::text::jsonb)",
                class_id,
                number,
                f"{class_id}:{number - 1}",
                row.cmd_id,
                offset,
                row.type_ref,
                row.at,
                json.dumps(row.payload),
            )
            for topic in topics_of(e):
                tx.execute(
                    "INSERT INTO facilitation.outbox (topic, payload) VALUES ($1, $2::text::jsonb)",
                    topic,
                    json.dumps(session_payload(class_id, number - 1, row)),
                )
        tx.execute(
            "INSERT INTO facilitation.class_index (class_id, status, updated_at, plan_id) VALUES ($1, $2, $3, $4) "
            "ON CONFLICT (class_id) DO UPDATE SET status = EXCLUDED.status, updated_at = EXCLUDED.updated_at",
            class_id,
            after.status.value,
            after.last_now,
            after.plan_ref.plan_id,
        )
        for room, r in sorted(after.rooms.items()):  # S-P2.3: each deadline is armed with the event that sets it
            if r.deadline is not None and (state is None or room not in state.rooms or state.rooms[room].deadline != r.deadline):
                _drive(self._arm_in(_Shim(tx), Timer(class_id, timer_id(room, r.deadline), TimerKind.SILENCE, r.deadline)))
        return CommitResult(tuple(decided), False)


def timer_id(room: str, due: datetime) -> str:
    """`r.<room>.<epoch ms>`: the room travels in the id (the sink reads it back), and a moved deadline is another timer."""
    return f"r.{room}.{int(due.timestamp() * 1000)}"


def _child_of(e: Event) -> str | None:
    if isinstance(e, MoveCommitted):
        return e.move.addressee
    if isinstance(e, TurnOpened | ChildCredited):
        return e.participant
    return None


__all__ = ["PgClassStore", "timer_id"]
