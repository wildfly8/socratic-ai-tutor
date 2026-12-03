"""`LearnerProgress`: the aggregate of invariants.md (ApplyEvidence, ApplyLesson, Purge, due reviews, rehydration)."""

from __future__ import annotations

from dataclasses import replace
from datetime import timedelta

import pytest

from socratic_ai_tutor.progress.domain.evidence import Outcome
from socratic_ai_tutor.progress.domain.progress import (
    AppliedEvidence,
    AppliedLesson,
    ApplyResult,
    DueWord,
    LearnerProgress,
)
from socratic_ai_tutor.progress.domain.word import UNSEEN, WordState, fold
from tests.property.progress.strategies import LEARNER, at, intro, lesson, progress_of, recall

I = Outcome.INDEPENDENT


def test_a_new_learner_has_nothing() -> None:
    state = LearnerProgress(LEARNER)
    assert (state.learner_id, state.version, state.reports) == (LEARNER, 0, ())
    assert dict(state.evidence) == {} and dict(state.lessons) == {} and dict(state.words) == {}
    assert state.word("item-brave") == UNSEEN and state.due(at(0), 2) == ()


@pytest.mark.parametrize("bad", ["", "has space", None, 5])
def test_a_learner_id_is_a_short_identifier(bad: object) -> None:
    with pytest.raises(ValueError, match="^a learner id is a short identifier$"):
        LearnerProgress(bad)  # type: ignore[arg-type]


def test_the_collections_of_a_state_cannot_be_changed_in_place() -> None:
    state = progress_of(intro("evt-1"), lesson("life-1"))
    for collection in (state.evidence, state.lessons, state.words):
        with pytest.raises(TypeError):
            collection["x"] = None  # type: ignore[index]


def test_applying_new_evidence_records_it_with_its_version_and_folds_the_word() -> None:
    first, second = intro("evt-1", 0), recall("evt-2", I, 1)
    state, result = LearnerProgress(LEARNER).apply_evidence(first)
    assert result is ApplyResult.APPLIED and state.version == 1
    state, result = state.apply_evidence(second)
    assert result is ApplyResult.APPLIED and state.version == 2
    assert dict(state.evidence) == {"evt-1": AppliedEvidence(first, 1), "evt-2": AppliedEvidence(second, 2)}
    assert state.word("item-brave") == fold([first, second]) and state.words["item-brave"].state is WordState.PRACTICING


def test_the_original_state_is_untouched_by_an_application() -> None:
    before = LearnerProgress(LEARNER)
    after, _ = before.apply_evidence(intro("evt-1"))
    assert before.version == 0 and dict(before.evidence) == {} and after is not before


def test_a_duplicate_changes_nothing_and_is_reported() -> None:
    state = progress_of(intro("evt-1", 0), recall("evt-2", I, 1))
    again, result = state.apply_evidence(recall("evt-2", I, 1))
    assert result is ApplyResult.DUPLICATE and again is state


def test_the_same_event_id_with_other_content_changes_nothing_and_is_a_conflict() -> None:
    state = progress_of(intro("evt-1", 0), recall("evt-2", I, 1))
    again, result = state.apply_evidence(recall("evt-2", Outcome.FAILED, 1))
    assert result is ApplyResult.CONFLICT and again is state
    assert state.evidence["evt-2"].evidence.outcome is I


def test_a_conflict_is_any_difference_of_the_record() -> None:
    state = progress_of(recall("evt-2", I, 1))
    for other in (recall("evt-2", I, 2), recall("evt-2", I, 1, session="sess-9"), recall("evt-2", I, 1, item="item-calm"),
                  recall("evt-2", I, 1, version=2)):
        assert state.apply_evidence(other)[1] is ApplyResult.CONFLICT


# --- LRN-I1: order independence ------------------------------------------------------------------------------------------


def test_a_late_record_that_precedes_an_earlier_recall_is_folded_before_it() -> None:
    late_intro = intro("evt-1", 0)
    state = progress_of(recall("evt-2", I, 5), late_intro)  # the introduction arrives after the recall
    assert state.word("item-brave") == fold([late_intro, recall("evt-2", I, 5)])
    assert state.word("item-brave").last_key == (at(5), "evt-2") and state.word("item-brave").last_at == at(5)


def test_two_records_with_the_same_time_give_the_same_state_in_either_arrival_order() -> None:
    independent, failed = recall("evt-a", I, 5), recall("evt-b", Outcome.FAILED, 5)
    forward, backward = progress_of(independent, failed), progress_of(failed, independent)
    assert forward.words == backward.words
    assert forward.word("item-brave").box == 1 and forward.word("item-brave").last_key == (at(5), "evt-b")


def test_the_last_key_after_a_late_record_stays_the_maximum_key() -> None:
    state = progress_of(recall("evt-2", I, 5), intro("evt-1", 0))
    assert state.word("item-brave").last_key == (at(5), "evt-2")
    state, _ = state.apply_evidence(recall("evt-3", I, 3))  # between the two: again a late record
    assert state.word("item-brave").last_key == (at(5), "evt-2")
    state, _ = state.apply_evidence(recall("evt-4", Outcome.SUPPORTED, 9))  # later than everything: the incremental path
    assert state.word("item-brave").last_key == (at(9), "evt-4")
    assert state.word("item-brave") == fold([record.evidence for record in state.evidence.values()])


def test_a_record_equal_in_time_to_the_last_one_but_later_by_id_takes_the_incremental_path() -> None:
    state = progress_of(recall("evt-a", I, 5))
    state, _ = state.apply_evidence(recall("evt-b", Outcome.FAILED, 5))
    assert state.word("item-brave").last_key == (at(5), "evt-b") and state.word("item-brave").box == 1


def test_words_of_different_items_do_not_touch_each_other() -> None:
    state = progress_of(intro("evt-1", 0), intro("evt-2", 1, item="item-calm"), recall("evt-3", I, 2, item="item-calm"))
    assert state.word("item-brave").box == 1 and state.word("item-calm").box == 2
    assert sorted(state.words) == ["item-brave", "item-calm"]


def test_progress_is_kept_per_item_across_its_versions() -> None:
    state = progress_of(intro("evt-1", 0, version=1), recall("evt-2", I, 1, version=2))
    assert state.word("item-brave").box == 2 and state.word("item-brave").last_version == 2


# --- lesson facts ----------------------------------------------------------------------------------------------------------


def test_applying_a_lesson_fact_is_set_semantics_like_evidence() -> None:
    fact = lesson("life-1", seconds=540)
    state, result = LearnerProgress(LEARNER).apply_lesson(fact)
    assert result is ApplyResult.APPLIED and state.version == 1 and dict(state.lessons) == {"life-1": AppliedLesson(fact, 1)}
    again, result = state.apply_lesson(fact)
    assert result is ApplyResult.DUPLICATE and again is state
    conflicting, result = state.apply_lesson(lesson("life-1", seconds=541))
    assert result is ApplyResult.CONFLICT and conflicting is state


def test_evidence_and_lesson_facts_share_one_gapless_version() -> None:
    state = progress_of(intro("evt-1"), lesson("life-1"), recall("evt-2", I, 1), lesson("life-2", hours=2))
    assert state.version == 4
    versions = sorted([a.seq for a in state.evidence.values()] + [a.seq for a in state.lessons.values()])
    assert versions == [1, 2, 3, 4]


def test_a_lesson_fact_does_not_touch_any_word() -> None:
    state = progress_of(intro("evt-1"))
    after, _ = state.apply_lesson(lesson("life-1"))
    assert after.words == state.words


# --- as_of, rehydration, purge --------------------------------------------------------------------------------------------


def test_as_of_keeps_what_was_applied_up_to_that_version_and_recomputes_the_words() -> None:
    state = progress_of(recall("evt-2", I, 5), lesson("life-1"), intro("evt-1", 0), recall("evt-3", I, 9))
    earlier = state.as_of(2)
    assert earlier.version == 2 and sorted(earlier.evidence) == ["evt-2"] and sorted(earlier.lessons) == ["life-1"]
    assert earlier.word("item-brave") == fold([recall("evt-2", I, 5)])
    assert state.as_of(4) == replace(state, reports=())
    assert state.as_of(0) == LearnerProgress(LEARNER)


def test_as_of_refuses_a_version_the_learner_has_not_reached() -> None:
    state = progress_of(intro("evt-1"))
    for bad in (-1, 2, True, 1.0, None):
        with pytest.raises(ValueError, match="^as_of is a version this learner has reached$"):
            state.as_of(bad)  # type: ignore[arg-type]


def test_rehydration_recomputes_the_snapshot_from_the_stored_records() -> None:
    state = progress_of(recall("evt-2", I, 5), lesson("life-1"), intro("evt-1", 0), recall("evt-3", I, 30, session="sess-2"))
    rebuilt = LearnerProgress.rehydrate(LEARNER, state.evidence.values(), state.lessons.values())
    assert rebuilt == state  # O4: replaying what is stored yields the stored state
    assert LearnerProgress.rehydrate(LEARNER, reversed(list(state.evidence.values())), state.lessons.values()) == state


def test_rehydration_keeps_the_stored_reports_in_their_order() -> None:
    state, first = progress_of(intro("evt-1")).render_report()
    state, second = state.apply_evidence(recall("evt-2", I, 1))[0].render_report()
    rebuilt = LearnerProgress.rehydrate(LEARNER, state.evidence.values(), state.lessons.values(), [first, second])
    assert rebuilt.reports == (first, second) and rebuilt == state
    assert LearnerProgress.rehydrate(LEARNER, state.evidence.values(), state.lessons.values()).reports == ()


def test_rehydration_of_nothing_is_a_new_learner() -> None:
    assert LearnerProgress.rehydrate(LEARNER, [], []) == LearnerProgress(LEARNER)


def test_rehydration_refuses_versions_that_are_not_gapless_and_unique() -> None:
    first, second = AppliedEvidence(intro("evt-1"), 1), AppliedEvidence(recall("evt-2", I, 1), 3)
    with pytest.raises(ValueError, match="^the stored versions are not 1 to n without gaps or repeats$"):
        LearnerProgress.rehydrate(LEARNER, [first, second], [])
    with pytest.raises(ValueError, match="^the stored versions are not 1 to n without gaps or repeats$"):
        LearnerProgress.rehydrate(LEARNER, [first], [AppliedLesson(lesson("life-1"), 1)])
    with pytest.raises(ValueError, match="^the stored records repeat an event id$"):
        LearnerProgress.rehydrate(LEARNER, [first, AppliedEvidence(intro("evt-1", 2), 2)], [])


def test_purge_returns_the_learner_to_the_beginning_reports_included() -> None:
    state = progress_of(intro("evt-1"), lesson("life-1"))
    state, _ = state.render_report()
    purged = state.purge()
    assert purged == LearnerProgress(LEARNER) and purged.reports == ()
    again, result = purged.apply_evidence(intro("evt-1"))  # a redelivery after a purge is new again here: the gate stops it
    assert result is ApplyResult.APPLIED and again.version == 1


# --- due reviews (FR-LRN-4) ---------------------------------------------------------------------------------------------


def test_a_word_is_due_when_its_next_review_time_has_come() -> None:
    state = progress_of(intro("evt-1", 0), recall("evt-2", I, 1))  # box 2: due at hour 25
    assert state.due(at(24.99), 2) == ()
    assert state.due(at(25), 2) == (DueWord("item-brave", 1, at(25)),)  # the boundary: due at the very time
    assert state.due(at(1000), 2) == (DueWord("item-brave", 1, at(25)),)


def test_due_words_come_most_overdue_first_ties_by_item_and_at_most_the_limit() -> None:
    state = progress_of(
        intro("evt-1", 3, item="item-dog"), intro("evt-2", 1, item="item-calm"), intro("evt-3", 1, item="item-brave"),
        intro("evt-4", 2, item="item-moon"),
    )
    now = at(10)
    assert [w.item_id for w in state.due(now, 10)] == ["item-brave", "item-calm", "item-moon", "item-dog"]
    assert [w.item_id for w in state.due(now, 2)] == ["item-brave", "item-calm"]
    assert [w.item_id for w in state.due(now, 1)] == ["item-brave"] and state.due(now, 0) == ()


def test_a_due_word_carries_the_version_the_child_last_met() -> None:
    state = progress_of(intro("evt-1", 0, version=1), recall("evt-2", I, 1, version=4))
    assert state.due(at(100), 2) == (DueWord("item-brave", 4, at(25)),)


def test_due_refuses_a_negative_limit_and_a_time_that_is_not_utc() -> None:
    state = progress_of(intro("evt-1"))
    for bad in (-1, True, 1.5, None):
        with pytest.raises(ValueError, match="^limit is a non-negative integer$"):
            state.due(at(1), bad)  # type: ignore[arg-type]
    with pytest.raises(ValueError, match="^now is a UTC time$"):
        state.due(at(1).replace(tzinfo=None), 2)


def test_mastered_words_are_reviewed_too() -> None:
    state = progress_of(intro("evt-1", 0), recall("evt-2", I, 1, session="sess-1"), recall("evt-3", I, 25, session="sess-2"))
    assert state.word("item-brave").state is WordState.MASTERED
    assert state.due(at(25) + timedelta(days=2), 2) == (DueWord("item-brave", 1, at(25) + timedelta(days=2)),)
