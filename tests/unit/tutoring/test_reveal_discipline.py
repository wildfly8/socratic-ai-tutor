"""TUT-I5: honest explanation, neither withheld nor premature: rules 8a to 8d and their order (specs/001-tutoring invariants.md;
tasks.md T145, T114)."""

from __future__ import annotations

import pytest

from socratic_ai_tutor.shared.result import Rejection
from socratic_ai_tutor.tutoring.domain import (
    Band,
    Evidence,
    Grade,
    Label,
    MoveCommitted,
    MoveType,
    OutcomeKind,
    PlanParams,
    QuestionResolved,
    Reading,
    ResponseRecorded,
    allowed,
    policy,
)
from tests.property.tutoring.factories import (
    ASKING,
    ERRS,
    FRUSTRATED_WORDS,
    HEDGED,
    PART,
    SAYS,
    SOUNDNESS,
    VAGUE,
    Lesson,
    frame,
    guide,
    plan_of,
    summarise,
)

pytestmark = pytest.mark.invariant("TUT-I5", "unit")

M = MoveType


def soundness_lesson(**params) -> Lesson:
    plan = plan_of([frame(), guide(SOUNDNESS), summarise()], [SOUNDNESS], params=PlanParams(**params) if params else None)
    return Lesson(plan=plan).to_question()


def resolved(lesson: Lesson) -> QuestionResolved:
    return next(e for e in reversed(lesson.log) if isinstance(e, QuestionResolved))


def spoken(lesson: Lesson) -> MoveCommitted:
    return next(e for e in reversed(lesson.log) if isinstance(e, MoveCommitted))


def test_explicit_frustration_at_level_zero_gives_the_explanation() -> None:
    lesson = Lesson().to_question()
    lesson.must(lesson.hear(Label.FRUSTRATED, FRUSTRATED_WORDS))
    assert allowed(lesson.state) == {M.EXPLAIN}
    choice = policy(lesson.state)
    assert choice is not None and (choice.move, choice.reason) == (M.EXPLAIN, "frustrated")
    lesson.must(lesson.say(M.EXPLAIN))
    assert spoken(lesson).policy_reason == "frustrated"
    assert (resolved(lesson).outcome, resolved(lesson).ladder, resolved(lesson).frus) == (OutcomeKind.EXPLAINED, 0, 3)


def test_just_tell_me_gives_the_explanation() -> None:
    lesson = Lesson().to_question()
    lesson.must(lesson.hear(Label.QUESTION, "Can you just tell me?"))
    assert allowed(lesson.state) == {M.EXPLAIN}
    choice = policy(lesson.state)
    assert choice is not None and (choice.move, choice.reason) == (M.EXPLAIN, "learner_asked")
    lesson.must(lesson.say(M.EXPLAIN))
    assert (resolved(lesson).outcome, resolved(lesson).evidence, resolved(lesson).grade) == (OutcomeKind.EXPLAINED, Evidence.EXPLAINED, None)


def test_a_question_of_the_learner_is_met_by_the_explanation_never_a_scaffold() -> None:
    lesson = Lesson().to_question()
    lesson.must(lesson.hear(Label.QUESTION, ASKING))
    for move in (M.SCAFFOLD, M.PROBE, M.CHALLENGE, M.REDIRECT, M.RE_ENGAGE):
        out = lesson.say(move)
        assert isinstance(out, Rejection) and out.code == "move_not_allowed"


def test_frustration_that_builds_up_brings_the_explanation_at_the_threshold() -> None:
    lesson = Lesson().to_question()  # F = 3; an uncertain answer weighs 1
    for expected in (1, 2):
        lesson.must(lesson.hear(Label.UNCERTAIN, "I am not sure."))
        assert allowed(lesson.state) == {M.SCAFFOLD}
        lesson.must(lesson.say(M.SCAFFOLD))
        assert lesson.state.q.frus == expected  # type: ignore[union-attr]
    lesson.must(lesson.hear(Label.UNCERTAIN, "I am not sure."))  # 2 + 1 reaches the threshold
    assert allowed(lesson.state) == {M.EXPLAIN}
    lesson.must(lesson.say(M.EXPLAIN))
    assert (resolved(lesson).ladder, resolved(lesson).frus) == (2, 3)


def test_a_covering_answer_at_level_four_gives_the_credit_as_supported() -> None:
    lesson = Lesson().to_question()
    for _ in range(4):
        lesson.must(lesson.hear(Label.CLAIM, VAGUE))
        lesson.must(lesson.say(M.SCAFFOLD))
    lesson.must(lesson.hear(Label.CLAIM, SAYS["c-validity"]))
    assert allowed(lesson.state) == {M.ACKNOWLEDGE}
    lesson.must(lesson.say(M.ACKNOWLEDGE))
    r = resolved(lesson)
    assert (r.outcome, r.evidence, r.grade, r.ladder) == (OutcomeKind.ARTICULATED, Evidence.SUPPORTED, Grade.CONFIDENT, 4)
    assert lesson.state.articulated == frozenset()  # supported: the tutor had stated or modelled the claim


def test_a_covering_answer_is_credited_and_never_met_by_anything_else() -> None:
    lesson = Lesson().to_question()
    lesson.must(lesson.hear(Label.CLAIM, SAYS["c-validity"]))
    assert allowed(lesson.state) == {M.ACKNOWLEDGE}
    for move in (M.SCAFFOLD, M.PROBE, M.CHALLENGE, M.REDIRECT, M.EXPLAIN, M.RE_ENGAGE):
        out = lesson.say(move)
        assert isinstance(out, Rejection) and out.code == "move_not_allowed"
    lesson.must(lesson.say(M.ACKNOWLEDGE))
    assert spoken(lesson).policy_reason == "articulated" and resolved(lesson).outcome is OutcomeKind.ARTICULATED


def test_a_partial_answer_gets_a_follow_up_and_then_the_ladder() -> None:
    lesson = soundness_lesson()
    lesson.must(lesson.hear(Label.CLAIM, PART["c-soundness"]))  # "valid" covers one of the two elements of the rubric
    response = next(e for e in reversed(lesson.log) if isinstance(e, ResponseRecorded))
    assert (response.reading, response.found, response.misconception) == (Reading.PARTIAL, ("e-structure",), None)
    assert allowed(lesson.state) == {M.PROBE, M.SCAFFOLD}  # no credit for a part of the rubric
    choice = policy(lesson.state)
    assert choice is not None and (choice.move, choice.reason) == (M.PROBE, "probe")
    out = lesson.say(M.ACKNOWLEDGE)
    assert isinstance(out, Rejection) and out.code == "move_not_allowed"
    lesson.must(lesson.say(M.PROBE))
    lesson.must(lesson.hear(Label.CLAIM, PART["c-soundness"]))  # the same part again
    assert allowed(lesson.state) == {M.PROBE, M.SCAFFOLD}
    lesson.must(lesson.say(M.PROBE))
    lesson.must(lesson.hear(Label.CLAIM, PART["c-soundness"]))
    assert allowed(lesson.state) == {M.SCAFFOLD}  # K = 2 follow-ups used


def test_a_known_error_gets_a_probe_then_a_challenge() -> None:
    lesson = Lesson().to_question()
    lesson.must(lesson.hear(Label.CLAIM, ERRS["c-validity"]))
    choice = policy(lesson.state)
    assert choice is not None and (choice.move, choice.reason) == (M.PROBE, "probe")
    lesson.must(lesson.say(M.PROBE))
    assert spoken(lesson).misconception == "m-true-conclusion"
    lesson.must(lesson.hear(Label.CLAIM, ERRS["c-validity"]))
    choice = policy(lesson.state)
    assert choice is not None and (choice.move, choice.reason) == (M.CHALLENGE, "challenge")


def test_a_covering_answer_that_states_a_known_error_is_not_credited() -> None:
    lesson = soundness_lesson()
    both = "It follows logically and the premises are true, which is the same thing as valid."
    lesson.must(lesson.hear(Label.CLAIM, both))
    response = next(e for e in reversed(lesson.log) if isinstance(e, ResponseRecorded))
    assert (response.reading, response.misconception, response.grade) == (Reading.PARTIAL, "m-same-as-valid", None)
    assert M.ACKNOWLEDGE not in allowed(lesson.state)


def test_silence_with_the_ladder_spent_and_redirects_left_allows_a_nudge_or_the_explanation() -> None:
    lesson = Lesson().to_question()
    for _ in range(4):
        lesson.must(lesson.hear(Label.CLAIM, VAGUE))
        lesson.must(lesson.say(M.SCAFFOLD))
    lesson.must(lesson.hear(Label.SILENCE))
    assert allowed(lesson.state) == {M.RE_ENGAGE, M.EXPLAIN}
    choice = policy(lesson.state)
    assert choice is not None and (choice.move, choice.reason) == (M.RE_ENGAGE, "redirect")
    lesson.must(lesson.say(M.EXPLAIN))  # the tutor may also give the explanation: it is never withheld
    assert resolved(lesson).outcome is OutcomeKind.EXPLAINED


def test_a_hedged_covering_response_at_the_frustration_threshold_is_credited() -> None:
    """Rules 8a and 8b both match (`q.frus + w(Uncertain) = 3 ≥ F`); the credit comes first, and weighs nothing."""
    lesson = Lesson().to_question()
    for _ in range(2):
        lesson.must(lesson.hear(Label.UNCERTAIN, "I am not sure."))
        lesson.must(lesson.say(M.SCAFFOLD))
    assert lesson.state.q.frus == 2  # type: ignore[union-attr]
    lesson.must(lesson.hear(Label.UNCERTAIN, HEDGED))
    assert allowed(lesson.state) == {M.ACKNOWLEDGE}
    lesson.must(lesson.say(M.ACKNOWLEDGE))
    r = resolved(lesson)
    assert (r.outcome, r.evidence, r.grade, r.frus) == (OutcomeKind.ARTICULATED, Evidence.UNVERIFIED, Grade.DOUBTFUL, 2)


def test_a_hedged_covering_answer_is_acknowledged_and_recorded_as_unverified() -> None:
    lesson = Lesson().to_question()
    lesson.must(lesson.hear(Label.UNCERTAIN, HEDGED))
    lesson.must(lesson.say(M.ACKNOWLEDGE))
    assert (resolved(lesson).evidence, resolved(lesson).grade) == (Evidence.UNVERIFIED, Grade.DOUBTFUL)
    assert lesson.state.articulated == frozenset()  # only an independent articulation counts as the learner's own


def test_a_low_band_covering_answer_is_credited_with_a_doubtful_grade() -> None:
    lesson = Lesson().to_question()
    lesson.must(lesson.hear(Label.CLAIM, SAYS["c-validity"], Band.LOW))
    lesson.must(lesson.say(M.ACKNOWLEDGE))
    assert (resolved(lesson).evidence, resolved(lesson).grade) == (Evidence.UNVERIFIED, Grade.DOUBTFUL)


def test_no_explanation_before_it_is_earned() -> None:
    """Over-withholding is as wrong as premature giving: with a vague claim the ladder is climbed, and no explanation is offered."""
    lesson = Lesson().to_question()
    for level in range(4):
        lesson.must(lesson.hear(Label.CLAIM, VAGUE))
        assert M.EXPLAIN not in allowed(lesson.state), level
        out = lesson.say(M.EXPLAIN)
        assert isinstance(out, Rejection) and out.code == "move_not_allowed"
        lesson.must(lesson.say(M.SCAFFOLD))


def test_the_policy_never_picks_outside_the_envelope() -> None:
    lesson = Lesson().to_question()
    for label in (Label.CLAIM, Label.UNCERTAIN, Label.OFF_TOPIC, Label.SILENCE):
        trial = Lesson().to_question()
        trial.must(trial.hear(label))
        choice = policy(trial.state)
        assert choice is not None and choice.move in allowed(trial.state)
    assert policy(lesson.state) is None  # the session waits for the learner: no move is allowed
