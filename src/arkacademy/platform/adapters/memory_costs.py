"""The cost stores in memory: what a context's tests and a development run use in place of PostgreSQL, and the reference that
`tests/integration/platform/test_costs_pg.py` holds the SQL to (specs/009-platform T090, PLT-D25)."""

from __future__ import annotations

from collections.abc import Sequence
from datetime import date, datetime

from ..domain.costs import CostLine, Totals, UsageDay, UsageDelta, check_days, usage_days

__all__ = ["MemoryEntryStore", "MemoryUsageStore"]


class MemoryUsageStore:
    """`UsageStore` over a dict, keyed as the table is: hour, route, model, processor."""

    def __init__(self) -> None:
        self.rows: dict[tuple[datetime, str, str, str], Totals] = {}

    async def add(self, deltas: Sequence[UsageDelta]) -> None:
        for item in deltas:
            key = (item.bucket, item.route, item.model, item.processor)
            self.rows[key] = self.rows.get(key, Totals()) + item.totals

    async def days(self, start: date, end: date, zone: str) -> list[UsageDay]:
        return usage_days((UsageDelta(*key, totals) for key, totals in self.rows.items()), start, end, zone)


class MemoryEntryStore:
    """`EntryStore` over a dict, keyed as the table is: day, route, processor, category."""

    def __init__(self) -> None:
        self.lines: dict[tuple[date, str, str, str], CostLine] = {}
        self.entered_at: dict[tuple[date, str, str, str], datetime] = {}

    async def put(self, line: CostLine, now: datetime) -> None:
        key = (line.local_day, line.route, line.processor, line.category)
        self.lines[key] = line
        self.entered_at[key] = now

    async def between(self, start: date, end: date) -> list[CostLine]:
        check_days(start, end)
        return [line for key, line in sorted(self.lines.items()) if start <= key[0] <= end]
