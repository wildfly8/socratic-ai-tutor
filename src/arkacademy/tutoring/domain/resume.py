"""The resume context: the five recovery items (specs/001-tutoring data-model.md §8; constitution V; TUT-I8, TUT-P2 (c)).

`resume(s)` is a pure projection of the state, hence of the event store alone: the current objective, the last question asked,
the child's last response, what has been learned, and the next planned step. After any crash or reconnection the lesson
resumes from them, and what the turn graph used must equal `resume(rehydrate(store))` (TUT-P2).

`next_step(s)` is the data model's `next(s)`.
"""

from __future__ import annotations

from dataclasses import dataclass, replace
from enum import StrEnum

from .envelope import budget_spent, choose, envelope
from .events import QuestionResolved
from .plan import STEP_MOVE
from .state import LessonSession, Prompt, Response
from .values import MoveType, ObjectiveId, PhaseKind, Status


class NextKind(StrEnum):
    SAFE_RESPONSE = "SafeResponse"  # a safety hold: nothing else comes first
    WRAP_UP = "WrapUp"  # a stop, a spent budget, or every step done
    REASK = "ReAsk"  # the lesson was waiting for an answer: ask again (`prompt`)
    REACT = "React"  # a response is pending: the policy's move (`move`)
    PRESENT = "Present"  # the next step of the plan (`step`) by `move`


@dataclass(frozen=True)
class Next:
    kind: NextKind
    move: MoveType | None = None
    step: int | None = None
    prompt: Prompt | None = None


@dataclass(frozen=True)
class ResumeContext:
    objective: ObjectiveId | None  # 1. the objective being learned, or none when only objective-free steps remain
    last_prompt: Prompt | None  # 2. the last question asked
    last_response: Response | None  # 3. the child's last response (`stale` when a resume discarded it)
    introduced: frozenset[ObjectiveId]  # 4. what has been learned: the words met and resolved ...
    learned: frozenset[ObjectiveId]  # ... the words recalled on their own, confidently ...
    outcomes: tuple[QuestionResolved, ...]  # ... and every outcome with its grade
    next: Next | None  # 5. the next planned teaching step; none once the lesson is over


def current_objective(s: LessonSession) -> ObjectiveId | None:
    """`q.o` while a question is open, else the objective of the first step from the cursor on that has one."""
    if s.q is not None:
        return s.q.o
    return next((step.o for step in s.plan.steps[s.cursor:] if step.o is not None), None)


def next_step(s: LessonSession) -> Next | None:
    """What the tutor does next (§8 item 5), with a pending `ReEngage` taken as done: `SafeResponse` under a safety hold;
    `WrapUp` for a stop or a spent budget; the prompt again when the lesson waits for an answer; the policy's reaction to a
    pending response; `WrapUp` when every step is done; else the next step. None for a lesson that is over."""
    if s.status.terminal:
        return None
    if s.safety_hold:
        return Next(NextKind.SAFE_RESPONSE, MoveType.SAFE_RESPONSE)
    if s.stop_requested or budget_spent(s):
        return Next(NextKind.WRAP_UP, MoveType.WRAP_UP)
    if s.phase.awaiting:
        return Next(NextKind.REASK, prompt=s.last_prompt)
    if s.phase.kind is PhaseKind.RESPONDED:
        probe = replace(s, status=Status.ACTIVE, reengage=False)
        choice = choose(probe, *envelope(probe))
        return Next(NextKind.REACT, choice.move) if choice is not None else None
    if s.cursor == s.m:
        return Next(NextKind.WRAP_UP, MoveType.WRAP_UP)
    return Next(NextKind.PRESENT, STEP_MOVE[s.plan.steps[s.cursor].kind], s.cursor)


def resume(s: LessonSession) -> ResumeContext:
    return ResumeContext(current_objective(s), s.last_prompt, s.last_response, s.introduced, s.learned, s.resolutions,
                         next_step(s))
