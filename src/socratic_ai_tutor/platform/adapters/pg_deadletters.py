"""The dead letters in PostgreSQL (specs/009-platform T044, FR-PLT-10, PLT-D20): which deliveries are dead now, and putting one back.

`public.outbox_dead_letters` is a history: each burial is a row, and a delivery that was put back and died again has two. What is dead
*now* is a delivery whose state in `public.outbox_deliveries` is `dead`, shown with its latest burial. Putting one back is one
transaction that takes the same locks in the same order as the relay (the context's outbox row first, then the delivery state), so a
relay that is delivering the row and an operator who is putting it back wait for each other and cannot deadlock: the delivery becomes
`pending` and due, with the attempts of a fresh start (1, the delivery that failed), and the row's done column is cleared so that the
relay's claim sees the row again. The payload is never read. Connect as the schema owner (`SOCRATIC_AI_TUTOR_DATABASE_URL`), not as the
application's role.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from datetime import datetime
from typing import Any

from socratic_ai_tutor.platform.application.deadletters import DeadLetter
from socratic_ai_tutor.platform.domain.outbox import OutboxSource

__all__ = ["PgDeadLetters"]

_DEAD = """
SELECT l.id, l.source, l.row_id, l.handler, l.topic, l.attempts, l.code, l.dead_at
  FROM public.outbox_dead_letters l
  JOIN public.outbox_deliveries d
    ON d.source = l.source AND d.row_id = l.row_id AND d.handler = l.handler AND d.status = 'dead'
 WHERE l.id = (SELECT max(m.id) FROM public.outbox_dead_letters m
                WHERE m.source = l.source AND m.row_id = l.row_id AND m.handler = l.handler)
   AND ($1::text IS NULL OR l.source = $1)
 ORDER BY l.id
"""
_PUT_BACK = """
UPDATE public.outbox_deliveries
   SET status = 'pending', attempts = 1, next_attempt_at = $4, updated_at = $4
 WHERE source = $1 AND row_id = $2 AND handler = $3 AND status = 'dead'
"""


class PgDeadLetters:
    """`DeadLetterStore` over one asyncpg connection. `sources` says how an outbox table names its columns when it is not the standard
    table of `outbox_ddl` (the same `OutboxSource` the relay was given)."""

    def __init__(self, connection: Any, sources: Mapping[str, OutboxSource] | None = None) -> None:
        self._connection = connection
        self._sources = dict(sources or {})

    def _source(self, name: str) -> OutboxSource:
        return self._sources.get(name) or OutboxSource(name)

    async def dead(self, source: str | None) -> Sequence[DeadLetter]:
        rows = await self._connection.fetch(_DEAD, source)
        return [
            DeadLetter(r["id"], r["source"], r["row_id"], r["handler"], r["topic"], r["attempts"], r["code"], r["dead_at"]) for r in rows
        ]

    async def requeue(self, letter: DeadLetter, now: datetime) -> bool:
        table = self._source(letter.source)
        async with self._connection.transaction():
            row = table.id_column
            held = await self._connection.fetchval(f"SELECT 1 FROM {table.table} WHERE {row}::text = $1 FOR UPDATE", letter.row_id)
            if held is None:  # purged since: nothing to deliver
                return False
            status = await self._connection.execute(_PUT_BACK, letter.source, letter.row_id, letter.handler, now)
            if status.rsplit(" ", 1)[-1] != "1":  # not dead any more: someone put it back first
                return False
            await self._connection.execute(f"UPDATE {table.table} SET {table.done_column} = NULL WHERE {row}::text = $1", letter.row_id)
            return True
