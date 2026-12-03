"""The envelope and the policy (specs/001-tutoring data-model.md §6; FR-TUT-3; TUT-D4, TUT-I3 to TUT-I6, TUT-I9, TUT-I10).

`allowed(s)` is the set of moves the aggregate allows in a state; the hard behavioural invariants are properties of it. The
policy chooses one move inside it, deterministically; the aggregate validates the choice. `forbidden(s, move)` is the lexeme
specs a move's text may not leak.

**Concealment, as amended by TUT-2026-11-28 b.** The data model concealed a graded step's own word only while its question was
open (`q ≠ ⊥`), so the `Ask` that opens a `Check` could say the word it asks for, and the later recall would be no evidence of
recall (constitution X). The word of a question is also concealed while the lesson is `Ready` at its step, about to ask it
(`pending_objective`); for an `Elicit` the word was concealed already, because it is not introduced yet. This is what
`003-curriculum`'s static computation has always assumed (CUR-I2, `forbidden` there) and what `plan.hidden_objectives` computes.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import timedelta

from socratic_ai_tutor.shared.lexicon import LeakSpec

from .plan import SESSION_MOVES, STEP_MOVE, Fallback
from .state import LessonSession
from .values import GRADED, Classification, MoveType, ObjectiveId, PhaseKind, Status, weight

EMPTY: frozenset[MoveType] = frozenset()

_REASONS = {
    "1": "safety_hold", "2": "stop_or_budget", "3": "re_engage", "5": "lesson_done", "6": "next_step", "7": "acknowledge",
    "8a": "correct_answer", "8b": "frustrated",
}


def budget_spent(s: LessonSession) -> bool:
    """`active ≥ B − Wr`: the wrap-up reserve is all that is left of the active budget."""
    params = s.plan.params
    return s.active >= timedelta(seconds=params.budget_s - params.wrap_up_reserve_s)


def envelope(s: LessonSession) -> tuple[frozenset[MoveType], str]:
    """The moves allowed in `s` and the number of the rule of §6 that allows them (`none` when no rule applies, `4` when
    the lesson waits for the child). The first matching rule applies."""
    if s.status is not Status.ACTIVE:
        return EMPTY, "none"
    if s.safety_hold:
        return frozenset({MoveType.SAFE_RESPONSE}), "1"
    if s.stop_requested or budget_spent(s):
        return frozenset({MoveType.WRAP_UP}), "2"
    if s.reengage:
        return frozenset({MoveType.RE_ENGAGE}), "3"
    if s.phase.awaiting:
        return EMPTY, "4"
    if s.phase.kind is PhaseKind.READY:
        if s.cursor == s.m:
            return frozenset({MoveType.WRAP_UP}), "5"
        if s.cursor < s.m:
            return frozenset({STEP_MOVE[s.plan.steps[s.cursor].kind]}), "6"
        return EMPTY, "none"
    return reaction(s)


def reaction(s: LessonSession) -> tuple[frozenset[MoveType], str]:
    """Rules 7 to 8d: the moves that answer the response the lesson holds (`phase` is `Responded`), whatever else is pending: the
    resume context reads them with a pending `ReEngage` taken as done (§8)."""
    params = s.plan.params
    q, classification = s.q, s.phase.classification
    if q is None:
        return frozenset({MoveType.ACKNOWLEDGE}), "7"
    if classification is Classification.CORRECT:
        return frozenset({MoveType.CONFIRM}), "8a"
    if q.frus + weight(classification) >= params.frustration_threshold:
        return frozenset({MoveType.REVEAL}), "8b"
    ladder = MoveType.HINT if q.hint < params.hint_levels else MoveType.REVEAL
    if classification in (Classification.SILENCE, Classification.OFF_TOPIC) and q.redirects < params.redirects:
        return frozenset({MoveType.REDIRECT, ladder}), "8c"
    return frozenset({ladder}), "8d"


def allowed(s: LessonSession) -> frozenset[MoveType]:
    return envelope(s)[0]


@dataclass(frozen=True)
class Choice:
    move: MoveType
    reason: str  # why the policy chose it: recorded in `MoveCommitted.policy_reason`


def policy(s: LessonSession) -> Choice | None:
    """The deterministic choice (TUT-D4), inside the envelope of `s`; none when the envelope is empty."""
    moves, rule = envelope(s)
    return choose(s, moves, rule) if moves else None


def choose(s: LessonSession, moves: frozenset[MoveType], rule: str) -> Choice:
    """The policy over an envelope already computed, which is not empty: the only move allowed, or, where the envelope allows a
    `Redirect` too (rule 8c), the `Redirect` for the first silence or off-topic answer to a question and the ladder's next rung
    after that."""
    if rule in _REASONS:
        return Choice(next(iter(moves)), _REASONS[rule])
    if rule == "8c" and s.q is not None and s.q.redirects == 0:
        return Choice(MoveType.REDIRECT, "first_redirect")
    rung = next(iter(moves - {MoveType.REDIRECT}))
    return Choice(rung, "next_hint" if rung is MoveType.HINT else "ladder_spent")


def pending_objective(s: LessonSession) -> ObjectiveId | None:
    """The objective of the question that is open, or that the lesson is about to ask at its current step."""
    if s.q is not None:
        return s.q.o
    if s.phase.kind is PhaseKind.READY and s.cursor < s.m and s.plan.steps[s.cursor].kind in GRADED:
        return s.plan.steps[s.cursor].o
    return None


def forbidden(s: LessonSession, move: MoveType) -> tuple[LeakSpec, ...]:
    """The lexeme specs a text for `move` may not leak (TUT-I6): the words not introduced yet, the word of the question that
    is open or about to be asked, except in the move that resolves it (`Confirm`, `Reveal`), and every held-out word."""
    plan = s.plan
    hidden = set(plan.new_objectives - s.introduced)
    pending = pending_objective(s)
    if pending is not None:
        hidden.add(pending)
    if move in (MoveType.CONFIRM, MoveType.REVEAL) and s.q is not None:
        hidden.discard(s.q.o)
    return (*(plan.leak(o) for o in sorted(hidden)), *(w.leak for w in plan.held_out))


def fallback_for(s: LessonSession, move: MoveType) -> Fallback | None:
    """The plan's pre-approved text for `move` where the lesson is (TUT-P3, S-P3.2): the text of the current step, and for a `Hint` the
    one for the level it reaches; `WrapUp` and `ReEngage` belong to no step. None where the plan has no text (`SafeResponse` is `005`'s)."""
    level = s.q.hint + 1 if move is MoveType.HINT and s.q is not None else None
    return s.plan.fallback(None if move in SESSION_MOVES else s.cursor, move, level)
