"""The commands of a class (specs/011-facilitation data-model.md §4).

Every command carries `cmd_id` (derived by the application from the input that caused it, FAC-D15), `epoch` (the lease number of
the runner that issues it) and `now`. A command is a value: it refuses what cannot be read at all when it is made, and `decide`
refuses everything else by returning a `Rejection`, so `decide` never raises for a command it is given. What a guard needs from
outside the aggregate arrives as a field: the facets of an admitted child, the attribution an utterance was given by `006`, the
policies that were revoked.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime

from arkacademy.shared.childdata import Nickname, RedactedText
from arkacademy.shared.ids import require_id

from .events import require_count, require_utc
from .plan import GroupPlan, PlanRef
from .values import (
    Attribution,
    BreakoutCloseReason,
    EndReason,
    Facet,
    Facets,
    Move,
    RemoveReason,
    SpeakerKind,
    SpeechOutcome,
    TeacherAction,
    YieldCause,
)


@dataclass(frozen=True)
class Command:
    cmd_id: str
    epoch: int
    now: datetime

    def __post_init__(self) -> None:
        require_id(self.cmd_id, "a command id")
        require_count(self.epoch, "an epoch", 1)
        require_utc(self.now, "a command's time")


@dataclass(frozen=True)
class OpenClass(Command):
    class_id: str
    plan_ref: PlanRef
    plan: GroupPlan = field(repr=False)
    teachers: tuple[str, ...]
    held_out: tuple[str, ...] = ()  # `item_id@version` of the words held out for this class (008 OUT-P1 S5), frozen into `ClassOpened`


@dataclass(frozen=True)
class AdmitChild(Command):
    participant: str
    room: str
    nickname: Nickname = field(repr=False)
    facets: Facets
    epoch_at_join: int


@dataclass(frozen=True)
class ChangeEligibility(Command):
    participant: str
    facet: Facet
    value: bool
    cause: str


@dataclass(frozen=True)
class RemoveParticipant(Command):
    participant: str
    reason: RemoveReason


@dataclass(frozen=True)
class StartClass(Command):
    pass


@dataclass(frozen=True)
class OpenBreakout(Command):
    room: str
    members: tuple[str, ...]


@dataclass(frozen=True)
class CloseBreakout(Command):
    room: str
    reason: BreakoutCloseReason


@dataclass(frozen=True)
class AcknowledgeTeacher(Command):
    teacher: str


@dataclass(frozen=True)
class ObserveSpeech(Command):
    """An utterance of the room, with the attribution `006` gave it. `declined` says that the runner's stop floor read the
    child's own words as a refusal; `off_topic` is the classifier's label of the utterance (never a statement about the child)."""

    room: str
    utterance: str
    attribution: Attribution
    kind: SpeakerKind
    duration_ms: int
    text: RedactedText | None = field(repr=False, default=None)
    off_topic: bool = False
    declined: bool = False


@dataclass(frozen=True)
class CommitMove(Command):
    room: str
    move: Move
    basis: int
    revoked_policies: frozenset[str] = frozenset()


@dataclass(frozen=True)
class EndLumiSpeech(Command):
    room: str
    move_id: str
    outcome: SpeechOutcome


@dataclass(frozen=True)
class YieldFloor(Command):
    room: str
    cause: YieldCause


@dataclass(frozen=True)
class CreditChild(Command):
    """Credit `participant` for the utterance `utterance`. It carries no attribution: the credit reads `heard` (FAC-I6 S1)."""

    room: str
    participant: str
    utterance: str


@dataclass(frozen=True)
class ApplyTeacherCommand(Command):
    teacher: str
    action: TeacherAction


@dataclass(frozen=True)
class RaiseSafetyHold(Command):
    room: str
    cause: str
    utterance: str | None
    attribution: Attribution


@dataclass(frozen=True)
class Tick(Command):
    """A timer fired: `room` for the room's floor deadline, `None` for the class watchdog (budget, acknowledgements, phases, drift)."""

    room: str | None = None


@dataclass(frozen=True)
class EndClass(Command):
    reason: EndReason


@dataclass(frozen=True)
class ResumeClass(Command):
    """The runner restarts: `epoch` is the old epoch + 1 and `connection_id` the new room connection (its id is the command's cause)."""

    connection_id: str = "conn"


COMMANDS: tuple[type[Command], ...] = (
    OpenClass, AdmitChild, ChangeEligibility, RemoveParticipant, StartClass, OpenBreakout, CloseBreakout, AcknowledgeTeacher,
    ObserveSpeech, CommitMove, EndLumiSpeech, YieldFloor, CreditChild, ApplyTeacherCommand, RaiseSafetyHold, Tick, EndClass,
    ResumeClass,
)
