"""TUT-I3: one open question and response attribution (specs/001-tutoring invariants.md; data-model §4, §7)."""

from __future__ import annotations

from dataclasses import replace

import pytest

from socratic_ai_tutor.shared.childdata import RedactedText
from socratic_ai_tutor.shared.result import Rejection
from socratic_ai_tutor.tutoring.domain import (
    Classification,
    Grade,
    MoveType,
    OutcomeKind,
    PhaseKind,
    Prompt,
    RecordResponse,
    ResponseRecorded,
)
from socratic_ai_tutor.tutoring.domain.values import AWAIT_GRADED, AWAIT_OPEN, responded
from tests.property.tutoring import oracles as o
from tests.property.tutoring.factories import BRAVE, Lesson

C, M = Classification, MoveType
pytestmark = pytest.mark.invariant("TUT-I3", "unit")

NOT_AWAITING = Rejection("not_awaiting", "the lesson is not waiting for a response")
WRONG_PROMPT = Rejection("wrong_prompt", "the response is not to the prompt the lesson awaits")


def graded_question() -> Lesson:
    return Lesson(step_s=1).to_question()  # Ask c2 opened the question of the Elicit step 1


# --- a response names the prompt it answers ----------------------------------------------------------------------------------


def test_a_response_to_the_question_names_its_prompt_and_its_question() -> None:
    L = graded_question()
    out = L.hear(C.INCORRECT, text="Happy?")
    e = out[0]
    assert isinstance(e, ResponseRecorded) and (e.pid, e.qid, e.classification, e.grade) == ("c2", "c2", C.INCORRECT, None)
    assert e.text == RedactedText("Happy?") and (e.cmd_id, e.at) == ("c3", L.state.last_now)
    assert L.state.phase == responded(C.INCORRECT)
    assert (L.state.last_response.pid, L.state.last_response.qid, L.state.last_response.stale) == ("c2", "c2", False)


def test_a_response_to_an_open_question_belongs_to_no_graded_question() -> None:
    L = Lesson(step_s=1)
    L.say(M.NARRATE, "A little bird sat on a tall branch.")
    L.say(M.ASK, "What do we call someone who tries when scared?")
    L.hear(C.CORRECT)
    L.say(M.CONFIRM, "Yes, brave!")
    L.say(M.ASK_OPEN, "Can you tell me about a time you were brave?")  # c5
    assert L.state.last_prompt == Prompt("c5", M.ASK_OPEN, "Can you tell me about a time you were brave?", None)
    out = L.hear(C.PARTIAL, text="At the park")
    assert (out[0].pid, out[0].qid) == ("c5", None) and L.state.q is None and L.state.phase == responded(C.PARTIAL)


def test_a_silence_is_a_response_with_no_words() -> None:
    L = graded_question()
    out = L.hear(C.SILENCE, text=None)
    assert out[0].text is None and L.state.last_response.text is None


def test_a_response_to_an_earlier_prompt_is_refused() -> None:
    L = graded_question()
    L.hear(C.INCORRECT)  # c3
    L.say(M.HINT, "Think of a bird flying for the first time.")  # c4 is the prompt now
    assert L.hear(C.PARTIAL, pid="c2") == WRONG_PROMPT  # the answer to the question's first prompt, late
    assert L.hear(C.PARTIAL, pid="c3") == WRONG_PROMPT  # a command id is not a prompt
    assert L.hear(C.PARTIAL, pid="nobody") == WRONG_PROMPT
    assert L.state.phase == AWAIT_GRADED
    out = L.hear(C.PARTIAL, pid="c4")  # the hint's prompt
    assert (out[0].pid, out[0].qid) == ("c4", "c2")  # it answers a prompt of the question c2


def test_a_response_when_nothing_is_awaited_is_refused() -> None:
    L = Lesson(step_s=1)
    assert L.hear(C.SILENCE, pid="c0") == NOT_AWAITING  # nothing asked yet: the lesson is ready
    L.to_question()
    L.hear(C.INCORRECT)
    assert L.hear(C.PARTIAL) == NOT_AWAITING  # a response is pending already: one answer to one prompt
    L.say(M.HINT, "Think of a bird flying for the first time.")
    L.hear(C.CORRECT)
    L.say(M.CONFIRM, "Yes, brave!")
    assert L.hear(C.PARTIAL, pid="c8") == NOT_AWAITING  # the question is resolved


def test_the_guards_of_a_response_come_in_the_order_of_the_data_model() -> None:
    L = graded_question()
    L.pause()
    assert L.hear(C.INCORRECT) == Rejection("not_active", "the lesson is not active")  # first: the lesson must be active
    L.resume(5)
    assert L.hear(C.INCORRECT, pid="c2") == Rejection("reengage_pending", "the tutor has not welcomed the child back yet")
    assert L.hear(C.INCORRECT, pid="zzz") == WRONG_PROMPT  # the prompt is looked at before the welcome back
    L.say(M.RE_ENGAGE, "Welcome back! What do we call someone who tries when scared?")
    prompt = L.state.last_prompt.pid
    ungraded = RecordResponse("g1", L.state.epoch, L.state.last_now, prompt, None, C.CORRECT, None)
    assert L.run(ungraded) == Rejection("grade_mismatch", "a grade goes with a correct answer and with no other")


def test_a_response_to_a_prompt_never_asked_is_refused_when_the_state_has_none() -> None:
    L = Lesson(step_s=1)
    L.state = replace(L.state, phase=AWAIT_OPEN)  # a state no run reaches: waiting with no prompt
    assert L.hear(C.SILENCE, pid="c0") == WRONG_PROMPT


# --- the echo after a reveal --------------------------------------------------------------------------------------------------


def reveal_after_a_frustrated_answer() -> Lesson:
    L = graded_question()
    L.hear(C.FRUSTRATED, text="This is too hard!")
    L.say(M.REVEAL, "It is brave. Can you say it with me?")  # c4: the invitation is a prompt of no question
    return L


def test_the_echo_after_a_reveal_is_a_response_to_no_graded_question() -> None:
    L = reveal_after_a_frustrated_answer()
    assert L.state.q is None and L.state.phase == AWAIT_OPEN and L.state.last_prompt.qid is None
    assert L.state.last_prompt == Prompt("c4", M.REVEAL, "It is brave. Can you say it with me?", None)
    out = L.hear(C.CORRECT, text="Brave!")
    assert (out[0].pid, out[0].qid, out[0].grade) == ("c4", None, Grade.CONFIDENT)
    assert [r.outcome for r in L.state.resolutions] == [OutcomeKind.REVEALED]  # the echo resolves nothing
    assert L.say(M.ACKNOWLEDGE, "Well said!")[0].move is M.ACKNOWLEDGE and L.state.cursor == 2


def test_the_reveals_own_prompt_is_the_only_one_that_can_be_answered() -> None:
    L = reveal_after_a_frustrated_answer()
    assert L.hear(C.CORRECT, pid="c2") == WRONG_PROMPT  # the old question's prompt


# --- the prompts the state remembers ------------------------------------------------------------------------------------------


def test_each_prompting_move_sets_the_last_prompt() -> None:
    L = graded_question()
    ask = L.state.last_prompt
    assert (ask.pid, ask.move, ask.qid, ask.text) == ("c2", M.ASK, "c2", "What do we call someone who tries when scared?")
    L.hear(C.INCORRECT)
    L.say(M.HINT, "Think of a bird flying for the first time.")
    hint = L.state.last_prompt
    assert (hint.pid, hint.move, hint.qid) == ("c4", M.HINT, "c2") and L.state.phase == AWAIT_GRADED
    L.hear(C.SILENCE, text=None)
    L.say(M.REDIRECT, "Let us try once more.")
    assert (L.state.last_prompt.pid, L.state.last_prompt.move, L.state.last_prompt.qid) == ("c6", M.REDIRECT, "c2")


def test_a_move_that_asks_nothing_leaves_the_last_prompt_as_it_was() -> None:
    L = graded_question()
    L.hear(C.CORRECT)
    before = L.state.last_prompt
    L.say(M.CONFIRM, "Yes, brave!")
    assert L.state.last_prompt == before and L.state.phase.kind is PhaseKind.READY


def test_a_welcome_back_that_re_asks_keeps_the_question_of_the_prompt() -> None:
    L = graded_question()
    L.hear(C.INCORRECT)
    L.say(M.HINT, "Think of a bird flying for the first time.")  # c4
    L.pause()
    L.resume(5)  # c6
    out = L.say(M.RE_ENGAGE, "Welcome back! Think of a bird. What is the word?")  # c7
    assert (out[0].pid, out[0].qid) == ("c7", "c2")
    assert (L.state.last_prompt.pid, L.state.last_prompt.move, L.state.last_prompt.qid, L.state.reengage) == ("c7", M.RE_ENGAGE, "c2", False)
    assert L.hear(C.PARTIAL, pid="c4") == WRONG_PROMPT  # the earlier prompt was replaced by the re-ask
    assert L.hear(C.PARTIAL, pid="c7")[0].qid == "c2"


def test_a_welcome_back_with_nothing_to_re_ask_makes_no_prompt() -> None:
    L = Lesson(step_s=1)
    L.resume()
    out = L.say(M.RE_ENGAGE, "Welcome back!")
    assert (out[0].pid, out[0].qid) == (None, None) and L.state.last_prompt is None and L.state.reengage is False


def test_a_welcome_back_after_a_reveal_re_asks_the_invitation_without_a_question() -> None:
    L = reveal_after_a_frustrated_answer()
    L.resume(5)
    out = L.say(M.RE_ENGAGE, "Welcome back! Can you say brave?")  # c6
    assert (out[0].pid, out[0].qid) == ("c6", None) and L.state.last_prompt.qid is None and L.state.phase == AWAIT_OPEN


# --- a resume that discards ---------------------------------------------------------------------------------------------------


def test_a_long_gap_discards_a_pending_response_and_the_lesson_waits_for_the_answer_again() -> None:
    L = graded_question()
    L.hear(C.PARTIAL)
    L.resume(31)  # the discard gap is 30 s
    assert L.log[-1].discard is True
    assert (L.state.phase, L.state.last_response.stale, L.state.q is not None) == (AWAIT_GRADED, True, True)
    assert L.state.last_response.classification is C.PARTIAL  # kept: item 3 of the recovery context
    assert o.i3_s(L.state) and o.i1_s1_2(L.state)


def test_a_discarded_response_to_an_open_question_returns_to_awaiting_the_open_answer() -> None:
    L = Lesson(step_s=1)
    L.say(M.NARRATE, "A little bird sat on a tall branch.")
    L.say(M.ASK, "What do we call someone who tries when scared?")
    L.hear(C.CORRECT)
    L.say(M.CONFIRM, "Yes, brave!")
    L.say(M.ASK_OPEN, "Can you tell me about a time you were brave?")
    L.hear(C.PARTIAL)
    L.resume(100)
    assert (L.state.phase, L.state.q, L.state.last_response.stale) == (AWAIT_OPEN, None, True) and o.i3_s(L.state)


def test_a_short_gap_keeps_the_pending_response() -> None:
    L = graded_question()
    L.hear(C.PARTIAL)
    L.resume(30)  # not over the gap
    assert L.log[-1].discard is False and L.state.phase == responded(C.PARTIAL) and L.state.last_response.stale is False


def test_the_question_is_one_slot_that_belongs_to_the_current_step() -> None:
    L = graded_question()
    assert (L.state.q.step, L.state.cursor, L.state.q.o) == (1, 1, BRAVE.o) and o.i3_p(L.state, L.log) and o.j3(L.state, L.log)
