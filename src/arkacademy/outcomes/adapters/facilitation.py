"""`011-facilitation`'s class events as this context's class session and class summary (specs/008-outcomes OUT-D30, T062, T063).

`011` publishes its events through `arkacademy.facilitation.contracts` (`decode_event` is total: an event or a fixed reason, never
the row). This adapter is the one place that reads them: it folds a class's decoded stream into a `ClassSessionFact` (the plan's
words, the roster with when each child joined and left, the times) for the exposure index, and into a `ClassSummary` (turns per
eligible child, time on the plan, episodes of drift and how long they lasted, teacher commands, hand-backs, alerts) for the
class-level measures. Events are read by their `type_ref` and their fields, so no class of `011`'s domain is imported. A child is
the pseudonymous id of `004`; no text of any utterance is read.

What the stream does not carry, and the caller supplies from its own sources: the held-out words frozen into the class
(`held_out_ids`: `011` does not record them in the class's events yet, so an adapter that is not given them conceals nothing, which
counts too many words as exposed and postpones a delayed item, never hastens it), the latencies (`009`'s measurements), the
resolution of alerts (`005`'s console) and the incidents and critical failures (`005`, `007`). On-plan time is the session's time
less the time of the episodes of drift (a signal until its clearing, per room, clipped to the session): this context's definition,
to be confirmed with `011`.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any

from arkacademy.facilitation.contracts import Undecodable, decode_event
from arkacademy.outcomes.domain.class_exposure import ClassSessionFact, Presence
from arkacademy.outcomes.domain.class_metrics import ClassSummary


class ClassStreamError(ValueError):
    """A class stream with a row that `011`'s codec does not decode, or one that does not open a class. It never quotes the row."""

    def __init__(self, reason: str) -> None:
        super().__init__(reason)
        self.reason = reason


@dataclass(frozen=True)
class ClassEventRow:
    """One row of a class's stream as `011` stores and publishes it."""

    type_ref: str
    cmd_id: str
    at: datetime
    payload: Any = field(repr=False)


def decode_stream(rows: Sequence[ClassEventRow]) -> tuple[Any, ...]:
    events = []
    for row in rows:
        event = decode_event(row.type_ref, row.cmd_id, row.at, row.payload)
        if isinstance(event, Undecodable):
            raise ClassStreamError(event.reason)
        events.append(event)
    return tuple(events)


def _plan_words(events: Sequence[Any]) -> frozenset[str]:
    opened = next((e for e in events if e.type_ref == "ClassOpened@v1"), None)
    if opened is None:
        raise ClassStreamError("not_opened")
    return frozenset(item for phase in opened.plan.phases for item in phase.items)


def session_fact(class_id: str, rows: Sequence[ClassEventRow], held_out_ids: frozenset[str] = frozenset()) -> ClassSessionFact:
    """The class session for the exposure index: from `ClassStarted` (a class that has not started has no exposure: `not_started`)
    to `ClassEnded`."""
    events = decode_stream(rows)
    words = _plan_words(events)
    started = next((e for e in events if e.type_ref == "ClassStarted@v1"), None)
    if started is None:
        raise ClassStreamError("not_started")
    ended = next((e for e in events if e.type_ref == "ClassEnded@v1"), None)
    joined: dict[str, datetime] = {}
    left: dict[str, datetime] = {}
    for event in events:
        if event.type_ref == "ChildAdmitted@v1":
            joined.setdefault(event.participant, max(event.at, started.started_at))
        elif event.type_ref == "ParticipantRemoved@v1":
            left.setdefault(event.participant, event.at)
    roster = tuple(Presence(child, joined[child], left.get(child)) for child in sorted(joined)
                   if left.get(child, joined[child]) >= joined[child])
    return ClassSessionFact(class_id, words, held_out_ids, started.started_at,
                            None if ended is None else ended.at, roster)


def summary(
    class_id: str, rows: Sequence[ClassEventRow], *, arm: str | None, floor_yield_ms: Sequence[int] = (), invitation_ms: Sequence[int] = (),
    alerts_resolved: int = 0, privacy_incidents: int = 0, critical_failures: int = 0,
) -> ClassSummary:
    """The class-level row of a class session that has ended (`not_ended` otherwise: a class that is still running has no summary)."""
    events = decode_stream(rows)
    _plan_words(events)
    started = next((e for e in events if e.type_ref == "ClassStarted@v1"), None)
    ended = next((e for e in events if e.type_ref == "ClassEnded@v1"), None)
    if started is None or ended is None:
        raise ClassStreamError("not_ended")
    session_s = int((ended.at - started.started_at).total_seconds())
    admitted = sorted({e.participant for e in events if e.type_ref == "ChildAdmitted@v1"}
                      - {e.participant for e in events if e.type_ref == "ParticipantRemoved@v1"})
    credited = [e.participant for e in events if e.type_ref == "ChildCredited@v1"]
    episodes: dict[str, datetime] = {}
    drift_s: list[int] = []
    for event in events:
        if event.type_ref == "DriftSignalled@v1":
            episodes.setdefault(event.room, event.at)
        elif event.type_ref == "DriftCleared@v1" and event.room in episodes:
            drift_s.append(int((event.at - episodes.pop(event.room)).total_seconds()))
    drift_s.extend(int((ended.at - since).total_seconds()) for since in episodes.values())  # a drift still open when the class ended
    count = lambda ref: sum(1 for e in events if e.type_ref == ref)  # noqa: E731
    alerts = count("HandedBack@v1") + count("SafetyHoldRaised@v1")
    return ClassSummary(
        class_id, arm, tuple((child, credited.count(child)) for child in admitted), session_s, max(0, session_s - min(sum(drift_s),
        session_s)),
        tuple(drift_s), count("TeacherCommandApplied@v1"), count("HandedBack@v1"), alerts, min(alerts_resolved, alerts),
        tuple(floor_yield_ms),
        tuple(invitation_ms), privacy_incidents, critical_failures)
