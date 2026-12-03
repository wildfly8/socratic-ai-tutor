"""LRN-I1: the stored word state is the fold of the evidence set in canonical order (specs/002-learner-progress invariants.md).

pt-init: the initial state satisfies J. pt-step: from every state that satisfies J (and nothing else), applying any record, new,
duplicate, early or late, leads to a state that satisfies J. pt-trace: random deliveries, then the same multiset permuted and
duplicated gives the same state.
"""

from __future__ import annotations

import pytest
from hypothesis import given
from hypothesis import strategies as st
from hypothesis.stateful import RuleBasedStateMachine, invariant, precondition, rule

from socratic_ai_tutor.progress.domain.evidence import Evidence, Kind, Outcome
from socratic_ai_tutor.progress.domain.progress import ApplyResult, LearnerProgress
from socratic_ai_tutor.progress.domain.word import fold
from tests.property.progress import oracles
from tests.property.progress.strategies import (
    LEARNER,
    at,
    evidence_records,
    intro,
    j1_progresses,
    local_day_of,
    progress_of,
    recall,
)

# --- pt-init ---------------------------------------------------------------------------------------------------------------


@pytest.mark.invariant("LRN-I1", "pt-init")
@given(st.text(alphabet="abcdef0123456789-", min_size=1, max_size=12))
def test_the_initial_state_satisfies_j1(learner_id: str) -> None:
    state = LearnerProgress(learner_id)
    assert oracles.j1(state)
    assert state.version == 0 and dict(state.evidence) == {} and dict(state.words) == {} and state.reports == ()


# --- pt-step ---------------------------------------------------------------------------------------------------------------


def check_step(old: LearnerProgress, record: Evidence, new: LearnerProgress, result: ApplyResult) -> None:
    """What one ApplyEvidence may do, whatever state it started from."""
    known = old.evidence.get(record.event_id)
    if known is not None:
        assert result is (ApplyResult.DUPLICATE if known.evidence == record else ApplyResult.CONFLICT)
        assert new == old, "a record that is already in E changed the state"
        return
    assert result is ApplyResult.APPLIED
    assert new.version == old.version + 1
    assert dict(new.evidence) == {**old.evidence, record.event_id: new.evidence[record.event_id]}
    assert new.evidence[record.event_id].evidence == record and new.evidence[record.event_id].seq == new.version
    assert {item: word for item, word in new.words.items() if item != record.item_id} == \
        {item: word for item, word in old.words.items() if item != record.item_id}, "another word changed"
    assert new.lessons == old.lessons and new.reports == old.reports


@pytest.mark.invariant("LRN-I1", "pt-step")
@given(j1_progresses(), evidence_records())
def test_every_record_preserves_j1(state: LearnerProgress, record: Evidence) -> None:
    assert oracles.j1(state)  # the generator draws only J states
    new, result = state.apply_evidence(record)
    assert oracles.j1(new), (state, record, new)
    check_step(state, record, new, result)


@pytest.mark.invariant("LRN-I1", "pt-step")
@given(j1_progresses(min_records=1), st.data())
def test_a_record_already_in_the_set_changes_nothing(state: LearnerProgress, data: st.DataObject) -> None:
    record = data.draw(st.sampled_from([a.evidence for a in state.evidence.values()]))
    new, result = state.apply_evidence(record)
    assert result is ApplyResult.DUPLICATE and new == state and oracles.j1(new)


@pytest.mark.invariant("LRN-I1", "pt-step")
@given(j1_progresses(min_records=1), st.data())
def test_an_early_or_late_record_is_folded_where_it_belongs(state: LearnerProgress, data: st.DataObject) -> None:
    """A new record whose key lies before, between or after the stored ones of its item gives F of the whole set."""
    stored = [a.evidence for a in state.evidence.values()]
    anchor = data.draw(st.sampled_from(stored))
    shift = data.draw(st.sampled_from([-2, -1, 0, 1, 2]))  # hours before or after a stored record, or at the same instant
    kind, outcome = data.draw(st.sampled_from([(Kind.INTRODUCTION, Outcome.ANSWERED), (Kind.RECALL, Outcome.INDEPENDENT),
                                               (Kind.RECALL, Outcome.FAILED), (Kind.RECALL, Outcome.UNVERIFIED)]))
    hours = (anchor.occurred_at - at(0)).total_seconds() / 3600 + shift
    record = Evidence(f"evt-new-{data.draw(st.integers(0, 3))}", data.draw(st.sampled_from(["sess-1", "sess-9"])), anchor.item_id, 1,
                      kind, outcome, at(hours), local_day_of(at(hours)))
    new, result = state.apply_evidence(record)
    assert result is ApplyResult.APPLIED and oracles.j1(new)
    group = [a.evidence for a in new.evidence.values() if a.evidence.item_id == record.item_id]
    assert oracles.as_dict(new.words[record.item_id]) == oracles.expected_word(group)


# --- pt-trace --------------------------------------------------------------------------------------------------------------


class FoldTrace(RuleBasedStateMachine):
    """Random deliveries of new and repeated records. `unique` is the ghost record of the first record seen under each id."""

    def __init__(self) -> None:
        super().__init__()
        self.progress = LearnerProgress(LEARNER)
        self.delivered: list[Evidence] = []
        self.unique: dict[str, Evidence] = {}

    def _deliver(self, record: Evidence) -> None:
        old = self.progress
        self.progress, result = old.apply_evidence(record)
        self.delivered.append(record)
        first = self.unique.get(record.event_id)
        if first is None:
            self.unique[record.event_id] = record
        assert result is (ApplyResult.APPLIED if first is None else
                          ApplyResult.DUPLICATE if first == record else ApplyResult.CONFLICT)
        check_step(old, record, self.progress, result)

    @rule(record=evidence_records())
    def deliver_a_record(self, record: Evidence) -> None:
        self._deliver(record)

    @precondition(lambda self: self.delivered)
    @rule(data=st.data())
    def redeliver_a_record_seen_before(self, data: st.DataObject) -> None:
        self._deliver(data.draw(st.sampled_from(self.delivered)))

    @rule(data=st.data())
    def replay_the_same_multiset_permuted_and_duplicated(self, data: st.DataObject) -> None:
        """The same records in another order, some twice, give the same set and the same word states."""
        records = list(self.unique.values())
        repeats = data.draw(st.lists(st.sampled_from(records), max_size=4)) if records else []
        replay = data.draw(st.permutations(records + repeats))
        other = LearnerProgress(LEARNER)
        for record in replay:
            other, _ = other.apply_evidence(record)
        assert other.words == self.progress.words
        assert {k: v.evidence for k, v in other.evidence.items()} == {k: v.evidence for k, v in self.progress.evidence.items()}

    @invariant()
    def j1_holds(self) -> None:
        assert oracles.j1(self.progress)

    @invariant()
    def the_state_is_the_fold_of_the_unique_records(self) -> None:
        by_item: dict[str, list[Evidence]] = {}
        for record in self.unique.values():
            by_item.setdefault(record.item_id, []).append(record)
        assert set(self.progress.words) == set(by_item)
        for item, group in by_item.items():
            assert oracles.as_dict(self.progress.words[item]) == oracles.expected_word(group)
            assert self.progress.words[item] == fold(group)


TestFoldTrace = FoldTrace.TestCase
TestFoldTrace.pytestmark = [pytest.mark.invariant("LRN-I1", "pt-trace")]


# --- unit (the examples invariants.md names) -------------------------------------------------------------------------------


@pytest.mark.invariant("LRN-I1", "unit")
def test_two_records_with_the_same_time_in_either_arrival_order() -> None:
    independent, failed = recall("evt-a", Outcome.INDEPENDENT, 5), recall("evt-b", Outcome.FAILED, 5)
    forward, backward = progress_of(independent, failed), progress_of(failed, independent)
    assert forward.words == backward.words
    assert forward.word("item-brave").box == 1 and forward.word("item-brave").last_key == (at(5), "evt-b")
    assert oracles.j1(forward) and oracles.j1(backward)


@pytest.mark.invariant("LRN-I1", "unit")
def test_a_late_record_before_an_earlier_recall() -> None:
    state = progress_of(recall("evt-2", Outcome.INDEPENDENT, 5), intro("evt-1", 0))
    assert state.word("item-brave") == fold([intro("evt-1", 0), recall("evt-2", Outcome.INDEPENDENT, 5)])
    assert state.word("item-brave").last_at == at(5) and state.word("item-brave").last_key == (at(5), "evt-2")


@pytest.mark.invariant("LRN-I1", "unit")
def test_a_duplicate_changes_nothing_not_even_the_version() -> None:
    state = progress_of(intro("evt-1"), recall("evt-2", Outcome.INDEPENDENT, 1))
    again, result = state.apply_evidence(recall("evt-2", Outcome.INDEPENDENT, 1))
    assert result is ApplyResult.DUPLICATE and again == state and again.version == 2 == len(state.evidence)


@pytest.mark.invariant("LRN-I1", "unit")
def test_a_record_between_the_last_key_and_a_stored_earlier_one_is_not_folded_after_the_later_one() -> None:
    # the CTI of invariants.md: if lastKey were smaller than a stored key, this record would take the incremental path
    state = progress_of(intro("evt-1", 0), recall("evt-3", Outcome.FAILED, 9))
    state, _ = state.apply_evidence(recall("evt-2", Outcome.INDEPENDENT, 5))
    assert state.word("item-brave").last_key == (at(9), "evt-3") and state.word("item-brave").last_recall.value == "Failed"
    assert state.word("item-brave").box == 1  # introduction, independent, then failed: in that order


@pytest.mark.invariant("LRN-I1", "unit")
def test_rehydration_recomputes_the_stored_snapshot() -> None:
    state = progress_of(recall("evt-2", Outcome.INDEPENDENT, 5), intro("evt-1", 0), recall("evt-3", Outcome.SUPPORTED, 6))
    rebuilt = LearnerProgress.rehydrate(LEARNER, state.evidence.values(), state.lessons.values())
    assert rebuilt == state and oracles.j1(rebuilt)
