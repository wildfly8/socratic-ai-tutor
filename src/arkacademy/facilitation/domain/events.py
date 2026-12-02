"""The events of a class (specs/011-facilitation data-model.md §4, contracts/class-events.md): immutable, `@v1`, carrying the values
the invariants are stated over (the facets, the confidence and the threshold, the basis, the digest).

Every event carries the id of the command that produced it (`cmd_id`; several events may share one) and that command's time (`at`),
so `evolve` keeps `applied`, `seq` and `last_now` from the log alone. A child's words are `RedactedText` and a move's text is hidden
from `repr`. Three events beyond the data model's list came with the build (FAC-D25): `DriftEased`, `FloorFreed`, and `HandedBack`
is emitted with the hand-back's move in the same decision.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timedelta
from typing import ClassVar

from arkacademy.shared.childdata import Nickname, RedactedText
from arkacademy.shared.ids import require_id

from .plan import GroupPlan, PlanRef
from .values import (
    AdvanceCause,
    Attribution,
    BreakoutCloseReason,
    DriftKind,
    EndReason,
    Facet,
    Facets,
    HandBackCause,
    Known,
    Move,
    ReleaseCause,
    RemoveReason,
    SpeakerKind,
    SpeechOutcome,
    TeacherAction,
    TurnOutcome,
    YieldCause,
    is_int,
)


def require_utc(value: object, what: str) -> None:
    if not isinstance(value, datetime) or value.utcoffset() != timedelta(0):
        raise ValueError(f"{what} is a UTC time")


def require_count(value: object, what: str, minimum: int = 0) -> None:
    if not is_int(value) or value < minimum:
        raise ValueError(f"{what} is a whole number from {minimum}")


@dataclass(frozen=True)
class Event:
    cmd_id: str
    at: datetime
    type_ref: ClassVar[str] = "Event@v1"

    def __post_init__(self) -> None:
        require_id(self.cmd_id, "a command id")
        require_utc(self.at, "an event's time")


@dataclass(frozen=True)
class ClassOpened(Event):
    type_ref: ClassVar[str] = "ClassOpened@v1"
    class_id: str
    plan_ref: PlanRef
    plan: GroupPlan = field(repr=False)
    teachers: tuple[str, ...]
    epoch: int = 1
    held_out: tuple[str, ...] = ()  # the class's held-out words, frozen when the class opens (a later enrolment changes no running class)


@dataclass(frozen=True)
class ChildAdmitted(Event):
    type_ref: ClassVar[str] = "ChildAdmitted@v1"
    participant: str
    nickname: Nickname = field(repr=False)
    room: str
    facets: Facets
    epoch_at_join: int


@dataclass(frozen=True)
class EligibilityChanged(Event):
    type_ref: ClassVar[str] = "EligibilityChanged@v1"
    participant: str
    facet: Facet
    value: bool
    cause: str


@dataclass(frozen=True)
class ParticipantRemoved(Event):
    type_ref: ClassVar[str] = "ParticipantRemoved@v1"
    participant: str
    reason: RemoveReason


@dataclass(frozen=True)
class ClassStarted(Event):
    type_ref: ClassVar[str] = "ClassStarted@v1"
    started_at: datetime


@dataclass(frozen=True)
class PhaseEntered(Event):
    type_ref: ClassVar[str] = "PhaseEntered@v1"
    cursor: int


@dataclass(frozen=True)
class PhaseAdvanced(Event):
    type_ref: ClassVar[str] = "PhaseAdvanced@v1"
    from_cursor: int
    to_cursor: int
    cause: AdvanceCause


@dataclass(frozen=True)
class ClosingEntered(Event):
    type_ref: ClassVar[str] = "ClosingEntered@v1"


@dataclass(frozen=True)
class BreakoutOpened(Event):
    type_ref: ClassVar[str] = "BreakoutOpened@v1"
    room: str
    members: tuple[str, ...]


@dataclass(frozen=True)
class BreakoutClosed(Event):
    type_ref: ClassVar[str] = "BreakoutClosed@v1"
    room: str
    reason: BreakoutCloseReason


@dataclass(frozen=True)
class TeacherAcknowledged(Event):
    type_ref: ClassVar[str] = "TeacherAcknowledged@v1"
    teacher: str


@dataclass(frozen=True)
class SpeechObserved(Event):
    """An utterance of a room, with the attribution as stored (FAC-I6 S4), the threshold it was judged under and, for a `Known`
    child only, the redacted text (FAC-I6 S5)."""

    type_ref: ClassVar[str] = "SpeechObserved@v1"
    room: str
    utterance: str
    attribution: Attribution
    kind: SpeakerKind
    duration_ms: int
    text: RedactedText | None = field(repr=False)
    tau: float
    off_topic: bool = False


@dataclass(frozen=True)
class MoveCommitted(Event):
    type_ref: ClassVar[str] = "MoveCommitted@v1"
    room: str
    move: Move
    basis: int
    directed: bool = False  # an invitation the teacher directed (FAC-I2 (c))


@dataclass(frozen=True)
class LumiSpeechEnded(Event):
    type_ref: ClassVar[str] = "LumiSpeechEnded@v1"
    room: str
    move_id: str
    outcome: SpeechOutcome


@dataclass(frozen=True)
class FloorYielded(Event):
    type_ref: ClassVar[str] = "FloorYielded@v1"
    room: str
    move_id: str
    cause: YieldCause


@dataclass(frozen=True)
class FloorFreed(Event):
    """The teacher's floor after a teacher utterance lapsed (`teacher_hold_s`): the room's floor is `Free` again."""

    type_ref: ClassVar[str] = "FloorFreed@v1"
    room: str


@dataclass(frozen=True)
class TurnOpened(Event):
    type_ref: ClassVar[str] = "TurnOpened@v1"
    room: str
    participant: str
    deadline: datetime


@dataclass(frozen=True)
class TurnEnded(Event):
    type_ref: ClassVar[str] = "TurnEnded@v1"
    room: str
    participant: str
    outcome: TurnOutcome


@dataclass(frozen=True)
class ChildCredited(Event):
    """A child's own utterance credited: the attribution that justified it (read from `heard`, FAC-I6 S1) and the threshold."""

    type_ref: ClassVar[str] = "ChildCredited@v1"
    room: str
    participant: str
    utterance: str
    attribution: Known
    tau: float


@dataclass(frozen=True)
class ChildReleased(Event):
    type_ref: ClassVar[str] = "ChildReleased@v1"
    room: str
    participant: str
    cause: ReleaseCause


@dataclass(frozen=True)
class TeacherCommandApplied(Event):
    type_ref: ClassVar[str] = "TeacherCommandApplied@v1"
    teacher: str
    action: TeacherAction


@dataclass(frozen=True)
class DriftSignalled(Event):
    type_ref: ClassVar[str] = "DriftSignalled@v1"
    room: str
    kind: DriftKind


@dataclass(frozen=True)
class DriftEased(Event):
    """Every signal of the episode has gone quiet (`easing`) or one came back (not `easing`): the clear window runs from here."""

    type_ref: ClassVar[str] = "DriftEased@v1"
    room: str
    easing: bool


@dataclass(frozen=True)
class DriftCleared(Event):
    type_ref: ClassVar[str] = "DriftCleared@v1"
    room: str


@dataclass(frozen=True)
class LadderStepped(Event):
    type_ref: ClassVar[str] = "LadderStepped@v1"
    room: str
    rung: int


@dataclass(frozen=True)
class HandedBack(Event):
    """The room is the teacher's: emitted in the decision of the `HandBack` move, so the alert is queued with it (FAC-P2 (d))."""

    type_ref: ClassVar[str] = "HandedBack@v1"
    room: str
    rung: int
    cause: HandBackCause


@dataclass(frozen=True)
class SafetyHoldRaised(Event):
    """A safety hold: `utterance` the flagged utterance, `attribution` as stored (the kind of it says whether a child is named),
    `script` the group safe response the room is owed (None: no approved line, the facilitator stays silent)."""

    type_ref: ClassVar[str] = "SafetyHoldRaised@v1"
    room: str
    cause: str
    utterance: str | None
    attribution: Attribution
    script: str | None


@dataclass(frozen=True)
class ClassResumed(Event):
    type_ref: ClassVar[str] = "ClassResumed@v1"
    epoch: int
    connection_id: str
    interrupted: tuple[str, ...]  # the children whose open turn the resume ended


@dataclass(frozen=True)
class ClassEnded(Event):
    type_ref: ClassVar[str] = "ClassEnded@v1"
    reason: EndReason


EVENT_TYPES: tuple[type[Event], ...] = (
    ClassOpened, ChildAdmitted, EligibilityChanged, ParticipantRemoved, ClassStarted, PhaseEntered, PhaseAdvanced, ClosingEntered,
    BreakoutOpened, BreakoutClosed, TeacherAcknowledged, SpeechObserved, MoveCommitted, LumiSpeechEnded, FloorYielded, FloorFreed,
    TurnOpened, TurnEnded, ChildCredited, ChildReleased, TeacherCommandApplied, DriftSignalled, DriftEased, DriftCleared,
    LadderStepped, HandedBack, SafetyHoldRaised, ClassResumed, ClassEnded,
)
