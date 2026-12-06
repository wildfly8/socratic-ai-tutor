"""The parts of the process invariants that are statements about the domain's functions (specs/001-tutoring invariants.md):

* TUT-P1 (guarded speech): S-P1.3, every committed move satisfied `valid(verdict, text)` at commit; the verdict guard of `CommitMove`.
* TUT-P2 (crash-consistent resume): (c) fidelity, the resume context is a function of the log (`resume(rehydrate(log))`), and (d)
  legality, the first tutor move after a resume is `ReEngage` unless a safety hold, a stop or the budget comes first, and every move is
  in `allowed(rehydrate(log))`; the epoch fencing of S-P2.5; a re-executed command id is a no-op.
* TUT-P3 (turn totality): S-P3.1, a non-empty envelope in every active state that is not waiting; S-P3.2, the fallback of the step for
  the move the policy chooses is accepted by `decide`; `decide` never raises.

What needs the turn graph, the checkpointer or the repository (the ids derived from the input, the attempt counter, the speak node,
the crash-point matrix, the TLA+ model) is part B's: tasks.md lists it."""

from __future__ import annotations

import hashlib

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

from socratic_ai_tutor.shared.result import Rejection
from socratic_ai_tutor.tutoring.domain import (
    CommitMove,
    MoveCommitted,
    MoveType,
    ResumeSession,
    SessionResumed,
    allowed,
    decide,
    fallback_for,
    policy,
    rehydrate,
    resume,
)
from tests.property.tutoring import oracles as o
from tests.property.tutoring.factories import verdict
from tests.property.tutoring.machine import LessonMachine, battery, init_state, run
from tests.property.tutoring.strategies import commands, j_states, plans

M = MoveType


def valid_speech(event: MoveCommitted, revoked=frozenset()) -> bool:
    """S-P1.3: bound to the exact text, speakable, its policy not revoked."""
    return (event.verdict.text_hash == hashlib.sha256(event.text.encode("utf-8")).hexdigest()
            and event.verdict.kind in ("Allow", "Preapproved") and event.verdict.policy_version not in revoked)


def expected_fallback(state, move: MoveType):
    """The plan's pre-approved text for `move` where the lesson is (a scaffold's level is the one it reaches, a probe's or challenge's the
    misconception the last response matched, else the step's generic one), derived here from data-model §2 and not by `fallback_for` of the
    domain, which the tests below compare with it."""
    plan = state.plan
    if move in (M.WRAP_UP, M.RE_ENGAGE):
        return plan.fallback(None, move)
    if move is M.SCAFFOLD:
        return plan.fallback(state.cursor, move, state.q.ladder + 1)
    if move in (M.PROBE, M.CHALLENGE):
        error = state.last_response.misconception if state.last_response is not None else None
        return (plan.fallback(state.cursor, move, error) if error is not None else None) or plan.fallback(state.cursor, move)
    return plan.fallback(state.cursor, move)


def fallback_commit(state, move: MoveType, cmd_id: str = "fb"):
    fb = expected_fallback(state, move)
    assert fb is not None, move
    return CommitMove(cmd_id, state.epoch, state.last_now, move, fb.text, fb.verdict)


# --- TUT-P1 -------------------------------------------------------------------------------------------------------------------


@pytest.mark.invariant("TUT-P1", "pt-init")
@given(plans())
def test_nothing_has_been_committed_when_a_session_starts(plan) -> None:
    js = init_state(plan)
    assert not any(isinstance(e, MoveCommitted) for e in js.log)


@pytest.mark.invariant("TUT-P1", "pt-step")
@given(j_states(None), st.data())
def test_every_move_a_command_commits_has_a_valid_verdict_for_its_exact_text(js, data) -> None:
    revoked = frozenset({"p-old"})
    for command in [*battery(js), data.draw(commands(js))]:
        step = run(js, command)
        for event in step.events:
            if isinstance(event, MoveCommitted):
                assert valid_speech(event, revoked if isinstance(command, CommitMove) else frozenset())
                assert (event.text, event.verdict) == (command.text, command.verdict)


@pytest.mark.invariant("TUT-P1", "pt-step")
@given(j_states(None), st.sampled_from(["missing", "other text", "block", "redacted", "revoked"]))
def test_a_verdict_that_is_missing_or_for_another_text_or_that_does_not_allow_speech_is_refused(js, flaw: str) -> None:
    moves = sorted(o.allowed_ref(js.state), key=lambda m: m.value)
    if not moves:
        return
    text = "Lovely, let us go on."
    judged = {"missing": None, "other text": verdict(text + "!"), "block": verdict(text, "Block"), "redacted": verdict(text, "AllowRedacted"),
              "revoked": verdict(text, "Allow", policy="p-old")}[flaw]
    command = CommitMove("flaw", js.state.epoch, js.state.last_now, moves[0], text, judged, frozenset({"p-old"}))
    outcome = decide(js.state, command)
    assert isinstance(outcome, Rejection) and outcome.code in ("no_verdict", "verdict_hash", "verdict_kind", "policy_revoked")


class SpeechTrace(LessonMachine):
    only = frozenset()

    def _step(self, command) -> None:
        super()._step(command)
        assert all(valid_speech(e) for e in self.js.log if isinstance(e, MoveCommitted))


TestSpeechTrace = pytest.mark.invariant("TUT-P1", "pt-trace")(SpeechTrace.TestCase)
TestSpeechTrace.settings = settings(max_examples=40, stateful_step_count=50, deadline=None)


# --- TUT-P2 -------------------------------------------------------------------------------------------------------------------


@pytest.mark.invariant("TUT-P2", "pt-init")
@given(plans())
def test_the_resume_context_of_a_fresh_session_is_the_same_from_the_state_and_from_the_log(plan) -> None:
    js = init_state(plan)
    assert resume(js.state) == resume(rehydrate(js.log)) == resume(o.ref_fold(js.log))


@pytest.mark.invariant("TUT-P2", "pt-step")
@given(j_states(None), st.integers(0, 90_000), st.booleans())
def test_after_a_resume_the_first_move_is_the_welcome_back_unless_a_hold_a_stop_or_the_budget_comes_first(js, gap, pause_first) -> None:
    s = js.state
    if s.status.terminal:
        return
    command = ResumeSession("u-new", s.epoch + 1, s.last_now, "conn-new", gap)
    outcome = decide(s, command)
    assert isinstance(outcome, tuple) and isinstance(outcome[0], SessionResumed) and outcome[0].epoch == s.epoch + 1
    after = rehydrate(js.log + outcome)
    expected = ({M.SAFE_RESPONSE} if after.safety_hold else {M.WRAP_UP} if o.exhausted(after) else {M.RE_ENGAGE})
    assert allowed(after) == expected == o.allowed_ref(after)
    assert resume(after) == resume(o.ref_fold(js.log + outcome))
    # the connection that was fenced cannot write any more
    stale = decide(after, CommitMove("late", s.epoch, after.last_now, M.FRAME, "Lovely.", verdict("Lovely.")))
    assert isinstance(stale, Rejection) and stale.code == "stale_epoch"


class ResumeTrace(LessonMachine):
    only = frozenset()
    fresh = False

    def _step(self, command) -> None:
        before = self.js
        super()._step(command)
        new = self.js.log[len(before.log):]
        for event in new:
            if isinstance(event, SessionResumed):
                self.fresh = True
            elif isinstance(event, MoveCommitted) and self.fresh:
                assert event.move in (M.SAFE_RESPONSE, M.WRAP_UP, M.RE_ENGAGE), event.move
                self.fresh = False
        rebuilt = rehydrate(self.js.log)  # "a crash at any point": the state is what the log says, and so is what resume reports
        assert resume(rebuilt) == resume(self.js.state) and allowed(rebuilt) == allowed(self.js.state)


TestResumeTrace = pytest.mark.invariant("TUT-P2", "pt-trace")(ResumeTrace.TestCase)
TestResumeTrace.settings = settings(max_examples=40, stateful_step_count=50, deadline=None)


# --- TUT-P3 -------------------------------------------------------------------------------------------------------------------


@pytest.mark.invariant("TUT-P3", "pt-init")
@given(plans())
def test_a_fresh_session_has_a_move_and_the_fallback_of_it_is_accepted(plan) -> None:
    js = init_state(plan)
    assert allowed(js.state) and policy(js.state) is not None
    outcome = decide(js.state, fallback_commit(js.state, policy(js.state).move))
    assert isinstance(outcome, tuple) and outcome[0].meta.realizer == "fallback"


@pytest.mark.invariant("TUT-P3", "pt-step")
@given(j_states(None), st.data())
def test_every_active_state_that_is_not_waiting_has_a_move_and_its_fallback_is_accepted(js, data) -> None:
    s = js.state
    if s.status.value == "Active" and not s.phase.awaiting:
        assert allowed(s), "S-P3.1: an active lesson that waits for no one has a move"  # a silent tutor
    for move in sorted(allowed(s) - {M.SAFE_RESPONSE}, key=lambda m: m.value):  # the safe response is `005`'s own pre-approved script
        outcome = decide(s, fallback_commit(s, move))
        assert isinstance(outcome, tuple), (move, outcome)  # S-P3.2: WF5 at start keeps every fallback leak-free and pre-approved


@pytest.mark.invariant("TUT-P3", "pt-step")
@given(j_states(None))
def test_the_fallback_the_domain_finds_is_the_plans_text_for_the_key_of_the_move(js) -> None:
    """`fallback_for`, which the turn graph uses for the last attempt of a turn, finds what data-model §2 keys: the text of the lesson's
    step, for a hint the level it reaches, and for `WrapUp` and `ReEngage` the one that belongs to no step."""
    s = js.state
    for move in sorted(allowed(s) - {M.SAFE_RESPONSE}, key=lambda m: m.value):
        assert fallback_for(s, move) is not None and fallback_for(s, move) == expected_fallback(s, move), move


@pytest.mark.invariant("TUT-P3", "pt-step")
@given(j_states("TUT-I2"), st.data())
def test_decide_never_raises_whatever_the_command(js, data) -> None:
    for command in [*battery(js), data.draw(commands(js))]:
        outcome = decide(js.state, command)
        assert isinstance(outcome, (tuple, Rejection))


class TurnTrace(LessonMachine):
    only = frozenset()

    def _step(self, command) -> None:
        super()._step(command)
        s = self.js.state
        if s.status.value == "Active" and not s.phase.awaiting:
            assert allowed(s)
            for move in allowed(s) - {M.SAFE_RESPONSE}:
                assert isinstance(decide(s, fallback_commit(s, move)), tuple)


TestTurnTrace = pytest.mark.invariant("TUT-P3", "pt-trace")(TurnTrace.TestCase)
TestTurnTrace.settings = settings(max_examples=40, stateful_step_count=50, deadline=None)
