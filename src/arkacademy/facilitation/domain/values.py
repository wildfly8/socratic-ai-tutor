"""Values of the facilitation context (specs/011-facilitation data-model.md §1): enumerations (wire words), the floor, the
attribution, the references a move may carry, the verdict a move is bound to, the move itself.

Everything here is immutable and standard library plus `arkacademy.shared`. `Attribution` is this context's own value of the
shape `006-voice` delivers (VOX-I4): a contract test pins that the two agree (FAC-I6); it is not shared code.
"""

from __future__ import annotations

import hashlib
import math
import re
from dataclasses import dataclass, field
from enum import StrEnum
from typing import TypeGuard

from arkacademy.shared.ids import is_valid_id, require_id

_SHA256 = re.compile(r"[0-9a-f]{64}")


def is_int(value: object) -> TypeGuard[int]:
    """An integer that is not a bool."""
    return isinstance(value, int) and not isinstance(value, bool)


def is_sha256(value: object) -> bool:
    return isinstance(value, str) and _SHA256.fullmatch(value) is not None


def text_hash(text: str) -> str | None:
    """SHA-256 of the UTF-8 text, as `005-safety` and `006-voice` compute it; `None` for a text that is not Unicode."""
    try:
        return hashlib.sha256(text.encode()).hexdigest()
    except UnicodeEncodeError:
        return None


MAIN_ROOM = "main"


class ClassStatus(StrEnum):
    OPEN = "Open"
    RUNNING = "Running"
    CLOSING = "Closing"
    ENDED = "Ended"


class EndReason(StrEnum):
    COMPLETED = "Completed"
    TIME_BUDGET = "TimeBudget"
    TEACHER_ENDED = "TeacherEnded"
    ABANDONED = "Abandoned"


END_COMMAND_REASONS = frozenset({EndReason.TEACHER_ENDED, EndReason.ABANDONED})  # what `EndClass` may say


class RoomMode(StrEnum):
    LIVE = "Live"
    PAUSED = "Paused"
    TAKEN_OVER = "TakenOver"
    HANDED_BACK = "HandedBack"
    SAFETY_HOLD = "SafetyHold"


class FloorKind(StrEnum):
    FREE = "Free"
    LUMI = "Lumi"
    TEACHER = "Teacher"
    CHILD = "Child"


@dataclass(frozen=True)
class Floor:
    """The one holder of a room's floor: nobody, Lumi's move, the teacher or a child (FAC-I2 S4)."""

    kind: FloorKind
    ref: str | None = None  # the move id of `Lumi(m)`, the participant of `Child(p)`

    def __post_init__(self) -> None:
        if (self.kind in (FloorKind.LUMI, FloorKind.CHILD)) != (self.ref is not None):
            raise ValueError("Lumi and Child name their holder; Free and Teacher name none")
        if self.ref is not None:
            require_id(self.ref, "a floor holder")


FREE = Floor(FloorKind.FREE)
TEACHER_FLOOR = Floor(FloorKind.TEACHER)


def lumi(move_id: str) -> Floor:
    return Floor(FloorKind.LUMI, move_id)


def child(participant: str) -> Floor:
    return Floor(FloorKind.CHILD, participant)


class Facet(StrEnum):
    CONSENT = "Consent"
    GATE = "Gate"
    PRESENT = "Present"
    OPTED_OUT = "OptedOut"


@dataclass(frozen=True)
class Facets:
    """The four facets of eligibility (FAC-D3). `eligible` is a function of them and of nothing else (FAC-I1 S4)."""

    consent: bool
    gate: bool
    present: bool
    opted_out: bool = False

    @property
    def eligible(self) -> bool:
        return self.consent and self.gate and self.present and not self.opted_out

    def with_facet(self, facet: Facet, value: bool) -> Facets:
        if facet is Facet.CONSENT:
            return Facets(value, self.gate, self.present, self.opted_out)
        if facet is Facet.GATE:
            return Facets(self.consent, value, self.present, self.opted_out)
        if facet is Facet.PRESENT:
            return Facets(self.consent, self.gate, value, self.opted_out)
        return Facets(self.consent, self.gate, self.present, value)

    def __post_init__(self) -> None:
        if not all(isinstance(v, bool) for v in (self.consent, self.gate, self.present, self.opted_out)):
            raise ValueError("a facet is true or false")


class MoveKind(StrEnum):
    PHASE_INTRO = "PhaseIntro"
    PROMPT_ROOM = "PromptRoom"
    CALL_AND_RESPONSE = "CallAndResponse"
    PAIR_PROMPT = "PairPrompt"
    HAND_SIGNAL = "HandSignal"
    PRAISE_GROUP = "PraiseGroup"
    WAIT_CUE = "WaitCue"
    RE_ANCHOR = "ReAnchor"
    HAND_BACK = "HandBack"
    WRAP_UP = "WrapUp"
    GOODBYE = "Goodbye"
    RESUME_CUE = "ResumeCue"
    SAFE_RESPONSE = "SafeResponseToRoom"
    INVITE = "Invite"
    RELEASE_TURN = "ReleaseTurn"
    ECHO_CHILD = "EchoChild"


SLOT = "{nickname}"
OWN_SLOT = "{own}"  # the child's own words, in an `EchoChild` only (003 contracts/facilitation-moves.md)
SLOT_KINDS = frozenset({MoveKind.INVITE, MoveKind.RELEASE_TURN})  # the only texts that may name a child
ADDRESSED_KINDS = frozenset({MoveKind.INVITE, MoveKind.RELEASE_TURN, MoveKind.ECHO_CHILD})  # kinds with an addressee
PROMPT_KINDS = frozenset({MoveKind.INVITE, MoveKind.PROMPT_ROOM, MoveKind.CALL_AND_RESPONSE, MoveKind.PAIR_PROMPT})
SCRIPT_KINDS = frozenset({MoveKind.PROMPT_ROOM, MoveKind.CALL_AND_RESPONSE, MoveKind.PAIR_PROMPT, MoveKind.HAND_SIGNAL,
                          MoveKind.PRAISE_GROUP, MoveKind.WAIT_CUE})  # what a phase's script may hold (§6, E8)
SAFE_SCRIPTS = frozenset({"grp.safe.room", "grp.safe.pause", "grp.safe.handback", "grp.safe.breakout_end", "grp.safe.limit"})
SAFE_SCRIPT_ROOM = "grp.safe.room"  # after an attributed flag
SAFE_SCRIPT_PAUSE = "grp.safe.pause"  # after an unattributed one


class TurnOutcome(StrEnum):
    SPOKE = "Spoke"
    DECLINED = "Declined"
    TIMED_OUT = "TimedOut"
    PREEMPTED = "Preempted"
    INTERRUPTED = "Interrupted"


class SpeechOutcome(StrEnum):
    COMPLETED = "Completed"
    ABANDONED = "Abandoned"


class YieldCause(StrEnum):
    TEACHER = "Teacher"
    CHILD_SPOKE = "ChildSpoke"
    ELIGIBILITY = "Eligibility"
    SAFETY = "Safety"
    CRASH = "Crash"
    TIMEOUT = "Timeout"  # the speech outlived `max_speech_s`
    MOVED = "Moved"  # the room closed or the addressee left it


COMMAND_YIELD_CAUSES = frozenset(YieldCause)  # `YieldFloor` accepts any cause of the table


class RemoveReason(StrEnum):
    CONSENT_REVOKED = "ConsentRevoked"
    DELETED = "Deleted"
    TEACHER_REMOVED = "TeacherRemoved"
    LEFT = "Left"
    SAFETY_BLOCK = "SafetyBlock"
    MINUTES_ENDED = "MinutesEnded"


class ReleaseCause(StrEnum):
    DECLINED = "Declined"
    SAFETY = "Safety"


class BreakoutCloseReason(StrEnum):
    TEACHER = "Teacher"
    ACK_LOST = "AckLost"
    CLOSING = "Closing"
    PHASE_ENDED = "PhaseEnded"


class HandBackCause(StrEnum):
    LADDER = "Ladder"
    POLICY = "Policy"
    TIMER = "Timer"


class AdvanceCause(StrEnum):
    TIMER = "Timer"
    SKIP = "Skip"


class DriftKind(StrEnum):
    DOMINANCE = "Dominance"
    SILENCE = "Silence"
    OFF_TOPIC = "OffTopic"
    OVERRUN = "Overrun"
    TEACHER_CUE = "TeacherCue"


class SpeakerKind(StrEnum):
    CHILD = "Child"
    TEACHER = "Teacher"
    UNKNOWN = "Unknown"


class AttributionSource(StrEnum):
    TRACK = "Track"
    DIARIZATION = "Diarization"


class UnattributedReason(StrEnum):
    LOW_CONFIDENCE = "LowConfidence"
    OVERLAP = "Overlap"
    UNKNOWN_SPEAKER = "UnknownSpeaker"
    MIXED_TRACK_UNBOUND = "MixedTrackUnbound"


@dataclass(frozen=True)
class Known:
    """`Known(participant, source, confidence)`: the speaker, on the evidence of a track or of diarization (VOX-I4)."""

    participant: str
    source: AttributionSource
    confidence: float

    def __post_init__(self) -> None:
        require_id(self.participant, "a participant")
        if not isinstance(self.source, AttributionSource):
            raise ValueError("a source is Track or Diarization")
        if isinstance(self.confidence, bool) or not isinstance(self.confidence, int | float) or not 0 <= self.confidence <= 1:
            raise ValueError("a confidence is a number from 0 to 1")
        if not math.isfinite(self.confidence):
            raise ValueError("a confidence is a number from 0 to 1")


@dataclass(frozen=True)
class Unattributed:
    """`Unattributed(reason)`: used for the floor and for safety only; it credits nobody (FAC-I6)."""

    reason: UnattributedReason

    def __post_init__(self) -> None:
        if not isinstance(self.reason, UnattributedReason):
            raise ValueError("an unattributed utterance has a reason")


Attribution = Known | Unattributed


@dataclass(frozen=True)
class PlanItem:
    item_id: str

    def __post_init__(self) -> None:
        require_id(self.item_id, "a plan item")


@dataclass(frozen=True)
class NicknameRef:
    """The nickname of the addressee of an invitation (FAC-I5 S3); the nickname itself is read from the roster."""

    participant: str

    def __post_init__(self) -> None:
        require_id(self.participant, "a participant")


@dataclass(frozen=True)
class OwnUtterance:
    """One of the addressee's own aloud utterances, only in an `EchoChild` (FAC-I5 P)."""

    participant: str
    utterance: str

    def __post_init__(self) -> None:
        require_id(self.participant, "a participant")
        require_id(self.utterance, "an utterance")


Ref = PlanItem | NicknameRef | OwnUtterance  # a closed sum: no reference to a ledger value, an evidence record, a hint level, a mistake


@dataclass(frozen=True)
class VerdictRef:
    """`005-safety`'s verdict as the class holds it: its id, the SHA-256 of the exact text it judged, the policy version and the
    kind (`Allow` bound to the text, or `Preapproved`)."""

    id: str
    text_hash: str
    policy_version: str
    kind: str

    def __post_init__(self) -> None:
        require_id(self.id, "a verdict id")
        if not is_sha256(self.text_hash):
            raise ValueError("a verdict is bound to a SHA-256 text hash")
        if not isinstance(self.policy_version, str) or not self.policy_version:
            raise ValueError("a verdict names its policy version")
        if not isinstance(self.kind, str) or not self.kind:
            raise ValueError("a verdict has a kind")


@dataclass(frozen=True)
class Move:
    """What the facilitator says: `move_ref` names the plan's pre-approved move (None when a model worded it), `refs` are its only
    sources, `ctx_digest` the digest of the context the realizer was given (FAC-I5 S2)."""

    id: str
    kind: MoveKind
    move_ref: str | None
    addressee: str | None
    refs: tuple[Ref, ...]
    text: str = field(repr=False)
    verdict: VerdictRef
    ctx_digest: str

    def __post_init__(self) -> None:
        require_id(self.id, "a move id")
        if not isinstance(self.kind, MoveKind):
            raise ValueError("a move has a kind")
        if self.move_ref is not None:
            require_id(self.move_ref, "a plan move")
        if self.addressee is not None:
            require_id(self.addressee, "an addressee")
        if not isinstance(self.text, str) or not self.text.strip():
            raise ValueError("a move has a text")
        if not is_sha256(self.ctx_digest):
            raise ValueError("a context digest is a SHA-256")
        if not isinstance(self.refs, tuple) or not all(isinstance(r, PlanItem | NicknameRef | OwnUtterance) for r in self.refs):
            raise ValueError("refs are a tuple of references")

    @property
    def text_hash(self) -> str | None:
        return text_hash(self.text)


class TeacherActionKind(StrEnum):
    PAUSE = "Pause"
    RESUME = "Resume"
    SKIP = "Skip"
    TAKE_OVER = "TakeOver"
    RELEASE = "Release"
    INVITE_CHILD = "InviteChild"
    REMOVE_CHILD = "RemoveChild"
    CUE = "Cue"
    ACKNOWLEDGE_BREAKOUT = "AcknowledgeBreakout"
    END = "End"


@dataclass(frozen=True)
class TeacherAction:
    """A teacher's command: `room` for the commands that name one (`None`: every room, for Pause, Resume and Cue), `child` for
    InviteChild and RemoveChild, `cue` the kind of a Cue."""

    kind: TeacherActionKind
    room: str | None = None
    child: str | None = None
    cue: str | None = None

    def __post_init__(self) -> None:
        if not isinstance(self.kind, TeacherActionKind):
            raise ValueError("a teacher action has a kind")
        for value in (self.room, self.child, self.cue):
            if value is not None and not is_valid_id(value):
                raise ValueError("a teacher action names rooms, children and cues by id")
