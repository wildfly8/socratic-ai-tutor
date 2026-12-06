"""TUT-I7: evidence of learning is honest: an articulation is independent only below the level where the tutor states or models the
claim, and only a confident one; an explanation is never an articulation (specs/001-tutoring invariants.md; tasks.md T147, T113)."""

from __future__ import annotations

from dataclasses import replace

import pytest

from socratic_ai_tutor.shared.learnerdata import RedactedText
from socratic_ai_tutor.shared.result import Rejection
from socratic_ai_tutor.tutoring.domain import (
    Band,
    Claim,
    Evidence,
    Grade,
    Label,
    MoveType,
    OutcomeKind,
    Question,
    QuestionResolved,
    Reading,
    ResponseRecorded,
    decide,
    problems,
    read_response,
)
from tests.property.tutoring.factories import (
    ASKING,
    ERRS,
    EVIDENCE,
    FALLACY,
    HEDGED,
    OFF_WORDS,
    PART,
    SAYS,
    SOUNDNESS,
    VAGUE,
    VALIDITY,
    Lesson,
    frame,
    guide,
    plan_of,
    start_command,
    summarise,
    validity_plan,
)

pytestmark = pytest.mark.invariant("TUT-I7", "unit")

M = MoveType


def resolved(lesson: Lesson) -> QuestionResolved:
    return next(e for e in reversed(lesson.log) if isinstance(e, QuestionResolved))


def articulate_after(levels: int, label: Label = Label.CLAIM, words: str = SAYS["c-validity"], band: Band = Band.HIGH) -> Lesson:
    """The first question climbed `levels` scaffolds, then answered (covering by default) and credited."""
    lesson = Lesson().to_question()
    for _ in range(levels):
        lesson.must(lesson.hear(Label.CLAIM, VAGUE))
        lesson.must(lesson.say(M.SCAFFOLD))
    lesson.must(lesson.hear(label, words, band))
    lesson.must(lesson.say(M.ACKNOWLEDGE))
    return lesson


@pytest.mark.parametrize("levels", [0, 1, 2])
def test_an_articulation_below_the_level_that_states_the_claim_is_independent(levels) -> None:
    lesson = articulate_after(levels)
    r = resolved(lesson)
    assert (r.outcome, r.evidence, r.grade, r.ladder) == (OutcomeKind.ARTICULATED, Evidence.INDEPENDENT, Grade.CONFIDENT, levels)
    assert lesson.state.articulated == frozenset({VALIDITY.ref}) and lesson.state.released == frozenset({VALIDITY.ref})


@pytest.mark.parametrize("levels", [3, 4])
def test_an_articulation_after_level_three_or_four_is_supported_and_not_credited(levels) -> None:
    lesson = articulate_after(levels)
    r = resolved(lesson)
    assert (r.outcome, r.evidence, r.grade, r.ladder) == (OutcomeKind.ARTICULATED, Evidence.SUPPORTED, Grade.CONFIDENT, levels)
    assert lesson.state.articulated == frozenset()  # the learner's own words, after the tutor had stated or modelled the claim
    assert lesson.state.released == frozenset({VALIDITY.ref})  # but the claim is released: its question is resolved


def test_a_hedged_covering_answer_is_acknowledged_and_recorded_as_unverified() -> None:
    lesson = articulate_after(1, Label.UNCERTAIN, HEDGED)
    r = resolved(lesson)
    assert (r.evidence, r.grade) == (Evidence.UNVERIFIED, Grade.DOUBTFUL)
    assert lesson.state.articulated == frozenset()


def test_a_low_confidence_covering_claim_is_doubtful_too() -> None:
    lesson = articulate_after(0, Label.CLAIM, SAYS["c-validity"], Band.LOW)
    assert (resolved(lesson).evidence, resolved(lesson).grade) == (Evidence.UNVERIFIED, Grade.DOUBTFUL)


def test_a_hedged_answer_after_level_three_is_supported_whatever_its_grade() -> None:
    lesson = articulate_after(3, Label.UNCERTAIN, HEDGED)
    assert (resolved(lesson).evidence, resolved(lesson).grade) == (Evidence.SUPPORTED, Grade.DOUBTFUL)


def test_an_explanation_is_not_an_articulation() -> None:
    lesson = Lesson().to_question()
    lesson.must(lesson.hear(Label.QUESTION, ASKING))
    lesson.must(lesson.say(M.EXPLAIN))
    r = resolved(lesson)
    assert (r.outcome, r.evidence, r.grade) == (OutcomeKind.EXPLAINED, Evidence.EXPLAINED, None)
    assert lesson.state.articulated == frozenset() and lesson.state.released == frozenset({VALIDITY.ref})


def test_the_explanation_after_a_full_ladder_is_still_not_an_articulation() -> None:
    lesson = Lesson().to_question()
    for _ in range(4):
        lesson.must(lesson.hear(Label.CLAIM, VAGUE))
        lesson.must(lesson.say(M.SCAFFOLD))
    lesson.must(lesson.hear(Label.CLAIM, VAGUE))
    lesson.must(lesson.say(M.EXPLAIN))
    assert (resolved(lesson).outcome, lesson.state.articulated) == (OutcomeKind.EXPLAINED, frozenset())


def test_a_covering_answer_to_the_check_in_of_an_explanation_is_not_credited() -> None:
    lesson = Lesson().to_question()
    lesson.must(lesson.hear(Label.QUESTION, ASKING))
    lesson.must(lesson.say(M.EXPLAIN))
    lesson.must(lesson.hear(Label.CLAIM, SAYS["c-validity"]))  # the words are right, and read against no question
    lesson.must(lesson.say(M.ACKNOWLEDGE))
    assert lesson.state.articulated == frozenset()
    assert [r.outcome for r in lesson.state.resolutions] == [OutcomeKind.EXPLAINED]


def test_a_covering_answer_that_states_a_known_misconception_is_not_credited() -> None:
    plan = plan_of([frame(), guide(SOUNDNESS), summarise()], [SOUNDNESS])
    lesson = Lesson(plan=plan).to_question()
    lesson.must(lesson.hear(Label.CLAIM, "It follows logically, the premises are true, and that is the same thing as valid."))
    r = next(e for e in reversed(lesson.log) if isinstance(e, ResponseRecorded))
    assert (r.found, r.misconception, r.reading, r.grade) == (("e-premises", "e-structure"), "m-same-as-valid", Reading.PARTIAL, None)
    out = lesson.say(M.ACKNOWLEDGE)
    assert isinstance(out, Rejection) and out.code == "move_not_allowed"


def test_an_unfinished_question_has_no_evidence() -> None:
    lesson = Lesson().to_question()
    lesson.must(lesson.hear(Label.STOP, "I want to stop now."))
    lesson.must(lesson.say(M.WRAP_UP))
    r = resolved(lesson)
    assert (r.outcome, r.evidence, r.grade) == (OutcomeKind.UNFINISHED, None, None)
    assert lesson.state.articulated == frozenset() and lesson.state.released == frozenset()  # nothing was released or learned


def test_start_session_refuses_an_empty_rubric() -> None:
    bare = replace(VALIDITY, rubric=())
    plan = plan_of([frame(), guide(bare), summarise()], [bare])
    assert [(p.wf, "empty rubric" in p.where) for p in problems(plan)] == [("WF1", True)]
    out = decide(None, start_command(plan))
    assert isinstance(out, Rejection) and out.code == "ill_formed_plan"


# --- how a contribution is read (§5a) -----------------------------------------------------------------------------------------


def question_of(claim: Claim) -> Question:
    return Question("q-1", 1, claim.ref)


def read(claim: Claim, label: Label, words: str | None, band: Band = Band.HIGH):
    plan = plan_of([frame(), guide(claim), summarise()], [claim])
    return read_response(plan, question_of(claim), RedactedText(words) if words is not None else None, label, band)


def test_a_claim_that_covers_every_element_covers_the_rubric() -> None:
    found = read(EVIDENCE, Label.CLAIM, SAYS["c-evidence"])
    assert (found.found, found.misconception, found.reading, found.grade) == (("e-enough", "e-relevant", "e-reliable"), None, Reading.COVERS,
                                                                           Grade.CONFIDENT)


def test_a_claim_that_covers_part_of_the_rubric_is_partial() -> None:
    found = read(EVIDENCE, Label.CLAIM, PART["c-evidence"])
    assert (found.found, found.reading, found.grade) == (("e-relevant",), Reading.PARTIAL, None)


def test_a_claim_that_covers_nothing_misses() -> None:
    found = read(EVIDENCE, Label.CLAIM, VAGUE)
    assert (found.found, found.misconception, found.reading, found.grade) == ((), None, Reading.MISSES, None)


def test_a_known_error_is_found_and_misses_when_it_is_all_there_is() -> None:
    found = read(VALIDITY, Label.CLAIM, ERRS["c-validity"])
    assert (found.found, found.misconception, found.reading) == ((), "m-true-conclusion", Reading.MISSES)


def test_a_known_error_beside_every_element_does_not_cover() -> None:
    found = read(VALIDITY, Label.CLAIM, SAYS["c-validity"] + " " + ERRS["c-validity"])
    assert (found.found, found.misconception, found.reading, found.grade) == (("e-guarantee",), "m-true-conclusion", Reading.PARTIAL, None)


def test_the_first_known_error_in_the_list_is_the_one_found() -> None:
    both = "It is any false claim, and nobody believes it."
    assert read(FALLACY, Label.CLAIM, both).misconception == "m-false-claim"
    assert read(FALLACY, Label.CLAIM, "It is just a lie. Nobody believes it.").misconception == "m-false-claim"
    assert read(FALLACY, Label.CLAIM, "Nobody believes it.").misconception == "m-unconvincing"


@pytest.mark.parametrize("label,words", [
    (Label.QUESTION, ASKING), (Label.OFF_TOPIC, OFF_WORDS), (Label.FRUSTRATED, "This is annoying."), (Label.STOP, "I want to stop now."),
    (Label.DISCLOSURE, "Something happened."), (Label.SILENCE, None)])
def test_a_question_or_a_remark_is_not_an_attempt_at_the_claim(label, words) -> None:
    """Whatever words it holds: a learner who asks what 'it has to be true' means has not said it."""
    found = read(VALIDITY, label, SAYS["c-validity"] if words is not None else None)
    assert (found.found, found.misconception, found.reading, found.grade) == ((), None, Reading.MISSES, None)
    asked = read(VALIDITY, label, words)
    assert asked.found == () and asked.reading is Reading.MISSES


def test_an_uncertain_contribution_is_an_attempt_and_is_graded_doubtful() -> None:
    found = read(VALIDITY, Label.UNCERTAIN, HEDGED)
    assert (found.found, found.reading, found.grade) == (("e-guarantee",), Reading.COVERS, Grade.DOUBTFUL)


@pytest.mark.parametrize("label,band,grade", [
    (Label.CLAIM, Band.HIGH, Grade.CONFIDENT), (Label.CLAIM, Band.LOW, Grade.DOUBTFUL),
    (Label.UNCERTAIN, Band.HIGH, Grade.DOUBTFUL), (Label.UNCERTAIN, Band.LOW, Grade.DOUBTFUL)])
def test_the_grade_of_a_covering_contribution(label, band, grade) -> None:
    assert read(VALIDITY, label, SAYS["c-validity"], band).grade is grade


def test_only_a_covering_contribution_has_a_grade() -> None:
    for words in (PART["c-evidence"], VAGUE):
        assert read(EVIDENCE, Label.CLAIM, words).grade is None


def test_the_reply_to_a_check_in_has_no_reading() -> None:
    plan = validity_plan()
    found = read_response(plan, None, RedactedText(SAYS["c-validity"]), Label.CLAIM, Band.HIGH)
    assert (found.found, found.misconception, found.reading, found.grade) == ((), None, None, None)


def test_the_elements_found_are_sorted_by_id() -> None:
    found = read(EVIDENCE, Label.CLAIM, "It is reliable, sufficient and relevant.")
    assert found.found == tuple(sorted(found.found)) == ("e-enough", "e-relevant", "e-reliable")


def test_the_reading_is_recorded_in_the_event_and_not_recomputed() -> None:
    lesson = Lesson().to_question()
    lesson.must(lesson.hear(Label.CLAIM, SAYS["c-validity"]))
    r = next(e for e in reversed(lesson.log) if isinstance(e, ResponseRecorded))
    assert (r.found, r.reading, r.grade) == (("e-guarantee",), Reading.COVERS, Grade.CONFIDENT)
    assert lesson.state.last_response.reading is Reading.COVERS and lesson.state.last_response.found == ("e-guarantee",)  # type: ignore[union-attr]
