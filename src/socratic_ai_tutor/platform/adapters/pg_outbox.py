"""The PostgreSQL store of the outbox relay (specs/009-platform T011, FR-PLT-10).

`claim` opens a transaction and selects the oldest outbox row of the registered topics that has a handler due, `FOR UPDATE SKIP LOCKED`:
a row another relay holds is skipped, not waited for, so any number of relays share a table. What the relay then records (the state
of each handler, a dead letter, the row's own done column) is written in that same transaction, so it commits together or not at all,
and a crash anywhere in between leaves the row as it was, to be delivered again (at least once).

The relay's state is `public.outbox_deliveries` and `public.outbox_dead_letters` (`adapters/migrations/0001_platform.sql`); the rows
of a context's outbox are read and their done column set, nothing else is written to a context's schema.
"""

from __future__ import annotations

import contextlib
import json
from collections.abc import AsyncIterator, Awaitable, Callable, Collection, Mapping
from contextlib import asynccontextmanager
from datetime import datetime
from typing import Any

from socratic_ai_tutor.platform.application.relay import HandlerState
from socratic_ai_tutor.platform.contracts.outbox import OutboxRow
from socratic_ai_tutor.platform.domain.outbox import OutboxSource

__all__ = ["PgRelayStore", "claim_sql"]

_STATES = "SELECT handler, status, attempts, next_attempt_at FROM public.outbox_deliveries WHERE source = $1 AND row_id = $2"
_MARK = """
INSERT INTO public.outbox_deliveries (source, row_id, handler, status, attempts, next_attempt_at, last_code, updated_at)
VALUES ($1, $2, $3, $4, $5, $6, $7, $8)
ON CONFLICT (source, row_id, handler) DO UPDATE
   SET status = EXCLUDED.status, attempts = EXCLUDED.attempts, next_attempt_at = EXCLUDED.next_attempt_at,
       last_code = EXCLUDED.last_code, updated_at = EXCLUDED.updated_at
"""
_DEAD = (
    "INSERT INTO public.outbox_dead_letters (source, row_id, handler, topic, attempts, code, dead_at) "
    "VALUES ($1, $2, $3, $4, $5, $6, $7)"
)


def claim_sql(source: OutboxSource) -> str:
    """The query that takes the next row: not done, of a registered topic, never tried or with a handler whose time has come."""
    created = f"o.{source.created_column}" if source.created_column else "NULL::timestamptz"
    key, topic, payload, done = source.id_column, source.topic_column, source.payload_column, source.done_column
    return f"""
SELECT o.{key} AS raw_id, o.{key}::text AS row_id, o.{topic} AS topic, o.{payload}::text AS payload, {created} AS created_at
  FROM {source.table} o
 WHERE o.{done} IS NULL
   AND o.{topic} = ANY($1::text[])
   AND (NOT EXISTS (SELECT 1 FROM public.outbox_deliveries d WHERE d.source = $2 AND d.row_id = o.{key}::text)
        OR EXISTS (SELECT 1 FROM public.outbox_deliveries d
                    WHERE d.source = $2 AND d.row_id = o.{key}::text AND d.status = 'pending' AND d.next_attempt_at <= $3))
 ORDER BY o.{key}
   FOR UPDATE OF o SKIP LOCKED
 LIMIT 1
"""


def _payload(text: str | None) -> object:
    try:
        return json.loads(text) if text is not None else None
    except ValueError:
        return None  # not JSON at all: the relay gives up on it as malformed


class _Claim:
    def __init__(
        self, connection: Any, source: OutboxSource, record: Mapping[str, Any], states: Mapping[str, HandlerState], now: datetime
    ) -> None:
        self._connection, self._source, self._record, self._now = connection, source, record, now
        self._states = states
        self._row = OutboxRow(source.name, record["row_id"], record["topic"], _payload(record["payload"]), 1, record["created_at"])  # type: ignore[arg-type]

    @property
    def row(self) -> OutboxRow:
        return self._row

    @property
    def states(self) -> Mapping[str, HandlerState]:
        return self._states

    async def mark(self, handler: str, state: HandlerState, code: str | None) -> None:
        await self._connection.execute(
            _MARK, self._source.name, self._row.row_id, handler, state.status, state.attempts, state.next_attempt_at, code, self._now)
        if state.status == "dead":
            await self._connection.execute(
                _DEAD, self._source.name, self._row.row_id, handler, self._row.topic, state.attempts, code or "unknown", self._now)

    async def finish(self) -> None:
        source = self._source
        await self._connection.execute(
            f"UPDATE {source.table} SET {source.done_column} = $2 WHERE {source.id_column} = $1", self._record["raw_id"], self._now
        )


class PgRelayStore:
    """`RelayStore` over asyncpg. `connect` gives one connection per claim, which the store closes (or hands to `release`)."""

    def __init__(
        self, connect: Callable[[], Awaitable[Any]], release: Callable[[Any], Awaitable[None]] | None = None
    ) -> None:
        self._connect = connect
        self._release = release

    @asynccontextmanager
    async def claim(self, source: OutboxSource, topics: Collection[str], now: datetime) -> AsyncIterator[_Claim | None]:
        connection = await self._connect()
        try:
            async with connection.transaction():
                record = await connection.fetchrow(claim_sql(source), list(topics), source.name, now)
                if record is None:
                    yield None
                    return
                rows = await connection.fetch(_STATES, source.name, record["row_id"])
                states = {r["handler"]: HandlerState(r["status"], r["attempts"], r["next_attempt_at"]) for r in rows}
                yield _Claim(connection, source, record, states, now)
        finally:
            with contextlib.suppress(Exception):
                if self._release is not None:
                    await self._release(connection)
                else:
                    await connection.close()
