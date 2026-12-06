"""Cost accounting as a service: the recorder that stores what the gateway's ledger counted, and the export that `008-outcomes` reads
(specs/009-platform FR-PLT-13, T090; PLT-D14, PLT-D25).

A model's cost is *measured*: the gateway counts every call in its `UsageLedger`, `UsageRecorder.flush` writes what was counted since the
last flush, and the export sums it by local day, route and processor. What the gateway cannot measure (the speech, the notifications, the
infrastructure) is *entered* by an operator from an invoice, one figure for a day, a route, a processor and a category, which a corrected
invoice replaces. The export gives both as `CostLine`s in integer micro-dollars, the shape of `008`'s `CostRow`; a call of a model with no
price has no line, and `unpriced_calls` says how many there were, so that a total cannot look smaller than it is.

The recorder loses at most what the process had counted and not yet stored when it dies: the providers' invoices are what the export is
reconciled with (PLT-D14).
"""

from __future__ import annotations

import asyncio
import contextlib
from collections.abc import Sequence
from datetime import date, datetime
from typing import Protocol

from socratic_ai_tutor.shared.clock import Clock

from ..domain.costs import CATEGORY_MODEL, CostLine, UsageDay, UsageDelta, check_days, check_zone
from ..domain.telemetry import Level
from .model_gateway import UsageLedger
from .telemetry import Telemetry

__all__ = ["CostExporter", "EntryRefused", "EntryStore", "UsageRecorder", "UsageStore", "enter"]


class UsageStore(Protocol):
    async def add(self, deltas: Sequence[UsageDelta]) -> None:
        """Add the deltas to what is stored (the same hour, route, model and processor sum up), all or none."""

    async def days(self, start: date, end: date, zone: str) -> Sequence[UsageDay]:
        """The usage of the local days `start` to `end` inclusive, in `zone`, by day, route and processor, in that order."""


class EntryStore(Protocol):
    async def put(self, line: CostLine, now: datetime) -> None:
        """Keep `line` as the figure of its day, route, processor and category, replacing the one that was there."""

    async def between(self, start: date, end: date) -> Sequence[CostLine]:
        """The entered figures of the days `start` to `end` inclusive."""


class EntryRefused(ValueError):
    """An entered figure is refused (the model's own cost is not one an operator enters)."""


class UsageRecorder:
    """Stores what a ledger counted. Run `flush` on a schedule and once more when the process stops."""

    def __init__(self, ledger: UsageLedger, store: UsageStore, *, telemetry: Telemetry | None = None) -> None:
        self._ledger = ledger
        self._store = store
        self._telemetry = telemetry

    async def flush(self) -> int:
        """Write what was counted since the last flush and return the number of rows written. If the store fails (or the flush is cancelled)
        the counts go back to the ledger, to be written by the next flush with what is counted meanwhile, and the failure is raised."""
        deltas = self._ledger.drain()
        if not deltas:
            return 0
        try:
            await self._store.add(deltas)
        except BaseException:
            self._ledger.restore(deltas)
            raise
        return len(deltas)

    async def run_forever(self, stop: asyncio.Event, *, interval_s: float = 60.0) -> None:
        """Flush every `interval_s` seconds until `stop` is set, and once more as it stops, so that what was counted last is not lost. This
        is per-process work: every process has its own ledger. A store that is away is waited for (the counts stay in the ledger); nothing
        but `stop`, or a cancellation, ends the loop."""
        while True:
            with contextlib.suppress(TimeoutError):
                await asyncio.wait_for(stop.wait(), timeout=interval_s)
            try:
                await self.flush()
            except Exception as error:  # noqa: BLE001  (the loop must outlive a store that is away; the error is summarised, not read)
                if self._telemetry is not None:
                    self._telemetry.log(Level.ERROR, "unhandled.error", error=error, node="usage.recorder")
            if stop.is_set():
                return


async def enter(entries: EntryStore, clock: Clock, line: CostLine) -> None:
    """Enter a figure from an invoice. The model's own category is refused: the gateway measures it."""
    if line.category == CATEGORY_MODEL:
        raise EntryRefused("the model's cost is measured by the gateway, not entered")
    await entries.put(line, clock.now())


class CostExporter:
    """`008-outcomes`' `CostExports`: the cost lines of the operator's days. `zone` says whose days they are and has no default: the caller
    names it (PLT-Q20)."""

    def __init__(self, usage: UsageStore, entries: EntryStore, *, zone: str) -> None:
        check_zone(zone)
        self._usage, self._entries, self._zone = usage, entries, zone

    async def lines(self, start: date, end: date) -> tuple[CostLine, ...]:
        check_days(start, end)
        found = [
            CostLine(day.local_day, day.route, day.processor, CATEGORY_MODEL, day.totals.cost_micro_usd)
            for day in await self._usage.days(start, end, self._zone)
            if day.totals.cost_micro_usd
        ]
        found.extend(await self._entries.between(start, end))
        return tuple(sorted(found, key=lambda line: (line.local_day, line.route, line.processor, line.category)))

    async def unpriced_calls(self, start: date, end: date) -> int:
        """The replies in these days that came from a model with no price: counted, but in no line."""
        check_days(start, end)
        return sum(day.totals.unpriced_calls for day in await self._usage.days(start, end, self._zone))
