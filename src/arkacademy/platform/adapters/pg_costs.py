"""The cost stores in PostgreSQL (specs/009-platform FR-PLT-13, T090; PLT-D14, PLT-D25): the gateway's usage added by the hour and read by
local day, and the figures an operator enters from invoices. The tables are `public.model_usage` and `public.cost_entries`
(`migrations/0003_platform_costs.sql`).

Each call takes a connection from `connect` and gives it back, so that a connection the database dropped is replaced by the next call.
Everything read is ordered by the byte order of the names (`COLLATE "C"`), which is the order of the in-memory reference, so that the two
answer alike whatever the database's own collation is.
"""

from __future__ import annotations

from collections.abc import Awaitable, Callable, Sequence
from dataclasses import astuple
from datetime import date, datetime
from typing import Any

from ..domain.costs import CostLine, Totals, UsageDay, UsageDelta, check_days, check_zone
from .pg_connect import borrowed

__all__ = ["PgCostEntries", "PgUsageStore"]

_ADD = """
INSERT INTO public.model_usage AS u
    (bucket, route, model, processor, calls, failures, input_tokens, output_tokens, cache_read_tokens, cache_write_tokens, cost_micro_usd,
     unpriced_calls)
VALUES ($1, $2, $3, $4, $5, $6, $7, $8, $9, $10, $11, $12)
ON CONFLICT (bucket, route, model, processor) DO UPDATE
   SET calls = u.calls + EXCLUDED.calls, failures = u.failures + EXCLUDED.failures,
       input_tokens = u.input_tokens + EXCLUDED.input_tokens, output_tokens = u.output_tokens + EXCLUDED.output_tokens,
       cache_read_tokens = u.cache_read_tokens + EXCLUDED.cache_read_tokens,
       cache_write_tokens = u.cache_write_tokens + EXCLUDED.cache_write_tokens,
       cost_micro_usd = u.cost_micro_usd + EXCLUDED.cost_micro_usd, unpriced_calls = u.unpriced_calls + EXCLUDED.unpriced_calls
"""
_DAYS = """
SELECT (bucket AT TIME ZONE $3::text)::date AS local_day, route, processor,
       sum(calls)::bigint AS calls, sum(failures)::bigint AS failures, sum(input_tokens)::bigint AS input_tokens,
       sum(output_tokens)::bigint AS output_tokens, sum(cache_read_tokens)::bigint AS cache_read_tokens,
       sum(cache_write_tokens)::bigint AS cache_write_tokens, sum(cost_micro_usd)::bigint AS cost_micro_usd,
       sum(unpriced_calls)::bigint AS unpriced_calls
  FROM public.model_usage
 WHERE (bucket AT TIME ZONE $3::text)::date BETWEEN $1 AND $2
 GROUP BY 1, route, processor
 ORDER BY 1, route COLLATE "C", processor COLLATE "C"
"""
_PUT = """
INSERT INTO public.cost_entries (local_day, route, processor, category, amount_micro_usd, entered_at)
VALUES ($1, $2, $3, $4, $5, $6)
ON CONFLICT (local_day, route, processor, category) DO UPDATE
   SET amount_micro_usd = EXCLUDED.amount_micro_usd, entered_at = EXCLUDED.entered_at
"""
_BETWEEN = """
SELECT local_day, route, processor, category, amount_micro_usd
  FROM public.cost_entries
 WHERE local_day BETWEEN $1 AND $2
 ORDER BY local_day, route COLLATE "C", processor COLLATE "C", category COLLATE "C"
"""

Connect = Callable[[], Awaitable[Any]]
Release = Callable[[Any], Awaitable[None]]


class PgUsageStore:
    """`application.costs.UsageStore` over asyncpg."""

    def __init__(self, connect: Connect, release: Release | None = None) -> None:
        self._connect, self._release = connect, release

    async def add(self, deltas: Sequence[UsageDelta]) -> None:
        if not deltas:
            return
        rows = [(d.bucket, d.route, d.model, d.processor, *astuple(d.totals)) for d in deltas]
        async with borrowed(self._connect, self._release) as connection, connection.transaction():
            await connection.executemany(_ADD, rows)

    async def days(self, start: date, end: date, zone: str) -> list[UsageDay]:
        check_days(start, end)
        check_zone(zone)
        async with borrowed(self._connect, self._release) as connection:
            found = await connection.fetch(_DAYS, start, end, zone)
        return [
            UsageDay(r["local_day"], r["route"], r["processor"], Totals(
                r["calls"], r["failures"], r["input_tokens"], r["output_tokens"], r["cache_read_tokens"], r["cache_write_tokens"],
                r["cost_micro_usd"], r["unpriced_calls"]))
            for r in found
        ]


class PgCostEntries:
    """`application.costs.EntryStore` over asyncpg."""

    def __init__(self, connect: Connect, release: Release | None = None) -> None:
        self._connect, self._release = connect, release

    async def put(self, line: CostLine, now: datetime) -> None:
        async with borrowed(self._connect, self._release) as connection:
            await connection.execute(_PUT, line.local_day, line.route, line.processor, line.category, line.amount_micro_usd, now)

    async def between(self, start: date, end: date) -> list[CostLine]:
        check_days(start, end)
        async with borrowed(self._connect, self._release) as connection:
            found = await connection.fetch(_BETWEEN, start, end)
        return [CostLine(r["local_day"], r["route"], r["processor"], r["category"], r["amount_micro_usd"]) for r in found]
