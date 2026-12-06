"""TUT-I4: the scaffold ladder: four levels, none skipped and none repeated, follow-ups and redirects bounded, every question
starting from level zero (specs/001-tutoring invariants.md; tasks.md T144, T114)."""

from __future__ import annotations

import pytest

from socratic_ai_tutor.shared.result import Rejection
from socratic_ai_tutor.tutoring.domain import (
    Label,
    MoveCommitted,
    MoveType,
    OutcomeKind,
    PlanParams,
    QuestionResolved,
    allowed,
    policy,
)
from tests.property.tutoring.factories import ERRS, SAYS, VAGUE, Lesson, two_claims_plan, validity_plan

pytestmark = pytest.mark.invariant("TUT-I4", "unit")

M = MoveType


def moves(lesson: Lesson) -> list[MoveCommitted]:
    return [e for e in lesson.log if isinstance(e, MoveCommitted)]


def counters(lesson: Lesson) -> tuple[int, int, int, int]:
    q = lesson.state.q
    assert q is not None
    return q.ladder, q.redirects, q.follow, q.frus


def test_four_non_covering_answers_give_scaffolds_one_to_four_and_the_fifth_the_explanation() -> None:
    lesson = Lesson().to_question()
    for level in (1, 2, 3, 4):
        lesson.must(lesson.hear(Label.CLAIM, VAGUE))
        assert allowed(lesson.state) == {M.SCAFFOLD}
        lesson.must(lesson.say(M.SCAFFOLD))
        assert moves(lesson)[-1].ladder_after == level and lesson.state.q.ladder == level  # type: ignore[union-attr]
    lesson.must(lesson.hear(Label.CLAIM, VAGUE))
    assert allowed(lesson.state) == {M.EXPLAIN}  # the ladder is spent: the tutor does not withhold the explanation
    choice = policy(lesson.state)
    assert choice is not None and (choice.move, choice.reason) == (M.EXPLAIN, "ladder_spent")
    lesson.must(lesson.say(M.EXPLAIN))
    resolved = [e for e in lesson.log if isinstance(e, QuestionResolved)][-1]
    assert (resolved.outcome, resolved.ladder) == (OutcomeKind.EXPLAINED, 4)


def test_a_fifth_scaffold_is_refused() -> None:
    lesson = Lesson().to_question()
    for _ in range(4):
        lesson.must(lesson.hear(Label.CLAIM, VAGUE))
        lesson.must(lesson.say(M.SCAFFOLD))
    lesson.must(lesson.hear(Label.CLAIM, VAGUE))
    out = lesson.say(M.SCAFFOLD)
    assert isinstance(out, Rejection) and out.code == "move_not_allowed"


@pytest.mark.parametrize("label", [Label.CLAIM, Label.UNCERTAIN, Label.OFF_TOPIC, Label.FRUSTRATED, Label.SILENCE])
def test_a_scaffold_is_one_level_whatever_the_contribution_it_answers(label: Label) -> None:
    """The rung does not depend on what the learner said: with a threshold that no frustration reaches, every label a scaffold may answer
    gives the next level, one at a time (a frustrated learner is not given two levels at once)."""
    lesson = Lesson(plan=validity_plan(params=PlanParams(frustration_threshold=99))).to_question()
    for level in (1, 2, 3, 4):
        lesson.must(lesson.hear(label, None if label is Label.SILENCE else VAGUE))
        assert M.SCAFFOLD in allowed(lesson.state)
        lesson.must(lesson.say(M.SCAFFOLD))
        assert moves(lesson)[-1].ladder_after == level and counters(lesson)[0] == level


def test_a_frustrated_learner_below_the_threshold_is_given_the_next_level_and_at_it_the_explanation() -> None:
    lesson = Lesson(plan=validity_plan(params=PlanParams(frustration_threshold=4))).to_question()  # a frustrated response weighs 3
    lesson.must(lesson.hear(Label.FRUSTRATED, "This is annoying."))
    assert allowed(lesson.state) == {M.SCAFFOLD}
    lesson.must(lesson.say(M.SCAFFOLD))
    assert moves(lesson)[-1].ladder_after == 1
    lesson.must(lesson.hear(Label.FRUSTRATED, "This is annoying."))  # 3 + 3 >= 4
    assert allowed(lesson.state) == {M.EXPLAIN}


def test_a_scaffold_is_not_offered_before_an_answer_and_the_levels_are_not_chosen_by_the_caller() -> None:
    lesson = Lesson().to_question()
    out = lesson.say(M.SCAFFOLD)  # the question is still waiting for its answer
    assert isinstance(out, Rejection) and out.code == "move_not_allowed"
    lesson.must(lesson.hear(Label.CLAIM, VAGUE))
    lesson.must(lesson.say(M.SCAFFOLD))
    lesson.must(lesson.hear(Label.CLAIM, VAGUE))
    lesson.must(lesson.say(M.SCAFFOLD))
    assert [m.ladder_after for m in moves(lesson) if m.move is M.SCAFFOLD] == [1, 2]  # derived from the state: none skipped or repeated


def test_the_levels_of_the_ladder_are_taken_in_the_order_of_the_policy_reason() -> None:
    lesson = Lesson().to_question()
    reasons = []
    for _ in range(4):
        lesson.must(lesson.hear(Label.CLAIM, VAGUE))
        chosen = policy(lesson.state)
        assert chosen is not None
        reasons.append((chosen.move, chosen.reason))
        lesson.must(lesson.say(chosen.move))
    assert reasons == [(M.SCAFFOLD, "next_scaffold")] * 4


def test_follow_ups_stop_at_k() -> None:
    lesson = Lesson().to_question()  # K = 2
    lesson.must(lesson.hear(Label.CLAIM, ERRS["c-validity"]))
    assert allowed(lesson.state) == {M.PROBE, M.CHALLENGE, M.SCAFFOLD}
    lesson.must(lesson.say(M.PROBE))
    lesson.must(lesson.hear(Label.CLAIM, ERRS["c-validity"]))
    assert allowed(lesson.state) == {M.PROBE, M.CHALLENGE, M.SCAFFOLD}
    lesson.must(lesson.say(M.CHALLENGE))
    assert counters(lesson)[2] == 2
    lesson.must(lesson.hear(Label.CLAIM, ERRS["c-validity"]))
    assert allowed(lesson.state) == {M.SCAFFOLD}  # two follow-ups were used: the ladder goes on
    out = lesson.say(M.PROBE)
    assert isinstance(out, Rejection) and out.code == "move_not_allowed"


def test_follow_ups_are_not_offered_once_the_ladder_is_spent() -> None:
    lesson = Lesson().to_question()
    for _ in range(4):
        lesson.must(lesson.hear(Label.CLAIM, VAGUE))
        lesson.must(lesson.say(M.SCAFFOLD))
    lesson.must(lesson.hear(Label.CLAIM, ERRS["c-validity"]))
    assert allowed(lesson.state) == {M.EXPLAIN}


def test_a_plan_with_no_follow_ups_goes_straight_to_the_ladder() -> None:
    lesson = Lesson(plan=validity_plan(params=PlanParams(follow_ups=0))).to_question()
    lesson.must(lesson.hear(Label.CLAIM, ERRS["c-validity"]))
    assert allowed(lesson.state) == {M.SCAFFOLD}


def test_redirects_stop_at_r() -> None:
    lesson = Lesson().to_question()  # R = 2
    for used in (0, 1):
        lesson.must(lesson.hear(Label.OFF_TOPIC))
        assert allowed(lesson.state) == {M.REDIRECT, M.SCAFFOLD}
        chosen = policy(lesson.state)
        assert chosen is not None and (chosen.move, chosen.reason) == (M.REDIRECT, "redirect")
        lesson.must(lesson.say(M.REDIRECT))
        assert counters(lesson)[1] == used + 1
    lesson.must(lesson.hear(Label.OFF_TOPIC))
    assert allowed(lesson.state) == {M.SCAFFOLD}  # the redirects are spent: the ladder goes on
    out = lesson.say(M.REDIRECT)
    assert isinstance(out, Rejection) and out.code == "move_not_allowed"


def test_silence_is_nudged_with_a_re_engage_that_counts_as_a_redirect() -> None:
    lesson = Lesson().to_question()
    lesson.must(lesson.hear(Label.SILENCE))
    assert allowed(lesson.state) == {M.RE_ENGAGE, M.SCAFFOLD}
    lesson.must(lesson.say(M.RE_ENGAGE))
    last = moves(lesson)[-1]
    assert (last.redirects_after, last.qid) == (1, lesson.state.q.qid) and counters(lesson)[1] == 1  # type: ignore[union-attr]
    assert lesson.state.last_prompt.move is M.RE_ENGAGE  # type: ignore[union-attr]


def test_with_the_ladder_spent_and_redirects_left_silence_may_be_nudged_or_explained() -> None:
    lesson = Lesson().to_question()
    for _ in range(4):
        lesson.must(lesson.hear(Label.CLAIM, VAGUE))
        lesson.must(lesson.say(M.SCAFFOLD))
    lesson.must(lesson.hear(Label.SILENCE))
    assert allowed(lesson.state) == {M.RE_ENGAGE, M.EXPLAIN}
    lesson.must(lesson.say(M.RE_ENGAGE))
    lesson.must(lesson.hear(Label.SILENCE))  # frustration: two silences at weight 1 and a third response at the threshold
    assert M.EXPLAIN in allowed(lesson.state)


def test_the_redirects_spent_and_the_ladder_spent_give_the_explanation() -> None:
    lesson = Lesson(plan=validity_plan(params=PlanParams(redirects=1, frustration_threshold=9))).to_question()
    lesson.must(lesson.hear(Label.OFF_TOPIC))
    lesson.must(lesson.say(M.REDIRECT))
    for _ in range(4):
        lesson.must(lesson.hear(Label.CLAIM, VAGUE))
        lesson.must(lesson.say(M.SCAFFOLD))
    lesson.must(lesson.hear(Label.OFF_TOPIC))
    assert allowed(lesson.state) == {M.EXPLAIN}


def test_the_counters_of_a_question_move_only_with_their_own_moves() -> None:
    lesson = Lesson().to_question()
    assert counters(lesson) == (0, 0, 0, 0)
    lesson.must(lesson.hear(Label.CLAIM, ERRS["c-validity"]))
    lesson.must(lesson.say(M.PROBE))
    assert counters(lesson) == (0, 0, 1, 0)
    lesson.must(lesson.hear(Label.OFF_TOPIC))
    lesson.must(lesson.say(M.REDIRECT))
    assert counters(lesson) == (0, 1, 1, 0)
    lesson.must(lesson.hear(Label.CLAIM, VAGUE))
    lesson.must(lesson.say(M.SCAFFOLD))
    assert counters(lesson) == (1, 1, 1, 0)


def test_a_new_question_restarts_at_zero() -> None:
    lesson = Lesson(plan=two_claims_plan())
    lesson.must(lesson.say(M.FRAME))
    lesson.must(lesson.say(M.ASK))
    lesson.must(lesson.hear(Label.CLAIM, VAGUE))
    lesson.must(lesson.say(M.SCAFFOLD))
    lesson.must(lesson.hear(Label.CLAIM, VAGUE))
    lesson.must(lesson.say(M.SCAFFOLD))
    assert counters(lesson)[0] == 2
    lesson.must(lesson.hear(Label.CLAIM, SAYS["c-validity"]))
    lesson.must(lesson.say(M.ACKNOWLEDGE))
    lesson.must(lesson.say(M.ASK))
    assert counters(lesson) == (0, 0, 0, 0)
    lesson.must(lesson.hear(Label.CLAIM, VAGUE))
    lesson.must(lesson.say(M.SCAFFOLD))
    assert moves(lesson)[-1].ladder_after == 1


def test_a_question_that_is_never_answered_ends_in_the_explanation() -> None:
    """Every question ends: the ladder, the follow-ups and the redirects are bounded, so a learner who says nothing useful gets the
    explanation after at most `H + R + K` reactions (here fewer: silence weighs 1 and the threshold is 3)."""
    lesson = Lesson().to_question()
    reactions = 0
    while lesson.state.q is not None:
        lesson.must(lesson.hear(Label.CLAIM, VAGUE))
        chosen = policy(lesson.state)
        assert chosen is not None
        lesson.must(lesson.say(chosen.move))
        reactions += 1
        assert reactions <= 4 + 2 + 2 + 1
    assert [r.outcome for r in lesson.state.resolutions] == [OutcomeKind.EXPLAINED]
