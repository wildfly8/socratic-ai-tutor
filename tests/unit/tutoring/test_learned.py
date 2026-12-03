"""TUT-I7: learned-set soundness and the evidence grade (specs/001-tutoring invariants.md; data-model §7, §9): only a confidently heard,
independent recall in a check is learned; the grade of an outcome is the grade of the answer it confirmed."""

from __future__ import annotations

import pytest

from socratic_ai_tutor.shared.result import Rejection
from socratic_ai_tutor.tutoring.domain import Classification, Grade, MoveType, OutcomeKind, RecordResponse, StepKind
from tests.property.tutoring import oracles as o
from tests.property.tutoring.factories import BRAVE, CALM, KIND, Lesson, two_words_plan

C, M = Classification, MoveType
pytestmark = pytest.mark.invariant("TUT-I7", "unit")

MISMATCH = Rejection("grade_mismatch", "a grade goes with a correct answer and with no other")
CHECK_OF_CALM = "What do we call someone who stays quiet and peaceful?"


def at_the_check_of_calm() -> Lesson:
    L = Lesson(two_words_plan(), step_s=1).to_checks()
    assert L.say(M.ASK, CHECK_OF_CALM) != () and L.state.q.kind is StepKind.CHECK
    return L


def last(L: Lesson):
    return L.state.resolutions[-1]


def test_an_independent_and_confident_recall_is_learned() -> None:
    L = at_the_check_of_calm()
    L.hear(C.CORRECT, Grade.CONFIDENT)
    out = L.say(M.CONFIRM, "Yes, calm!")
    resolved = out[1]
    assert (resolved.kind, resolved.outcome, resolved.hint, resolved.grade, resolved.o) == (StepKind.CHECK, OutcomeKind.CORRECT, 0, Grade.CONFIDENT, CALM.o)
    assert L.state.learned == {CALM.o} and CALM.o not in L.state.introduced  # a review word is learned without being introduced
    assert o.j7(L.state, L.log) and o.independent_recalls(L.log) == {CALM.o}


def test_a_doubtful_correct_check_is_confirmed_published_as_such_and_not_learned() -> None:
    L = at_the_check_of_calm()
    L.hear(C.CORRECT, Grade.DOUBTFUL, text="calm?")
    assert o.allowed_ref(L.state) == {M.CONFIRM}  # the child gets the benefit of the doubt
    out = L.say(M.CONFIRM, "Yes, calm!")
    assert (out[1].outcome, out[1].hint, out[1].grade) == (OutcomeKind.CORRECT, 0, Grade.DOUBTFUL)  # the record does not
    assert L.state.learned == frozenset() and L.state.cursor == 7 and o.j7(L.state, L.log)


def test_a_correct_check_after_a_hint_is_supported_recall_not_learned() -> None:
    L = at_the_check_of_calm()
    L.hear(C.INCORRECT)
    L.say(M.HINT, "It is the opposite of excited.")
    L.hear(C.CORRECT, Grade.CONFIDENT)
    out = L.say(M.CONFIRM, "Yes, calm!")
    assert (out[1].hint, out[1].grade, out[1].outcome) == (1, Grade.CONFIDENT, OutcomeKind.CORRECT)
    assert L.state.learned == frozenset() and o.j7(L.state, L.log)


def test_a_reveal_on_a_check_is_failed_recall_and_is_not_learned() -> None:
    L = at_the_check_of_calm()
    L.hear(C.FRUSTRATED)
    out = L.say(M.REVEAL, "It is calm. Can you say it?")
    assert (out[1].kind, out[1].outcome, out[1].grade) == (StepKind.CHECK, OutcomeKind.REVEALED, None)
    assert L.state.learned == frozenset() and L.state.introduced == {BRAVE.o, KIND.o} and L.state.q is None
    L.hear(C.CORRECT, Grade.CONFIDENT, text="calm")  # the echo is ungraded: it never counts
    L.say(M.ACKNOWLEDGE, "Well said!")
    assert L.state.learned == frozenset() and o.j7(L.state, L.log)


def test_an_elicit_introduces_and_never_makes_a_word_learned() -> None:
    L = Lesson(step_s=1).to_question()
    L.hear(C.CORRECT, Grade.CONFIDENT)
    L.say(M.CONFIRM, "Yes, brave!")
    assert L.state.introduced == {BRAVE.o} and L.state.learned == frozenset() and last(L).kind is StepKind.ELICIT
    R = Lesson(step_s=1).to_question()
    R.hear(C.FRUSTRATED)
    R.say(M.REVEAL, "It is brave. Can you say it?")
    assert R.state.introduced == {BRAVE.o} and R.state.learned == frozenset()  # a revealed word is introduced, met


def test_a_word_is_learned_by_its_check_when_it_was_introduced_in_the_lesson() -> None:
    L = Lesson(two_words_plan(), step_s=1).to_checks()
    L.say(M.ASK, CHECK_OF_CALM)
    L.hear(C.CORRECT)
    L.say(M.CONFIRM, "Yes, calm!")
    L.say(M.ASK, "What do we call someone who tries when scared?")
    L.hear(C.CORRECT, Grade.CONFIDENT)
    L.say(M.CONFIRM, "Yes, brave!")
    assert L.state.learned == {CALM.o, BRAVE.o} and o.i7_p(L.state, L.log) and o.i7_s7_1(L.state)


@pytest.mark.parametrize("c", [c for c in Classification if c is not C.CORRECT])
def test_a_grade_on_any_other_classification_is_refused(c: Classification) -> None:
    L = Lesson(step_s=1).to_question()
    for grade in Grade:
        assert L.run(RecordResponse("g", 1, L.state.last_now, "c2", None, c, grade)) == MISMATCH


def test_a_correct_response_without_a_grade_is_refused() -> None:
    L = Lesson(step_s=1).to_question()
    assert L.run(RecordResponse("g", 1, L.state.last_now, "c2", None, C.CORRECT, None)) == MISMATCH
    assert L.state.phase.kind.value == "AwaitGraded" and L.state.last_response is None


@pytest.mark.parametrize("grade", list(Grade))
def test_the_grade_of_an_outcome_is_the_grade_of_the_answer_it_confirmed(grade: Grade) -> None:
    L = Lesson(step_s=1).to_question()
    L.hear(C.CORRECT, grade)
    assert (L.state.last_response.classification, L.state.last_response.grade) == (C.CORRECT, grade)
    out = L.say(M.CONFIRM, "Yes, brave!")
    assert out[1].grade is grade and last(L).grade is grade and o.i7_p(L.state, L.log)


def test_an_unfinished_question_is_no_evidence() -> None:
    L = Lesson(step_s=1).to_question()
    L.hear(C.STOP_REQUEST)
    L.say(M.WRAP_UP, "Goodbye!")
    assert last(L).outcome is OutcomeKind.UNFINISHED and L.state.learned == frozenset() and L.state.introduced == frozenset()


def test_the_response_kept_for_the_recovery_context_carries_its_grade() -> None:
    L = at_the_check_of_calm()
    L.hear(C.CORRECT, Grade.DOUBTFUL)
    assert L.state.last_response.grade is Grade.DOUBTFUL and o.i7_s7_2(L.state)
    L.resume(100)
    assert L.state.last_response.stale and L.state.last_response.grade is Grade.DOUBTFUL and o.i7_s7_2(L.state)


def test_a_check_before_the_elicit_of_its_word_is_refused_at_the_start() -> None:
    """WF2 at start (the enforcement the proof names): else a check of a new word could be answered before the word is introduced."""
    from socratic_ai_tutor.tutoring.domain import decide
    from tests.property.tutoring.factories import check, elicit, plan_of, start_command
    bad = plan_of([check(BRAVE), elicit(BRAVE)], [BRAVE])
    assert decide(None, start_command(bad)) == Rejection("ill_formed_plan", "1 problem(s): WF2 step 0")
