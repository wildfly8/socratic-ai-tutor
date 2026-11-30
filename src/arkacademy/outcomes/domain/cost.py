"""Unit economics: the product's variable cost per active learner-month (specs/008-outcomes FR-OUT-13, OUT-D13, SC-OUT-9; T038).

The cost comes from the platform's cost exports by route and processor (`009` PLT-D14), through a port; this module is the pure
arithmetic over them, in integer micro-dollars (one cent is 10 000 micro-dollars), so nothing is rounded.

*Active learner-month* (OUT-D18): a learner-month is a block of 30 days counted from the first day of the teaching window, and a
learner is active in a block in which they completed at least one lesson. A learner who completed a lesson in a block is one
active learner-month however many lessons they had (the price is monthly); the cost of a block is every attributable cost of the
pilot divided by the active learner-months, and its ceiling is a share of the target monthly price. Only the categories that are
the product's own variable cost count (model, speech, infrastructure); any other line is reported, not counted.
"""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass
from datetime import date
from fractions import Fraction

from .rows import CostRow, EndKind, LessonRow

MONTH_DAYS = 30
MICRO_USD_PER_CENT = 10_000
ATTRIBUTABLE = frozenset({"model", "speech", "infrastructure"})


@dataclass(frozen=True)
class UnitCost:
    attributable_micro_usd: int
    excluded_micro_usd: int
    active_learner_months: int
    completed_lessons: int
    per_learner_month_micro_usd: Fraction
    per_completed_lesson_micro_usd: Fraction  # there is one whenever there is an active learner-month: that is a completed lesson
    share_of_price: Fraction  # the cost per active learner-month as a share of the target monthly price


def active_learner_months(lessons: Iterable[LessonRow], teaching_start: date) -> int:
    """The number of distinct (learner, 30-day block) pairs with a completed lesson."""
    blocks = {(row.participant_key, (row.local_day - teaching_start).days // MONTH_DAYS)
              for row in lessons if row.end_kind is EndKind.COMPLETED}
    return len(blocks)


def unit_cost(
    costs: Iterable[CostRow], lessons: Iterable[LessonRow], teaching_start: date, target_monthly_price_cents: int
) -> UnitCost | None:
    """The unit cost, or none when there is no active learner-month to divide by (a share without a denominator is none)."""
    rows, lines = tuple(lessons), tuple(costs)
    months = active_learner_months(rows, teaching_start)
    if months == 0 or target_monthly_price_cents < 1:
        return None
    attributable = sum(c.amount_micro_usd for c in lines if c.category in ATTRIBUTABLE)
    everything = sum(c.amount_micro_usd for c in lines)
    completed = sum(1 for row in rows if row.end_kind is EndKind.COMPLETED)
    per_month = Fraction(attributable, months)
    return UnitCost(attributable, everything - attributable, months, completed, per_month,
                    Fraction(attributable, completed),
                    per_month / (target_monthly_price_cents * MICRO_USD_PER_CENT))
