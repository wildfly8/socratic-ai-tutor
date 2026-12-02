"""The durable timers of a live class, as states and transitions (specs/009-platform FR-PLT-19, PLT-D31; `011` FAC-D21, FAC-P2).

A class's deadlines (a phase's end, a time box, the silence bound, the console-acknowledgement timeout, the 5-second watchdog) are not
kept in a
process's memory: a crash at minute 25 would lose them and a room would go silent (the counterexample of FAC-P2). The domain arms one as
a row
(`TimerArmed`), the scheduler claims what is due and delivers it, and a delivered timer is marked fired (`TimerFired`). The states:

    armed --claim--> claimed --fire--> fired        a timer is fired once, whatever the number of deliveries
       ^                |
       +---- release ---+   a failed delivery, or a claim whose lease lapsed (the process died): it is due again
    armed or claimed --cancel--> cancelled          the class ended or the phase moved on

Delivery is **at least once**: a claim that lapsed is claimed again, so a consumer applies a timer once by its id (`011` C1). What the
platform
guarantees is that arming the same timer twice is one timer, that two sweeps never hold the same live claim, that a lost process loses no
timer and
that a timer already fired is not fired again (a double fire is a no-op).

Pure: the standard library and `shared`.
"""

from __future__ import annotations

from dataclasses import dataclass, replace
from datetime import datetime, timedelta
from enum import Enum

from arkacademy.shared.ids import require_id

__all__ = ["Timer", "TimerKind", "TimerState", "arm", "cancel", "claim", "fire", "is_due", "release"]


class TimerKind(Enum):
    PHASE = "phase"  # a phase's deadline in the plan
    TIME_BOX = "time_box"  # the class's time budget
    SILENCE = "silence"  # the bound on a room's silence (`T_s`)
    ACKNOWLEDGEMENT = "acknowledgement"  # a breakout's console acknowledgement (`ackTimeoutS`)
    WATCHDOG = "watchdog"  # the class-level tick


class TimerState(Enum):
    ARMED = "armed"
    CLAIMED = "claimed"
    FIRED = "fired"
    CANCELLED = "cancelled"


def _aware(value: object, what: str) -> datetime:
    if not isinstance(value, datetime) or value.tzinfo is None or value.utcoffset() is None:
        raise ValueError(f"{what} is a timezone-aware time")
    return value


@dataclass(frozen=True)
class Timer:
    class_id: str
    timer_id: str
    kind: TimerKind
    due_at: datetime
    state: TimerState = TimerState.ARMED
    claimed_until: datetime | None = None
    fired_at: datetime | None = None
    attempts: int = 0  # how many times it was claimed

    def __post_init__(self) -> None:
        require_id(self.class_id, "a class id")
        require_id(self.timer_id, "a timer id")
        if not isinstance(self.kind, TimerKind) or not isinstance(self.state, TimerState):
            raise ValueError("a timer has a kind and a state")
        _aware(self.due_at, "a timer's due time")
        if (self.state is TimerState.CLAIMED) != (self.claimed_until is not None):
            raise ValueError("a timer is claimed exactly when it has a lease")
        if (self.state is TimerState.FIRED) != (self.fired_at is not None):
            raise ValueError("a timer is fired exactly when it has a time of firing")
        if self.claimed_until is not None:
            _aware(self.claimed_until, "a lease's end")
        if self.fired_at is not None:
            _aware(self.fired_at, "a time of firing")
        if type(self.attempts) is not int or self.attempts < 0:
            raise ValueError("attempts are a non-negative count")


def arm(existing: Timer | None, new: Timer) -> Timer:
    """Arming is idempotent by (class, timer id): the timer already there, in whatever state it is in, is the timer. A fired timer stays
    fired."""
    return new if existing is None else existing


def is_due(timer: Timer, now: datetime) -> bool:
    """Armed and past its time, or claimed by a process whose lease has lapsed. Fired and cancelled timers are never due."""
    if timer.due_at > now:
        return False
    if timer.state is TimerState.ARMED:
        return True
    return timer.state is TimerState.CLAIMED and timer.claimed_until is not None and timer.claimed_until <= now


def claim(timer: Timer, now: datetime, lease_s: float) -> Timer | None:
    """The timer claimed for `lease_s` seconds, or None when it is not due (or another sweep holds a live claim)."""
    if not lease_s > 0:
        raise ValueError("a lease is a positive number of seconds")
    if not is_due(timer, now):
        return None
    return replace(timer, state=TimerState.CLAIMED, claimed_until=now + timedelta(seconds=lease_s), attempts=timer.attempts + 1)


def fire(timer: Timer, now: datetime) -> Timer | None:
    """The timer fired, or None when there is nothing to fire: it is not claimed (already fired, cancelled, or released and so not this
    sweep's). A double fire is a no-op."""
    if timer.state is not TimerState.CLAIMED:
        return None
    return replace(timer, state=TimerState.FIRED, claimed_until=None, fired_at=now)


def release(timer: Timer) -> Timer | None:
    """A claimed timer put back as armed (its delivery failed), due again at once; None for any other state."""
    if timer.state is not TimerState.CLAIMED:
        return None
    return replace(timer, state=TimerState.ARMED, claimed_until=None)


def cancel(timer: Timer) -> Timer | None:
    """An armed or claimed timer cancelled (the class ended); None for a timer that is fired or already cancelled."""
    if timer.state in (TimerState.FIRED, TimerState.CANCELLED):
        return None
    return replace(timer, state=TimerState.CANCELLED, claimed_until=None)
