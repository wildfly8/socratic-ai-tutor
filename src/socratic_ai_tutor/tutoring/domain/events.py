"""The events of an inquiry session (specs/001-tutoring data-model.md §4, contracts/session-events.md; constitution, Domain
Modelling Rules): immutable, versioned (`Type@v2`), carrying the values the invariants are stated over.

Every event carries the id of the command that produced it (`cmd_id`; several events may share one) and that command's time
(`at`), so `evolve` can keep `applied`, `seq`, `last_now` and `active` from the log alone (TUT-I2, TUT-I8 (f)). The learner's
words are `RedactedText` and the tutor's text is hidden from `repr`: no event shows a word of the session in a log line.
`ResponseRecorded` records what the aggregate found in the words (the elements, the misconception, the reading, the grade), so
that nothing recomputes it and `evolve` never runs the term matcher.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from typing import ClassVar

from socratic_ai_tutor.shared.ids import is_valid_id, require_id
from socratic_ai_tutor.shared.learnerdata import RedactedText

from .plan import SessionPlan
from .values import (
    Band,
    ClaimRef,
    EndReason,
    Evidence,
    Grade,
    Label,
    MoveType,
    OutcomeKind,
    PauseReason,
    Reading,
    Status,
    VerdictRef,
    is_int,
)

MODALITIES = ("voice", "typed", "control")


def require_utc(value: object, what: str) -> None:
    if not isinstance(value, datetime) or value.utcoffset() != timedelta(0):
        raise ValueError(f"{what} is a UTC time")


def require_count(value: object, what: str, minimum: int = 0) -> None:
    if not is_int(value) or value < minimum:
        raise ValueError(f"{what} is a whole number from {minimum}")


@dataclass(frozen=True)
class ResponseMeta:
    """What the recognizer, the classifier, the stop floor and the input guard said about a contribution, and how it arrived
    (FR-TUT-15). Opaque to `decide`: it is copied into the event, never read."""

    asr_confidence: float | None = None
    classifier_model: str | None = None
    stop_floor: bool | None = None
    input_verdict_ref: str | None = None
    category: str | None = None  # of an escalation (`Disclosure`): the `tutoring.safety` row's category
    modality: str | None = None  # `voice`, `typed` or `control`
    pasted: bool | None = None  # a typed message that was pasted

    def __post_init__(self) -> None:
        value = self.asr_confidence
        if value is not None and (isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value)):
            raise ValueError("a score is a finite number")
        for name in ("classifier_model", "category"):
            text = getattr(self, name)
            if text is not None and (not isinstance(text, str) or not text):
                raise ValueError(f"{name} is a non-empty text")
        for name in ("stop_floor", "pasted"):
            flag = getattr(self, name)
            if flag is not None and not isinstance(flag, bool):
                raise ValueError(f"{name} is true or false")
        if self.modality is not None and self.modality not in MODALITIES:
            raise ValueError("a modality is voice, typed or control")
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
    plan: SessionPlan = field(repr=False)
    consent_epoch_at_start: int
    epoch: int = 1
    type_ref: ClassVar[str] = "SessionStarted@v2"

    def __post_init__(self) -> None:
        Event.__post_init__(self)
        require_id(self.session_id, "a session id")
        require_id(self.learner_id, "a learner id")
        if not isinstance(self.plan, SessionPlan):
            raise ValueError("a session starts on a plan")
        require_count(self.consent_epoch_at_start, "a consent epoch")
        require_count(self.epoch, "an epoch", 1)


@dataclass(frozen=True)
class ResponseRecorded(Event):
    """The learner's contribution to the prompt `pid`. `found` (the ids of the rubric elements the words cover, sorted),
    `misconception`, `reading` and `grade` are computed by `decide` from the words and the rubric (data-model §5a); `reading` is
    none for a reply to the check-in of an `Explain`, and `grade` is set exactly when the reading is `Covers`."""

    pid: str
    qid: str | None
    text: RedactedText | None = field(repr=False)  # none for a silence
    label: Label
    band: Band
    found: tuple[str, ...] = ()
    misconception: str | None = None
    reading: Reading | None = None
    grade: Grade | None = None
    meta: ResponseMeta = ResponseMeta()
    type_ref: ClassVar[str] = "ResponseRecorded@v2"

    def __post_init__(self) -> None:
        Event.__post_init__(self)
        require_id(self.pid, "a prompt id")
        if self.qid is not None:
            require_id(self.qid, "a question id")
        if self.text is not None and not isinstance(self.text, RedactedText):
            raise ValueError("the learner's words are redacted text")
        if not isinstance(self.label, Label) or not isinstance(self.band, Band):
            raise ValueError("a response has a label and a band")
        found = tuple(self.found)
        if list(found) != sorted(set(found)):
            raise ValueError("the found elements are distinct and sorted")
        object.__setattr__(self, "found", tuple(require_id(i, "an element id") for i in found))
        if self.misconception is not None:
            require_id(self.misconception, "a misconception id")
        if not (self.reading is None or isinstance(self.reading, Reading)) or not (self.grade is None or isinstance(self.grade, Grade)):
            raise ValueError("a response has a reading and a grade or neither")
        if (self.grade is not None) != (self.reading is Reading.COVERS):
            raise ValueError("a grade goes with a covering reading and with no other")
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
    ladder_after: int | None = None  # a `Scaffold`: its level, 1 to 4
    redirects_after: int | None = None  # a `Redirect`, or a `ReEngage` after a silence
    follow_after: int | None = None  # a `Probe` or a `Challenge`
    frus_after: int | None = None
    misconception: str | None = None  # the error a follow-up answers
    meta: MoveMeta = MoveMeta()
    type_ref: ClassVar[str] = "MoveCommitted@v2"

    def __post_init__(self) -> None:
        Event.__post_init__(self)
        if not isinstance(self.move, MoveType) or not isinstance(self.text, str) or not self.text.strip():
            raise ValueError("a move has a type and a text")
        if not isinstance(self.verdict, VerdictRef) or not isinstance(self.meta, MoveMeta):
            raise ValueError("a move has a verdict and meta")
        object.__setattr__(self, "envelope", tuple(self.envelope))
        if not all(isinstance(m, MoveType) for m in self.envelope) or not isinstance(self.policy_reason, str) or not self.policy_reason:
            raise ValueError("a move records its envelope and the policy's reason")
        for value in (self.pid, self.qid, self.misconception):
            if value is not None:
                require_id(value, "a prompt, question or misconception id")
        for counter in (self.ladder_after, self.redirects_after, self.follow_after, self.frus_after):
            if counter is not None:
                require_count(counter, "a counter")


@dataclass(frozen=True)
class QuestionResolved(Event):
    """Understanding evidence (§9), one record for each resolved question. `evidence` is none for an `Unfinished` question and
    `grade` is the acknowledged contribution's own, for an `Articulated` one; `ladder`, `follow` and `frus` are for audit only
    (LRN-I4)."""

    qid: str
    claim: ClaimRef
    concepts: tuple[str, ...]
    step: int
    review: bool
    outcome: OutcomeKind
    evidence: Evidence | None
    grade: Grade | None
    ladder: int
    follow: int
    frus: int
    type_ref: ClassVar[str] = "QuestionResolved@v2"

    def __post_init__(self) -> None:
        Event.__post_init__(self)
        require_id(self.qid, "a question id")
        if not isinstance(self.claim, ClaimRef):
            raise ValueError("a question is about a claim")
        object.__setattr__(self, "concepts", tuple(require_id(c, "a concept id") for c in self.concepts))
        require_count(self.step, "a step")
        if not isinstance(self.review, bool) or not isinstance(self.outcome, OutcomeKind):
            raise ValueError("a question is a review or not, and has an outcome")
        allowed = {
            OutcomeKind.ARTICULATED: (Evidence.INDEPENDENT, Evidence.UNVERIFIED, Evidence.SUPPORTED),
            OutcomeKind.EXPLAINED: (Evidence.EXPLAINED,),
            OutcomeKind.UNFINISHED: (None,),
        }[self.outcome]
        if self.evidence not in allowed:
            raise ValueError("the evidence of a resolved question follows from its outcome")
        graded = self.grade is not None
        if (graded and not isinstance(self.grade, Grade)) or (graded and self.outcome is not OutcomeKind.ARTICULATED):
            raise ValueError("only an articulation has a grade")
        for counter, what in ((self.ladder, "a ladder level"), (self.follow, "a follow-up count"), (self.frus, "a frustration count")):
            require_count(counter, what)


@dataclass(frozen=True)
class SessionPaused(Event):
    reason: PauseReason
    type_ref: ClassVar[str] = "SessionPaused@v2"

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
    type_ref: ClassVar[str] = "SessionResumed@v2"

    def __post_init__(self) -> None:
        Event.__post_init__(self)
        require_count(self.epoch, "an epoch", 1)
        require_count(self.gap_s, "a gap")
        if not isinstance(self.discard, bool) or not is_valid_id(self.connection_id):
            raise ValueError("a resume says whether it discarded, and for which connection")


@dataclass(frozen=True)
class SessionClosed(Event):
    """The last event of a stream. `active_s` is the seconds the session was `Active`: the figure the application passes to the
    learner gate as `used_s` and `002-learner-progress` reports (LRN-Q3)."""

    status: Status
    reason: EndReason | None
    active_s: int
    type_ref: ClassVar[str] = "SessionClosed@v2"

    def __post_init__(self) -> None:
        Event.__post_init__(self)
        if self.status not in (Status.COMPLETED, Status.ENDED) or (self.reason is None) != (self.status is Status.COMPLETED):
            raise ValueError("a session completes without a reason or ends with one")
        if self.reason is not None and not isinstance(self.reason, EndReason):
            raise ValueError("a session ends for a reason of the session")
        require_count(self.active_s, "active seconds")


EVENT_TYPES = (SessionStarted, ResponseRecorded, MoveCommitted, QuestionResolved, SessionPaused, SessionResumed, SessionClosed)
