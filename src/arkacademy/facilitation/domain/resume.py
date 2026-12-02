"""Resume (specs/011-facilitation data-model.md §9; FAC-P4): what a class recovers from its event store alone.

`rehydrate(log)` folds the events into a state (`evolve.rehydrate`); the checkpoint of a room's turn holds only a node position and
an attempt counter (FAC-P4 S-P4.1). `ResumeClass` (in `session`) bumps the epoch, ends every open child turn `Interrupted`, yields any
in-flight speech (`Crash`), re-arms the deadlines and makes the next move of a `Live` room the plan's `ResumeCue`. `resume(s)` reads
the five recovery items of a class, all derivable from the log: the roster with each child's eligibility; every room's floor and
mode; the turn ledgers; the plan position and the clock; the ladder, the drift map and the hold.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime

from .state import ClassSession, Ledger, eligible
from .values import Floor, RoomMode


@dataclass(frozen=True)
class RoomRecovery:
    floor: Floor
    mode: RoomMode
    ledgers: dict[str, Ledger]
    rung: int | None  # the open ladder's rung
    signals: frozenset[str]
    held: bool
    safe_pending: str | None
    deadline: datetime | None


@dataclass(frozen=True)
class Recovery:
    epoch: int
    roster: dict[str, bool]  # each admitted child and whether they are eligible
    rooms: dict[str, RoomRecovery]
    cursor: int
    phase_start: datetime | None
    started_at: datetime | None
    last_now: datetime
    tseq: int


def resume(s: ClassSession) -> Recovery:
    """The five recovery items of a class (§9), read from a state that was folded from the event store."""
    rooms = {k: RoomRecovery(r.floor, r.mode, dict(r.ledger), None if r.ladder is None else r.ladder.rung,
                             frozenset(x.value for x in r.drift), r.hold is not None, r.safe_pending, r.deadline)
             for k, r in s.rooms.items()}
    return Recovery(s.epoch, {p: eligible(s, p) for p in s.participants}, rooms, s.cursor, s.phase_start, s.started_at, s.last_now,
                    s.tseq)
