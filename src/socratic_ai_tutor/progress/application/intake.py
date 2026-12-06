"""Intake: the anti-corruption layer between `001-tutoring`'s published language and the progress context's records
(specs/001-tutoring contracts/session-events.md, version 2; specs/002-learner-progress data-model §4; LRN-D6, LRN-D14, LRN-I4 S4.4).

Two topics arrive through the outbox relay, at least once and in any order:

- `tutoring.evidence`: `QuestionResolved@v2`. Its `evidence` (`Independent`, `Unverified`, `Supported` or `Explained`) was decided by
  `001`'s domain and is read as it is, never re-derived (LRN-D14); one evidence record is made for each distinct concept of the
  question's claim. The grade, the scaffold level, the follow-up and frustration counts, the question's id and step and the
  `outcome` word are not read to decide anything and are not kept (S4.4): no feeling, attention or perception value reaches `E`.
- `tutoring.lifecycle`: `SessionClosed@v2` is a closed session (`Life`): completed or ended, with its active seconds. A close
  without `active_s` is dropped with its own reason, never read as zero. `SessionStarted@v2`, `SessionPaused@v2` and
  `SessionResumed@v2` travel on the same topic for other consumers and are ignored here.

A decoder is total: every input gives records or a typed `Dropped` whose reason is a fixed code that never quotes the input. The
learner's local day is the day of the row's time in the learner's zone (`LearnerZones`, LRN-D9); until `004` publishes the learner's
declared zone one configured zone serves every learner, UTC by default (LRN-Q4).
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field
from datetime import UTC, datetime, tzinfo
from typing import Any
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from socratic_ai_tutor.progress.domain.evidence import Evidence, Outcome, SessionFact
from socratic_ai_tutor.shared.ids import is_valid_id

EVIDENCE_TOPIC = "tutoring.evidence"
LIFECYCLE_TOPIC = "tutoring.lifecycle"
QUESTION_RESOLVED = "QuestionResolved@v2"
SESSION_CLOSED = "SessionClosed@v2"
IGNORED_SCHEMAS = frozenset({"SessionStarted@v2", "SessionPaused@v2", "SessionResumed@v2"})

DEFAULT_ZONE = "UTC"  # the zone of every learner until `004` publishes the learner's declared one (LRN-D9, LRN-Q4)

MALFORMED = "malformed"
UNKNOWN_SCHEMA = "unknown_schema"
NO_EVIDENCE = "no_evidence"
NO_CONCEPTS = "no_concepts"
MISSING_ACTIVE_TIME = "missing_active_time"

_OUTCOMES = {"Independent": Outcome.INDEPENDENT, "Unverified": Outcome.UNVERIFIED, "Supported": Outcome.SUPPORTED,
             "Explained": Outcome.EXPLAINED}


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
    """A delivery of a kind this context does not use (for example a session that started)."""


class ConfiguredZone:
    """One zone for every learner: the stand-in for the learner's declared zone until `004` publishes it (LRN-D9, LRN-Q4).

    The zone is a name of the time zone database or a `tzinfo`; an unknown name is refused when the zone is configured, not when
    the first event arrives."""

    def __init__(self, zone: str | tzinfo = DEFAULT_ZONE) -> None:
        self._zone = _zone_named(zone) if isinstance(zone, str) else zone

    async def zone_of(self, learner_id: str) -> tzinfo:
        return self._zone


def _zone_named(name: str) -> tzinfo:
    if name == "UTC":
        return UTC
    try:
        return ZoneInfo(name)
    except (ZoneInfoNotFoundError, ValueError):
        raise ValueError("the configured time zone is not a name of the time zone database") from None


def is_ignored(delivery: Delivery) -> bool:
    """Whether this context uses nothing of the delivery: the lifecycle events other than a close. The consumer asks before it reads the
    learner's zone, which decoding such an event does not need."""
    return delivery.topic == LIFECYCLE_TOPIC and delivery.schema in IGNORED_SCHEMAS


def decode_evidence(delivery: Delivery, zone: tzinfo) -> tuple[Evidence, ...] | Dropped:
    if delivery.schema != QUESTION_RESOLVED:
        return Dropped(UNKNOWN_SCHEMA)
    payload = delivery.payload
    if not isinstance(payload, Mapping):
        return Dropped(MALFORMED)
    if payload.get("outcome") == "Unfinished":
        return Dropped(NO_EVIDENCE)
    evidence, claim, concepts = payload.get("evidence"), _claim(payload.get("claim")), _concepts(payload.get("concepts"))
    when = _utc(delivery.at)
    outcome = _OUTCOMES.get(evidence) if isinstance(evidence, str) else None
    if (outcome is None or claim is None or concepts is None or when is None
            or not is_valid_id(delivery.event_id) or not is_valid_id(delivery.session_id)):
        return Dropped(MALFORMED)
    if not concepts:
        return Dropped(NO_CONCEPTS)
    inquiry_id, inquiry_version, claim_id = claim
    try:
        day = when.astimezone(zone).date()
        return tuple(Evidence(delivery.event_id, concept, delivery.session_id, inquiry_id, inquiry_version, claim_id, outcome, when, day)
                     for concept in concepts)
    except (ValueError, OverflowError):
        return Dropped(MALFORMED)


def decode_session(delivery: Delivery, zone: tzinfo) -> SessionFact | Dropped | Ignored:
    if delivery.schema in IGNORED_SCHEMAS:
        return Ignored()
    if delivery.schema != SESSION_CLOSED:
        return Dropped(UNKNOWN_SCHEMA)
    payload = delivery.payload
    if not isinstance(payload, Mapping) or payload.get("status") not in ("Completed", "Ended"):
        return Dropped(MALFORMED)
    active_s = payload.get("active_s")
    if active_s is None:
        return Dropped(MISSING_ACTIVE_TIME)
    when = _utc(delivery.at)
    if when is None:
        return Dropped(MALFORMED)
    try:
        return SessionFact(delivery.event_id, delivery.session_id, when, when.astimezone(zone).date(),
                           payload["status"] == "Completed", active_s)
    except (ValueError, OverflowError):
        return Dropped(MALFORMED)


def _claim(value: object) -> tuple[str, int, str] | None:
    """The claim as `001` names it: `{inquiry_id, version, claim_id}`, a claim id being unique only within its inquiry."""
    if not isinstance(value, Mapping):
        return None
    inquiry_id, version, claim_id = value.get("inquiry_id"), value.get("version"), value.get("claim_id")
    if not (is_valid_id(inquiry_id) and is_valid_id(claim_id)) or isinstance(version, bool) or not isinstance(version, int) or version < 1:
        return None
    return inquiry_id, version, claim_id  # type: ignore[return-value]


def _concepts(value: object) -> list[str] | None:
    """The distinct concept ids of the claim, in the order of their first appearance; none when the field is not a list of ids."""
    if not isinstance(value, (list, tuple)) or not all(is_valid_id(concept) for concept in value):
        return None
    return list(dict.fromkeys(value))


def _utc(value: object) -> datetime | None:
    if not isinstance(value, datetime) or value.utcoffset() is None:
        return None
    try:
        return value.astimezone(UTC)
    except OverflowError:
        return None
