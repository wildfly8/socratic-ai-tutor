"""The events of a lesson session (specs/001-tutoring data-model.md §4, contracts/session-events.md; constitution, Domain
Modelling Rules): immutable, versioned (`Type@v1`), carrying the values the invariants are stated over.

Every event carries the id of the command that produced it (`cmd_id`; several events may share one) and that command's time
(`at`), so `evolve` can keep `applied`, `seq`, `last_now` and `active` from the log alone (TUT-I2, TUT-I8 (f)). The child's
words are `RedactedText` and the tutor's text is hidden from `repr`: no event shows a word of the lesson in a log line.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from typing import ClassVar

from socratic_ai_tutor.shared.childdata import RedactedText
from socratic_ai_tutor.shared.ids import is_valid_id, require_id

from .plan import PlanRef, SessionPlan
from .values import (
    Classification,
    EndReason,
    Grade,
    MoveType,
    ObjectiveId,
    OutcomeKind,
    PauseReason,
    Status,
    StepKind,
    VerdictRef,
    is_int,
)


def require_utc(value: object, what: str) -> None:
    if not isinstance(value, datetime) or value.utcoffset() != timedelta(0):
        raise ValueError(f"{what} is a UTC time")


def require_count(value: object, what: str, minimum: int = 0) -> None:
    if not is_int(value) or value < minimum:
        raise ValueError(f"{what} is a whole number from {minimum}")


@dataclass(frozen=True)
class ResponseMeta:
    """What the matcher, the classifier and the input guard said about a response (FR-TUT-15). Opaque to `decide`: it is
    copied into the event, never read."""

    asr_confidence: float | None = None
    matcher_score: float | None = None
    matcher_band: str | None = None
    classifier_model: str | None = None
    stop_floor: bool | None = None
    input_verdict_ref: str | None = None
    category: str | None = None  # of an escalation (`Unsafe`): the `tutoring.safety` row's category

    def __post_init__(self) -> None:
        for value in (self.asr_confidence, self.matcher_score):
            if value is not None and (isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value)):
                raise ValueError("a score is a finite number")
        for name in ("matcher_band", "classifier_model", "category"):
            value = getattr(self, name)
            if value is not None and (not isinstance(value, str) or not value):
                raise ValueError(f"{name} is a non-empty text")
        if self.stop_floor is not None and not isinstance(self.stop_floor, bool):
            raise ValueError("stop_floor is true or false")
        if self.input_verdict_ref is not None:
            require_id(self.input_verdict_ref, "an input verdict reference")


@dataclass(frozen=True)
class MoveMeta:
    """How a move's words were made (FR-TUT-15): the realizer's model id or `fallback`, the attempts and the latency."""

    realizer: str = "fallback"
    attempts: int = 1
    latency_ms: int = 0

    def __post_init__(self) -> None:
        if not isinstance(self.realizer, str) or not self.realizer:
            raise ValueError("a realizer is a model id or fallback")
        require_count(self.attempts, "attempts", 1)
        require_count(self.latency_ms, "latency")


@dataclass(frozen=True)
class Event:
    cmd_id: str
    at: datetime
    type_ref: ClassVar[str] = ""

    def __post_init__(self) -> None:
        require_id(self.cmd_id, "a command id")
        require_utc(self.at, "an event's time")


@dataclass(frozen=True)
class SessionStarted(Event):
    session_id: str
    learner_id: str
    plan_ref: PlanRef
    plan: SessionPlan = field(repr=False)
    consent_epoch_at_start: int
    epoch: int = 1
    type_ref: ClassVar[str] = "SessionStarted@v1"

    def __post_init__(self) -> None:
        Event.__post_init__(self)
        require_id(self.session_id, "a session id")
        require_id(self.learner_id, "a learner id")
        if not isinstance(self.plan_ref, PlanRef) or not isinstance(self.plan, SessionPlan):
            raise ValueError("a session starts on a plan and its reference")
        require_count(self.consent_epoch_at_start, "a consent epoch")
        require_count(self.epoch, "an epoch", 1)


@dataclass(frozen=True)
class ResponseRecorded(Event):
    pid: str
    qid: str | None
    text: RedactedText | None = field(repr=False)  # none for a silence
    classification: Classification
    grade: Grade | None = None  # exactly when the classification is `Correct`
    meta: ResponseMeta = ResponseMeta()
    type_ref: ClassVar[str] = "ResponseRecorded@v1"

    def __post_init__(self) -> None:
        Event.__post_init__(self)
        require_id(self.pid, "a prompt id")
        if self.qid is not None:
            require_id(self.qid, "a question id")
        if self.text is not None and not isinstance(self.text, RedactedText):
            raise ValueError("the child's words are redacted text")
        if not isinstance(self.classification, Classification) or not (self.grade is None or isinstance(self.grade, Grade)):
            raise ValueError("a response has a classification and, if correct, a grade")
        if not isinstance(self.meta, ResponseMeta):
            raise ValueError("response meta is ResponseMeta")


@dataclass(frozen=True)
class MoveCommitted(Event):
    move: MoveType
    text: str = field(repr=False)
    verdict: VerdictRef
    envelope: tuple[MoveType, ...]  # the moves the state allowed, sorted by name (FR-TUT-15)
    policy_reason: str
    pid: str | None = None  # the prompt this move asks, when it asks one
    qid: str | None = None  # the question it belongs to
    hint_after: int | None = None
    redirects_after: int | None = None
    frus_after: int | None = None
    meta: MoveMeta = MoveMeta()
    type_ref: ClassVar[str] = "MoveCommitted@v1"

    def __post_init__(self) -> None:
        Event.__post_init__(self)
        if not isinstance(self.move, MoveType) or not isinstance(self.text, str) or not self.text.strip():
            raise ValueError("a move has a type and a text")
        if not isinstance(self.verdict, VerdictRef) or not isinstance(self.meta, MoveMeta):
            raise ValueError("a move has a verdict and meta")
        object.__setattr__(self, "envelope", tuple(self.envelope))
        if not all(isinstance(m, MoveType) for m in self.envelope) or not isinstance(self.policy_reason, str) or not self.policy_reason:
            raise ValueError("a move records its envelope and the policy's reason")
        for value in (self.pid, self.qid):
            if value is not None:
                require_id(value, "a prompt id")
        for counter in (self.hint_after, self.redirects_after, self.frus_after):
            if counter is not None:
                require_count(counter, "a counter")


@dataclass(frozen=True)
class QuestionResolved(Event):
    """Learning evidence (§9): an `Elicit` resolved is introduction, a `Check` is recall. `grade` is the confirmed answer's
    own, exactly for `Correct`; `frus` is for audit only."""

    qid: str
    o: ObjectiveId
    kind: StepKind
    step: int
    outcome: OutcomeKind
    hint: int
    frus: int
    grade: Grade | None = None
    type_ref: ClassVar[str] = "QuestionResolved@v1"

    def __post_init__(self) -> None:
        Event.__post_init__(self)
        require_id(self.qid, "a question id")
        if not isinstance(self.o, ObjectiveId) or self.kind not in (StepKind.ELICIT, StepKind.CHECK):
            raise ValueError("a question is about an objective, in an Elicit or a Check")
        require_count(self.step, "a step")
        if not isinstance(self.outcome, OutcomeKind) or not (self.grade is None or isinstance(self.grade, Grade)):
            raise ValueError("a question has an outcome and, if correct, a grade")
        require_count(self.hint, "a hint level")
        require_count(self.frus, "a frustration count")


@dataclass(frozen=True)
class SessionPaused(Event):
    reason: PauseReason
    type_ref: ClassVar[str] = "SessionPaused@v1"

    def __post_init__(self) -> None:
        Event.__post_init__(self)
        if not isinstance(self.reason, PauseReason):
            raise ValueError("a pause has a reason")


@dataclass(frozen=True)
class SessionResumed(Event):
    epoch: int
    gap_s: int
    discard: bool
    connection_id: str
    type_ref: ClassVar[str] = "SessionResumed@v1"

    def __post_init__(self) -> None:
        Event.__post_init__(self)
        require_count(self.epoch, "an epoch", 1)
        require_count(self.gap_s, "a gap")
        if not isinstance(self.discard, bool) or not is_valid_id(self.connection_id):
            raise ValueError("a resume says whether it discarded, and for which connection")


@dataclass(frozen=True)
class SessionClosed(Event):
    """The last event of a stream. `active_s` is the seconds the lesson was `Active`: the figure the application passes to
    the child gate as `used_s` and `002-learner-progress` reports (TUT-2026-11-28)."""

    status: Status
    reason: EndReason | None
    active_s: int
    type_ref: ClassVar[str] = "SessionClosed@v1"

    def __post_init__(self) -> None:
        Event.__post_init__(self)
        if self.status not in (Status.COMPLETED, Status.ENDED) or (self.reason is None) != (self.status is Status.COMPLETED):
            raise ValueError("a lesson completes without a reason or ends with one")
        if self.reason is not None and not isinstance(self.reason, EndReason):
            raise ValueError("a lesson ends for a reason of the lesson")
        require_count(self.active_s, "active seconds")


EVENT_TYPES = (SessionStarted, ResponseRecorded, MoveCommitted, QuestionResolved, SessionPaused, SessionResumed, SessionClosed)
