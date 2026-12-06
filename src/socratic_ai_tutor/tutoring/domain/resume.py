"""The resume context: the five recovery items (specs/001-tutoring data-model.md §8; constitution V; TUT-I8, TUT-P2 (c)).

`resume(s)` is a pure projection of the state, hence of the event store alone: the current question's claim, the last prompt, the
learner's last contribution, what has been understood (the released and the articulated claims, with the outcomes and their
evidence), and the next planned step. After any crash or reconnection the session resumes from them, and what the turn graph used
must equal `resume(rehydrate(store))` (TUT-P2).

`next_step(s)` is the data model's `next(s)`.
"""

from __future__ import annotations

from dataclasses import dataclass
from enum import StrEnum

from .envelope import budget_spent, choose, reaction
from .events import QuestionResolved
from .plan import STEP_MOVE
from .state import LessonSession, Prompt, Response
from .values import ClaimRef, MoveType, PhaseKind, StepKind


class NextKind(StrEnum):
    SAFE_RESPONSE = "SafeResponse"  # a safety hold: nothing else comes first
    WRAP_UP = "WrapUp"  # a stop, a spent budget, or every step done
    REASK = "ReAsk"  # the session was waiting for the learner: ask again (`prompt`)
    REACT = "React"  # a contribution is pending: the policy's move (`move`)
    PRESENT = "Present"  # the next step of the plan (`step`) by `move`


@dataclass(frozen=True)
class Next:
    kind: NextKind
    move: MoveType | None = None
    step: int | None = None
    prompt: Prompt | None = None


@dataclass(frozen=True)
class ResumeContext:
    claim: ClaimRef | None  # 1. the claim of the current question, or none when only steps without a claim remain
    last_prompt: Prompt | None  # 2. the last prompt
    last_response: Response | None  # 3. the learner's last contribution (`stale` when a resume discarded it)
    released: frozenset[ClaimRef]  # 4. what has been understood: the claims met and resolved ...
    articulated: frozenset[ClaimRef]  # ... the claims articulated independently and confidently ...
    outcomes: tuple[QuestionResolved, ...]  # ... and every outcome with its evidence
    next: Next | None  # 5. the next planned step; none once the session is over


def current_question(s: LessonSession) -> ClaimRef | None:
    """`q.claim` while a question is open, else the claim of the first `Guide` step from the cursor on."""
    if s.q is not None:
        return s.q.claim
    return next((step.claim_ref for step in s.plan.steps[s.cursor :] if step.kind is StepKind.GUIDE), None)


def next_step(s: LessonSession) -> Next | None:
    """What the tutor does next (§8 item 5), with a pending `ReEngage` taken as done: `SafeResponse` under a safety hold; `WrapUp` for
    a stop or a spent budget; the prompt again when the session waits for the learner; the policy's reaction to a pending
    contribution; `WrapUp` when every step is done; else the next step. None for a session that is over."""
    if s.status.terminal:
        return None
    if s.safety_hold:
        return Next(NextKind.SAFE_RESPONSE, MoveType.SAFE_RESPONSE)
    if s.stop_requested or budget_spent(s):
        return Next(NextKind.WRAP_UP, MoveType.WRAP_UP)
    if s.phase.awaiting:
        return Next(NextKind.REASK, prompt=s.last_prompt)
    if s.phase.kind is PhaseKind.RESPONDED:
        return Next(NextKind.REACT, choose(s, *reaction(s)).move)
    if s.cursor == s.m:
        return Next(NextKind.WRAP_UP, MoveType.WRAP_UP)
    return Next(NextKind.PRESENT, STEP_MOVE[s.plan.steps[s.cursor].kind], s.cursor)


def resume(s: LessonSession) -> ResumeContext:
    return ResumeContext(current_question(s), s.last_prompt, s.last_response, s.released, s.articulated, s.resolutions, next_step(s))
