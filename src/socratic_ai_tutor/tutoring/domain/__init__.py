"""Domain of the tutoring context: the standard library and socratic_ai_tutor.shared only (constitution, Dependency Rules).

The lesson aggregate of specs/001-tutoring (data-model.md): `LessonSession` is event-sourced and pure.

- `decide(state, command) -> events | Rejection` and `evolve(state, event) -> state` (`session`), `rehydrate(events)`.
- The commands (`commands`) and events (`events`); the state (`state`); the frozen plan and WF1 to WF5 (`plan`).
- The envelope `allowed(s)`, `forbidden(s, move)`, the policy and the plan's `fallback_for(s, move)` (`envelope`); `resume(s)` and
  `next_step(s)` (`resume`).

Nothing here reads a clock, draws an id or does I/O: time, ids, verdicts, revoked policies and the gap of a resume arrive as
fields of the commands, and the repository and the turn graph live in `application` and `adapters`.
"""

from .commands import (
    COMMANDS,
    Command,
    CommitMove,
    EndSession,
    PauseSession,
    RecordResponse,
    ResumeSession,
    StartSession,
)
from .envelope import Choice, allowed, fallback_for, forbidden, policy
from .events import (
    EVENT_TYPES,
    Event,
    MoveCommitted,
    MoveMeta,
    QuestionResolved,
    ResponseMeta,
    ResponseRecorded,
    SessionClosed,
    SessionPaused,
    SessionResumed,
    SessionStarted,
)
from .plan import Fallback, L1Lines, PlanParams, PlanRef, Problem, SessionPlan, Step, Word, problems
from .resume import Next, NextKind, ResumeContext, next_step, resume
from .session import decide, evolve, rehydrate
from .state import LessonSession, Prompt, Question, Response
from .values import (
    Classification,
    EndReason,
    Grade,
    MoveType,
    ObjectiveId,
    OutcomeKind,
    PauseReason,
    Phase,
    PhaseKind,
    Status,
    StepKind,
    VerdictRef,
)

__all__ = [
    "COMMANDS",
    "EVENT_TYPES",
    "Choice",
    "Classification",
    "Command",
    "CommitMove",
    "EndReason",
    "EndSession",
    "Event",
    "Fallback",
    "Grade",
    "L1Lines",
    "LessonSession",
    "MoveCommitted",
    "MoveMeta",
    "MoveType",
    "Next",
    "NextKind",
    "ObjectiveId",
    "OutcomeKind",
    "PauseReason",
    "PauseSession",
    "Phase",
    "PhaseKind",
    "PlanParams",
    "PlanRef",
    "Problem",
    "Prompt",
    "Question",
    "QuestionResolved",
    "RecordResponse",
    "Response",
    "ResponseMeta",
    "ResponseRecorded",
    "ResumeContext",
    "ResumeSession",
    "SessionClosed",
    "SessionPaused",
    "SessionPlan",
    "SessionResumed",
    "SessionStarted",
    "StartSession",
    "Status",
    "Step",
    "StepKind",
    "VerdictRef",
    "Word",
    "allowed",
    "decide",
    "evolve",
    "fallback_for",
    "forbidden",
    "next_step",
    "policy",
    "problems",
    "rehydrate",
    "resume",
]
