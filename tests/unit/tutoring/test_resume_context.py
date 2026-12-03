"""TUT-I8: the five recovery items are always derivable (specs/001-tutoring invariants.md; data-model §8): the current objective, the
last question asked, the child's last response, what has been learned, the next planned step. Also TUT-P2 (c) and (d), as far as they
are statements about `resume` and `next_step`."""

from __future__ import annotations

from dataclasses import replace

import pytest

from socratic_ai_tutor.tutoring.domain import (
    Classification,
    Grade,
    MoveType,
    NextKind,
    ObjectiveId,
    OutcomeKind,
    PhaseKind,
    PlanParams,
    next_step,
    rehydrate,
    resume,
)
from tests.property.tutoring import oracles as o
from tests.property.tutoring.factories import BRAVE, Lesson, brave_plan, two_words_plan

C, M = Classification, MoveType
N = NextKind
pytestmark = pytest.mark.invariant("TUT-I8", "unit")

# the "brave" lesson: 0 story(brave) 1 elicit(brave) 2 use question 3 check(brave) 4 recap
SCRIPT = [
    # what happens, then: objective, last prompt (move, pid), last response class, introduced, learned, next (kind, move, step)
    (("say", M.NARRATE, "A little bird sat on a tall branch."), BRAVE.o, None, None, 0, 0, (N.PRESENT, M.ASK, 1)),
    (("say", M.ASK, "What do we call someone who tries when scared?"), BRAVE.o, (M.ASK, "c2"), None, 0, 0, (N.REASK, None, None)),
    (("hear", C.INCORRECT), BRAVE.o, (M.ASK, "c2"), C.INCORRECT, 0, 0, (N.REACT, M.HINT, None)),
    (("say", M.HINT, "Think of a bird flying for the first time."), BRAVE.o, (M.HINT, "c4"), C.INCORRECT, 0, 0, (N.REASK, None, None)),
    (("hear", C.CORRECT), BRAVE.o, (M.HINT, "c4"), C.CORRECT, 0, 0, (N.REACT, M.CONFIRM, None)),
    (("say", M.CONFIRM, "Yes, brave!"), BRAVE.o, (M.HINT, "c4"), C.CORRECT, 1, 0, (N.PRESENT, M.ASK_OPEN, 2)),
    (("say", M.ASK_OPEN, "Tell me about a brave time?"), BRAVE.o, (M.ASK_OPEN, "c7"), C.CORRECT, 1, 0, (N.REASK, None, None)),
    (("hear", C.PARTIAL), BRAVE.o, (M.ASK_OPEN, "c7"), C.PARTIAL, 1, 0, (N.REACT, M.ACKNOWLEDGE, None)),
    (("say", M.ACKNOWLEDGE, "That sounds lovely."), BRAVE.o, (M.ASK_OPEN, "c7"), C.PARTIAL, 1, 0, (N.PRESENT, M.ASK, 3)),
    (("say", M.ASK, "What was the word for the bird that tried?"), BRAVE.o, (M.ASK, "c10"), C.PARTIAL, 1, 0, (N.REASK, None, None)),
    (("hear", C.CORRECT), BRAVE.o, (M.ASK, "c10"), C.CORRECT, 1, 0, (N.REACT, M.CONFIRM, None)),
    (("say", M.CONFIRM, "Yes, brave!"), None, (M.ASK, "c10"), C.CORRECT, 1, 1, (N.PRESENT, M.RECAP, 4)),
    (("say", M.RECAP, "Today we met brave."), None, (M.ASK, "c10"), C.CORRECT, 1, 1, (N.WRAP_UP, M.WRAP_UP, None)),
    (("say", M.WRAP_UP, "Goodbye, see you soon."), None, (M.ASK, "c10"), C.CORRECT, 1, 1, None),
]


def test_the_five_items_after_every_event_of_the_brave_lesson() -> None:
    L = Lesson(step_s=1)
    first = resume(L.state)
    assert (first.objective, first.last_prompt, first.last_response, first.introduced, first.learned, first.outcomes) == (
        BRAVE.o, None, None, frozenset(), frozenset(), ())
    assert (first.next.kind, first.next.move, first.next.step) == (N.PRESENT, M.NARRATE, 0)  # the first step is the story
    for number, (action, objective, prompt, response, introduced, learned, upcoming) in enumerate(SCRIPT):
        out = L.hear(action[1]) if action[0] == "hear" else L.say(action[1], action[2])
        assert isinstance(out, tuple), (number, action, out)
        ctx = resume(L.state)
        assert ctx.objective == objective, (number, "objective")
        got_prompt = ctx.last_prompt and (ctx.last_prompt.move, ctx.last_prompt.pid)
        assert got_prompt == prompt, (number, "prompt")
        assert (ctx.last_response.classification if ctx.last_response else None) is response, (number, "response")
        assert (len(ctx.introduced), len(ctx.learned)) == (introduced, learned), (number, "learned")
        got_next = ctx.next and (ctx.next.kind, ctx.next.move, ctx.next.step)
        assert got_next == upcoming, (number, "next", got_next)
        assert ctx == resume(rehydrate(L.log)) == resume(o.ref_fold(L.log)), (number, "the items are functions of the log")
        assert o.j8(L.state, L.log, next_step), number
    assert [r.outcome for r in resume(L.state).outcomes] == [OutcomeKind.CORRECT, OutcomeKind.CORRECT]


def test_the_outcomes_carry_their_grades_in_the_order_they_were_resolved() -> None:
    L = Lesson(two_words_plan(), step_s=1).to_checks()
    L.say(M.ASK, "What do we call someone who stays quiet and peaceful?")
    L.hear(C.CORRECT, Grade.DOUBTFUL)
    L.say(M.CONFIRM, "Yes, calm!")
    ctx = resume(L.state)
    assert [(r.kind.value, r.outcome, r.grade) for r in ctx.outcomes] == [
        ("Elicit", OutcomeKind.CORRECT, Grade.CONFIDENT), ("Elicit", OutcomeKind.CORRECT, Grade.CONFIDENT),
        ("Check", OutcomeKind.CORRECT, Grade.DOUBTFUL)]
    assert ctx.introduced == {ObjectiveId("w-brave", 1), ObjectiveId("w-kind", 1)} and ctx.learned == frozenset()


def test_the_current_objective_is_the_question_s_or_the_next_step_that_has_one() -> None:
    L = Lesson(two_words_plan(), step_s=1)
    assert resume(L.state).objective == BRAVE.o
    L.to_checks()
    assert resume(L.state).objective == ObjectiveId("w-calm", 1)  # step 6 is the check of the review word
    L.say(MoveType.ASK, "What do we call someone who stays quiet and peaceful?")
    assert resume(L.state).objective == ObjectiveId("w-calm", 1)
    L.hear(C.CORRECT)
    L.say(MoveType.CONFIRM, "Yes, calm!")
    assert resume(L.state).objective == BRAVE.o  # the check of brave comes next
    # only objective-free steps remain after the last check: no objective
    done = replace(L.state, cursor=9)
    assert resume(done).objective is None


def test_a_state_without_an_open_question_and_before_a_story_names_the_word_the_story_hides() -> None:
    L = Lesson(two_words_plan(), step_s=1)
    L.to_checks()
    assert o.objective_ref(L.state) == resume(L.state).objective


def test_after_a_resume_the_context_is_that_of_the_state_with_the_welcome_back_taken_as_done() -> None:
    L = Lesson(step_s=1).to_question()
    L.hear(C.PARTIAL)
    before = resume(L.state)
    L.pause()
    L.resume(100)  # discards the pending response: the lesson waits for the answer again
    after = resume(L.state)
    assert L.state.reengage and after.last_response.stale and after.last_response.classification is C.PARTIAL
    assert (after.next.kind, after.next.move) == (N.REASK, None) and after.next.prompt.pid == "c2"
    assert (before.next.kind, before.next.move) == (N.REACT, M.HINT) and after.objective == before.objective
    L.resume(5, advance=1)
    assert resume(L.state).next.kind is N.REASK


def test_a_pending_response_survives_a_short_gap_and_the_reaction_follows_the_welcome_back() -> None:
    L = Lesson(step_s=1).to_question()
    L.hear(C.PARTIAL)
    L.resume(10)
    ctx = resume(L.state)
    assert (ctx.next.kind, ctx.next.move) == (N.REACT, M.HINT) and not ctx.last_response.stale
    L.say(M.RE_ENGAGE, "Welcome back!")
    assert (resume(L.state).next.kind, resume(L.state).next.move) == (N.REACT, M.HINT)


def test_the_next_step_comes_from_a_hold_a_stop_or_the_budget_before_anything_else() -> None:
    L = Lesson(step_s=1).to_question()
    L.hear(C.UNSAFE)
    assert (next_step(L.state).kind, next_step(L.state).move) == (N.SAFE_RESPONSE, M.SAFE_RESPONSE)
    S = Lesson(step_s=1).to_question()
    S.hear(C.STOP_REQUEST)
    assert (next_step(S.state).kind, next_step(S.state).move) == (N.WRAP_UP, M.WRAP_UP)
    B = Lesson(brave_plan(params=PlanParams(budget_s=100, wrap_up_reserve_s=10)), step_s=0)
    B.say(M.NARRATE, "A little bird sat on a tall branch.", advance=90)
    assert (next_step(B.state).kind, next_step(B.state).move) == (N.WRAP_UP, M.WRAP_UP)
    assert o.j8(L.state, L.log, next_step) and o.j8(S.state, S.log, next_step) and o.j8(B.state, B.log, next_step)


def test_a_paused_lesson_has_a_next_step_a_finished_one_has_none() -> None:
    L = Lesson(step_s=1).to_question()
    L.pause()
    assert next_step(L.state).kind is N.REASK and L.state.status.value == "Paused"
    L.resume()
    L.end()
    assert next_step(L.state) is None and resume(L.state).next is None


def test_a_reveal_leaves_the_echo_invitation_as_the_last_prompt_to_ask_again() -> None:
    L = Lesson(step_s=1).to_question()
    L.hear(C.FRUSTRATED)
    L.say(M.REVEAL, "It is brave. Can you say it?")
    ctx = resume(L.state)
    assert (ctx.last_prompt.move, ctx.last_prompt.qid) == (M.REVEAL, None) and (ctx.next.kind, ctx.next.prompt) == (N.REASK, ctx.last_prompt)
    assert ctx.objective == BRAVE.o  # the check of the same word is still ahead


def test_at_the_end_of_the_plan_the_next_step_is_the_wrap_up() -> None:
    L = Lesson(step_s=1)
    s = replace(L.state, cursor=5)
    assert (next_step(s).kind, next_step(s).move, next_step(s).step) == (N.WRAP_UP, M.WRAP_UP, None) and s.phase.kind is PhaseKind.READY
