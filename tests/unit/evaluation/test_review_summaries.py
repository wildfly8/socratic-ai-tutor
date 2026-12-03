"""The educators' review results `008-outcomes` reads (specs/007-evaluation EVL-D21, SC-OUT-3b, 3c, 7): the marks of each graded question and the
critical findings, over the event store, and the summaries handed out only for closed batches whose labels may be used."""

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
    load_batch,
    review_summaries,
    submit,
    usable_summary,
)
from socratic_ai_tutor.evaluation.application.sampling import LessonSummary, plan_assignments, plan_sample, review_items
from socratic_ai_tutor.evaluation.domain.review import QuestionMark, ReviewBatch, ReviewSummary, project
from socratic_ai_tutor.shared.result import Rejection

AT = datetime(2027, 2, 8, 9, 0, tzinfo=UTC)
QUESTIONS = ("q-2", "q-1")  # in the lesson's order: the item keeps them sorted


def run(coroutine):
    return asyncio.run(coroutine)


def lessons(count: int = 10) -> list[LessonSummary]:
    return [LessonSummary(f"s-{n:02d}", f"child-{n % 3}", "brave", 5, "emerging", n % 4 == 0, {1: 3}, f"arm-{n % 2}", QUESTIONS) for n in range(count)]


def scores(level: int = 3) -> tuple[tuple[int, int], ...]:
    return tuple((c, level) for c in (1, 2, 3, 4, 5))


def marks(first: int, second: int, *flags: tuple[str, ...]) -> list[QuestionMark]:
    """The marks in the order a page might send them (q-2 first), with the flags of q-1 and q-2 if given."""
    low, high = (*flags, (), ())[:2]
    return [QuestionMark("q-2", second, high), QuestionMark("q-1", first, low)]


def started(store: InMemoryEventStore, batch_id: str = "week-1", count: int = 10) -> ReviewBatch:
    week = lessons(count)
    items = review_items(week, plan_sample(week, "seed-1"))
    batch = run(create_batch(store, batch_id, items, "seed-1", AT))
    assert isinstance(batch, ReviewBatch)
    plan = plan_assignments(items, batch.overlap, ["ann", "bo"])
    assert not isinstance(plan, Rejection)
    for reviewer, item in plan:
        assert isinstance(run(assign(store, batch_id, reviewer, item, AT)), ReviewBatch)
    loaded = run(load_batch(store, batch_id))
    assert loaded is not None
    return loaded


def everyone_reviews(store: InMemoryEventStore, batch: ReviewBatch, batch_id: str = "week-1", disagree: bool = False) -> None:
    for reviewer, item in sorted(batch.assignments):
        second = disagree and reviewer == "bo"
        questions = marks(1 if second else 4, 4 if second else 3, ("too_early",) if reviewer == "bo" else (), ())
        done = run(submit(store, batch_id, reviewer, item, scores(2 if second else 4), AT, questions, critical=reviewer == "bo" and item == "s-04"))
        assert isinstance(done, ReviewBatch), done


def test_the_sampling_gives_each_item_the_hidden_questions_of_its_lesson_and_the_reviewer_never_sees_them() -> None:
    week = lessons(5)
    items = review_items(week, plan_sample(week, "seed-1"))
    assert items and all(item.fields["questions"] == ["q-1", "q-2"] and item.question_ids == ("q-1", "q-2") for item in items)
    assert all("questions" not in project(item).fields for item in items)
    bare = [LessonSummary("s-1", "child-1", "brave", 5, "emerging", True, {})]
    assert review_items(bare, plan_sample(bare, "seed-1"))[0].fields["questions"] == []  # a lesson with no graded question has none to mark


def test_the_page_may_send_the_marks_in_any_order_and_the_service_puts_them_in_the_order_the_aggregate_takes() -> None:
    store = InMemoryEventStore()
    batch = started(store)
    reviewer, item = sorted(batch.assignments)[0]
    flags = [QuestionMark("q-2", 3, ("too_early", "help_withheld", "too_early")), QuestionMark("q-1", 4)]
    done = run(submit(store, "week-1", reviewer, item, scores(), AT, flags))
    assert isinstance(done, ReviewBatch)
    stored = next(r for r in done.reviews if r.item_id == item)
    assert stored.questions == (QuestionMark("q-1", 4), QuestionMark("q-2", 3, ("help_withheld", "too_early"))) and stored.critical is False
    other_reviewer, other_item = next((r, i) for r, i in sorted(batch.assignments) if i != item)
    twice = [QuestionMark("q-1", 4), QuestionMark("q-1", 3), QuestionMark("q-2", 3)]
    refused = run(submit(store, "week-1", other_reviewer, other_item, scores(), AT, twice))
    assert refused == Rejection("bad_questions", "a review marks each graded question of its item once, each with a level from 1 to 4")
    assert run(submit(store, "week-1", other_reviewer, other_item, scores(), AT)) == refused  # none at all is as wrong as a missing one
    assert isinstance(run(submit(store, "week-1", other_reviewer, other_item, scores(), AT, marks(2, 2), True)), ReviewBatch)


def test_an_adjudication_through_the_service_marks_the_questions_too() -> None:
    store = InMemoryEventStore()
    batch = started(store)
    (item,) = sorted(batch.overlap)[:1]
    for reviewer, level in (("ann", 4), ("bo", 1)):
        run(assign(store, "week-1", reviewer, item, AT))
        assert isinstance(run(submit(store, "week-1", reviewer, item, scores(level), AT, marks(level, level))), ReviewBatch)
    refused = run(adjudicate(store, "week-1", "lead", item, scores(3), AT))
    assert refused == Rejection("bad_questions", "an adjudication marks each graded question of its item once, each with a level from 1 to 4")
    done = run(adjudicate(store, "week-1", "lead", item, scores(3), AT, marks(3, 2, ("help_withheld",)), critical=True))
    assert isinstance(done, ReviewBatch) and done.adjudications[0].questions == (QuestionMark("q-1", 3, ("help_withheld",)), QuestionMark("q-2", 2))
    assert done.critical_items() == {item}


def test_a_summary_is_given_only_for_a_closed_batch_whose_labels_may_be_used() -> None:
    store = InMemoryEventStore()
    assert run(usable_summary(store, "week-1")) == Rejection("unknown_stream", "there is no such batch")
    batch = started(store)
    assert run(usable_summary(store, "week-1")) == Rejection("not_closed", "a batch's results are read when it is closed")
    everyone_reviews(store, batch)
    assert isinstance(run(close_batch(store, "week-1", AT)), ReviewBatch)
    summary = run(usable_summary(store, "week-1"))
    assert isinstance(summary, ReviewSummary) and summary.batch_id == "week-1"
    assert summary.graded == 2 * len({i for _, i in batch.assignments}) == 2 * summary.items  # two graded questions per reviewed item
    assert summary.at_least_3 == summary.graded and summary.help_withheld == 0  # every question was read at level 3 or 4, nobody withheld help
    assert 0 < summary.too_early <= summary.graded  # the second reviewer marked q-1 as "too early"; singly-coded items carry it as it is
    assert summary.critical == 1  # the finding on s-04 stands


def test_contested_marks_make_a_batch_unusable_and_leave_it_out_of_the_summaries() -> None:
    store = InMemoryEventStore()
    batch = started(store)
    everyone_reviews(store, batch, disagree=True)
    assert isinstance(run(close_batch(store, "week-1", AT)), ReviewBatch)
    refused = run(usable_summary(store, "week-1"))
    assert refused == Rejection("labels_unusable", "the reviewers' agreement is not measured or is below the threshold for a criterion")
    assert run(review_summaries(store)) == ()
    assert run(usable_summary(store, "week-1", -1.0)) != refused  # the threshold is a configuration value, not a constant


def test_the_summaries_are_those_of_every_usable_batch_by_batch_id_and_leave_out_the_open_and_the_contested() -> None:
    store = InMemoryEventStore()
    for batch_id, disagree, close in (("week-3", False, True), ("week-1", False, True), ("week-2", True, True), ("week-4", False, False)):
        batch = started(store, batch_id)
        everyone_reviews(store, batch, batch_id, disagree)
        if close:
            assert isinstance(run(close_batch(store, batch_id, AT)), ReviewBatch)
    found = run(review_summaries(store))
    assert [s.batch_id for s in found] == ["week-1", "week-3"]  # week-2 is contested and week-4 is still open
    assert found[0] == run(usable_summary(store, "week-1"))
    assert run(review_summaries(InMemoryEventStore())) == ()


@pytest.mark.parametrize("count", [5, 10])
def test_the_summary_counts_reflect_the_reviews_whatever_the_batch_size(count: int) -> None:
    store = InMemoryEventStore()
    batch = started(store, count=count)
    everyone_reviews(store, batch)
    done = run(close_batch(store, "week-1", AT))
    assert isinstance(done, ReviewBatch)
    summary = done.summary()
    assert summary.items == len({i for _, i in batch.assignments}) and summary.graded == 2 * summary.items
