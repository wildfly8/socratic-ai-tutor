"""The store of scheduled runs in PostgreSQL (specs/009-platform FR-PLT-15, T052; PLT-D26): the table `public.job_runs`
(`migrations/0004_platform_jobs.sql`), whose primary key (job, slot) is how processes agree that one of them runs a slot.

Each call takes a connection from `connect` and gives it back, so that a connection the database dropped is replaced by the next call.
`begin` is one statement: the insert is the claim, and the `ON CONFLICT` clause takes over only a run whose retry is due or whose
lease is over, so that two processes that begin the same slot at the same instant are told apart by the table, whatever their clocks
say.
"""

from __future__ import annotations

from collections.abc import Awaitable, Callable
from datetime import datetime
from typing import Any

from ..application.jobs import RunRecord
from .pg_connect import borrowed

__all__ = ["PgJobStore"]

_BEGIN = """
INSERT INTO public.job_runs AS r (name, slot, attempts, started_at, outcome)
VALUES ($1, $2, 1, $3, 'running')
ON CONFLICT (name, slot) DO UPDATE
   SET attempts = r.attempts + 1, started_at = $3, finished_at = NULL, outcome = 'running', code = NULL, next_attempt_at = NULL
 WHERE (r.outcome = 'retry' AND r.next_attempt_at <= $3)
    OR (r.outcome = 'running' AND r.started_at < $3 - make_interval(secs => $4::double precision))
RETURNING attempts
"""
_END = """
UPDATE public.job_runs SET finished_at = $4, outcome = $5, code = $6, next_attempt_at = $7
 WHERE name = $1 AND slot = $2 AND attempts = $3 AND outcome = 'running'
"""
_REQUEUE = """
UPDATE public.job_runs SET outcome = 'retry', next_attempt_at = $2
 WHERE name = $1 AND outcome = 'failed' AND slot = (SELECT max(slot) FROM public.job_runs WHERE name = $1)
"""
_RECENT = """
SELECT name, slot, attempts, started_at, finished_at, outcome, code, next_attempt_at
  FROM public.job_runs
 WHERE ($1::text IS NULL OR name = $1)
 ORDER BY slot DESC, started_at DESC, name COLLATE "C"
 LIMIT $2
"""

Connect = Callable[[], Awaitable[Any]]
Release = Callable[[Any], Awaitable[None]]


class PgJobStore:
    """`application.jobs.JobStore` over asyncpg."""

    def __init__(self, connect: Connect, release: Release | None = None) -> None:
        self._connect, self._release = connect, release

    async def begin(self, name: str, slot: datetime, now: datetime, lease_s: float) -> int | None:
        async with borrowed(self._connect, self._release) as connection:
            attempt = await connection.fetchval(_BEGIN, name, slot, now, lease_s)
        return None if attempt is None else int(attempt)

    async def end(
        self, name: str, slot: datetime, attempt: int, now: datetime, outcome: str, code: str | None, next_attempt_at: datetime | None
    ) -> None:
        async with borrowed(self._connect, self._release) as connection:
            await connection.execute(_END, name, slot, attempt, now, outcome, code, next_attempt_at)

    async def requeue(self, name: str, now: datetime) -> int:
        async with borrowed(self._connect, self._release) as connection:
            done = await connection.execute(_REQUEUE, name, now)
        return int(done.rpartition(" ")[2])  # "UPDATE 1"

    async def recent(self, name: str | None, limit: int) -> list[RunRecord]:
        async with borrowed(self._connect, self._release) as connection:
            found = await connection.fetch(_RECENT, name, limit)
        return [
            RunRecord(r["name"], r["slot"], r["attempts"], r["started_at"], r["finished_at"], r["outcome"], r["code"], r["next_attempt_at"])
            for r in found
        ]
