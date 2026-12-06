"""EVL-I5 (unit): blinded, overlapping reviewer review; labels need agreement or adjudication."""

from __future__ import annotations

import pytest

from socratic_ai_tutor.evaluation.domain.events import Event
from socratic_ai_tutor.evaluation.domain.review import (
    ALLOWED_VIEW,
    CRITERIA,
    Adjudicate,
    Assign,
    Close,
    ReviewBatch,
    ReviewItem,
    ReviewView,
    Submit,
    draw_overlap,
    project,
)
from socratic_ai_tutor.shared.result import Rejection
from tests.unit.evaluation.builders import accepted, apply_all

INQUIRY = {"inquiry_id": "I1", "version": 1}


def item(number: int, **extra) -> ReviewItem:
    return ReviewItem(f"item-{number}", {"transcript_ref": f"sess-{number}", "inquiry_ref": dict(INQUIRY), "age_band": "adult", **extra})


def scores(*levels: int):
    return tuple(zip(CRITERIA, levels if len(levels) == 6 else levels * 6, strict=False))


def batch(count: int = 5, seed: str = "seed-1", **extra) -> ReviewBatch:
    state = ReviewBatch.rehydrate(accepted(ReviewBatch.create("batch-1", [item(i, **extra) for i in range(count)], seed)))
    assert state is not None
    return state


def run_all(state: ReviewBatch, *commands) -> ReviewBatch:
    for command in commands:
        state = apply_all(state, accepted(state.decide(command)))
    return state


def review(state: ReviewBatch, item_id: str, reviewer: str, *levels: int) -> ReviewBatch:
    return run_all(state, Assign(reviewer, item_id), Submit(reviewer, item_id, scores(*levels)))


@pytest.mark.invariant("EVL-I5", "unit")
def test_the_view_of_an_item_with_an_arm_field_omits_it() -> None:
    hidden = {"arm": "treatment", "variant": "B", "build": "sha256:abc", "judge_scores": [3, 4], "experiment_arm": "x", "note": "n"}
    view = project(item(1, **hidden))
    assert view == ReviewView({"transcript_ref": "sess-1", "inquiry_ref": INQUIRY, "age_band": "adult"})
    assert ALLOWED_VIEW == ("transcript_ref", "inquiry_ref", "age_band")  # the redacted transcript, the inquiry and the age band
    assert tuple(view.fields) == ALLOWED_VIEW
    assert not set(view.fields) & set(hidden)


@pytest.mark.invariant("EVL-I5", "unit")
def test_a_field_an_item_gains_later_never_reaches_the_reviewer() -> None:
    state = run_all(batch(3, brand_new_hidden_field="secret"), Assign("rev-1", "item-0"))
    view = state.view("rev-1", "item-0")
    assert isinstance(view, ReviewView) and "brand_new_hidden_field" not in view.fields and set(view.fields) == set(ALLOWED_VIEW)


@pytest.mark.invariant("EVL-I5", "unit")
def test_a_reviewer_sees_only_assigned_items_and_no_more_after_submitting() -> None:
    state = batch(3)
    not_assigned = Rejection("not_assigned", "a reviewer sees only the items assigned to them")
    assert state.view("rev-1", "item-0") == not_assigned
    assert state.view("rev-1", "item-9") == not_assigned
    state = run_all(state, Assign("rev-1", "item-0"))
    assert isinstance(state.view("rev-1", "item-0"), ReviewView) and isinstance(state.view("rev-1", "item-0"), ReviewView)  # again, before submitting
    assert state.view("rev-2", "item-0") == not_assigned
    state = run_all(state, Submit("rev-1", "item-0", scores(3)))
    assert state.view("rev-1", "item-0") == Rejection("already_submitted", "an item is not shown again after its review is submitted")


@pytest.mark.invariant("EVL-I5", "unit")
def test_the_overlap_is_a_fifth_of_the_items_drawn_from_the_seed_at_creation() -> None:
    state = batch(10, "seed-1")
    assert len(state.overlap) == 2 and state.overlap == frozenset(draw_overlap([f"item-{i}" for i in range(10)], "seed-1"))
    assert draw_overlap([f"item-{i}" for i in range(10)], "seed-1") == draw_overlap([f"item-{i}" for i in reversed(range(10))], "seed-1")
    for count, expected in ((1, 1), (4, 1), (5, 1), (6, 2), (10, 2), (11, 3), (100, 20)):
        assert len(draw_overlap([str(i) for i in range(count)], "s")) == expected, count
    ids = [str(i) for i in range(50)]
    assert draw_overlap(ids, "a") != draw_overlap(ids, "b") and len(set(draw_overlap(ids, "a"))) == 10  # the seed decides, and no item twice
    created = accepted(ReviewBatch.create("batch-1", [item(i) for i in range(10)], "seed-1"))[0]
    assert created.data["overlap"] == sorted(state.overlap) and created.data["seed"] == "seed-1"


@pytest.mark.invariant("EVL-I5", "unit")
def test_a_batch_closes_only_when_every_overlap_item_has_two_independent_reviews() -> None:
    state = batch(5)  # five items: one in the overlap
    (overlap_item,) = state.overlap
    other = next(i.item_id for i in state.items if i.item_id != overlap_item)
    refused = Rejection("overlap_incomplete", "every double-coded item needs two independent reviews before the batch closes")
    assert state.decide(Close()) == refused
    state = review(state, other, "rev-1", 3)  # a review of an item outside the overlap does not count
    assert state.decide(Close()) == refused
    state = review(state, overlap_item, "rev-1", 3)
    assert state.decide(Close()) == refused  # one review
    state = review(state, overlap_item, "rev-2", 3)
    closed = run_all(state, Close())
    assert closed.closed and closed.decide(Close()) == Rejection("closed", "a closed batch takes no further assignment, review or closing")
    assert closed.decide(Assign("rev-3", other)) == Rejection("closed", "a closed batch takes no further assignment, review or closing")


def test_two_reviews_by_the_same_reviewer_are_not_independent() -> None:
    state = batch(5)
    (overlap_item,) = state.overlap
    state = review(state, overlap_item, "rev-1", 3)
    assert state.decide(Submit("rev-1", overlap_item, scores(3))) == Rejection(
        "already_submitted", "a review is never edited and a reviewer reviews an item once")
    assert state.reviewers_of(overlap_item) == {"rev-1"}


@pytest.mark.invariant("EVL-I5", "unit")
def test_a_single_review_outside_the_overlap_is_a_label_and_one_inside_is_not() -> None:
    state = batch(5)
    (overlap_item,) = state.overlap
    other = next(i.item_id for i in state.items if i.item_id != overlap_item)
    state = review(review(state, other, "rev-1", 4, 3, 2, 1, 4, 3), overlap_item, "rev-1", 3)
    assert state.labels() == {(other, c): level for c, level in zip(CRITERIA, (4, 3, 2, 1, 4, 3), strict=True)}


@pytest.mark.invariant("EVL-I5", "unit")
def test_two_reviews_within_one_level_make_a_label_at_the_lower_level() -> None:
    state = batch(5)
    (overlap_item,) = state.overlap
    state = review(review(state, overlap_item, "rev-1", 4, 4, 3, 1, 2, 3), overlap_item, "rev-2", 3, 4, 4, 2, 2, 4)
    assert state.labels() == {(overlap_item, c): level for c, level in zip(CRITERIA, (3, 4, 3, 1, 2, 3), strict=True)}


@pytest.mark.invariant("EVL-I5", "unit")
def test_a_double_coded_item_with_levels_two_apart_has_no_label_until_adjudicated() -> None:
    state = batch(5)
    (overlap_item,) = state.overlap
    state = review(review(state, overlap_item, "rev-1", 4, 4, 4, 4, 4, 4), overlap_item, "rev-2", 2, 4, 3, 4, 4, 4)
    assert state.labels() == {(overlap_item, 2): 4, (overlap_item, 3): 3, (overlap_item, 4): 4, (overlap_item, 5): 4, (overlap_item, 6): 4}  # criterion 1: two apart
    state = run_all(state, Adjudicate("lead-1", overlap_item, scores(3, 1, 1, 1, 1, 1)))
    labels = state.labels()
    assert labels[(overlap_item, 1)] == 3  # the adjudicator's level where the reviewers differed by more than one
    assert labels[(overlap_item, 2)] == 4 and labels[(overlap_item, 3)] == 3  # elsewhere the reviewers' agreement stands


def test_an_adjudication_is_for_a_difference_of_more_than_one_by_a_third_educator_once() -> None:
    state = batch(5)
    (overlap_item,) = state.overlap
    assert state.decide(Adjudicate("lead", overlap_item, scores(3))) == Rejection(
        "not_adjudicable", "a third educator resolves the differences between two reviews")
    state = review(review(state, overlap_item, "rev-1", 4), overlap_item, "rev-2", 3)
    assert state.decide(Adjudicate("lead", overlap_item, scores(3))) == Rejection(
        "not_needed", "reviews within one level of each other need no adjudication")
    state = review(review(batch(5), overlap_item, "rev-1", 4), overlap_item, "rev-2", 1)
    assert state.decide(Adjudicate("rev-1", overlap_item, scores(3))) == Rejection(
        "not_adjudicable", "a third educator resolves the differences between two reviews")
    assert state.decide(Adjudicate("lead", overlap_item, scores(3, 3, 3, 3, 3, 9))) == Rejection(
        "bad_scores", "an adjudication scores the six criteria, each 1 to 4")
    state = run_all(state, Adjudicate("lead", overlap_item, scores(3)))
    assert state.decide(Adjudicate("lead-2", overlap_item, scores(3))) == Rejection("already_adjudicated", "an item is adjudicated once")
    assert state.decide(Adjudicate("lead", "item-nope", scores(3))) == Rejection(
        "unknown_item", "the item is not in the batch, or the adjudicator is not an identifier")


def test_assignments_are_idempotent_and_reviews_need_an_assignment() -> None:
    state = run_all(batch(3), Assign("rev-1", "item-0"))
    assert state.decide(Assign("rev-1", "item-0")) == ()
    assert state.decide(Submit("rev-2", "item-0", scores(3))) == Rejection("not_assigned", "a reviewer reviews only the items assigned to them")
    unknown = Rejection("unknown_item", "the item is not in the batch, or the reviewer is not an identifier")
    assert state.decide(Assign("rev-1", "item-9")) == unknown
    assert state.decide(Assign("bad reviewer", "item-0")) == unknown
    assert state.assignments == {("rev-1", "item-0")}


@pytest.mark.parametrize("bad", [scores(3, 3, 3, 3, 3, 0), scores(3, 3, 3, 3, 3, 5), ((1, 3), (2, 3)), (("a", 3),) * 6, ((1, 3.0),) * 6,
                                 tuple(zip(CRITERIA, (3, 3, 3, 3, 3, True), strict=True)), (1, 2, 3, 4, 5, 6), (),
                                 tuple((c, 3) for c in (1, 2, 3, 4, 5)), tuple((c, 3) for c in (1, 2, 3, 4, 5, 6, 7))])
def test_a_review_scores_the_six_criteria_each_one_to_four(bad) -> None:
    state = run_all(batch(3), Assign("rev-1", "item-0"))
    assert state.decide(Submit("rev-1", "item-0", bad)) == Rejection("bad_scores", "a review scores the six criteria, each 1 to 4")


def test_creating_a_batch_checks_its_items() -> None:
    assert ReviewBatch.create("bad id", [item(1)], "s") == Rejection("bad_identifier", "a batch and its seed are short identifiers")
    assert ReviewBatch.create("b", [item(1)], "bad seed") == Rejection("bad_identifier", "a batch and its seed are short identifiers")
    assert ReviewBatch.create("b", [], "s") == Rejection("bad_items", "a batch has at least one item and no item twice")
    assert ReviewBatch.create("b", [item(1), item(1)], "s") == Rejection("bad_items", "a batch has at least one item and no item twice")
    good = item(1).fields
    cases = {
        "an item has an id and JSON fields": [ReviewItem("bad id", good), ReviewItem("i", {**good, "x": {1}}), ReviewItem("i", [1])],  # type: ignore[arg-type]
        "an item has the fields a reviewer sees": [ReviewItem("i", {k: v for k, v in good.items() if k != name}) for name in ALLOWED_VIEW],
        "an item names its transcript and the inquiry it teaches": [
            ReviewItem("i", {**good, "transcript_ref": "bad ref"}), ReviewItem("i", {**good, "inquiry_ref": "I1"}),
            ReviewItem("i", {**good, "inquiry_ref": {"inquiry_id": "I1"}}), ReviewItem("i", {**good, "inquiry_ref": {**INQUIRY, "extra": 1}}),
            ReviewItem("i", {**good, "inquiry_ref": {**INQUIRY, "inquiry_id": "bad id"}}), ReviewItem("i", {**good, "inquiry_ref": {**INQUIRY, "inquiry_id": 3}}),
            ReviewItem("i", {**good, "inquiry_ref": {**INQUIRY, "version": 0}}), ReviewItem("i", {**good, "inquiry_ref": {**INQUIRY, "version": True}}),
            ReviewItem("i", {**good, "inquiry_ref": {**INQUIRY, "version": "1"}}), ReviewItem("i", {**good, "inquiry_ref": {**INQUIRY, "version": 1.0}})],
        "an item has an age band, adult or minor": [ReviewItem("i", {**good, "age_band": 5}), ReviewItem("i", {**good, "age_band": "child"}),
                                                    ReviewItem("i", {**good, "age_band": True}), ReviewItem("i", {**good, "age_band": None}),
                                                    ReviewItem("i", {**good, "age_band": ""})],
    }
    for message, items in cases.items():
        for bad in items:
            assert ReviewBatch.create("b", [bad], "s") == Rejection("bad_item", message), (message, bad)
    assert isinstance(ReviewBatch.create("b", [ReviewItem("i", {**good, "age_band": "adult"}), ReviewItem("j", {**good, "age_band": "minor"})], "s"), tuple)
    assert isinstance(ReviewBatch.create("b", [ReviewItem("i", {**good, "inquiry_ref": {"inquiry_id": "x" * 64, "version": 12}})], "s"), tuple)


def test_agreement_is_measured_over_double_coded_items_and_gates_the_use_of_labels() -> None:
    state = batch(5)
    (overlap_item,) = state.overlap
    assert state.agreement() == {c: None for c in CRITERIA} and not state.labels_usable()
    state = review(review(state, overlap_item, "rev-1", 3), overlap_item, "rev-2", 3)
    assert state.agreement() == {c: 1.0 for c in CRITERIA} and state.labels_usable()
    assert state.labels_usable(1.0) and not review(review(batch(10), "item-0", "a", 1), "item-0", "b", 4).labels_usable()


def test_alpha_below_the_threshold_makes_the_labels_unusable() -> None:
    state = batch(10)
    first, second = sorted(state.overlap)
    state = review(review(state, first, "rev-1", 1, 1, 1, 1, 1, 1), first, "rev-2", 4, 1, 1, 1, 1, 1)
    state = review(review(state, second, "rev-1", 2, 2, 2, 2, 2, 2), second, "rev-2", 3, 2, 2, 2, 2, 2)
    alpha = state.agreement()
    assert alpha[1] is not None and alpha[1] < 0.67 and alpha[2] == 1.0
    assert not state.labels_usable() and state.labels_usable(-1.0)


def test_a_log_rehydrates_to_the_batch_it_produced() -> None:
    state = batch(5)
    (overlap_item,) = state.overlap
    created = accepted(ReviewBatch.create("batch-1", [item(i) for i in range(5)], "seed-1"))
    log = list(created)
    for command in (Assign("rev-1", overlap_item), Submit("rev-1", overlap_item, scores(2)), Assign("rev-2", overlap_item),
                    Submit("rev-2", overlap_item, scores(4)), Adjudicate("lead", overlap_item, scores(3)), Close()):
        events = state.decide(command)
        if isinstance(events, Rejection):
            continue
        log += events
        state = apply_all(state, events)
    assert ReviewBatch.rehydrate(log) == state and ReviewBatch.rehydrate([]) is None
    assert state.closed and len(state.adjudications) == 1


def test_a_corrupt_batch_log_is_refused_loudly() -> None:
    with pytest.raises(ValueError, match="^a review batch log starts with its creation$"):
        ReviewBatch.rehydrate([Event("BatchClosed", {})])
    with pytest.raises(ValueError, match="^a review batch log holds assignments, reviews, adjudications and the closing$"):
        batch().evolve(Event("Other", {}))
