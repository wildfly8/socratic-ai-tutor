"""The envelope and the policy (specs/001-tutoring data-model.md §6; FR-TUT-3; TUT-D4, TUT-D26; TUT-I3 to TUT-I6, TUT-I9, TUT-I10).

`allowed(s)` is the set of moves the aggregate allows in a state; the hard behavioural invariants are properties of it. The
policy chooses one move inside it, deterministically, and says why (`Choice.reason`, the reasons of TUT-D26); the aggregate
validates the choice. `forbidden(s, move)` is the term specs a move's text may not state (§6, Concealment), and
`fallback_for(s, move)` the plan's pre-approved text for a move where the session is (TUT-P3).

The rules are numbered as in data-model §6 (1, 2, 3, 4, 5, 6, 7, 8a, 8b, 8c, 8d): `envelope(s)` returns the moves and the number of the
rule that gave them, which is what the policy's reason is read from.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import timedelta

from socratic_ai_tutor.shared.lexicon import TermSpec

from .plan import SESSION_MOVES, STEP_MOVE, Fallback
from .state import LessonSession
from .values import LADDER, RESOLVING_MOVES, Label, MoveType, PhaseKind, Reading, Status, weight

EMPTY: frozenset[MoveType] = frozenset()
_FOLLOW_UPS = frozenset({MoveType.PROBE, MoveType.CHALLENGE})

# the reason of the policy's pick, by the rule that offered the move (rules 8b, 8c and 8d name theirs in `choose`)
_REASONS = {
    "1": "safety_hold",
    "2": "stop_or_budget",
    "3": "re_engage",
    "5": "lesson_done",
    "6": "next_step",
    "7": "acknowledge",
    "8a": "articulated",
}


def budget_spent(s: LessonSession) -> bool:
    """`active ≥ B − Wr`: the wrap-up reserve is all that is left of the active budget."""
    params = s.plan.params
    return s.active >= timedelta(seconds=params.budget_s - params.wrap_up_reserve_s)


def envelope(s: LessonSession) -> tuple[frozenset[MoveType], str]:
    """The moves allowed in `s` and the number of the rule of §6 that allows them (`none` when the session is not active, `4` when
    it waits for the learner). The first matching rule applies."""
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


def followups(s: LessonSession) -> frozenset[MoveType]:
    """The follow-ups rule 8d offers: `{Probe, Challenge}` when the response matched a misconception, `{Probe}` for a partial claim
    that matched none; only while the question has follow-ups left and the ladder is not spent (the explanation is never withheld
    after that)."""
    q, response = s.q, s.last_response
    if q is None or response is None or q.follow >= s.plan.params.follow_ups or q.ladder >= LADDER:
        return EMPTY
    if response.misconception is not None:
        return _FOLLOW_UPS
    if s.phase.label is Label.CLAIM and response.reading is Reading.PARTIAL:
        return frozenset({MoveType.PROBE})
    return EMPTY


def reaction(s: LessonSession) -> tuple[frozenset[MoveType], str]:
    """Rules 7 to 8d: the moves that answer the response the session holds (`phase` is `Responded`), whatever else is pending: the
    resume context reads them with a pending `ReEngage` taken as done (§8)."""
    params = s.plan.params
    q, c, response = s.q, s.phase.label, s.last_response
    if q is None:
        return frozenset({MoveType.ACKNOWLEDGE}), "7"
    if response is not None and response.reading is Reading.COVERS:
        return frozenset({MoveType.ACKNOWLEDGE}), "8a"  # the credit: it comes before an explanation both rules would give
    if c is Label.QUESTION or q.frus + weight(c) >= params.frustration_threshold:
        return frozenset({MoveType.EXPLAIN}), "8b"
    ladder = MoveType.SCAFFOLD if q.ladder < LADDER else MoveType.EXPLAIN
    if c in (Label.SILENCE, Label.OFF_TOPIC) and q.redirects < params.redirects:
        return frozenset({MoveType.RE_ENGAGE if c is Label.SILENCE else MoveType.REDIRECT, ladder}), "8c"
    return frozenset({ladder}) | followups(s), "8d"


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
    """The policy over an envelope already computed, which is not empty: the only move allowed; in rule 8c the nudge (a silence gets
    a gentle check-in, never a scaffold, until the redirects are spent); in rule 8d the follow-up if one is offered (`Probe` while
    the question has had none, then `Challenge` when a misconception is recognised), else the ladder's element."""
    if rule in _REASONS:
        return Choice(next(iter(moves)), _REASONS[rule])
    if rule == "8b":
        return Choice(MoveType.EXPLAIN, "learner_asked" if s.phase.label is Label.QUESTION else "frustrated")
    if rule == "8c":
        return Choice(MoveType.RE_ENGAGE if s.phase.label is Label.SILENCE else MoveType.REDIRECT, "redirect")
    follow = moves & _FOLLOW_UPS
    if follow:
        again = MoveType.CHALLENGE in follow and s.q is not None and s.q.follow >= 1
        return Choice(MoveType.CHALLENGE if again else MoveType.PROBE, "challenge" if again else "probe")
    rung = next(iter(moves))
    return Choice(rung, "next_scaffold" if rung is MoveType.SCAFFOLD else "ladder_spent")


def forbidden(s: LessonSession, move: MoveType) -> tuple[TermSpec, ...]:
    """The term specs a text for `move` may not state (§6): the concealed terms of every claim whose question is not resolved, except
    the claim of the open question for the move that resolves it (`Acknowledge`, `Explain`), and every held-out term. The
    difference is over claims, not over term specs, so a held-out spec is never removed with a claim of the plan (WF3)."""
    plan = s.plan
    hidden = [c for c in plan.claims if c.ref not in s.released]
    if move in RESOLVING_MOVES and s.q is not None:
        hidden = [c for c in hidden if c.ref != s.q.claim]
    return (*(term for c in hidden for term in c.terms), *(term for held in plan.held_out for term in held.terms))


def fallback_for(s: LessonSession, move: MoveType) -> Fallback | None:
    """The plan's pre-approved text for `move` where the session is (TUT-P3, S-P3.2): the text of the current step, for a `Scaffold`
    the one for the level it reaches, for a `Probe` or a `Challenge` the one for the misconception the response matched (a `Probe`
    without one is the step's generic probe); `WrapUp` and `ReEngage` belong to no step. None where the plan has no text
    (`SafeResponse` is `005`'s)."""
    plan = s.plan
    if move in SESSION_MOVES:
        return plan.fallback(None, move)
    step, response = s.cursor, s.last_response
    if move is MoveType.SCAFFOLD:
        return plan.fallback(step, move, s.q.ladder + 1 if s.q is not None else None)
    if move in _FOLLOW_UPS:
        error = response.misconception if response is not None else None
        return (plan.fallback(step, move, error) if error is not None else None) or plan.fallback(step, move)
    return plan.fallback(step, move)
