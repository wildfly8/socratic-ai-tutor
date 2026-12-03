"""The store of scheduled runs in memory: what a context's tests and a development run use in place of PostgreSQL, and the reference that
`tests/integration/platform/test_jobs_pg.py` holds the SQL to (specs/009-platform T052, PLT-D26)."""

from __future__ import annotations

from dataclasses import replace
from datetime import datetime, timedelta

from ..application.jobs import RunRecord

__all__ = ["MemoryJobStore"]


class MemoryJobStore:
    """`application.jobs.JobStore` over a dict keyed as the table is: job name and slot."""

    def __init__(self) -> None:
        self.runs: dict[tuple[str, datetime], RunRecord] = {}

    async def begin(self, name: str, slot: datetime, now: datetime, lease_s: float) -> int | None:
        found = self.runs.get((name, slot))
        if found is None:
            self.runs[(name, slot)] = RunRecord(name, slot, 1, now, None, "running", None, None)
            return 1
        retry_due = found.outcome == "retry" and found.next_attempt_at is not None and found.next_attempt_at <= now
        abandoned = found.outcome == "running" and found.started_at < now - timedelta(seconds=lease_s)
        if not (retry_due or abandoned):
            return None
        self.runs[(name, slot)] = RunRecord(name, slot, found.attempts + 1, now, None, "running", None, None)
        return found.attempts + 1

    async def end(
        self, name: str, slot: datetime, attempt: int, now: datetime, outcome: str, code: str | None, next_attempt_at: datetime | None
    ) -> None:
        found = self.runs.get((name, slot))
        if found is not None and found.outcome == "running" and found.attempts == attempt:
            self.runs[(name, slot)] = replace(found, finished_at=now, outcome=outcome, code=code, next_attempt_at=next_attempt_at)

    async def requeue(self, name: str, now: datetime) -> int:
        slots = [slot for (job, slot) in self.runs if job == name]
        if not slots:
            return 0
        latest = self.runs[(name, max(slots))]
        if latest.outcome != "failed":
            return 0
        self.runs[(name, latest.slot)] = replace(latest, outcome="retry", next_attempt_at=now)
        return 1

    async def recent(self, name: str | None, limit: int) -> list[RunRecord]:
        chosen = sorted((r for r in self.runs.values() if name is None or r.name == name), key=lambda r: r.name)
        return sorted(chosen, key=lambda r: (r.slot, r.started_at), reverse=True)[:limit]
