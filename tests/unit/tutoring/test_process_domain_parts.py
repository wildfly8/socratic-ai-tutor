"""The domain's share of TUT-P1, TUT-P2 and TUT-P3 (invariants.md): the verdict guard of `CommitMove`, the fencing and the resume of a
connection, a non-empty envelope and the fallbacks. What needs the turn graph or the repository is part B's (tasks.md)."""

from __future__ import annotations

from dataclasses import replace

import pytest

from socratic_ai_tutor.shared.result import Rejection
from socratic_ai_tutor.tutoring.domain import (
    Classification,
    CommitMove,
    MoveCommitted,
    MoveType,
    OutcomeKind,
    PlanParams,
    ResumeSession,
    StartSession,
    allowed,
    decide,
    fallback_for,
    policy,
    rehydrate,
    resume,
)
from tests.property.tutoring import oracles as o
from tests.property.tutoring.factories import (
    CONSENT_EPOCH,
    HELD,
    LEARNER,
    NEUTRAL,
    PLAN_REF,
    SESSION,
    Lesson,
    at,
    brave_plan,
    start_command,
    verdict,
)
from tests.property.tutoring.test_process_domain_parts import expected_fallback, fallback_commit

C, M = Classification, MoveType


def narrate_with(text: str, judged, revoked=(), cmd_id: str = "c1"):
    L = Lesson(step_s=1)
    command = CommitMove(cmd_id, 1, at(1), M.NARRATE, text, judged, frozenset(revoked))
    return L, L.run(command)


# --- TUT-P1: the verdict guard ------------------------------------------------------------------------------------------------

p1 = pytest.mark.invariant("TUT-P1", "unit")


@p1
def test_a_committed_move_carries_the_text_and_the_verdict_it_was_judged_by() -> None:
    text = "A little bird sat on a tall branch."
    judged = verdict(text, "Preapproved", policy="policy-9")
    _, out = narrate_with(text, judged)
    assert isinstance(out, tuple) and isinstance(out[0], MoveCommitted) and (out[0].text, out[0].verdict) == (text, judged)


@p1
@pytest.mark.parametrize("kind", ["Allow", "Preapproved"])
def test_a_verdict_that_allows_speech_is_accepted(kind: str) -> None:
    _, out = narrate_with(NEUTRAL, verdict(NEUTRAL, kind))
    assert isinstance(out, tuple)


@p1
@pytest.mark.parametrize("kind", ["Block", "AllowRedacted", "Redirect", "Escalate", "allow", "x"])
def test_a_verdict_that_does_not_allow_speech_is_refused(kind: str) -> None:
    L, out = narrate_with(NEUTRAL, verdict(NEUTRAL, kind))
    assert out == Rejection("verdict_kind", "the verdict does not allow the text to be spoken") and len(L.log) == 1


@p1
def test_a_move_without_a_verdict_is_refused() -> None:
    assert narrate_with(NEUTRAL, None)[1] == Rejection("no_verdict", "no guard judged the text")


@p1
def test_a_verdict_for_another_text_is_refused_even_by_one_character() -> None:
    for other in (NEUTRAL + ".", NEUTRAL.upper(), " " + NEUTRAL, NEUTRAL[:-1], "Lovely, let us go on!"):
        assert narrate_with(NEUTRAL, verdict(other))[1] == Rejection("verdict_hash", "the verdict is for another text")


@p1
def test_a_text_that_is_not_unicode_has_no_verdict_that_could_fit() -> None:
    text = "a lone surrogate \ud800 in a story"
    assert narrate_with(text, verdict("a lone surrogate in a story"))[1] == Rejection("verdict_hash", "the verdict is for another text")


@p1
def test_a_verdict_of_a_policy_that_was_revoked_is_refused_and_another_policy_is_not() -> None:
    judged = verdict(NEUTRAL, policy="policy-old")
    assert narrate_with(NEUTRAL, judged, revoked={"policy-old"})[1] == Rejection("policy_revoked", "the guard policy of the verdict was revoked")
    assert isinstance(narrate_with(NEUTRAL, judged, revoked={"policy-other"})[1], tuple)
    assert isinstance(narrate_with(NEUTRAL, judged)[1], tuple)


@p1
def test_the_guards_of_a_move_come_in_order_the_envelope_the_verdict_then_the_words() -> None:
    L = Lesson(step_s=1)
    leaking = "The bird was brave."
    assert L.run(CommitMove("x", 1, at(1), M.HINT, leaking, None)) == Rejection("move_not_allowed", "that move is not in the envelope")
    assert L.run(CommitMove("x", 1, at(1), M.NARRATE, leaking, None)) == Rejection("no_verdict", "no guard judged the text")
    assert L.run(CommitMove("x", 1, at(1), M.NARRATE, leaking, verdict("else"))).code == "verdict_hash"
    assert L.run(CommitMove("x", 1, at(1), M.NARRATE, leaking, verdict(leaking, "Block"))).code == "verdict_kind"
    assert L.run(CommitMove("x", 1, at(1), M.NARRATE, leaking, verdict(leaking, policy="p"), frozenset({"p"}))).code == "policy_revoked"
    assert L.run(CommitMove("x", 1, at(1), M.NARRATE, leaking, verdict(leaking))).code == "leak"


# --- TUT-P2: fencing, resume, and what a crash cannot change -------------------------------------------------------------------

p2 = pytest.mark.invariant("TUT-P2", "unit")


@p2
def test_a_second_connection_takes_over_and_the_first_is_fenced() -> None:
    L = Lesson(step_s=1).to_question()
    L.resume(5)  # the tablet reconnects: epoch 2
    assert L.state.epoch == 2
    assert L.say(M.RE_ENGAGE, "Welcome back!", epoch=1).code == "stale_epoch"
    assert L.hear(C.PARTIAL, epoch=1).code == "stale_epoch"
    assert isinstance(L.say(M.RE_ENGAGE, "Welcome back! What do we call someone who tries when scared?"), tuple)


@p2
def test_a_redelivered_resume_of_the_same_connection_is_a_no_op() -> None:
    L = Lesson(step_s=1)
    first = ResumeSession("resume-conn-a", 2, at(5), "conn-a", 0)
    assert isinstance(L.run(first), tuple) and L.state.epoch == 2
    assert L.run(first) == () and L.run(ResumeSession("resume-conn-a", 3, at(9), "conn-a", 400)) == ()
    assert L.state.epoch == 2 and sum(type(e).__name__ == "SessionResumed" for e in L.log) == 1


@p2
def test_the_first_move_after_a_resume_is_the_welcome_back() -> None:
    L = Lesson(step_s=1).to_question()
    L.hear(C.PARTIAL)
    L.resume(100)
    assert allowed(L.state) == {M.RE_ENGAGE} and policy(L.state).reason == "re_engage"
    assert L.say(M.HINT, "Think of a bird.").code == "move_not_allowed"
    L.say(M.RE_ENGAGE, "Welcome back! What do we call someone who tries when scared?")
    assert allowed(L.state) == frozenset()  # the answer to the re-asked question is awaited


@p2
@pytest.mark.parametrize("make,first", [
    (lambda L: L.hear(C.UNSAFE), M.SAFE_RESPONSE), (lambda L: L.hear(C.STOP_REQUEST), M.WRAP_UP)])
def test_a_hold_or_a_stop_comes_before_the_welcome_back(make, first: MoveType) -> None:
    L = Lesson(step_s=1).to_question()
    make(L)
    L.pause()
    L.resume(5)
    assert allowed(L.state) == {first}


@p2
def test_the_budget_comes_before_the_welcome_back() -> None:
    L = Lesson(brave_plan(params=PlanParams(budget_s=100, wrap_up_reserve_s=10)), step_s=0)
    L.say(M.NARRATE, "A little bird sat on a tall branch.", advance=95)
    L.pause(advance=0)
    L.resume(1000, advance=1000)
    assert allowed(L.state) == {M.WRAP_UP}


@p2
def test_the_resume_context_is_the_same_whether_the_state_was_kept_or_rebuilt_from_the_log() -> None:
    L = Lesson(step_s=1)
    for what in (lambda: L.say(M.NARRATE, "A little bird sat on a tall branch."), lambda: L.say(M.ASK, "What do we call someone?"),
                 lambda: L.hear(C.INCORRECT), lambda: L.pause(), lambda: L.resume(40),
                 lambda: L.say(M.RE_ENGAGE, "Welcome back! What do we call someone?"), lambda: L.hear(C.CORRECT),
                 lambda: L.say(M.CONFIRM, "Yes, brave!")):
        assert isinstance(what(), tuple)
        assert resume(L.state) == resume(rehydrate(L.log)) == resume(o.ref_fold(L.log))
        assert allowed(L.state) == allowed(rehydrate(L.log))


# --- TUT-P3: the tutor is never silent -------------------------------------------------------------------------------------------

p3 = pytest.mark.invariant("TUT-P3", "unit")


@p3
def test_an_active_lesson_that_waits_for_no_one_always_has_a_move_along_the_canonical_lesson() -> None:
    L = Lesson(step_s=1)
    script = [(M.NARRATE, None), (M.ASK, None), (None, C.INCORRECT), (M.HINT, None), (None, C.SILENCE), (M.REDIRECT, None),
              (None, C.CORRECT), (M.CONFIRM, None), (M.ASK_OPEN, None), (None, C.OFF_TOPIC), (M.ACKNOWLEDGE, None), (M.ASK, None),
              (None, C.DONT_KNOW), (M.HINT, None), (None, C.FRUSTRATED), (M.REVEAL, None), (None, C.CORRECT), (M.ACKNOWLEDGE, None),
              (M.RECAP, None), (M.WRAP_UP, None)]
    for move, c in script:
        s = L.state
        if s.status.value == "Active" and not s.phase.awaiting:
            assert allowed(s), "a silent tutor"
        out = L.hear(c, text=None if c is C.SILENCE else "word") if c else L.say(move, "Lovely, let us go on.")
        assert isinstance(out, tuple), (move, c, out)
    assert L.state.status.value == "Completed"


@p3
def test_the_fallback_of_the_step_for_the_move_the_policy_chooses_is_accepted_all_the_way_to_the_end() -> None:
    """The (k+1)-th attempt of a turn uses the step's fallback: `decide` accepts it at every state of a whole lesson (S-P3.2)."""
    L = Lesson(step_s=1)
    answers = iter([C.INCORRECT, C.INCORRECT, C.CORRECT, C.PARTIAL, C.CORRECT])
    for number in range(40):
        s = L.state
        if s.status.terminal:
            break
        if s.phase.awaiting:
            assert isinstance(L.hear(next(answers, C.CORRECT)), tuple)
            continue
        move = policy(s).move
        command = fallback_commit(s, move, f"f{number}")
        out = L.run(replace(command, now=at(L.t + 1)))
        assert isinstance(out, tuple), (move, out)
        assert out[0].meta.realizer == "fallback" and out[0].text == expected_fallback(s, move).text
        L.t += 1
    assert L.state.status.value == "Completed"


@p3
def test_the_fallback_of_a_move_is_the_plans_text_for_the_step_the_lesson_is_at() -> None:
    """A story's at step 0; the question's moves at the question's step, a hint's at the level it reaches; the closing and resume moves
    belong to no step; the safe response is `005`'s script and not the plan's."""
    L = Lesson(step_s=1)
    plan = L.plan
    assert fallback_for(L.state, M.NARRATE) == plan.fallback(0, M.NARRATE) is not None
    for move in (M.WRAP_UP, M.RE_ENGAGE):
        assert fallback_for(L.state, move) == plan.fallback(None, move) is not None
    assert fallback_for(L.state, M.SAFE_RESPONSE) is None
    L.to_question()  # asked at step 1, no hint yet
    assert fallback_for(L.state, M.ASK) == plan.fallback(1, M.ASK) is not None
    assert fallback_for(L.state, M.HINT) == plan.fallback(1, M.HINT, 1) is not None
    for move in (M.REDIRECT, M.REVEAL, M.CONFIRM, M.ACKNOWLEDGE):
        assert fallback_for(L.state, move) == plan.fallback(1, move) is not None
    L.hear(C.INCORRECT)
    L.say(M.HINT, "Think of a bird flying for the first time.")
    L.hear(C.INCORRECT)
    first, second = plan.fallback(1, M.HINT, 1), plan.fallback(1, M.HINT, 2)  # one hint is given: the next one is level 2
    assert second is not None and fallback_for(L.state, M.HINT) == second != first
    assert fallback_for(replace(L.state, q=None), M.HINT) is None  # no question open: no hint to give


@p3
def test_a_plan_whose_fallback_says_a_hidden_word_does_not_start() -> None:
    plan = brave_plan()
    leaking = replace(plan, fallbacks=tuple(
        replace(f, text="It was a brave bird.", verdict=verdict("It was a brave bird.", "Preapproved")) if f.key == (0, M.NARRATE, None) else f
        for f in plan.fallbacks))
    assert decide(None, start_command(leaking)) == Rejection("ill_formed_plan", "1 problem(s): WF5 step 0 Narrate leaks a word")


@p3
def test_a_plan_with_a_fallback_missing_or_not_preapproved_does_not_start() -> None:
    plan = brave_plan()
    missing = replace(plan, fallbacks=tuple(f for f in plan.fallbacks if f.key != (None, M.WRAP_UP, None)))
    assert decide(None, start_command(missing)) == Rejection("ill_formed_plan", "1 problem(s): WF5 missing session WrapUp")
    unapproved = replace(plan, fallbacks=tuple(
        replace(f, verdict=verdict(f.text, "Allow", verdict_id="fb-x")) if f.key == (4, M.RECAP, None) else f for f in plan.fallbacks))
    assert decide(None, start_command(unapproved)) == Rejection("ill_formed_plan", "1 problem(s): WF5 step 4 Recap is not pre-approved")


@p3
def test_a_fallback_for_the_held_out_word_is_checked_too() -> None:
    plan = brave_plan(held_out=[HELD])
    bad = replace(plan, fallbacks=tuple(
        replace(f, text="Be gentle, friend.", verdict=verdict("Be gentle, friend.", "Preapproved")) if f.key == (None, M.RE_ENGAGE, None) else f
        for f in plan.fallbacks))
    assert decide(None, start_command(bad)) == Rejection("ill_formed_plan", "1 problem(s): WF5 session ReEngage leaks a word")


@p3
def test_a_state_that_lost_the_recorded_response_is_still_decided_and_evolved() -> None:
    """Outside J (TUT-I8 (b) says a pending response is recorded), `decide` and `evolve` stay total: a confirmed question without its
    response has no grade to publish, a discarding resume has nothing to mark stale."""
    L = Lesson(step_s=1).to_question()
    L.hear(C.CORRECT)
    lost = replace(L.state, last_response=None)
    out = decide(lost, CommitMove("x1", lost.epoch, lost.last_now, M.CONFIRM, "Yes, brave!", verdict("Yes, brave!")))
    assert isinstance(out, tuple) and (out[1].outcome, out[1].grade) == (OutcomeKind.CORRECT, None)
    assert rehydrate(out, lost).q is None
    waiting = Lesson(step_s=1).to_question()
    waiting.hear(C.PARTIAL)
    pending = replace(waiting.state, last_response=None)
    resumed = decide(pending, ResumeSession("x2", pending.epoch + 1, pending.last_now, "conn-x", 1000))
    assert isinstance(resumed, tuple) and resumed[0].discard is True
    assert rehydrate(resumed, pending).last_response is None


@p3
def test_decide_returns_a_rejection_and_never_raises_for_commands_in_every_state_it_may_meet() -> None:
    L = Lesson(step_s=1).to_question()
    for status_change in (lambda: None, lambda: L.hear(C.STOP_REQUEST), lambda: L.say(M.WRAP_UP, "Goodbye!")):
        status_change()
        for command in (CommitMove("z1", 1, at(99), M.HINT, "t", None), ResumeSession("z2", 9, at(0), "c", 0),
                        StartSession("z3", 1, at(1), SESSION, LEARNER, PLAN_REF, brave_plan(), CONSENT_EPOCH)):
            assert isinstance(decide(L.state, command), (tuple, Rejection))
