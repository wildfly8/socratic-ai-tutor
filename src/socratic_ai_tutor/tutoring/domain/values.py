"""The values of the inquiry session (specs/001-tutoring data-model.md §1 and §3): ids, enumerations, the phase, the verdict
reference. Immutable, standard library and `socratic_ai_tutor.shared` only.

The names are the data model's, in snake_case (`last_prompt` for `lastPrompt`). Rejection codes and event names are the
wire words of `contracts/session-events.md`. The ladder's constants are the model's (`H = 4` levels, `S = 3` the first level
whose move states or models the claim): changing one is an amendment.
"""

from __future__ import annotations

import hashlib
import re
from dataclasses import dataclass
from enum import StrEnum
from typing import TypeGuard

from socratic_ai_tutor.shared.ids import ChildId, require_id

LearnerId = ChildId  # `004-family`'s learner id, pseudonymous (`ChildId` until the mechanical rename); the mapping is the identity

_SHA256 = re.compile(r"[0-9a-f]{64}")

LADDER = 4  # H: scaffold levels (L1 re-ask in other words, L2 a narrower question, L3 an example or analogy, L4 a partial explanation)
STATES_FROM = 3  # S: the first level whose move states or models the claim (TUT-D35): L1 and L2 are independent


def is_int(value: object) -> TypeGuard[int]:
    """An integer that is not a bool."""
    return isinstance(value, int) and not isinstance(value, bool)


def is_sha256(value: object) -> bool:
    """64 lower-case hexadecimal digits: a SHA-256 digest as `005-safety` and `006-voice` write it."""
    return isinstance(value, str) and _SHA256.fullmatch(value) is not None


def text_hash(text: str) -> str | None:
    """SHA-256 of the UTF-8 text, as `005-safety` and `006-voice` compute it; `None` for a text that is not Unicode."""
    try:
        return hashlib.sha256(text.encode()).hexdigest()
    except UnicodeEncodeError:
        return None


class Audience(StrEnum):
    """The age band the learner declared at enrolment (`004-family`): it selects the safe-response script and the guards'
    thresholds, never a rule of the aggregate (TUT-D37)."""

    ADULT = "adult"
    MINOR = "minor"


class Label(StrEnum):
    """What the classifier and the guards say of a learner's contribution, never a conclusion about the learner's mind
    (LRN-I4). `Silence` comes from the silence timer; `Stop` and `Disclosure` may be raised by any source and cleared by none
    (TUT-D20)."""

    CLAIM = "Claim"
    QUESTION = "Question"
    UNCERTAIN = "Uncertain"
    OFF_TOPIC = "OffTopic"
    STOP = "Stop"
    FRUSTRATED = "Frustrated"
    DISCLOSURE = "Disclosure"
    SILENCE = "Silence"


class Band(StrEnum):
    """Whether the words were recognised with a confidence at or above the threshold (TUT-Q7); typed input is `High`."""

    HIGH = "High"
    LOW = "Low"


class Reading(StrEnum):
    """How a contribution stands against the open question's rubric (§5a)."""

    COVERS = "Covers"
    PARTIAL = "Partial"
    MISSES = "Misses"


class Grade(StrEnum):
    """The evidence grade of a covering contribution (§5a), computed by the domain: the learner gets the benefit of the doubt in
    the conversation, the record does not (TUT-D7)."""

    CONFIDENT = "Confident"
    DOUBTFUL = "Doubtful"


class Evidence(StrEnum):
    """What a resolved question is worth as evidence of understanding (§5b)."""

    INDEPENDENT = "Independent"
    UNVERIFIED = "Unverified"
    SUPPORTED = "Supported"
    EXPLAINED = "Explained"


# w(c): the frustration weight of a contribution (TUT-D6); every other label weighs nothing
_WEIGHTS: dict[Label | None, int] = {Label.FRUSTRATED: 3, Label.UNCERTAIN: 1, Label.SILENCE: 1}


def weight(label: Label | None) -> int:
    """`w(c)`; no label (a phase that is not an answer) weighs nothing."""
    return _WEIGHTS.get(label, 0)


class MoveType(StrEnum):
    FRAME = "Frame"
    ASK = "Ask"
    PROBE = "Probe"
    CHALLENGE = "Challenge"
    SCAFFOLD = "Scaffold"
    EXPLAIN = "Explain"
    ACKNOWLEDGE = "Acknowledge"
    SUMMARISE = "Summarise"
    REDIRECT = "Redirect"
    RE_ENGAGE = "ReEngage"
    WRAP_UP = "WrapUp"
    SAFE_RESPONSE = "SafeResponse"


CLOSING_MOVES = frozenset({MoveType.WRAP_UP, MoveType.SAFE_RESPONSE})
TEACHING_MOVES = frozenset(MoveType) - CLOSING_MOVES
RESOLVING_MOVES = frozenset({MoveType.ACKNOWLEDGE, MoveType.EXPLAIN})  # after these the claim's terms may be stated


class StepKind(StrEnum):
    FRAME = "Frame"
    GUIDE = "Guide"
    SUMMARISE = "Summarise"


class Status(StrEnum):
    ACTIVE = "Active"
    PAUSED = "Paused"
    COMPLETED = "Completed"
    ENDED = "Ended"

    @property
    def terminal(self) -> bool:
        return self in (Status.COMPLETED, Status.ENDED)


class EndReason(StrEnum):
    LEARNER_STOPPED = "LearnerStopped"  # the learner asked to stop, aloud or with the stop control
    TIME_BUDGET = "TimeBudget"
    SAFETY = "Safety"
    GUARDIAN_STOPPED = "GuardianStopped"  # a minor's guardian stopped it from the portal
    CONSENT_REVOKED = "ConsentRevoked"
    ABANDONED = "Abandoned"
    PROTOCOL_WINDOW = "ProtocolWindow"  # ended by `008-outcomes` before a pilot learner's delay window (OUT-P1)


# the reasons an `EndSession` command may give; the others are decided by the aggregate itself
END_COMMAND_REASONS = frozenset({EndReason.GUARDIAN_STOPPED, EndReason.CONSENT_REVOKED, EndReason.ABANDONED, EndReason.PROTOCOL_WINDOW})


class PauseReason(StrEnum):
    DISCONNECTED = "Disconnected"
    NO_RESPONSE = "NoResponse"
    GUARDIAN_PAUSED = "GuardianPaused"


class OutcomeKind(StrEnum):
    """`Articulated(l, g)`, `Explained` or `Unfinished`; the scaffold level and the grade travel beside it in `QuestionResolved`."""

    ARTICULATED = "Articulated"
    EXPLAINED = "Explained"
    UNFINISHED = "Unfinished"


class PhaseKind(StrEnum):
    READY = "Ready"
    AWAIT_OPEN = "AwaitOpen"  # the reply to the check-in that follows an `Explain`: no question is open
    AWAIT_ANSWER = "AwaitAnswer"  # the reply to the open question
    RESPONDED = "Responded"


@dataclass(frozen=True)
class Phase:
    """What the session is waiting for. `Responded(c)` carries the label of the pending contribution."""

    kind: PhaseKind
    label: Label | None = None

    def __post_init__(self) -> None:
        if (self.kind is PhaseKind.RESPONDED) != (self.label is not None):
            raise ValueError("only a Responded phase has a label, and it always has one")

    @property
    def awaiting(self) -> bool:
        return self.kind in (PhaseKind.AWAIT_OPEN, PhaseKind.AWAIT_ANSWER)


READY = Phase(PhaseKind.READY)
AWAIT_OPEN = Phase(PhaseKind.AWAIT_OPEN)
AWAIT_ANSWER = Phase(PhaseKind.AWAIT_ANSWER)


def responded(label: Label) -> Phase:
    return Phase(PhaseKind.RESPONDED, label)


@dataclass(frozen=True, order=True)
class InquiryRef:
    """A published inquiry of `003-curriculum` at a version (`{inquiry_id, version}`; its content hash is a `Source` of the plan)."""

    inquiry_id: str
    version: int

    def __post_init__(self) -> None:
        require_id(self.inquiry_id, "an inquiry id")
        if not is_int(self.version) or self.version < 1:
            raise ValueError("an inquiry version is a positive integer")


@dataclass(frozen=True, order=True)
class ClaimRef:
    """A claim named with its inquiry: `{inquiry_id, version, claim_id}`. A claim id is unique only within its inquiry, so a claim
    is never named by its id alone (contracts/session-events.md)."""

    inquiry_id: str
    version: int
    claim_id: str

    def __post_init__(self) -> None:
        require_id(self.inquiry_id, "an inquiry id")
        if not is_int(self.version) or self.version < 1:
            raise ValueError("an inquiry version is a positive integer")
        require_id(self.claim_id, "a claim id")

    @property
    def inquiry(self) -> InquiryRef:
        return InquiryRef(self.inquiry_id, self.version)

    def __str__(self) -> str:
        return f"{self.inquiry_id}@{self.version}/{self.claim_id}"


SPEAKABLE_KINDS = frozenset({"Allow", "Preapproved"})  # the verdict kinds a learner may hear (TUT-P1)


@dataclass(frozen=True)
class VerdictRef:
    """`005-safety`'s verdict as the session holds it: its id, the SHA-256 of the exact text it judged, the policy version and
    the kind (`Allow` and `Preapproved` may be spoken)."""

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
