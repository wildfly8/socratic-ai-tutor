"""The PostgreSQL implementation of the storage ports of the tutoring application (specs/001-tutoring T046; contracts/ports.md): the event
store a `SessionCommitter` writes through, the session index the jobs scan, and the turn graph's checkpoints. It satisfies the same tests as
the in-memory reference (`memory.py`); the schema is `migrations/0001_tutoring.sql`, applied by the platform's migrator.

It works through a *database* of the shape the family context's `PgDatabase` has (`begin(lock_timeout_s, *, scope, role)` giving a
transaction with synchronous `execute`, `fetch`, `fetchrow` and `fetchval`, `commit` and `rollback`), and in production through that very
object: the child gate's co-transactions (`acquire_for_start`, `check_for_commit`, `set_safety_block`, `release`; FAM-D3) take the
transaction a `StoreTx` exposes as `.tx`, so the gate's `FOR SHARE` lock, the events, the index row and the outbox rows commit together
or not at all. **Every transaction is opened in the child's scope** (`set_config('app.child_id', ..., true)`, which the database does for
`begin(scope=...)`): without it the gate fails closed (`unknown-child`) and the row-level policies show no row (PLT-P2 S2, A3).

A writer that lost a race, a command id that is already stored and a deadlock are one thing to the committer, `StoreConflict`: it decides
again on fresh state or finds its id applied (TUT-D3, S-P2.2). Nothing here reads a clock, draws an id or logs a word of a lesson: the
payloads are the published language of the events, and an exception never carries one.
"""

from __future__ import annotations

import json
from collections.abc import Callable, Mapping, Sequence
from datetime import datetime
from typing import Any, Protocol, TypeVar

from asyncpg import exceptions as pg_errors

from socratic_ai_tutor.family.contracts import Tx
from socratic_ai_tutor.shared.scope import LearnerScope
from socratic_ai_tutor.tutoring.application.ports import IndexRow, StoreConflict
from socratic_ai_tutor.tutoring.application.stored import NewEvent, StoredEvent
from socratic_ai_tutor.tutoring.contracts import Undecodable, decode_event, encode_event

T = TypeVar("T")
LOCK_TIMEOUT_S = 5.0  # a call that leaves the process has a timeout (constitution IV)
SWEEP_ROLE = "socratic_ai_tutor_purge"  # the platform's cross-child role: the jobs read the index of every child through its policy
CONFLICTS = (pg_errors.UniqueViolationError, pg_errors.DeadlockDetectedError, pg_errors.SerializationError)


class Unit(Protocol):
    """One transaction of the database (`family.adapters.pg_family.PgTx` is one): it is also the child gate's `Tx`."""

    @property
    def tx_id(self) -> str: ...

    @property
    def is_open(self) -> bool: ...

    def execute(self, sql: str, *args: Any) -> str: ...

    def fetch(self, sql: str, *args: Any) -> list[Any]: ...

    def fetchrow(self, sql: str, *args: Any) -> Any: ...

    def fetchval(self, sql: str, *args: Any) -> Any: ...

    def commit(self) -> None: ...

    def rollback(self) -> None: ...

    def __enter__(self) -> Unit: ...

    def __exit__(self, exc_type: Any, exc: Any, traceback: Any) -> None: ...


class Database(Protocol):
    def begin(self, lock_timeout_s: float | None = None, *, scope: LearnerScope | None = None, role: str | None = None) -> Unit: ...


def _conflict(call: Callable[[], T]) -> T:
    """The call, with a lost race, a stored command id or a deadlock turned into the committer's `StoreConflict`."""
    try:
        return call()
    except CONFLICTS:
        raise StoreConflict("the stream moved or the command is already stored") from None


def _json(value: Any) -> dict[str, Any]:
    return json.loads(value) if isinstance(value, str) else dict(value)  # a connection with no jsonb codec gives text


def _stored(session_id: str, row: Any) -> StoredEvent:
    event = decode_event(row["type_ref"], row["cmd_id"], row["at"], _json(row["payload"]))
    if isinstance(event, Undecodable):
        raise RuntimeError("the store holds an event that the codec cannot read")  # never the payload: it is a child's lesson
    return StoredEvent(session_id, row["version"], row["event_id"], event)


_EVENTS = "SELECT version, event_id, cmd_id, type_ref, at, payload FROM tutoring.events WHERE session_id = $1 ORDER BY version"
_INSERT = ("INSERT INTO tutoring.events (session_id, version, event_id, cmd_id, cmd_seq, learner_id, type_ref, at, payload) "
           "VALUES ($1, $2, $3, $4, $5, $6, $7, $8, $9)")
_INDEX = ("INSERT INTO tutoring.session_index (session_id, learner_id, status, updated_at, plan_id) VALUES ($1, $2, $3, $4, $5) "
          "ON CONFLICT (session_id) DO UPDATE SET status = EXCLUDED.status, updated_at = EXCLUDED.updated_at, plan_id = EXCLUDED.plan_id "
          "WHERE tutoring.session_index.learner_id = EXCLUDED.learner_id")


class PgStoreTx:
    """A transaction of the child's scope: `load`, `append`, `set_index` and `add_outbox` write nothing until `commit`; the block that
    holds it commits when it ends, and rolls back when it raises or when `rollback()` was called inside."""

    def __init__(self, unit: Unit, scope: LearnerScope) -> None:
        self._unit, self._scope = unit, scope

    @property
    def tx(self) -> Tx:
        return self._unit

    def load(self, session_id: str) -> tuple[StoredEvent, ...]:
        return tuple(_stored(session_id, row) for row in self._unit.fetch(_EVENTS, session_id))

    def append(self, session_id: str, learner_id: str, expected_version: int, events: Sequence[NewEvent]) -> tuple[StoredEvent, ...]:
        if learner_id != self._scope.child_id:
            raise PermissionError("a row is written for the scope's child only")
        last = self._unit.fetchrow("SELECT version, type_ref FROM tutoring.events WHERE session_id = $1 ORDER BY version DESC LIMIT 1",
                                   session_id)
        current = 0 if last is None else last["version"]
        if current != expected_version:
            raise StoreConflict("the stream moved")
        if last is not None and last["type_ref"] == "SessionClosed@v1":
            raise StoreConflict("nothing follows SessionClosed")
        added: list[StoredEvent] = []
        version, position, previous = expected_version, 0, None
        for item in events:
            version += 1
            encoded = encode_event(item.event)
            position = position + 1 if encoded.cmd_id == previous else 0  # the place of the event in its command
            previous = encoded.cmd_id
            try:
                self._unit.execute(_INSERT, session_id, version, item.event_id, encoded.cmd_id, position, learner_id, encoded.type_ref,
                                   encoded.at, encoded.payload)
            except CONFLICTS:
                raise StoreConflict("the stream moved or the command is already stored") from None
            added.append(StoredEvent(session_id, version, item.event_id, item.event))
        return tuple(added)

    def set_index(self, session_id: str, learner_id: str, status: str, at: datetime, plan_id: str) -> None:
        self._unit.execute(_INDEX, session_id, learner_id, status, at, plan_id)

    def add_outbox(self, topic: str, payload: Mapping[str, Any]) -> None:
        self._unit.execute("INSERT INTO tutoring.outbox (topic, payload) VALUES ($1, $2)", topic, json.loads(json.dumps(dict(payload))))

    def commit(self) -> None:
        _conflict(self._unit.commit)

    def rollback(self) -> None:
        self._unit.rollback()

    def __enter__(self) -> PgStoreTx:
        return self

    def __exit__(self, exc_type: Any, exc: Any, traceback: Any) -> None:
        if not self._unit.is_open:
            return
        if exc_type is None:
            self.commit()
        else:
            self.rollback()


class PgSessionStore:
    """`SessionStore` over PostgreSQL: a transaction per command in the child's scope, and reads in a short one of its own."""

    def __init__(self, db: Database, lock_timeout_s: float | None = LOCK_TIMEOUT_S) -> None:
        self._db, self._lock_timeout_s = db, lock_timeout_s

    def begin(self, scope: LearnerScope) -> PgStoreTx:
        """A transaction in the child's scope that waits for a row lock (the child gate's) at most `lock_timeout_s`: the database's own
        lock timeout is raised to the caller as the database object does (the family context's `LockTimeout`), and the turn graph reads a
        failure of a node as `stuck`, to be run again."""
        return PgStoreTx(self._db.begin(self._lock_timeout_s, scope=scope), scope)

    def read(self, scope: LearnerScope, session_id: str) -> tuple[StoredEvent, ...]:
        with self.begin(scope) as t:
            return t.load(session_id)

    def completed_plans(self, scope: LearnerScope) -> frozenset[str]:
        with self._db.begin(scope=scope) as unit:
            rows = unit.fetch("SELECT DISTINCT plan_id FROM tutoring.session_index WHERE learner_id = $1 AND status = 'Completed'",
                              scope.child_id)
        return frozenset(row["plan_id"] for row in rows)


class PgSessionIndex:
    """`SessionIndex` for the jobs that scan the sessions of every child: it reads through the cross-child role's policy, and only reads."""

    def __init__(self, db: Database, role: str = SWEEP_ROLE) -> None:
        self._db, self._role = db, role

    def with_status(self, status: str, updated_before: datetime) -> tuple[IndexRow, ...]:
        with self._db.begin(role=self._role) as unit:
            rows = unit.fetch("SELECT session_id, learner_id, status, updated_at, plan_id FROM tutoring.session_index "
                              "WHERE status = $1 AND updated_at < $2 ORDER BY updated_at, session_id", status, updated_before)
        return tuple(IndexRow(r["session_id"], r["learner_id"], r["status"], r["updated_at"], r["plan_id"]) for r in rows)


class PgCheckpoints:
    """`CheckpointStore` over PostgreSQL: the execution cursor of a session, replaced as a whole, in the child's scope."""

    def __init__(self, db: Database) -> None:
        self._db = db

    def load(self, scope: LearnerScope, session_id: str) -> dict[str, Any] | None:
        with self._db.begin(scope=scope) as unit:
            row = unit.fetchrow("SELECT state FROM tutoring.checkpoints WHERE session_id = $1", session_id)
        return None if row is None else _json(row["state"])

    def save(self, scope: LearnerScope, session_id: str, state: Mapping[str, Any]) -> None:
        with self._db.begin(scope=scope) as unit:
            unit.execute(
                "INSERT INTO tutoring.checkpoints (session_id, learner_id, state, updated_at) VALUES ($1, $2, $3, now()) "
                "ON CONFLICT (session_id) DO UPDATE SET state = EXCLUDED.state, updated_at = now() "
                "WHERE tutoring.checkpoints.learner_id = EXCLUDED.learner_id", session_id, scope.child_id,
                json.loads(json.dumps(dict(state))))

    def delete(self, scope: LearnerScope, session_id: str) -> bool:
        with self._db.begin(scope=scope) as unit:
            return unit.fetchval("DELETE FROM tutoring.checkpoints WHERE session_id = $1 RETURNING 1", session_id) is not None


class PgOutbox:
    """The outbox of this context as `005-safety`'s escalation commit and other co-transactions write to it: a row in the transaction of
    the caller (`tx` is the database's transaction, the child gate's `Tx`), relayed at least once (`add(tx, topic, payload)`)."""

    def add(self, tx: Any, topic: str, payload: Mapping[str, Any]) -> None:
        tx.execute("INSERT INTO tutoring.outbox (topic, payload) VALUES ($1, $2)", topic, json.loads(json.dumps(dict(payload))))


__all__ = [
    "CONFLICTS", "LOCK_TIMEOUT_S", "SWEEP_ROLE", "Database", "PgCheckpoints", "PgOutbox", "PgSessionIndex", "PgSessionStore", "PgStoreTx",
    "Unit",
]
