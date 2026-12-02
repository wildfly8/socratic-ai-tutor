"""Drift and the re-anchoring ladder (specs/011-facilitation data-model.md §8; FAC-D8, FAC-D9, FAC-I4 (c)).

Drift signals are computed from observable facts of the state, never from a model's conclusion about a child: a classifier label
is a label of an utterance. `Tick` calls `drift_events` for each `Live` room of a running class. The first active signal opens an
episode (`DriftSignalled`, rung 1: `ComeBack`) unless the room is in its cooldown; `LadderStepped(rung + 1)` follows each
`rung_window_s` while a signal stays active (and the rung's move was said), up to rung `L`, the `HandBack`, whose commit hands the
room back in the same decision. The episode ends only by `DriftCleared` (every signal quiet for `clear_window_s`, which `DriftEased`
marks), a teacher `Resume`, or the hand-back (FAC-I4 S1).
"""

from __future__ import annotations

from datetime import datetime, timedelta

from .events import DriftCleared, DriftEased, DriftSignalled, Event, LadderStepped
from .state import ClassSession, invitables
from .values import ClassStatus, DriftKind, FloorKind, RoomMode

_ORDER = tuple(DriftKind)


def _overrun(s: ClassSession, now: datetime) -> bool:
    if s.phase_start is None:
        return False
    return (now - s.phase_start).total_seconds() * 100 >= s.phase.budget_s * s.plan.params.overrun_pct


def _dominance(s: ClassSession, room: str) -> bool:
    p = s.plan.params
    r = s.rooms[room]
    window = r.credits[-p.dominance_window:]
    if len(window) < p.dominance_window or len(invitables(s, room)) < p.dominance_min_children:
        return False
    return any(window.count(c) * 100 > p.dominance_pct * len(window) for c in set(window))


def _off_topic(s: ClassSession, room: str) -> bool:
    p = s.plan.params
    window = s.rooms[room].labels[-p.off_topic_window:]
    return len(window) >= p.off_topic_window and sum(window) * 100 >= p.off_topic_pct * len(window)


def _silence(s: ClassSession, room: str, now: datetime) -> bool:
    r = s.rooms[room]
    return (r.silent_since is not None and r.floor.kind is FloorKind.FREE
            and now - r.silent_since >= timedelta(seconds=s.plan.params.silence_s))


def active_signals(s: ClassSession, room: str, now: datetime) -> frozenset[DriftKind]:
    """The signals active in `room` at `now`, from the facts of the state; `TeacherCue` stays active for one clear window."""
    r = s.rooms[room]
    found: set[DriftKind] = set()
    if _dominance(s, room):
        found.add(DriftKind.DOMINANCE)
    if _silence(s, room, now):
        found.add(DriftKind.SILENCE)
    if _off_topic(s, room):
        found.add(DriftKind.OFF_TOPIC)
    if _overrun(s, now):
        found.add(DriftKind.OVERRUN)
    cue = r.drift.get(DriftKind.TEACHER_CUE)
    if cue is not None and now - cue < timedelta(seconds=s.plan.params.clear_window_s):
        found.add(DriftKind.TEACHER_CUE)
    return frozenset(found)


def drift_events(s: ClassSession, room: str, cmd_id: str, now: datetime) -> tuple[Event, ...]:
    """What `Tick` finds to do about drift in `room`: signals to record, the next rung, the easing and the clearing of an episode."""
    r = s.rooms[room]
    if s.status is not ClassStatus.RUNNING or r.mode is not RoomMode.LIVE:
        return ()
    p = s.plan.params
    active = active_signals(s, room, now)
    new = tuple(DriftSignalled(cmd_id, now, room, k) for k in _ORDER if k in active and k not in r.drift)
    ladder = r.ladder
    if ladder is None:
        cooling = r.cleared_at is not None and now - r.cleared_at < timedelta(seconds=p.rung_window_s)
        if cooling and DriftKind.TEACHER_CUE not in active:
            return ()
        return new
    if active:
        if ladder.eased_since is not None:
            return (*new, DriftEased(cmd_id, now, room, False))
        due = ladder.said and now - ladder.since >= timedelta(seconds=p.rung_window_s) and ladder.rung < len(s.plan.ladder)
        return (*new, LadderStepped(cmd_id, now, room, ladder.rung + 1)) if due else new
    if ladder.eased_since is None:
        return (DriftEased(cmd_id, now, room, True),)
    if now - ladder.eased_since >= timedelta(seconds=p.clear_window_s):
        return (DriftCleared(cmd_id, now, room),)
    return ()
