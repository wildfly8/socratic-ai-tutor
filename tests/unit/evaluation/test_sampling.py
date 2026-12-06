"""The weekly review sample (specs/007-evaluation FR-EVL-8, scenario 4; rubric.md "Educator review protocol")."""

from __future__ import annotations

from fractions import Fraction

import pytest

from socratic_ai_tutor.evaluation.application.sampling import (
    LOW_SCORE,
    RANDOM,
    SAFETY,
    LessonSummary,
    SamplingPolicy,
    plan_assignments,
    plan_sample,
    review_items,
)
from socratic_ai_tutor.evaluation.domain.review import ALLOWED_VIEW, ReviewItem, project
from socratic_ai_tutor.shared.result import Rejection


def lesson(ref: str, learner: str = "learner-a", *, flagged: bool = False, scores: dict[int, int] | None = None, arm: str | None = None) -> LessonSummary:
    return LessonSummary(ref, learner, "I1", 1, "adult", flagged, scores if scores is not None else {1: 3, 2: 4}, arm)


def reasons(selected) -> dict[str, tuple[str, ...]]:
    return {s.transcript_ref: s.reasons for s in selected}


def test_every_safety_flagged_lesson_is_selected_for_that_reason() -> None:
    lessons = [lesson(f"s-{n:02d}", f"learner-{n}", flagged=n in (3, 17)) for n in range(40)]
    found = reasons(plan_sample(lessons, "seed-1", SamplingPolicy(random_share=Fraction(0))))
    assert found == {"s-03": (SAFETY,), "s-17": (SAFETY,)}


def test_a_lesson_a_judge_scored_two_or_below_on_any_criterion_is_selected_and_three_is_not() -> None:
    lessons = [lesson("s-01", scores={1: 4, 2: 4, 3: 2}), lesson("s-02", scores={1: 3, 2: 3, 3: 3}), lesson("s-03", scores={6: 1}), lesson("s-04", scores={})]
    assert reasons(plan_sample(lessons, "seed", SamplingPolicy(random_share=Fraction(0)))) == {"s-01": (LOW_SCORE,), "s-03": (LOW_SCORE,)}
    stricter = SamplingPolicy(random_share=Fraction(0), low_score=3)
    assert set(reasons(plan_sample(lessons, "seed", stricter))) == {"s-01", "s-02", "s-03"}


@pytest.mark.parametrize(("lessons", "expected"), [(1, 1), (9, 1), (10, 1), (11, 2), (20, 2), (21, 3), (100, 10), (101, 11)])
def test_a_tenth_of_each_learners_lessons_rounded_up_is_drawn_at_random(lessons: int, expected: int) -> None:
    owned = [lesson(f"a-{n:03d}", "learner-a") for n in range(lessons)] + [lesson(f"b-{n:03d}", "learner-b") for n in range(5)]
    found = plan_sample(owned, "seed-7")
    assert sum(1 for s in found if s.transcript_ref.startswith("a-")) == expected
    assert sum(1 for s in found if s.transcript_ref.startswith("b-")) == 1  # a learner with few lessons is not lost in the draw
    assert all(s.reasons == (RANDOM,) for s in found)


def test_the_share_is_the_policys() -> None:
    owned = [lesson(f"a-{n:02d}") for n in range(10)]
    assert len(plan_sample(owned, "seed", SamplingPolicy(random_share=Fraction(1, 2)))) == 5
    assert len(plan_sample(owned, "seed", SamplingPolicy(random_share=Fraction(0)))) == 0
    assert SamplingPolicy().random_share == Fraction(1, 10) and SamplingPolicy().low_score == 2


def test_a_lesson_chosen_for_several_reasons_carries_all_of_them_sorted_and_is_in_the_sample_once() -> None:
    lessons = [lesson("s-01", flagged=True, scores={1: 1})]
    assert plan_sample(lessons, "seed")[0].reasons == (LOW_SCORE, RANDOM, SAFETY)
    assert len(plan_sample(lessons, "seed")) == 1


def test_the_draw_is_a_function_of_the_seed_and_not_of_the_order_the_lessons_arrive_in() -> None:
    lessons = [lesson(f"s-{n:03d}", f"learner-{n % 4}") for n in range(80)]
    first = plan_sample(lessons, "seed-1")
    assert first == plan_sample(lessons, "seed-1") == plan_sample(list(reversed(lessons)), "seed-1")
    assert [s.transcript_ref for s in first] == sorted(s.transcript_ref for s in first)
    assert first != plan_sample(lessons, "seed-2")


def test_the_random_draw_does_not_depend_on_who_was_flagged() -> None:
    plain = [lesson(f"s-{n:03d}", f"learner-{n % 4}") for n in range(80)]
    flagged = [lesson(f"s-{n:03d}", f"learner-{n % 4}", flagged=n == 5) for n in range(80)]
    drawn = {r for r, why in reasons(plan_sample(plain, "seed")).items() if RANDOM in why}
    assert drawn == {r for r, why in reasons(plan_sample(flagged, "seed")).items() if RANDOM in why}


def test_review_items_hold_the_three_visible_fields_and_keep_the_hidden_ones_with_the_batch() -> None:
    lessons = [lesson("s-02", "learner-b", flagged=True, scores={3: 2, 1: 4}, arm="arm-x"), lesson("s-01", "learner-a"), lesson("s-03", "learner-c")]
    selected = plan_sample(lessons, "seed", SamplingPolicy(random_share=Fraction(0)))
    (item,) = review_items(lessons, selected)
    inquiry = {"inquiry_id": "I1", "version": 1}
    assert item == ReviewItem("s-02", {
        "transcript_ref": "s-02", "inquiry_ref": inquiry, "age_band": "adult", "learner_ref": "learner-b",
        "reasons": ["low_score", "safety"], "judge_scores": {"1": 4, "3": 2}, "arm": "arm-x", "questions": []})
    assert dict(project(item).fields) == {"transcript_ref": "s-02", "inquiry_ref": inquiry, "age_band": "adult"}
    assert tuple(project(item).fields) == ALLOWED_VIEW


def test_review_items_are_only_the_selected_lessons_in_order() -> None:
    lessons = [lesson(f"s-{n}", flagged=n in (2, 7)) for n in range(10)]
    selected = plan_sample(lessons, "seed", SamplingPolicy(random_share=Fraction(0)))
    assert [i.item_id for i in review_items(list(reversed(lessons)), selected)] == ["s-2", "s-7"]
    assert review_items(lessons, ()) == ()


def items_of(count: int) -> list[ReviewItem]:
    return [ReviewItem(f"s-{n:02d}", {"transcript_ref": f"s-{n:02d}", "inquiry_ref": {"inquiry_id": "I1", "version": 1}, "age_band": "adult"}) for n in range(count)]


def test_every_item_has_a_reviewer_and_every_double_coded_item_has_two_different_ones() -> None:
    items = items_of(10)
    overlap = frozenset({"s-01", "s-04"})
    plan = plan_assignments(items, overlap, ["ann", "bo"])
    assert not isinstance(plan, Rejection)
    for item in items:
        who = [r for r, i in plan if i == item.item_id]
        assert len(who) == (2 if item.item_id in overlap else 1) and len(set(who)) == len(who)
    assert plan[:3] == (("ann", "s-00"), ("bo", "s-01"), ("ann", "s-01"))


def test_three_reviewers_take_turns_and_the_load_is_even() -> None:
    plan = plan_assignments(items_of(9), frozenset(), ["ann", "bo", "cy"])
    assert plan == tuple((("ann", "bo", "cy")[n % 3], f"s-{n:02d}") for n in range(9))
    with_overlap = plan_assignments(items_of(3), frozenset({"s-02"}), ["ann", "bo", "cy"])
    assert with_overlap == (("ann", "s-00"), ("bo", "s-01"), ("cy", "s-02"), ("ann", "s-02"))  # the second reviewer is the next one, wrapping round


@pytest.mark.parametrize("reviewers", [[], ["ann"], ["ann", "ann"], ["ann", "bo", "ann"]])
def test_fewer_than_two_different_educators_cannot_review_a_batch(reviewers: list[str]) -> None:
    result = plan_assignments(items_of(3), frozenset({"s-00"}), reviewers)
    assert isinstance(result, Rejection) and result.code == "too_few_reviewers"
