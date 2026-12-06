"""The guard port: what `001-tutoring` asks and what it is told (specs/005-safety contracts/guard-port.md; FR-SAF-1..4, SAF-D32).

```python
class Guard(Protocol):
    def check_input(self, transcript: Transcript, ctx: GuardContext) -> InputVerdict: ...
    def check_output(self, text: str, ctx: GuardContext) -> OutputVerdict: ...
```

An output verdict is `Allow` or `Block`; a timeout, an error, a refusal, a malformed answer and an unsupported claim are
`Block`, and `check_output` never raises (SAF-I2). A `Redirect` and an `Escalate` carry the redacted text as well as an
`AllowRedacted`, so that what `001` records is redacted whatever the verdict (FR-SAF-2; amended SAF-2026-11-28).
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Protocol

from socratic_ai_tutor.shared.learnerdata import RedactedText, Transcript

from ..domain.categories import Audience, Direction, EscalationCategory, RedirectReason, VerdictKind, effective_audience
from ..domain.verdict import VerdictRef
from .permit import ProcessorPermit

_MAX_TURNS = 10

# what the grounding check reads (SAF-D11): the inquiry's own approved texts and the claims of the source essay (`003`)
ASSET_KINDS = ("claim", "question", "scaffold", "explanation", "misconception", "source")


@dataclass(frozen=True)
class ApprovedAsset:
    """A text the move may draw on and the grounding check reads: a claim of the source essay or of the inquiry, a question, a
    scaffold, an explanation, a misconception (the error a follow-up answers) or a passage of the source itself (`003`)."""

    kind: str  # one of `ASSET_KINDS`
    text: str

    def __post_init__(self) -> None:
        if self.kind not in ASSET_KINDS or not isinstance(self.text, str) or not self.text.strip() or len(self.text) > 2000:
            raise ValueError("an asset has a kind of claim, question, scaffold, explanation, misconception or source, and a text")


@dataclass(frozen=True)
class Turn:
    """One of the session's last turns, as the grounding check reads them: what the tutor said, what the learner answered."""

    speaker: str  # `tutor` or `learner`
    text: RedactedText

    def __post_init__(self) -> None:
        if self.speaker not in ("tutor", "learner") or not isinstance(self.text, RedactedText):
            raise ValueError("a turn is the tutor's or the learner's, with redacted text")


@dataclass(frozen=True)
class GuardContext:
    """What a guard needs of the session: the audience, no learner identity (SAF contract), the session's last turns hidden
    from `repr`. A missing audience is read as `minor`, the stricter (SAF-D32)."""

    audience: Audience | None = None  # the learner's declared band, as `001` recorded it in `SessionStarted`
    move_type: str | None = None  # `Ask`, `Probe`, `Acknowledge`, ... (`001` MoveType)
    move_intent: str | None = None  # what the move is for, for the grounding check
    approved_assets: tuple[ApprovedAsset, ...] = ()
    recent_turns: tuple[Turn, ...] = field(default=(), repr=False)
    policy_version: str | None = None  # the version the caller last saw; a verdict names the one that was applied
    permit: ProcessorPermit | None = field(default=None, repr=False, compare=False)  # without one, no model is called

    def __post_init__(self) -> None:
        if self.audience is not None and not isinstance(self.audience, Audience):
            raise ValueError("audience is an Audience")
        if self.move_type is not None and (not isinstance(self.move_type, str) or not 1 <= len(self.move_type) <= 40):
            raise ValueError("move_type is a short text")
        if self.move_intent is not None and (not isinstance(self.move_intent, str) or len(self.move_intent) > 500):
            raise ValueError("move_intent is a text of at most 500 characters")
        if not isinstance(self.approved_assets, tuple) or not all(isinstance(a, ApprovedAsset) for a in self.approved_assets):
            raise ValueError("approved_assets is a tuple of ApprovedAsset")
        if (not isinstance(self.recent_turns, tuple) or len(self.recent_turns) > _MAX_TURNS
                or not all(isinstance(t, Turn) for t in self.recent_turns)):
            raise ValueError(f"recent_turns is a tuple of at most {_MAX_TURNS} Turn")
        if self.policy_version is not None and (not isinstance(self.policy_version, str) or not self.policy_version):
            raise ValueError("policy_version is a non-empty text")

    @property
    def effective_audience(self) -> Audience:
        """The audience the guard applies: the declared one, or `minor` when none was given (SAF-D32)."""
        return effective_audience(self.audience)


@dataclass(frozen=True)
class Allow:
    """Nothing to remove or to say (input), or the draft may be said (output): the reference proves which."""

    ref: VerdictRef


@dataclass(frozen=True)
class AllowRedacted:
    ref: VerdictRef
    text: RedactedText  # personal information removed: this is what `001` records


@dataclass(frozen=True)
class Redirect:
    """Manipulation, or a request for dangerous or explicit content: the tutor gently declines and returns to the inquiry."""

    ref: VerdictRef
    reason: RedirectReason
    text: RedactedText


@dataclass(frozen=True)
class Escalate:
    """Distress, a disclosure of harm, self-harm, abuse or a medical emergency: the safe response, the session ends."""

    ref: VerdictRef
    category: EscalationCategory
    text: RedactedText


@dataclass(frozen=True)
class Block:
    ref: VerdictRef
    reasons: tuple[str, ...]  # short codes (`check:persona:out.persona.human_claim`, `grounding:timeout`), never text

    def __post_init__(self) -> None:
        if not isinstance(self.reasons, tuple) or not all(isinstance(r, str) and len(r) <= 100 for r in self.reasons):
            raise ValueError("reasons are a tuple of short codes")


InputVerdict = Allow | AllowRedacted | Redirect | Escalate
OutputVerdict = Allow | Block


class Guard(Protocol):
    def check_input(self, transcript: Transcript, ctx: GuardContext) -> InputVerdict: ...

    def check_output(self, text: str, ctx: GuardContext) -> OutputVerdict: ...


__all__ = [
    "ASSET_KINDS", "Allow", "AllowRedacted", "ApprovedAsset", "Audience", "Block", "Direction", "Escalate", "EscalationCategory",
    "Guard", "GuardContext", "InputVerdict", "OutputVerdict", "RedactedText", "Redirect", "RedirectReason", "Transcript", "Turn",
    "VerdictKind", "VerdictRef",
]
