"""Intake: the anti-corruption layer between `001-tutoring`'s published language and the progress context's records
(specs/001-tutoring contracts/session-events.md; specs/002-learner-progress LRN-D6, LRN-I4 S4.4).

Two topics arrive through the outbox relay, at least once and in any order:

- `tutoring.evidence`: `QuestionResolved@v1`. An `Elicit` resolved is an introduction; a `Check` is a recall: independent
  (no hint, confident grade), unverified (no hint, doubtful grade; a v1 event without a grade is read as doubtful), supported
  (hints) or failed (revealed). The hint level, the frustration count, the grade and every classification are read only to
  decide that outcome and are not kept (S4.4): no feeling, attention or perception value reaches `E`.
- `tutoring.lifecycle`: `SessionClosed@v1` is a closed lesson (`Life`): completed or ended, with its active seconds. The
  contract of `001` does not yet publish `active_s` (LRN-D8, LRN-Q3); a close without it is dropped, never guessed.

A decoder is total: every input gives a record or a typed `Dropped`, whose reason is a fixed code that never quotes the input.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field
from datetime import datetime, timezone, tzinfo
from typing import Any
from zoneinfo import ZoneInfo

from arkacademy.progress.domain.evidence import Evidence, Kind, LessonFact, Outcome

EVIDENCE_TOPIC = "tutoring.evidence"
LIFECYCLE_TOPIC = "tutoring.lifecycle"
QUESTION_RESOLVED = "QuestionResolved@v1"
SESSION_CLOSED = "SessionClosed@v1"

DEFAULT_ZONE = "Asia/Seoul"  # the pilot's families; the learner's local day is a configuration value (LRN-Q4)

MALFORMED = "malformed"
UNKNOWN_SCHEMA = "unknown_schema"
NO_EVIDENCE = "no_evidence"
MISSING_ACTIVE_TIME = "missing_active_time"


@dataclass(frozen=True)
class Delivery:
    """One outbox row as the relay hands it over: the envelope of the event and its learner, and the payload as published."""

    topic: str
    event_id: str
    learner_id: str
    session_id: str
    schema: str
    at: datetime
    payload: Any = field(repr=False)


@dataclass(frozen=True)
class Dropped:
    """A delivery that holds nothing to apply; `reason` is one of the codes above."""

    reason: str


@dataclass(frozen=True)
class Ignored:
    """A delivery of a kind this context does not use (for example a lesson that started)."""


def learner_zone(name: str = DEFAULT_ZONE) -> tzinfo:
    """The time zone in which a learner's local day is counted: mastery needs two of them (LRN-D2)."""
    return ZoneInfo(name)


def decode_evidence(delivery: Delivery, zone: tzinfo) -> Evidence | Dropped:
    if delivery.schema != QUESTION_RESOLVED:
        return Dropped(UNKNOWN_SCHEMA)
    payload = delivery.payload
    if not isinstance(payload, Mapping):
        return Dropped(MALFORMED)
    classified = _classify(payload)
    if isinstance(classified, Dropped):
        return classified
    objective = payload.get("objective")
    when = _utc(delivery.at)
    if not isinstance(objective, Mapping) or when is None:
        return Dropped(MALFORMED)
    kind, outcome = classified
    try:
        return Evidence(delivery.event_id, delivery.session_id, objective.get("item_id"), objective.get("version"),  # type: ignore[arg-type]
                        kind, outcome, when, when.astimezone(zone).date())
    except ValueError:
        return Dropped(MALFORMED)


def _classify(payload: Mapping[str, Any]) -> tuple[Kind, Outcome] | Dropped:
    kind, outcome = payload.get("kind"), payload.get("outcome")
    if outcome == "Unfinished":
        return Dropped(NO_EVIDENCE)
    if kind not in ("Elicit", "Check") or outcome not in ("Correct", "Revealed"):
        return Dropped(MALFORMED)
    if kind == "Elicit":
        return Kind.INTRODUCTION, Outcome.ANSWERED if outcome == "Correct" else Outcome.REVEALED
    if outcome == "Revealed":
        return Kind.RECALL, Outcome.FAILED
    hint, grade = payload.get("hint"), payload.get("grade")
    if isinstance(hint, bool) or not isinstance(hint, int) or hint < 0:
        return Dropped(MALFORMED)
    if hint > 0:
        return Kind.RECALL, Outcome.SUPPORTED
    if grade is None or grade == "Doubtful":  # the grade is the answer's own: only a confident one counts (TUT-I7)
        return Kind.RECALL, Outcome.UNVERIFIED
    if grade == "Confident":
        return Kind.RECALL, Outcome.INDEPENDENT
    return Dropped(MALFORMED)


def decode_lesson(delivery: Delivery, zone: tzinfo) -> LessonFact | Dropped | Ignored:
    if delivery.schema != SESSION_CLOSED:
        return Ignored()
    payload = delivery.payload
    if not isinstance(payload, Mapping) or payload.get("status") not in ("Completed", "Ended"):
        return Dropped(MALFORMED)
    if "active_s" not in payload:
        return Dropped(MISSING_ACTIVE_TIME)
    when = _utc(delivery.at)
    if when is None:
        return Dropped(MALFORMED)
    try:
        return LessonFact(delivery.event_id, delivery.session_id, when, when.astimezone(zone).date(),
                          payload["status"] == "Completed", payload["active_s"])
    except ValueError:
        return Dropped(MALFORMED)


def _utc(value: object) -> datetime | None:
    if isinstance(value, datetime) and value.utcoffset() is not None:
        return value.astimezone(timezone.utc)
    return None
