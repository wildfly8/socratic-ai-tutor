"""The state of `LessonSession` (specs/001-tutoring data-model.md §3): what the invariants of `invariants.md` are stated over.

The state is a function of the event stream, `fold(evolve, ⊥, log)` (O4); it holds no log, no clock and no id generator. Its
`repr` shows no plan and no word of the lesson. The data model's names, in snake_case: `last_now` is `lastNow`, `last_prompt` is
`lastPrompt`, `stop_requested` is `stopRequested`, `consent_epoch_at_start` is `epochAtStart` (a constant, kept for the child gate).
`version` is the number of events folded (the repository's expected version), and `resolutions` the `QuestionResolved` events so
far, which the resume context reports as the outcomes.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timedelta

from socratic_ai_tutor.shared.childdata import RedactedText

from .events import QuestionResolved
from .plan import PlanRef, SessionPlan
from .values import READY, Classification, EndReason, Grade, MoveType, ObjectiveId, Phase, Status, StepKind


@dataclass(frozen=True)
class Question:
    """The open graded question: `qid` is the id of the `Ask` that opened it, `step` the step it belongs to."""

    qid: str
    step: int
    o: ObjectiveId
    kind: StepKind  # Elicit or Check
    hint: int = 0
    redirects: int = 0
    frus: int = 0


@dataclass(frozen=True)
class Prompt:
    """The last question-like utterance: an `Ask`, `Hint`, `Redirect`, `AskOpen`, a `Reveal`'s invitation to say the word, or a
    re-asking `ReEngage`. `qid` names the question it belongs to, if any."""

    pid: str
    move: MoveType
    text: str = field(repr=False)
    qid: str | None = None


@dataclass(frozen=True)
class Response:
    """The child's last response (redacted), its grade (only for `Correct`), and whether a resume discarded it."""

    pid: str
    qid: str | None
    classification: Classification
    grade: Grade | None
    text: RedactedText | None = field(repr=False)
    stale: bool = False


@dataclass(frozen=True)
class LessonSession:
    session_id: str
    learner_id: str
    plan_ref: PlanRef
    plan: SessionPlan = field(repr=False)
    consent_epoch_at_start: int  # `epochAtStart`: the consent epoch the child gate granted; `check_for_commit` compares it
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
    introduced: frozenset[ObjectiveId] = frozenset()
    learned: frozenset[ObjectiveId] = frozenset()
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
