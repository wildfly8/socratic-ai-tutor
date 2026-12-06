"""Educator review over the event store: what the review page calls (specs/007-evaluation FR-EVL-8, EVL-I5)."""

from __future__ import annotations

import asyncio
from datetime import UTC, datetime

import pytest

from socratic_ai_tutor.evaluation.adapters.memory import InMemoryEventStore
from socratic_ai_tutor.evaluation.application.review_service import (
    adjudicate,
    assign,
    close_batch,
    create_batch,
    educator_scores,
    judge_educator_pairs,
    load_batch,
    serve_view,
    submit,
    usable_labels,
)
from socratic_ai_tutor.evaluation.application.sampling import LessonSummary, plan_assignments, plan_sample, review_items
from socratic_ai_tutor.evaluation.domain.results import Score
from socratic_ai_tutor.evaluation.domain.review import ALLOWED_VIEW, ReviewBatch
from socratic_ai_tutor.shared.ids import is_valid_id
from socratic_ai_tutor.shared.result import Rejection

AT = datetime(2027, 2, 8, 9, 0, tzinfo=UTC)
HIDDEN = ("learner_ref", "reasons", "judge_scores", "arm")


def run(coroutine):
    return asyncio.run(coroutine)


def lessons(count: int = 10) -> list[LessonSummary]:
    return [LessonSummary(f"s-{n:02d}", f"learner-{n % 3}", "I1", 1, "adult", n % 4 == 0, {1: 2 if n % 5 == 0 else 3}, f"arm-{n % 2}") for n in range(count)]


def scores(level: int) -> tuple[tuple[int, int], ...]:
    return tuple((c, level) for c in (1, 2, 3, 4, 5, 6))


def started(store: InMemoryEventStore, count: int = 10, reviewers=("ann", "bo")) -> ReviewBatch:
    week = lessons(count)
    items = review_items(week, plan_sample(week, "seed-1"))
    batch = run(create_batch(store, "week-1", items, "seed-1", AT))
    assert isinstance(batch, ReviewBatch)
    plan = plan_assignments(items, batch.overlap, list(reviewers))
    assert not isinstance(plan, Rejection)
    for reviewer, item in plan:
        assert isinstance(run(assign(store, "week-1", reviewer, item, AT)), ReviewBatch)
    assigned = run(load_batch(store, "week-1"))
    assert isinstance(assigned, ReviewBatch) and len(assigned.assignments) == len(plan)
    return assigned


def test_a_batch_is_created_once_from_the_sample_with_the_overlap_drawn_from_the_seed() -> None:
    store = InMemoryEventStore()
    batch = started(store)
    assert len(batch.items) >= 3 and batch.overlap and batch.seed == "seed-1"
    again = run(create_batch(store, "week-1", batch.items, "seed-1", AT))
    assert isinstance(again, Rejection) and again.code == "exists"
    assert run(load_batch(store, "week-1")).overlap == batch.overlap  # type: ignore[union-attr]
    assert run(load_batch(store, "week-2")) is None


def test_a_batch_the_aggregate_refuses_is_refused_and_leaves_no_stream() -> None:
    store = InMemoryEventStore()
    refused = run(create_batch(store, "week-1", (), "seed-1", AT))
    assert isinstance(refused, Rejection) and refused.code == "bad_items" and run(load_batch(store, "week-1")) is None


def test_the_view_a_reviewer_is_served_is_exactly_the_three_visible_fields_whatever_the_item_holds() -> None:
    store = InMemoryEventStore()
    batch = started(store)
    item = batch.items[0]
    assert all(name in item.fields for name in HIDDEN)  # the item holds what must stay hidden
    reviewer = next(r for r, i in batch.assignments if i == item.item_id)
    view = run(serve_view(store, "week-1", reviewer, item.item_id))
    assert view == {name: item.fields[name] for name in ALLOWED_VIEW} and tuple(view) == ALLOWED_VIEW  # type: ignore[arg-type]
    assert not any(name in view for name in HIDDEN)  # type: ignore[operator]
    assert not any(str(item.fields[name]) in repr(view) for name in ("learner_ref", "arm"))


def test_an_item_is_served_only_to_an_assigned_reviewer_and_not_again_after_the_review() -> None:
    store = InMemoryEventStore()
    batch = started(store)
    item = batch.items[0].item_id
    reviewer = next(r for r, i in sorted(batch.assignments) if i == item)
    stranger = run(serve_view(store, "week-1", "cy", item))
    assert isinstance(stranger, Rejection) and stranger.code == "not_assigned"
    assert isinstance(run(serve_view(store, "week-1", reviewer, "s-99")), Rejection)
    assert isinstance(run(submit(store, "week-1", reviewer, item, scores(3), AT)), ReviewBatch)
    again = run(serve_view(store, "week-1", reviewer, item))
    assert isinstance(again, Rejection) and again.code == "already_submitted"
    unknown = run(serve_view(store, "week-9", reviewer, item))
    assert isinstance(unknown, Rejection) and unknown.code == "unknown_stream"


def test_a_review_is_final_and_a_batch_closes_only_when_the_double_coded_items_have_two_reviews() -> None:
    store = InMemoryEventStore()
    batch = started(store)
    assert isinstance(run(close_batch(store, "week-1", AT)), Rejection)
    for reviewer, item in sorted(batch.assignments):
        assert isinstance(run(submit(store, "week-1", reviewer, item, scores(3), AT)), ReviewBatch)
    twice = run(submit(store, "week-1", "ann", batch.items[0].item_id, scores(4), AT))
    assert isinstance(twice, Rejection)
    closed = run(close_batch(store, "week-1", AT))
    assert isinstance(closed, ReviewBatch) and closed.closed
    assert isinstance(run(assign(store, "week-1", "cy", batch.items[0].item_id, AT)), Rejection)


def test_labels_are_handed_out_only_when_the_reviewers_agree_enough() -> None:
    store = InMemoryEventStore()
    batch = started(store)
    unmeasured = run(usable_labels(store, "week-1"))
    assert isinstance(unmeasured, Rejection) and unmeasured.code == "labels_unusable"  # nothing is reviewed yet: alpha is not measured
    levels = {item: 1 + n % 4 for n, item in enumerate(sorted(i.item_id for i in batch.items))}
    for reviewer, item in sorted(batch.assignments):
        run(submit(store, "week-1", reviewer, item, scores(levels[item]), AT))
    labels = run(usable_labels(store, "week-1"))
    assert not isinstance(labels, Rejection)
    assert labels == {(item, c): levels[item] for item in levels for c in (1, 2, 3, 4, 5, 6)}
    assert isinstance(run(usable_labels(store, "week-9")), Rejection)


def test_reviewers_who_disagree_make_the_labels_unusable_until_the_agreement_is_there_and_the_threshold_is_a_parameter() -> None:
    store = InMemoryEventStore()
    batch = started(store, 10)
    for reviewer, item in sorted(batch.assignments):
        double = item in batch.overlap
        level = 4 if reviewer == "ann" or not double else 1  # the second reviewer of a double-coded item says the opposite
        run(submit(store, "week-1", reviewer, item, scores(level if double else 3), AT))
    refused = run(usable_labels(store, "week-1"))
    assert isinstance(refused, Rejection) and refused.code == "labels_unusable"
    assert not isinstance(run(usable_labels(store, "week-1", -1.0)), Rejection)  # the threshold is the caller's to lower, never the aggregate's


def test_a_third_educator_resolves_a_difference_of_more_than_one_level() -> None:
    store = InMemoryEventStore()
    batch = started(store, 5)
    item = sorted(batch.overlap)[0]
    first, second = sorted(r for r, i in batch.assignments if i == item)
    run(submit(store, "week-1", first, item, scores(4), AT))
    run(submit(store, "week-1", second, item, scores(1), AT))
    assert isinstance(run(adjudicate(store, "week-1", first, item, scores(2), AT)), Rejection)  # a reviewer of the item cannot adjudicate it
    done = run(adjudicate(store, "week-1", "lead", item, scores(2), AT))
    assert isinstance(done, ReviewBatch) and done.labels()[(item, 1)] == 2


def test_labels_become_the_educator_scores_of_a_run_in_a_stable_order() -> None:
    labels = {("s-02", 2): 3, ("s-01", 1): 4, ("s-01", 5): 2}
    made = educator_scores("week-1", labels)
    assert made == (Score("s-01", "rubric.1", 4.0, "educator", None, "educators:week-1"), Score("s-01", "rubric.5", 2.0, "educator", None, "educators:week-1"),
                    Score("s-02", "rubric.2", 3.0, "educator", None, "educators:week-1"))
    assert is_valid_id(made[0].reviewer) and educator_scores("week-1", {}) == ()


def test_the_weeks_overlap_pairs_the_judges_level_with_the_educators_for_one_criterion() -> None:
    labels = {("s-01", 1): 4, ("s-02", 1): 2, ("s-03", 1): 3, ("s-01", 2): 1}
    judged = {("s-01", 1): 3, ("s-02", 1): 2, ("s-04", 1): 4, ("s-01", 2): 4}
    assert judge_educator_pairs(labels, judged, 1) == ((3, 4), (2, 2))  # s-03 was not judged, s-04 has no label
    assert judge_educator_pairs(labels, judged, 2) == ((4, 1),) and judge_educator_pairs(labels, judged, 3) == ()


@pytest.mark.parametrize("count", [3, 20])
def test_the_review_a_week_of_lessons_leads_to_is_double_coded_for_a_fifth_of_it(count: int) -> None:
    batch = started(InMemoryEventStore(), count)
    assert len(batch.overlap) * 5 >= len(batch.items)
