"""The cost export as other contexts use it (specs/009-platform FR-PLT-13, T090; PLT-D14, PLT-D25): the cost lines of a range of local days,
in integer micro-dollars, by route and processor, each with a category.

`008-outcomes` asks for exactly this through its port `CostExports.lines(start, end)` and maps a `CostLine` to its own `CostRow` (the fields
are the same, in another order). `model` lines are the gateway's measurement; `speech`, `notification`, `infrastructure` and any other
category are figures from the providers' invoices that an operator entered. A reply of a model with no price is in no line, and
`unpriced_calls` counts them, so that a cost per learner-month cannot look smaller than it is without anybody saying so.
"""

from __future__ import annotations

from datetime import date
from typing import Protocol

from socratic_ai_tutor.platform.domain.costs import CATEGORY_MODEL, DEFAULT_ZONE, CostLine

__all__ = ["CATEGORY_MODEL", "DEFAULT_ZONE", "CostExport", "CostLine"]


class CostExport(Protocol):
    async def lines(self, start: date, end: date) -> tuple[CostLine, ...]:
        """The cost lines of the local days `start` to `end` inclusive, by day, route, processor and category."""

    async def unpriced_calls(self, start: date, end: date) -> int:
        """How many replies in those days came from a model with no price: counted in the usage, in no line."""
