"""The PostgreSQL stores of the evaluation context, on asyncpg (tables of `migrations/0001_evaluation.sql`).

`PgEventStore` is the append-only change log of every aggregate. The primary key `(stream_kind, stream_id, version)` is the optimistic
concurrency of `EventStore`: an append inserts versions `expected + 1 ...` in one transaction, and of two writers that decided on the
same version one insert violates the key and gets `VersionConflict`. The triggers of the migration refuse what the aggregates refuse
(an edit of a frozen version, anything after a verdict, an item after a benchmark's conclusion), so a defect above cannot write it.
`PgVerdictStore` holds the signed verdicts by run, read by digest: a run has one, and a second, different verdict is refused by the
key (EVL-P1 S1). Nothing here quotes an event's data in an error: the database's own error passes up as asyncpg raised it.
"""

from __future__ import annotations

import json
from collections.abc import Awaitable, Callable, Sequence
from datetime import datetime

import asyncpg

from socratic_ai_tutor.evaluation.application.ports import STREAM_KINDS, StreamId, VerdictConflict, VersionConflict
from socratic_ai_tutor.evaluation.domain.events import Event
from socratic_ai_tutor.evaluation.domain.release import SignedVerdict, Verdict

Connect = Callable[[], Awaitable[asyncpg.Connection]]
"""Opens a connection for one operation (a pool's `acquire` in the service)."""


class PgEventStore:
    def __init__(self, connect: Connect) -> None:
        self._connect = connect

    async def load(self, stream: StreamId) -> tuple[tuple[Event, ...], int]:
        connection = await self._connect()
        try:
            rows = await connection.fetch(
                "SELECT event_type, payload::text AS payload FROM evaluation.events WHERE stream_kind = $1 AND stream_id = $2 "
                "ORDER BY version", stream.kind, stream.id)
        finally:
            await connection.close()
        return tuple(Event(row["event_type"], json.loads(row["payload"])) for row in rows), len(rows)

    async def append(self, stream: StreamId, expected_version: int, events: Sequence[Event], at: datetime) -> None:
        if stream.kind not in STREAM_KINDS:
            raise ValueError("a stream has a known kind")
        connection = await self._connect()
        try:
            async with connection.transaction():
                current = await connection.fetchval(
                    "SELECT coalesce(max(version), 0) FROM evaluation.events WHERE stream_kind = $1 AND stream_id = $2",
                    stream.kind, stream.id)
                if current != expected_version:
                    raise VersionConflict("the stream moved")
                for offset, event in enumerate(events, start=1):
                    await connection.execute(
                        "INSERT INTO evaluation.events (stream_kind, stream_id, version, event_type, payload, at) "
                        "VALUES ($1, $2, $3, $4, $5::jsonb, $6)",
                        stream.kind, stream.id, expected_version + offset, event.type, json.dumps(event.data), at)
        except asyncpg.UniqueViolationError:
            raise VersionConflict("another writer appended first") from None
        except asyncpg.CheckViolationError:
            # A rule of the aggregates, refused by a trigger. If the stream moved since the decision, the rule was broken by the
            # other writer's append (a verdict that is now final): that is a lost race, and a retry decides again on fresh state.
            # If it did not move, the writer bypassed its aggregate: the violation is its own.
            moved = await connection.fetchval(
                "SELECT coalesce(max(version), 0) FROM evaluation.events WHERE stream_kind = $1 AND stream_id = $2", stream.kind, stream.id)
            if moved != expected_version:
                raise VersionConflict("the stream moved before the append") from None
            raise
        finally:
            await connection.close()

    async def stream_ids(self, kind: str) -> tuple[str, ...]:
        connection = await self._connect()
        try:
            rows = await connection.fetch(
                "SELECT stream_id FROM evaluation.events WHERE stream_kind = $1 AND version = 1 ORDER BY stream_id", kind)
        finally:
            await connection.close()
        return tuple(row["stream_id"] for row in rows)


class PgVerdictStore:
    def __init__(self, connect: Connect) -> None:
        self._connect = connect

    async def publish(self, signed: SignedVerdict) -> None:
        verdict = signed.verdict
        connection = await self._connect()
        try:
            stored = await connection.fetchrow(
                "SELECT payload::text AS payload, signature FROM evaluation.verdicts WHERE run_id = $1", verdict.run_id)
            if stored is not None:
                if json.loads(stored["payload"]) == verdict.to_data() and stored["signature"] == signed.signature:
                    return
                raise VerdictConflict("a run has one verdict")
            try:
                await connection.execute(
                    "INSERT INTO evaluation.verdicts (run_id, build_digest, result, payload, signature, issued_at) "
                    "VALUES ($1, $2, $3, $4::jsonb, $5, $6)",
                    verdict.run_id, verdict.build_digest, verdict.result, json.dumps(verdict.to_data()), signed.signature,
                    verdict.issued_at)
            except asyncpg.UniqueViolationError:
                raise VerdictConflict("a run has one verdict") from None
        finally:
            await connection.close()

    async def for_digest(self, digest: str) -> tuple[SignedVerdict, ...]:
        connection = await self._connect()
        try:
            rows = await connection.fetch(
                "SELECT payload::text AS payload, signature FROM evaluation.verdicts WHERE build_digest = $1 ORDER BY issued_at, run_id",
                digest)
        finally:
            await connection.close()
        return tuple(SignedVerdict(Verdict.from_data(json.loads(row["payload"])), row["signature"]) for row in rows)
