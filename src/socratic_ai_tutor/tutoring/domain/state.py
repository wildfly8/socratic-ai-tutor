"""The state of `LessonSession` (specs/001-tutoring data-model.md §3): what the invariants of `invariants.md` are stated over.

The state is a function of the event stream, `fold(evolve, ⊥, log)` (O4); it holds no log, no clock and no id generator. Its
`repr` shows no plan and no word of the session. The data model's names, in snake_case: `last_now` is `lastNow`, `last_prompt` is
`lastPrompt`, `stop_requested` is `stopRequested`, `consent_epoch_at_start` is `epochAtStart` (a constant, kept for the learner
gate). `version` is the number of events folded (the repository's expected version), and `resolutions` the `QuestionResolved`
events so far, which the resume context reports as the outcomes. The aggregate keeps its published name (TUT-D31).
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timedelta

from socratic_ai_tutor.shared.learnerdata import RedactedText

from .events import QuestionResolved
from .plan import SessionPlan
from .values import READY, Band, ClaimRef, EndReason, Grade, Label, MoveType, Phase, Reading, Status


@dataclass(frozen=True)
class Question:
    """The open guiding question: `qid` is the id of the `Ask` that opened it, `step` the `Guide` step it belongs to and `claim`
    that step's claim. `ladder` scaffold levels have been given, `redirects` redirects and `follow` follow-ups used, and `frus` is
    the frustration accumulated by the reactions that did not resolve it."""

    qid: str
    step: int
    claim: ClaimRef
    ladder: int = 0
    redirects: int = 0
    follow: int = 0
    frus: int = 0


@dataclass(frozen=True)
class Prompt:
    """The last question-like utterance: an `Ask`, `Scaffold`, `Probe`, `Challenge`, `Redirect`, a re-asking or nudging `ReEngage`
    or the check-in of an `Explain`. `qid` names the question it belongs to, if any (the check-in has none)."""

    pid: str
    move: MoveType
    text: str = field(repr=False)
    qid: str | None = None


@dataclass(frozen=True)
class Response:
    """The learner's last contribution (redacted) and how it was read (§5a); `stale` once a resume discarded it."""

    pid: str
    qid: str | None
    text: RedactedText | None = field(repr=False)
    label: Label
    found: tuple[str, ...]
    misconception: str | None
    band: Band
    reading: Reading | None
    grade: Grade | None
    stale: bool = False


@dataclass(frozen=True)
class LessonSession:
    session_id: str
    learner_id: str
    plan: SessionPlan = field(repr=False)
    consent_epoch_at_start: int  # `epochAtStart`: the consent epoch the learner gate granted; `check_for_commit` compares it
    status: Status
    end_reason: EndReason | None
    epoch: int
    applied: frozenset[str]
    seq: int
    version: int
    last_now: datetime
    active: timedelta
    cursor: int = 0
    phase: Phase = READY
    q: Question | None = None
    released: frozenset[ClaimRef] = frozenset()
    articulated: frozenset[ClaimRef] = frozenset()
    resolutions: tuple[QuestionResolved, ...] = ()
    last_prompt: Prompt | None = None
    last_response: Response | None = None
    stop_requested: bool = False
    safety_hold: bool = False
    reengage: bool = False

    @property
    def m(self) -> int:
        """The number of steps of the plan."""
        return len(self.plan.steps)
