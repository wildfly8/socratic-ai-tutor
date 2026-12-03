"""The fold F of one word (invariants.md "The model", LRN-D1 to LRN-D3): the concrete examples the spec names.

Each rule of F has its example here, and each boundary (the cap of box 5, two sessions on two days) its pair of cases.
"""

from __future__ import annotations

from datetime import timedelta

import pytest

from socratic_ai_tutor.progress.domain.evidence import Outcome
from socratic_ai_tutor.progress.domain.word import (
    BOX_INTERVAL_DAYS,
    MAX_BOX,
    UNSEEN,
    LastRecall,
    WordSnapshot,
    WordState,
    fold,
    step,
)
from tests.property.progress.strategies import at, intro, local_day_of, recall

I, R = Outcome.INDEPENDENT, "recall"


def after(*records) -> WordSnapshot:
    word = UNSEEN
    for record in records:
        word = step(word, record)
    return word


def test_the_unseen_word_has_no_state_box_or_schedule() -> None:
    assert UNSEEN == WordSnapshot()
    assert (UNSEEN.state, UNSEEN.box, UNSEEN.last_at, UNSEEN.next_at, UNSEEN.last_key) == (WordState.UNSEEN, None, None, None, None)
    assert UNSEEN.indep_sessions == frozenset() and UNSEEN.indep_days == frozenset()
    assert UNSEEN.last_recall is None and UNSEEN.last_version is None


def test_the_intervals_are_zero_one_two_four_and_seven_days_for_boxes_one_to_five() -> None:
    assert BOX_INTERVAL_DAYS == (0, 1, 2, 4, 7) and MAX_BOX == 5


# --- introduction -----------------------------------------------------------------------------------------------------


@pytest.mark.parametrize("outcome", [Outcome.ANSWERED, Outcome.REVEALED])
def test_an_introduction_makes_an_unseen_word_introduced_in_box_one_due_at_once(outcome: Outcome) -> None:
    word = step(UNSEEN, intro("evt-1", hours=2, outcome=outcome, version=3))
    assert (word.state, word.box) == (WordState.INTRODUCED, 1)
    assert word.last_at == word.next_at == at(2)  # box 1 has a zero-day interval
    assert word.last_key == (at(2), "evt-1") and word.last_version == 3
    assert word.indep_sessions == frozenset() and word.indep_days == frozenset() and word.last_recall is None


def test_a_second_introduction_changes_neither_state_nor_box_but_the_schedule() -> None:
    word = after(intro("evt-1", 0), recall("evt-2", I, 1))  # Practicing, box 2
    again = step(word, intro("evt-3", 30, version=2))
    assert (again.state, again.box) == (WordState.PRACTICING, 2)
    assert again.last_at == at(30) and again.next_at == at(30) + timedelta(days=1)
    assert again.last_key == (at(30), "evt-3") and again.last_version == 2


# --- scenario 1: evidence becomes state ------------------------------------------------------------------------------


def test_brave_discovered_and_recalled_without_a_hint_is_practicing_in_box_two_and_due_in_a_day() -> None:
    word = after(intro("evt-1", 0), recall("evt-2", I, 1))
    assert (word.state, word.box) == (WordState.PRACTICING, 2)
    assert word.last_at == at(1) and word.next_at == at(1) + timedelta(days=1)
    assert word.last_recall is LastRecall.INDEPENDENT
    assert word.indep_sessions == frozenset({"sess-1"}) and word.indep_days == frozenset({local_day_of(at(1))})


# --- scenario 2 and LRN-I2: mastery takes two sessions on two days --------------------------------------------------------


def test_two_independent_recalls_in_two_sessions_on_one_day_do_not_master_the_word() -> None:
    word = after(intro("evt-1", 0), recall("evt-2", I, 1, session="sess-1"), recall("evt-3", I, 2, session="sess-2"))
    assert word.state is WordState.PRACTICING
    assert len(word.indep_sessions) == 2 and len(word.indep_days) == 1


def test_two_independent_recalls_in_one_session_on_two_days_do_not_master_the_word() -> None:
    # a lesson that runs past midnight: one session, two local days
    word = after(intro("evt-1", 0), recall("evt-2", I, 14, session="sess-1"), recall("evt-3", I, 15, session="sess-1"))
    assert len(word.indep_days) == 2 and len(word.indep_sessions) == 1
    assert word.state is WordState.PRACTICING


def test_independent_recalls_in_two_sessions_on_two_days_master_the_word() -> None:
    word = after(intro("evt-1", 0), recall("evt-2", I, 1, session="sess-1"), recall("evt-3", I, 25, session="sess-2"))
    assert word.state is WordState.MASTERED and word.box == 3
    assert len(word.indep_sessions) == 2 and len(word.indep_days) == 2


def test_a_doubtful_recall_does_not_count_toward_mastery() -> None:
    word = after(intro("evt-1", 0), recall("evt-2", I, 1, session="sess-1"),
                 recall("evt-3", Outcome.UNVERIFIED, 25, session="sess-2"))
    assert word.state is WordState.PRACTICING
    assert word.indep_sessions == frozenset({"sess-1"}) and word.indep_days == frozenset({local_day_of(at(1))})
    assert word.last_recall is LastRecall.INDEPENDENT


def test_an_unverified_recall_on_a_mastered_word_neither_demotes_nor_changes_the_box() -> None:
    mastered = after(intro("evt-1", 0), recall("evt-2", I, 1, session="sess-1"), recall("evt-3", I, 25, session="sess-2"))
    word = step(mastered, recall("evt-4", Outcome.UNVERIFIED, 49, session="sess-3"))
    assert (word.state, word.box, word.last_recall) == (WordState.MASTERED, 3, LastRecall.INDEPENDENT)
    assert word.indep_sessions == mastered.indep_sessions and word.indep_days == mastered.indep_days
    assert word.last_at == at(49) and word.next_at == at(49) + timedelta(days=2)  # the schedule step still runs
    assert word.last_key == (at(49), "evt-4")


def test_a_supported_recall_demotes_a_mastered_word_and_keeps_its_box() -> None:
    mastered = after(intro("evt-1", 0), recall("evt-2", I, 1, session="sess-1"), recall("evt-3", I, 25, session="sess-2"))
    word = step(mastered, recall("evt-4", Outcome.SUPPORTED, 49, session="sess-3"))
    assert (word.state, word.box, word.last_recall) == (WordState.PRACTICING, 3, LastRecall.SUPPORTED)
    assert word.indep_sessions == mastered.indep_sessions  # a supported recall is not independent evidence


def test_a_failed_recall_demotes_a_mastered_word_and_resets_the_box() -> None:
    mastered = after(intro("evt-1", 0), recall("evt-2", I, 1, session="sess-1"), recall("evt-3", I, 25, session="sess-2"))
    word = step(mastered, recall("evt-4", Outcome.FAILED, 49))
    assert (word.state, word.box, word.last_recall) == (WordState.PRACTICING, 1, LastRecall.FAILED)
    assert word.next_at == at(49)  # box 1: due again at once


def test_a_mastered_word_that_is_recalled_independently_again_is_mastered_again() -> None:
    word = after(intro("evt-1", 0), recall("evt-2", I, 1, session="sess-1"), recall("evt-3", I, 25, session="sess-2"),
                 recall("evt-4", Outcome.FAILED, 49), recall("evt-5", I, 73, session="sess-3"))
    assert word.state is WordState.MASTERED and word.box == 2


def test_supported_and_failed_recalls_of_a_word_never_recalled_alone_leave_it_introduced() -> None:
    for outcome in (Outcome.SUPPORTED, Outcome.FAILED, Outcome.UNVERIFIED):
        word = after(intro("evt-1", 0), recall("evt-2", outcome, 1))
        assert word.state is WordState.INTRODUCED, outcome


def test_a_supported_recall_of_a_word_recalled_alone_before_leaves_it_practicing() -> None:
    word = after(intro("evt-1", 0), recall("evt-2", I, 1), recall("evt-3", Outcome.SUPPORTED, 2))
    assert word.state is WordState.PRACTICING and word.box == 2


# --- LRN-I3: boxes and the schedule ----------------------------------------------------------------------------------------


def test_six_independent_recalls_stay_in_box_five_and_the_interval_is_seven_days() -> None:
    word = after(intro("evt-0", 0), *[recall(f"evt-{n}", I, n) for n in range(1, 7)])
    assert word.box == 5 and word.next_at == word.last_at + timedelta(days=7)


@pytest.mark.parametrize("recalls,box,days", [(0, 1, 0), (1, 2, 1), (2, 3, 2), (3, 4, 4), (4, 5, 7)])
def test_the_interval_of_each_box(recalls: int, box: int, days: int) -> None:
    word = after(intro("evt-0", 0), *[recall(f"evt-{n}", I, n) for n in range(1, recalls + 1)])
    assert word.box == box
    assert word.next_at - word.last_at == timedelta(days=days)


def test_the_next_review_time_comes_from_the_new_box_not_the_old_one() -> None:
    word = after(intro("evt-0", 0), recall("evt-1", I, 1))  # box 1 -> 2
    assert word.next_at == at(1) + timedelta(days=1)
    failed = step(after(*[intro("evt-0", 0)] + [recall(f"evt-{n}", I, n) for n in range(1, 5)]), recall("evt-9", Outcome.FAILED, 9))
    assert failed.box == 1 and failed.next_at == at(9)  # from box 5 back to box 1: not seven days


def test_a_failed_recall_resets_to_box_one_whatever_the_box_was() -> None:
    word = after(intro("evt-0", 0), *[recall(f"evt-{n}", I, n) for n in range(1, 5)])
    assert word.box == 5
    assert step(word, recall("evt-9", Outcome.FAILED, 9)).box == 1


@pytest.mark.parametrize("outcome", [Outcome.SUPPORTED, Outcome.UNVERIFIED])
def test_supported_and_unverified_recalls_keep_the_box(outcome: Outcome) -> None:
    word = after(intro("evt-0", 0), recall("evt-1", I, 1), recall("evt-2", I, 2))
    assert word.box == 3
    assert step(word, recall("evt-3", outcome, 3)).box == 3


# --- a recall of an unseen word is first an introduction ------------------------------------------------------------------------


@pytest.mark.parametrize("outcome,state,box,last_recall", [
    (Outcome.INDEPENDENT, WordState.PRACTICING, 2, LastRecall.INDEPENDENT),
    (Outcome.UNVERIFIED, WordState.INTRODUCED, 1, None),
    (Outcome.SUPPORTED, WordState.INTRODUCED, 1, LastRecall.SUPPORTED),
    (Outcome.FAILED, WordState.INTRODUCED, 1, LastRecall.FAILED),
])
def test_a_recall_of_an_unseen_word_is_first_an_introduction(outcome, state, box, last_recall) -> None:
    word = step(UNSEEN, recall("evt-1", outcome, 4))
    assert (word.state, word.box, word.last_recall) == (state, box, last_recall)
    assert word.last_at == at(4) and word.next_at == at(4) + timedelta(days=BOX_INTERVAL_DAYS[box - 1])


# --- the fold --------------------------------------------------------------------------------------------------------------


def test_the_fold_of_nothing_is_the_unseen_word() -> None:
    assert fold([]) == UNSEEN


def test_the_fold_puts_the_records_in_canonical_order_whatever_the_order_given() -> None:
    records = [intro("evt-1", 0), recall("evt-2", I, 1, session="sess-1"), recall("evt-3", I, 25, session="sess-2")]
    expected = after(*records)
    for order in ([2, 1, 0], [1, 0, 2], [2, 0, 1], [0, 2, 1]):
        assert fold([records[i] for i in order]) == expected


def test_records_with_the_same_time_are_ordered_by_their_event_id_not_by_arrival() -> None:
    independent = recall("evt-a", I, 5)
    failed = recall("evt-b", Outcome.FAILED, 5)
    first = fold([independent, failed])
    second = fold([failed, independent])
    assert first == second
    assert first.box == 1 and first.last_recall is LastRecall.FAILED  # evt-a, then evt-b
    assert first.last_key == (at(5), "evt-b")


def test_the_fold_takes_any_iterable_and_leaves_it_alone() -> None:
    records = [recall("evt-2", I, 1), intro("evt-1", 0)]
    assert fold(iter(records)) == fold(tuple(records)) and [r.event_id for r in records] == ["evt-2", "evt-1"]


def test_the_last_version_is_the_version_of_the_last_record_in_canonical_order() -> None:
    word = fold([intro("evt-2", 5, version=2), intro("evt-1", 0, version=7)])
    assert word.last_version == 2
