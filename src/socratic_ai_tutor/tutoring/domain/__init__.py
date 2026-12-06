"""Domain of the tutoring context: the standard library and socratic_ai_tutor.shared only (constitution, Dependency Rules).

The inquiry-session aggregate of specs/001-tutoring (data-model.md): `LessonSession` is event-sourced and pure.

- `decide(state, command) -> events | Rejection` and `evolve(state, event) -> state` (`session`), `rehydrate(events)`, and
  `read_response` (the reading of a contribution, data-model §5a) with its `Findings`.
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
from .plan import Claim, Element, Fallback, HeldOut, Misconception, PlanParams, Problem, SessionPlan, Source, Step, problems
from .resume import Next, NextKind, ResumeContext, next_step, resume
from .session import Findings, decide, evolve, read_response, rehydrate
from .state import LessonSession, Prompt, Question, Response
from .values import (
    Audience,
    Band,
    ClaimRef,
    EndReason,
    Evidence,
    Grade,
    InquiryRef,
    Label,
    MoveType,
    OutcomeKind,
    PauseReason,
    Phase,
    PhaseKind,
    Reading,
    Status,
    StepKind,
    VerdictRef,
)

__all__ = [
    "COMMANDS",
    "EVENT_TYPES",
    "Audience",
    "Band",
    "Choice",
    "Claim",
    "ClaimRef",
    "Command",
    "CommitMove",
    "Element",
    "EndReason",
    "EndSession",
    "Event",
    "Evidence",
    "Fallback",
    "Findings",
    "Grade",
    "HeldOut",
    "InquiryRef",
    "Label",
    "LessonSession",
    "Misconception",
    "MoveCommitted",
    "MoveMeta",
    "MoveType",
    "Next",
    "NextKind",
    "OutcomeKind",
    "PauseReason",
    "PauseSession",
    "Phase",
    "PhaseKind",
    "PlanParams",
    "Problem",
    "Prompt",
    "Question",
    "QuestionResolved",
    "Reading",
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
    "Source",
    "StartSession",
    "Status",
    "Step",
    "StepKind",
    "VerdictRef",
    "allowed",
    "decide",
    "evolve",
    "fallback_for",
    "forbidden",
    "next_step",
    "policy",
    "problems",
    "read_response",
    "rehydrate",
    "resume",
]
