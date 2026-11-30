"""Cost lines, without any I/O: what the model gateway used in each hour, the local day an hour belongs to, and the lines that
`008-outcomes` divides by its active learner-months (specs/009-platform FR-PLT-13, T090; PLT-D14, PLT-D25).

The gateway counts every call in a `UsageLedger`, and the ledger hands over what it counted as **deltas**: one per (hour, route, model,
processor), the hour being the instant's hour at UTC. A store adds them up (a delta is added, never replaced, so that several processes
write one table), and a day's cost is the sum of the hours that fall in that day *in the pilot's zone*, so the same rows answer for Korea's
days and for any other zone. An hour is counted to the day it starts in: exact for a zone whose offset is a whole number of hours, as
Korea's is; a half-hour zone would put the half hour that crosses midnight on the earlier day.

Only counts, sums, route names and processor names are here: no prompt, no reply, no child.

Pure: the standard library only.
"""

from __future__ import annotations

import re
from collections.abc import Iterable
from dataclasses import astuple, dataclass
from datetime import UTC, date, datetime, timedelta
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from .outbox import is_code

__all__ = [
    "CATEGORY_MODEL",
    "DEFAULT_ZONE",
    "UNKNOWN",
    "CostLine",
    "Totals",
    "UsageDay",
    "UsageDelta",
    "check_days",
    "check_zone",
    "clean_key",
    "hour_bucket",
    "local_day_of",
    "micro_usd_of",
    "usage_days",
    "usd_text",
]

CATEGORY_MODEL = "model"
"""The category of the lines the gateway's own usage gives; any other category is a figure from an invoice, entered by an operator."""

VARIABLE_CATEGORIES = ("model", "speech", "infrastructure")
"""What `008-outcomes` counts as the product's variable cost (OUT-D13); any other category is reported and not counted."""

DEFAULT_ZONE = "Asia/Seoul"
"""The pilot's families live in Korea, whose days are at UTC+9 all year (`008` data model: local days in Korea)."""

UNKNOWN = "unknown"
MAX_TEXT = 80


@dataclass(frozen=True)
class Totals:
    calls: int = 0
    failures: int = 0
    input_tokens: int = 0
    output_tokens: int = 0
    cache_read_tokens: int = 0
    cache_write_tokens: int = 0
    cost_micro_usd: int = 0
    unpriced_calls: int = 0  # replies of a model with no price: their cost is unknown, not zero

    def __add__(self, other: Totals) -> Totals:
        return Totals(*(a + b for a, b in zip(astuple(self), astuple(other), strict=True)))


# --- time ---------------------------------------------------------------------------------------------------------------------


def hour_bucket(at: datetime) -> datetime:
    """The hour at UTC that `at` falls in, as the instant it starts."""
    if not isinstance(at, datetime) or at.utcoffset() is None:
        raise ValueError("a time has a zone")
    return at.astimezone(UTC).replace(minute=0, second=0, microsecond=0)


def check_zone(zone: str) -> ZoneInfo:
    """The time zone named `zone` (`Asia/Seoul`, the pilot's, is what the exports default to)."""
    if isinstance(zone, str):
        try:
            return ZoneInfo(zone)
        except (ZoneInfoNotFoundError, ValueError):
            pass
    raise ValueError("a zone is the name of a time zone, such as Asia/Seoul")


def local_day_of(bucket: datetime, zone: str) -> date:
    """The day, in `zone`, that the hour starting at `bucket` starts in."""
    return bucket.astimezone(check_zone(zone)).date()


# --- what is counted and what is exported ----------------------------------------------------------------------------------------


def _text(value: object) -> bool:
    return isinstance(value, str) and len(value.strip()) > 0 and len(value) <= MAX_TEXT and value.isprintable()


@dataclass(frozen=True)
class CostLine:
    """One figure of cost: a day, the route and the processor it was spent on, its category and an amount in integer micro-dollars. This is
    what `008-outcomes`' port `CostExports.lines` asks for (its `CostRow`); `model` lines are the gateway's measurement, the others are
    entered from the providers' invoices."""

    local_day: date
    route: str
    processor: str
    category: str
    amount_micro_usd: int

    def __post_init__(self) -> None:
        if type(self.local_day) is not date:  # a datetime is a date too, and is not a day
            raise ValueError("a cost line is of a day")
        if not is_code(self.route):
            raise ValueError("a route is a code name")
        if not _text(self.processor):
            raise ValueError("a processor is a short text")
        if not is_code(self.category):
            raise ValueError("a category is a code name")
        if type(self.amount_micro_usd) is not int or self.amount_micro_usd < 0:
            raise ValueError("an amount is a count of micro-dollars")


@dataclass(frozen=True)
class UsageDelta:
    """What one route and model used in one hour, through one processor (`model` is empty for a failed call, which names none)."""

    bucket: datetime
    route: str
    model: str
    processor: str
    totals: Totals

    def __post_init__(self) -> None:
        bucket = self.bucket
        on_the_hour = isinstance(bucket, datetime) and bucket == bucket.replace(minute=0, second=0, microsecond=0)
        if not (on_the_hour and bucket.utcoffset() == timedelta(0)):
            raise ValueError("a bucket is an hour at UTC")
        if not is_code(self.route):
            raise ValueError("a route is a code name")
        if self.model and not is_code(self.model):
            raise ValueError("a model is a code name or empty")
        if not _text(self.processor):
            raise ValueError("a processor is a short text")
        if not (isinstance(self.totals, Totals) and all(n >= 0 for n in astuple(self.totals))):
            raise ValueError("usage is counts that are not negative")


def clean_key(route: str, model: str, processor: str) -> tuple[str, str, str]:
    """The route, the model and the processor as the usage tables hold them. What a table cannot hold (a model name longer than a code
    name, a processor named with a line break) is tidied or filed under `unknown` and never refused: a cost that cannot be named is still
    a cost, and a refusal would turn a counted call into a failed one."""
    tidy = " ".join(processor.split())[:MAX_TEXT].strip() if isinstance(processor, str) else ""
    return (
        route if is_code(route) else UNKNOWN,
        model if model == "" or is_code(model) else UNKNOWN,
        tidy if _text(tidy) else UNKNOWN,
    )


@dataclass(frozen=True)
class UsageDay:
    """A local day's usage of one route through one processor, all models and all hours of it summed."""

    local_day: date
    route: str
    processor: str
    totals: Totals


def check_days(start: date, end: date) -> None:
    """The days asked for run from `start` to `end` inclusive and never backwards."""
    if start > end:
        raise ValueError("the first day is not after the last")


def usage_days(deltas: Iterable[UsageDelta], start: date, end: date, zone: str) -> list[UsageDay]:
    """The deltas summed by local day, route and processor for the days from `start` to `end` inclusive, in that order. The PostgreSQL store
    does the same in SQL, and a test holds the two to one answer."""
    check_days(start, end)
    where = check_zone(zone)
    sums: dict[tuple[date, str, str], Totals] = {}
    for item in deltas:
        day = item.bucket.astimezone(where).date()
        if start <= day <= end:
            key = (day, item.route, item.processor)
            sums[key] = sums.get(key, Totals()) + item.totals
    return [UsageDay(day, route, processor, totals) for (day, route, processor), totals in sorted(sums.items())]


# --- dollars ---------------------------------------------------------------------------------------------------------------------

_DOLLARS = re.compile(r"[0-9]+(?:\.[0-9]{1,6})?", re.ASCII)
MICRO = 1_000_000


def micro_usd_of(text: str) -> int:
    """An amount of dollars as written on an invoice (`5.25`) in whole micro-dollars. Exact: no float, at most six decimals, no sign."""
    shown = text.strip() if isinstance(text, str) else ""
    if not _DOLLARS.fullmatch(shown):
        raise ValueError("an amount is dollars with at most six decimals, such as 5.25")
    dollars, _, cents = shown.partition(".")
    return int(dollars) * MICRO + int(cents.ljust(6, "0"))


def usd_text(micro_usd: int) -> str:
    """Micro-dollars as dollars with six decimals (`5.250000`), the form `micro_usd_of` reads back."""
    if type(micro_usd) is not int or micro_usd < 0:
        raise ValueError("an amount is a count of micro-dollars")
    return f"{micro_usd // MICRO}.{micro_usd % MICRO:06d}"
