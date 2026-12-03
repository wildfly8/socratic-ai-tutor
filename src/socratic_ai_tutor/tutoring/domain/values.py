"""The values of the lesson (specs/001-tutoring data-model.md §1 and §3): ids, enumerations, the phase, the verdict
reference. Immutable, standard library and `socratic_ai_tutor.shared` only.

The names are the data model's, in snake_case (`last_prompt` for `lastPrompt`). Rejection codes and event names are the
wire words of `contracts/session-events.md`.
"""

from __future__ import annotations

import hashlib
import re
from dataclasses import dataclass
from enum import StrEnum
from typing import TypeGuard

from socratic_ai_tutor.shared.ids import ChildId, require_id

LearnerId = ChildId  # `004-family`'s ChildId, pseudonymous; the mapping is the identity (data-model §1)

_SHA256 = re.compile(r"[0-9a-f]{64}")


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


class Classification(StrEnum):
    """What the child's response was. `Correct` comes only from the deterministic matcher (TUT-D18); an answer in the
    child's first language that shows the meaning is `Partial` (TUT-D19)."""

    CORRECT = "Correct"
    PARTIAL = "Partial"
    INCORRECT = "Incorrect"
    DONT_KNOW = "DontKnow"
    SILENCE = "Silence"
    OFF_TOPIC = "OffTopic"
    FRUSTRATED = "Frustrated"
    STOP_REQUEST = "StopRequest"
    UNSAFE = "Unsafe"


class Grade(StrEnum):
    """The evidence grade of a `Correct` response (TUT-D7, TUT-D18): the child gets the benefit of the doubt, the record
    does not."""

    CONFIDENT = "Confident"
    DOUBTFUL = "Doubtful"


# w(c): the frustration weight of a response (TUT-D6); every other classification weighs nothing
_WEIGHTS: dict[Classification | None, int] = {
    Classification.FRUSTRATED: 3, Classification.DONT_KNOW: 1, Classification.SILENCE: 1,
}


def weight(classification: Classification | None) -> int:
    """`w(c)`; no classification (a phase that is not an answer) weighs nothing."""
    return _WEIGHTS.get(classification, 0)


class MoveType(StrEnum):
    NARRATE = "Narrate"
    ASK_OPEN = "AskOpen"
    ACKNOWLEDGE = "Acknowledge"
    ASK = "Ask"
    HINT = "Hint"
    REDIRECT = "Redirect"
    CONFIRM = "Confirm"
    REVEAL = "Reveal"
    RECAP = "Recap"
    RE_ENGAGE = "ReEngage"
    WRAP_UP = "WrapUp"
    SAFE_RESPONSE = "SafeResponse"


CLOSING_MOVES = frozenset({MoveType.WRAP_UP, MoveType.SAFE_RESPONSE})
TEACHING_MOVES = frozenset(MoveType) - CLOSING_MOVES
RESOLVING_MOVES = frozenset({MoveType.CONFIRM, MoveType.REVEAL, MoveType.ACKNOWLEDGE})  # after these the word may be said


class StepKind(StrEnum):
    NARRATE = "Narrate"
    ASK_OPEN = "AskOpen"
    ELICIT = "Elicit"
    CHECK = "Check"
    RECAP = "Recap"


GRADED = frozenset({StepKind.ELICIT, StepKind.CHECK})


class Status(StrEnum):
    ACTIVE = "Active"
    PAUSED = "Paused"
    COMPLETED = "Completed"
    ENDED = "Ended"

    @property
    def terminal(self) -> bool:
        return self in (Status.COMPLETED, Status.ENDED)


class EndReason(StrEnum):
    CHILD_STOPPED = "ChildStopped"
    TIME_BUDGET = "TimeBudget"
    SAFETY = "Safety"
    GUARDIAN_STOPPED = "GuardianStopped"
    CONSENT_REVOKED = "ConsentRevoked"
    ABANDONED = "Abandoned"
    PROTOCOL_WINDOW = "ProtocolWindow"  # ended by `008-outcomes` before a pilot learner's delay window (OUT-P1)


# the reasons an `EndSession` command may give; the others are decided by the aggregate itself
END_COMMAND_REASONS = frozenset(
    {EndReason.GUARDIAN_STOPPED, EndReason.CONSENT_REVOKED, EndReason.ABANDONED, EndReason.PROTOCOL_WINDOW}
)


class PauseReason(StrEnum):
    DISCONNECTED = "Disconnected"
    NO_RESPONSE = "NoResponse"
    GUARDIAN_PAUSED = "GuardianPaused"


class OutcomeKind(StrEnum):
    """`Correct(h, g)`, `Revealed` or `Unfinished`; the hint level and the grade travel beside it in `QuestionResolved`."""

    CORRECT = "Correct"
    REVEALED = "Revealed"
    UNFINISHED = "Unfinished"


class PhaseKind(StrEnum):
    READY = "Ready"
    AWAIT_OPEN = "AwaitOpen"
    AWAIT_GRADED = "AwaitGraded"
    RESPONDED = "Responded"


@dataclass(frozen=True)
class Phase:
    """What the lesson is waiting for. `Responded(c)` carries the classification of the pending response."""

    kind: PhaseKind
    classification: Classification | None = None

    def __post_init__(self) -> None:
        if (self.kind is PhaseKind.RESPONDED) != (self.classification is not None):
            raise ValueError("only a Responded phase has a classification, and it always has one")

    @property
    def awaiting(self) -> bool:
        return self.kind in (PhaseKind.AWAIT_OPEN, PhaseKind.AWAIT_GRADED)


READY = Phase(PhaseKind.READY)
AWAIT_OPEN = Phase(PhaseKind.AWAIT_OPEN)
AWAIT_GRADED = Phase(PhaseKind.AWAIT_GRADED)


def responded(classification: Classification) -> Phase:
    return Phase(PhaseKind.RESPONDED, classification)


@dataclass(frozen=True, order=True)
class ObjectiveId:
    """A curriculum item at a version, `itemId@v` (`003-curriculum`)."""

    item_id: str
    version: int

    def __post_init__(self) -> None:
        require_id(self.item_id, "an item id")
        if not is_int(self.version) or self.version < 1:
            raise ValueError("an item version is a positive integer")

    def __str__(self) -> str:
        return f"{self.item_id}@{self.version}"


SPEAKABLE_KINDS = frozenset({"Allow", "Preapproved"})  # the verdict kinds a child may hear (TUT-P1)


@dataclass(frozen=True)
class VerdictRef:
    """`005-safety`'s verdict as the lesson holds it: its id, the SHA-256 of the exact text it judged, the policy version and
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
