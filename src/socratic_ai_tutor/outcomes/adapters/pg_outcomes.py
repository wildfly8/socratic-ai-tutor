"""The PostgreSQL outcomes store (specs/008-outcomes plan.md; tables of `migrations/0001_outcomes.sql`), on asyncpg.

It has the semantics of `InMemoryOutcomesStore`, with the database's own locks and constraints doing the work the proofs assume
(invariants.md A1 to A3):

- the aggregates are rebuilt from `outcomes.event_log`, appended to at the position that was read (a concurrent writer of the same
  stream hits the primary key and its transaction fails, never both succeed) and never changed;
- `lock_register` and `lock_child` are row locks (`FOR UPDATE`, and `FOR SHARE` for a lesson's start), taken in the order register
  then child;
- the register's events are projected, in the same transaction, onto `outcomes.enrollment_state`, whose unique sequence number,
  fixed assignment and child-scoped row-level security are what a lesson's start, scoped to its child, reads the enrollment through;
- `app.role` ('ops' for the pilot's operations, empty for a child-scoped transaction) and `app.child_id` are set in the transaction,
  so that row-level security shows it what it may see (PLT-P2). `for_child` gives a store whose transactions are scoped to one
  child.

A snapshot is stored as the canonical text that was hashed, under that hash, which the database checks. Nothing here quotes a
child's data in an error.
"""

from __future__ import annotations

import json
from collections.abc import AsyncIterator, Awaitable, Callable, Sequence
from contextlib import asynccontextmanager
from typing import Any

import asyncpg

from socratic_ai_tutor.outcomes.application.ports import check_scope, scope_of
from socratic_ai_tutor.outcomes.domain import enrollment as E
from socratic_ai_tutor.outcomes.domain.canonical import canonical
from socratic_ai_tutor.outcomes.domain.claims import ClaimKey
from socratic_ai_tutor.outcomes.domain.exposure import ExposureLedger, SessionFact
from socratic_ai_tutor.outcomes.domain.rows import SnapshotTables
from socratic_ai_tutor.outcomes.domain.snapshot import Snapshot
from socratic_ai_tutor.shared.ids import require_id

from .codec import decode, decode_event, encode_event

Connect = Callable[[], Awaitable[asyncpg.Connection]]


class ConcurrencyError(RuntimeError):
    """Another transaction wrote the stream first."""


class _Transaction:
    def __init__(self, connection: asyncpg.Connection) -> None:
        self.connection = connection  # for neighbours that read in the same transaction (`001`'s session index)
        self._read_length: dict[str, int] = {}
        self._held_children: dict[str, bool] = {}
        self._holds_register = False

    async def read(self, stream: str) -> Sequence[Any]:
        rows = await self.connection.fetch(
            "SELECT type, payload::text AS payload FROM outcomes.event_log WHERE stream = $1 ORDER BY seq", stream)
        self._read_length[stream] = len(rows)
        return [decode_event(row["type"], json.loads(row["payload"])) for row in rows]

    async def append(self, stream: str, events: Sequence[object], *, child_id: str | None = None) -> None:
        if child_id is not None:
            require_id(child_id, "a child id")
        check_scope(stream, child_id)
        base = self._read_length.get(stream)
        if base is None:
            base = await self.connection.fetchval("SELECT coalesce(max(seq), 0) FROM outcomes.event_log WHERE stream = $1", stream)
        for number, event in enumerate(events, start=base + 1):
            tag, data = encode_event(event)
            await self.connection.execute(
                "INSERT INTO outcomes.event_log (stream, seq, scope, child_id, type, payload) VALUES ($1, $2, $3, $4, $5, $6::jsonb)",
                stream, number, scope_of(stream), child_id, tag, json.dumps(data, sort_keys=True))
            if stream.startswith("register:"):
                await self._project(event)
        self._read_length[stream] = base + len(events)

    async def _project(self, event: object) -> None:
        c = self.connection
        if isinstance(event, E.Enrolled):
            await c.execute(
                "INSERT INTO outcomes.enrollment_state "
                "(child_id, seq, participant_key, arm, stratum, consent_epoch, assent_at, enrolled_at, status) "
                "VALUES ($1, $2, $3, $4, $5, $6, $7, $8, 'Active')",
                event.child_id, event.seq, event.participant_key, event.arm, event.stratum, event.consent_epoch, event.assent_at, event.at)
        elif isinstance(event, E.Withdrawn):
            await c.execute(
                "UPDATE outcomes.enrollment_state SET status = 'Withdrawn', ended_at = $2, withdrawn_reason = $3 WHERE child_id = $1",
                event.child_id, event.at, event.reason)
        elif isinstance(event, E.DelayWindowOpened):
            await c.execute("UPDATE outcomes.enrollment_state SET window_opened_at = $2 WHERE child_id = $1", event.child_id, event.at)
        elif isinstance(event, E.EnrollmentCompleted):
            await c.execute("UPDATE outcomes.enrollment_state SET status = 'Completed', ended_at = $2 WHERE child_id = $1",
                            event.child_id, event.at)

    async def streams(self, prefix: str) -> Sequence[str]:
        rows = await self.connection.fetch(
            "SELECT DISTINCT stream FROM outcomes.event_log WHERE starts_with(stream, $1) ORDER BY stream", prefix)
        return [row["stream"] for row in rows]

    async def lock_register(self) -> None:
        if not self._holds_register:
            await self.connection.execute("INSERT INTO outcomes.register_lock (id) VALUES (1) ON CONFLICT DO NOTHING")
            await self.connection.fetchval("SELECT id FROM outcomes.register_lock WHERE id = 1 FOR UPDATE")
            self._holds_register = True

    async def lock_child(self, child_id: str, *, exclusive: bool) -> None:
        require_id(child_id, "a child id")
        held = self._held_children.get(child_id)
        if held is not None and (held or not exclusive):
            return
        if held is not None:
            raise RuntimeError("a transaction does not upgrade a shared lock of a child")
        await self.connection.execute("INSERT INTO outcomes.child_lock (child_id) VALUES ($1) ON CONFLICT DO NOTHING", child_id)
        mode = "UPDATE" if exclusive else "SHARE"
        await self.connection.fetchval(f"SELECT child_id FROM outcomes.child_lock WHERE child_id = $1 FOR {mode}", child_id)
        self._held_children[child_id] = exclusive

    async def enrollment_of(self, child_id: str) -> E.Enrollment | None:
        row = await self.connection.fetchrow("SELECT * FROM outcomes.enrollment_state WHERE child_id = $1", child_id)
        if row is None:
            return None
        return E.Enrollment(row["seq"], row["child_id"], row["participant_key"], row["arm"], row["stratum"], row["consent_epoch"],
                            row["assent_at"], row["enrolled_at"], E.EnrollmentStatus(row["status"]), row["window_opened_at"],
                            row["ended_at"], row["withdrawn_reason"])

    async def ledger(self, child_id: str) -> ExposureLedger:
        rows = await self.connection.fetch("SELECT * FROM outcomes.ledger_session WHERE child_id = $1 ORDER BY session_id", child_id)
        return ExposureLedger(tuple(
            SessionFact(r["session_id"], frozenset(ClaimKey.parse(label) for label in r["claims"]),
                        frozenset(ClaimKey.parse(label) for label in r["concealed"]), r["started_at"], r["closed_at"]) for r in rows))

    async def save_ledger(self, child_id: str, ledger: ExposureLedger) -> None:
        for fact in ledger.sessions:
            await self.connection.execute(
                "INSERT INTO outcomes.ledger_session (child_id, session_id, claims, concealed, started_at, closed_at) "
                "VALUES ($1, $2, $3, $4, $5, $6) "
                "ON CONFLICT (child_id, session_id) DO UPDATE SET claims = EXCLUDED.claims, concealed = EXCLUDED.concealed, "
                "started_at = EXCLUDED.started_at, closed_at = EXCLUDED.closed_at",
                child_id, fact.session_id, sorted(key.label for key in fact.claims), sorted(key.label for key in fact.concealed),
                fact.started_at, fact.closed_at)

    async def snapshot(self, snapshot_hash: str) -> Snapshot | None:
        row = await self.connection.fetchrow("SELECT * FROM outcomes.snapshot WHERE snapshot_hash = $1", snapshot_hash)
        if row is None:
            return None
        body = json.loads(row["content"])
        return Snapshot(row["protocol_hash"], row["taken_at"], decode(SnapshotTables, body["tables"]), row["snapshot_hash"])

    async def put_snapshot(self, snapshot: Snapshot) -> None:
        content = canonical({"protocol_hash": snapshot.protocol_hash, "tables": snapshot.tables})
        await self.connection.execute(
            "INSERT INTO outcomes.snapshot (snapshot_hash, protocol_hash, taken_at, content) VALUES ($1, $2, $3, $4) "
            "ON CONFLICT (snapshot_hash) DO NOTHING",
            snapshot.hash, snapshot.protocol_hash, snapshot.taken_at, content)


class PgOutcomesStore:
    """`connect` opens a connection for each transaction (a pool's `acquire` in the service)."""

    def __init__(self, connect: Connect, *, child_id: str | None = None) -> None:
        self._connect, self._child_id = connect, child_id

    def for_child(self, child_id: str) -> PgOutcomesStore:
        """A store whose transactions see what a transaction scoped to this child sees (and no register, no other child)."""
        return PgOutcomesStore(self._connect, child_id=require_id(child_id, "a child id"))

    @asynccontextmanager
    async def begin(self) -> AsyncIterator[_Transaction]:
        connection = await self._connect()
        try:
            async with connection.transaction():
                await connection.execute("SELECT set_config('app.role', $1, true), set_config('app.child_id', $2, true)",
                                         "" if self._child_id else "ops", self._child_id or "")
                yield _Transaction(connection)
        finally:
            await connection.close()

    async def purge_child(self, child_id: str) -> str:
        """family.deletion: the child's own rows go and the register keeps the enrollment under a tombstone (the migration's
        `purge_child`)."""
        connection = await self._connect()
        try:
            async with connection.transaction():
                await connection.execute("SELECT set_config('app.role', 'ops', true)")
                return str(await connection.fetchval("SELECT outcomes.purge_child($1)", require_id(child_id, "a child id")))
        finally:
            await connection.close()
