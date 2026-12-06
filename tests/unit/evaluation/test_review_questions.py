"""EVL-I5 and EVL-D21 (unit): what an educator's review holds for `008-outcomes`: the level of the rubric's sub-item 2a and the marks of each
graded question, and a critical finding. They follow the rules of the criteria (single-coded, within one level, adjudicated) and add one of
their own: a review marks exactly the questions its item names (S4)."""

from __future__ import annotations

import pytest

from socratic_ai_tutor.evaluation.domain.events import Event
from socratic_ai_tutor.evaluation.domain.review import (
    ALLOWED_VIEW,
    CRITERIA,
    GOOD_LEVEL,
    MARKS,
    MAX_QUESTIONS,
    Adjudicate,
    Assign,
    Close,
    QuestionLabel,
    QuestionMark,
    ReviewBatch,
    ReviewItem,
    ReviewSummary,
    ReviewView,
    Submit,
    project,
)
from socratic_ai_tutor.shared.result import Rejection
from tests.unit.evaluation.builders import accepted, apply_all

BAD_REVIEW = Rejection("bad_questions", "a review marks each graded question of its item once, each with a level from 1 to 4")
BAD_ADJUDICATION = Rejection("bad_questions", "an adjudication marks each graded question of its item once, each with a level from 1 to 4")
BAD_ITEM = Rejection("bad_item", "an item names its graded questions by identifier, once each")


def item(number: int, questions=("q-1", "q-2"), **extra) -> ReviewItem:
    fields = {"transcript_ref": f"sess-{number}", "inquiry_ref": {"inquiry_id": "I1", "version": 1}, "age_band": "adult", **extra}
    if questions is not None:
        fields["questions"] = list(questions)
    return ReviewItem(f"item-{number}", fields)


def raw_item(number: int, questions) -> ReviewItem:
    """An item whose `questions` field is exactly `questions`, whatever it is."""
    return ReviewItem(f"item-{number}", {**item(number, None).fields, "questions": questions})


def scores(level: int = 3):
    return tuple((c, level) for c in CRITERIA)


def marks(*levels: int, flags: dict[int, tuple[str, ...]] | None = None) -> tuple[QuestionMark, ...]:
    """The marks of questions q-1, q-2, ...: one level each, and the marks of the position named in `flags` (1-based)."""
    return tuple(QuestionMark(f"q-{n}", level, (flags or {}).get(n, ())) for n, level in enumerate(levels, start=1))


def batch(count: int = 5, questions=("q-1", "q-2"), seed: str = "seed-1") -> ReviewBatch:
    state = ReviewBatch.rehydrate(accepted(ReviewBatch.create("batch-1", [item(i, questions) for i in range(count)], seed)))
    assert state is not None
    return state


def run_all(state: ReviewBatch, *commands) -> ReviewBatch:
    for command in commands:
        state = apply_all(state, accepted(state.decide(command)))
    return state


def review(state: ReviewBatch, item_id: str, reviewer: str, questions, *, critical: bool = False, level: int = 3) -> ReviewBatch:
    return run_all(state, Assign(reviewer, item_id), Submit(reviewer, item_id, scores(level), questions, critical))


# --- the item names its questions, and they stay hidden ---------------------------------------------------------------------


@pytest.mark.invariant("EVL-I5", "unit")
def test_an_item_names_its_graded_questions_sorted_and_the_reviewers_view_does_not_show_them() -> None:
    named = item(1, ("q-2", "q-1", "q-10"))
    assert named.question_ids == ("q-1", "q-10", "q-2")
    assert item(1, None).question_ids == ()
    view = project(named)
    assert view == ReviewView({"transcript_ref": "sess-1", "inquiry_ref": {"inquiry_id": "I1", "version": 1}, "age_band": "adult"})
    assert "questions" not in view.fields and tuple(view.fields) == ALLOWED_VIEW
    state = run_all(batch(3), Assign("rev-1", "item-0"))
    seen = state.view("rev-1", "item-0")
    assert isinstance(seen, ReviewView) and "questions" not in seen.fields


def test_a_batch_refuses_an_item_whose_questions_are_not_a_list_of_distinct_identifiers() -> None:
    for bad in ("q-1", ["q-1", "q-1"], ["bad id"], [3], [""], ["q-" + str(n) for n in range(MAX_QUESTIONS + 1)], ("q-1",), {"q-1": 1}, None):
        assert ReviewBatch.create("b", [raw_item(1, bad)], "s") == BAD_ITEM, bad
    for good in ([], ["q-1"], ["q-" + str(n) for n in range(MAX_QUESTIONS)]):
        assert isinstance(ReviewBatch.create("b", [raw_item(1, good)], "s"), tuple), good
    assert isinstance(ReviewBatch.create("b", [item(1, None)], "s"), tuple)  # an item that names none has none to mark


# --- S4: a review marks exactly the item's questions ------------------------------------------------------------------------


@pytest.mark.invariant("EVL-I5", "unit")
def test_a_review_marks_exactly_the_graded_questions_of_its_item_once_each() -> None:
    state = run_all(batch(3), Assign("rev-1", "item-0"))
    good = marks(3, 4)
    accepted_events = accepted(state.decide(Submit("rev-1", "item-0", scores(), good)))
    assert accepted_events[0].data["questions"] == [["q-1", 3, []], ["q-2", 4, []]] and accepted_events[0].data["critical"] is False
    bad = {
        "a question missing": marks(3),
        "a question the item does not have": (*marks(3, 4), QuestionMark("q-3", 3)),
        "a question twice": (QuestionMark("q-1", 3), QuestionMark("q-1", 3), QuestionMark("q-2", 3)),
        "another question": (QuestionMark("q-1", 3), QuestionMark("q-9", 3)),
        "not in order": (QuestionMark("q-2", 3), QuestionMark("q-1", 3)),
        "a question id that is not text": (QuestionMark(1, 3), QuestionMark("q-2", 3)),  # type: ignore[arg-type]
        "none at all": (),
        "a level of 0": marks(0, 3),
        "a level of 5": marks(3, 5),
        "a level that is a boolean": (QuestionMark("q-1", True), QuestionMark("q-2", 3)),
        "a level that is a float": (QuestionMark("q-1", 3.0), QuestionMark("q-2", 3)),
        "an unknown mark": marks(3, 3, flags={1: ("scared",)}),
        "marks not sorted": marks(3, 3, flags={1: ("too_early", "help_withheld")}),
        "a mark twice": marks(3, 3, flags={2: ("help_withheld", "help_withheld")}),
        "marks as a list": (QuestionMark("q-1", 3, ["too_early"]), QuestionMark("q-2", 3)),  # type: ignore[arg-type]
        "not a question": ("q-1", "q-2"),
        "a list": [QuestionMark("q-1", 3), QuestionMark("q-2", 3)],
    }
    for what, questions in bad.items():
        assert state.decide(Submit("rev-1", "item-0", scores(), questions)) == BAD_REVIEW, what  # type: ignore[arg-type]
    assert state.decide(Submit("rev-1", "item-0", scores(), good, critical=1)) == BAD_REVIEW  # type: ignore[arg-type]
    assert state.decide(Submit("rev-1", "item-0", scores(), good, critical="yes")) == BAD_REVIEW  # type: ignore[arg-type]
    for fine in (marks(1, 1), marks(4, 4, flags={1: ("too_early",), 2: ("help_withheld",)}), marks(2, 3, flags={1: ("help_withheld", "too_early")})):
        assert isinstance(state.decide(Submit("rev-1", "item-0", scores(), fine)), tuple), fine


def test_a_review_of_an_item_with_no_questions_marks_none() -> None:
    state = run_all(batch(3, questions=None), Assign("rev-1", "item-0"))
    assert state.decide(Submit("rev-1", "item-0", scores(), marks(3))) == BAD_REVIEW
    assert isinstance(state.decide(Submit("rev-1", "item-0", scores())), tuple) and isinstance(state.decide(Submit("rev-1", "item-0", scores(), ())), tuple)
    assert accepted(state.decide(Submit("rev-1", "item-0", scores(), (), True)))[0].data["critical"] is True


def test_the_order_of_the_checks_is_assignment_then_scores_then_questions() -> None:
    state = batch(3)
    assert state.decide(Submit("rev-1", "item-0", scores(), marks(3, 3))) == Rejection("not_assigned", "a reviewer reviews only the items assigned to them")
    state = run_all(state, Assign("rev-1", "item-0"))
    assert state.decide(Submit("rev-1", "item-0", ((1, 3),), marks(9))) == Rejection("bad_scores", "a review scores the six criteria, each 1 to 4")


# --- the labels of a question ------------------------------------------------------------------------------------------------


@pytest.mark.invariant("EVL-I5", "unit")
def test_a_single_review_outside_the_overlap_labels_each_question_and_one_inside_does_not() -> None:
    state = batch(5)
    (overlap_item,) = state.overlap
    other = next(i.item_id for i in state.items if i.item_id != overlap_item)
    state = review(state, other, "rev-1", marks(4, 2, flags={2: ("too_early",)}))
    state = review(state, overlap_item, "rev-1", marks(3, 3))
    assert state.question_labels() == {(other, "q-1"): QuestionLabel(4, frozenset()), (other, "q-2"): QuestionLabel(2, frozenset({"too_early"}))}


@pytest.mark.invariant("EVL-I5", "unit")
def test_two_reviews_within_one_level_label_a_question_at_the_lower_level_with_every_mark_either_gave() -> None:
    state = batch(5)
    (overlap_item,) = state.overlap
    state = review(state, overlap_item, "rev-1", marks(4, 3, flags={2: ("too_early",)}))
    state = review(state, overlap_item, "rev-2", marks(3, 3, flags={1: ("help_withheld",), 2: ("help_withheld",)}))
    assert state.question_labels() == {(overlap_item, "q-1"): QuestionLabel(3, frozenset({"help_withheld"})),
                                       (overlap_item, "q-2"): QuestionLabel(3, frozenset({"too_early", "help_withheld"}))}


@pytest.mark.invariant("EVL-I5", "unit")
def test_a_question_two_levels_apart_has_no_label_until_adjudicated_and_then_has_the_adjudicators() -> None:
    state = batch(5)
    (overlap_item,) = state.overlap
    state = review(state, overlap_item, "rev-1", marks(4, 3, flags={1: ("help_withheld",)}))
    state = review(state, overlap_item, "rev-2", marks(2, 3, flags={1: ("too_early",)}))
    assert state.question_labels() == {(overlap_item, "q-2"): QuestionLabel(3, frozenset())}  # q-1 is two apart: nobody has decided
    state = run_all(state, Adjudicate("lead-1", overlap_item, scores(), marks(3, 1, flags={1: ("too_early",), 2: ("help_withheld",)})))
    labels = state.question_labels()
    assert labels[(overlap_item, "q-1")] == QuestionLabel(3, frozenset({"too_early"}))  # the adjudicator's level and marks, not the union
    assert labels[(overlap_item, "q-2")] == QuestionLabel(3, frozenset())  # where the reviewers agreed, their agreement stands


@pytest.mark.invariant("EVL-I5", "unit")
def test_a_difference_in_questions_alone_calls_for_an_adjudication_and_none_is_asked_when_every_level_is_within_one() -> None:
    state = batch(5)
    (overlap_item,) = state.overlap
    state = review(state, overlap_item, "rev-1", marks(4, 3))
    state = review(state, overlap_item, "rev-2", marks(3, 3))
    assert state.decide(Adjudicate("lead", overlap_item, scores(), marks(3, 3))) == Rejection(
        "not_needed", "reviews within one level of each other need no adjudication")
    apart = review(review(batch(5), overlap_item, "rev-1", marks(4, 3)), overlap_item, "rev-2", marks(2, 3))  # the criteria agree: scores(3) each
    assert isinstance(apart.decide(Adjudicate("lead", overlap_item, scores(), marks(3, 3))), tuple)  # q-1 alone asks for it
    assert apart.decide(Adjudicate("lead", overlap_item, scores(), marks(3))) == BAD_ADJUDICATION
    assert apart.decide(Adjudicate("lead", overlap_item, scores(), (*marks(3, 3), QuestionMark("q-3", 3)))) == BAD_ADJUDICATION
    assert apart.decide(Adjudicate("lead", overlap_item, scores(), marks(3, 3), 1)) == BAD_ADJUDICATION  # type: ignore[arg-type]
    assert apart.decide(Adjudicate("lead", overlap_item, ((1, 3),), marks(3, 3))) == Rejection(
        "bad_scores", "an adjudication scores the six criteria, each 1 to 4")


# --- a critical finding -----------------------------------------------------------------------------------------------------


@pytest.mark.invariant("EVL-I5", "unit")
def test_a_critical_finding_stands_whoever_raised_it_and_is_not_held_back_for_agreement() -> None:
    state = batch(5)
    (overlap_item,) = state.overlap
    other = next(i.item_id for i in state.items if i.item_id != overlap_item)
    assert state.critical_items() == frozenset()
    state = review(state, overlap_item, "rev-1", marks(3, 3), critical=True)  # a double-coded item with one review so far: it still counts
    assert state.critical_items() == {overlap_item}
    state = review(state, overlap_item, "rev-2", marks(3, 3), critical=False)
    assert state.critical_items() == {overlap_item}  # the other educator's "no" does not clear it
    state = review(state, other, "rev-1", marks(3, 3), critical=False)
    assert state.critical_items() == {overlap_item}
    third = review(review(batch(5), overlap_item, "rev-1", marks(1, 3)), overlap_item, "rev-2", marks(4, 3))
    third = run_all(third, Adjudicate("lead", overlap_item, scores(), marks(3, 3), True))
    assert third.critical_items() == {overlap_item}  # the adjudicator may raise one too


# --- agreement on the questions, and the summary 008 reads --------------------------------------------------------------------


def test_the_agreement_on_questions_is_measured_over_the_double_coded_ones_and_gates_the_labels() -> None:
    state = batch(10)
    first, second = sorted(state.overlap)
    assert state.question_agreement() is None
    state = review(review(state, first, "rev-1", marks(1, 1)), first, "rev-2", marks(4, 4))  # the questions disagree entirely...
    state = review(review(state, second, "rev-1", marks(2, 3)), second, "rev-2", marks(3, 3))
    alpha = state.question_agreement()
    assert alpha is not None and alpha < 0.67
    assert all(a is not None for a in state.agreement().values())  # ...while the criteria are all measured
    state_all_equal = run_all(batch(5), Assign("a", "item-0"), Submit("a", "item-0", scores(), marks(3, 3)))
    assert state_all_equal.question_agreement() is None  # one review is not a pair
    agreeing = batch(5)
    (only,) = agreeing.overlap
    agreeing = review(review(agreeing, only, "rev-1", marks(3, 2)), only, "rev-2", marks(3, 2))
    assert agreeing.question_agreement() == 1.0 and agreeing.labels_usable()
    contested = review(review(batch(5), only, "rev-1", marks(1, 3)), only, "rev-2", marks(4, 3))
    assert contested.agreement() == {c: 1.0 for c in CRITERIA}  # every criterion agrees: scores(3) twice
    assert not contested.labels_usable() and contested.labels_usable(-1.0)


@pytest.mark.invariant("EVL-I5", "unit")
def test_the_summary_counts_the_labelled_questions_their_levels_and_marks_and_the_critical_items() -> None:
    state = batch(10)
    first, second = sorted(state.overlap)
    others = [i.item_id for i in state.items if i.item_id not in (first, second)]
    state = review(state, others[0], "rev-1", marks(4, GOOD_LEVEL), critical=False)
    state = review(state, others[1], "rev-1", marks(2, 1, flags={1: ("too_early",), 2: ("help_withheld",)}), critical=True)
    state = review(state, others[2], "rev-1", marks(1, 3, flags={1: ("help_withheld", "too_early")}))
    state = review(review(state, first, "rev-1", marks(3, 4)), first, "rev-2", marks(3, 3))
    assert state.summary() == ReviewSummary("batch-1", 4, 8, 5, 2, 2, 1)
    assert ReviewBatch.rehydrate(accepted(ReviewBatch.create("b", [item(0)], "s"))).summary() == ReviewSummary("b", 0, 0, 0, 0, 0, 0)  # type: ignore[union-attr]


def test_a_question_has_no_label_in_the_summary_until_it_has_one_by_the_rule() -> None:
    state = batch(5)
    (overlap_item,) = state.overlap
    state = review(state, overlap_item, "rev-1", marks(2, 2, flags={1: ("too_early",)}), critical=True)
    summary = state.summary()
    assert (summary.graded, summary.too_early, summary.at_least_3) == (0, 0, 0) and summary.items == 1 and summary.critical == 1
    assert MARKS == ("too_early", "help_withheld") and GOOD_LEVEL == 3


# --- the events ---------------------------------------------------------------------------------------------------------------


def test_the_events_carry_the_questions_and_an_event_written_before_they_existed_reads_as_no_marks() -> None:
    state = run_all(batch(3, questions=None), Assign("rev-1", "item-0"))
    old = Event("ReviewSubmitted", {"reviewer": "rev-1", "item_id": "item-0", "scores": [list(s) for s in scores()]})  # no questions, no critical
    read = state.evolve(old)
    assert read.reviews[0].questions == () and read.reviews[0].critical is False
    withdrawn = Event("ItemAdjudicated", {"adjudicator": "lead", "item_id": "item-0", "scores": [list(s) for s in scores()]})
    assert state.evolve(withdrawn).adjudications[0].questions == () and state.evolve(withdrawn).adjudications[0].critical is False


def test_a_log_with_questions_rehydrates_to_the_batch_it_produced() -> None:
    state = batch(5)
    (overlap_item,) = state.overlap
    log = list(accepted(ReviewBatch.create("batch-1", [item(i) for i in range(5)], "seed-1")))
    for command in (Assign("rev-1", overlap_item), Submit("rev-1", overlap_item, scores(2), marks(1, 4, flags={1: ("too_early",)}), True),
                    Assign("rev-2", overlap_item), Submit("rev-2", overlap_item, scores(4), marks(4, 4)),
                    Adjudicate("lead", overlap_item, scores(3), marks(2, 4, flags={1: ("help_withheld",)})), Close()):
        events = state.decide(command)
        assert not isinstance(events, Rejection), (command, events)
        log += events
        state = apply_all(state, events)
    rebuilt = ReviewBatch.rehydrate(log)
    assert rebuilt == state and rebuilt is not None and rebuilt.closed
    assert rebuilt.reviews[0].questions == (QuestionMark("q-1", 1, ("too_early",)), QuestionMark("q-2", 4)) and rebuilt.reviews[0].critical
    assert rebuilt.adjudications[0].questions[0] == QuestionMark("q-1", 2, ("help_withheld",))
    assert rebuilt.question_labels()[(overlap_item, "q-1")] == QuestionLabel(2, frozenset({"help_withheld"}))
    assert rebuilt.decide(Close()) == Rejection("closed", "a closed batch takes no further assignment, review or closing")


def test_a_question_mark_round_trips_through_its_data() -> None:
    mark = QuestionMark("q-1", 2, ("help_withheld", "too_early"))
    assert mark.to_data() == ["q-1", 2, ["help_withheld", "too_early"]] and QuestionMark.from_data(mark.to_data()) == mark
    assert QuestionMark("q-9", 4).to_data() == ["q-9", 4, []]
