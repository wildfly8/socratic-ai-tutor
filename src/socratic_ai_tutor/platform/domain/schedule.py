"""When a scheduled job is due, without any I/O: the slots of an interval, of a day and of a week (specs/009-platform FR-PLT-15, T052;
PLT-D26).

A **slot** is an instant at which a job is due, always given at UTC. A job runs once per slot, in one process, whichever process notices
first: the store (`application.jobs`) makes the slot the key of the run. `latest_slot(schedule, now)` is the slot a job that has not run
yet should run for now (a process that was down over three slots runs the latest only: a job does what is due *now*, so the missed
runs would repeat the same work), and `next_slot` the first one after `now`.

An interval counts from the epoch, so that every process agrees on its slots without talking to another. A day and a week are a
wall-clock time in a named zone, so that "03:30" is 03:30 in Los Angeles in January and in July alike, though not at the same instant at
UTC; a time that does not exist one day of the year (the clock skips from 02:00 to 03:00) is the moment the clock would have shown it,
and a time that happens twice (the clock goes back from 02:00 to 01:00) is the first of the two. The zone is the operator's: a time that
belongs to a learner is read in the body of a job, in the learner's own zone, and its job is `Every(3600)` (`contracts/jobs.py`).

Pure: the standard library only.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, date, datetime, time, timedelta
from zoneinfo import ZoneInfo

from .costs import check_zone
from .telemetry import is_name

__all__ = ["Daily", "Every", "Schedule", "Weekly", "check_name", "latest_slot", "next_slot"]

MAX_INTERVAL_S = 7 * 86400
_EPOCH = datetime(1970, 1, 1, tzinfo=UTC)


def check_name(name: str) -> str:
    """A job's name, which telemetry and the table of runs carry: a code name such as `progress.weekly_report`."""
    if not is_name(name):
        raise ValueError("a job is named by a code name such as progress.weekly_report, at most 64 characters")
    return name


@dataclass(frozen=True)
class Every:
    """Every `seconds` seconds, from the epoch."""

    seconds: int

    def __post_init__(self) -> None:
        if type(self.seconds) is not int or not 1 <= self.seconds <= MAX_INTERVAL_S:
            raise ValueError("an interval is a whole number of seconds, at most a week")


def _wall_clock(at: time, zone: str) -> ZoneInfo:
    if not isinstance(at, time) or at.tzinfo is not None:
        raise ValueError("a time of day is a wall-clock time without a zone")
    return check_zone(zone)


@dataclass(frozen=True)
class Daily:
    """Every day at `at` (a wall-clock time) in `zone`."""

    at: time
    zone: str

    def __post_init__(self) -> None:
        _wall_clock(self.at, self.zone)


@dataclass(frozen=True)
class Weekly:
    """Every week on `weekday` (0 for Monday to 6 for Sunday) at `at` in `zone`."""

    weekday: int
    at: time
    zone: str

    def __post_init__(self) -> None:
        if type(self.weekday) is not int or not 0 <= self.weekday <= 6:
            raise ValueError("a weekday is 0 for Monday to 6 for Sunday")
        _wall_clock(self.at, self.zone)


Schedule = Every | Daily | Weekly


def _at(day: date, at: time, zone: ZoneInfo) -> datetime:
    """The instant, at UTC, at which the clock of `zone` shows `at` on `day` (the first time, if it shows it twice)."""
    return datetime.combine(day, at, tzinfo=zone).astimezone(UTC)


def _days_back(schedule: Daily | Weekly, local: date) -> date:
    """The latest day, up to `local`, on which the schedule has a slot."""
    if isinstance(schedule, Weekly):
        return local - timedelta(days=(local.weekday() - schedule.weekday) % 7)
    return local


def latest_slot(schedule: Schedule, now: datetime) -> datetime:
    """The latest slot at or before `now`."""
    if isinstance(schedule, Every):
        since = now - _EPOCH
        whole = since.days * 86400 + since.seconds  # whole seconds, exactly
        return _EPOCH + timedelta(seconds=whole // schedule.seconds * schedule.seconds)
    zone = check_zone(schedule.zone)
    day = _days_back(schedule, now.astimezone(zone).date())
    slot = _at(day, schedule.at, zone)
    if slot > now:  # today's (or this week's) has not come yet: the one before it
        day -= timedelta(days=7 if isinstance(schedule, Weekly) else 1)
        slot = _at(day, schedule.at, zone)
    return slot


def next_slot(schedule: Schedule, now: datetime) -> datetime:
    """The first slot after `now`."""
    if isinstance(schedule, Every):
        return latest_slot(schedule, now) + timedelta(seconds=schedule.seconds)
    zone = check_zone(schedule.zone)
    day = _days_back(schedule, now.astimezone(zone).date())
    step = timedelta(days=7 if isinstance(schedule, Weekly) else 1)
    slot = _at(day, schedule.at, zone)
    while slot <= now:
        day += step
        slot = _at(day, schedule.at, zone)
    return slot
