"""LRN-I1: the stored concept state is the fold of the evidence set in canonical order (specs/002-learner-progress invariants.md).

pt-init: the initial state satisfies J. pt-step: from every state that satisfies J (and nothing else), applying any record, new,
duplicate, conflicting, early or late, leads to a state that satisfies J, and so does each of the records of one event in either
order. pt-trace: random deliveries, then the same multiset permuted and duplicated gives the same state.
"""

from __future__ import annotations

import pytest
from hypothesis import given
from hypothesis import strategies as st
from hypothesis.stateful import RuleBasedStateMachine, invariant, precondition, rule

from socratic_ai_tutor.progress.domain.concept import fold
from socratic_ai_tutor.progress.domain.evidence import Evidence, Outcome
from socratic_ai_tutor.progress.domain.progress import ApplyResult, LearnerProgress
from tests.property.progress import oracles
from tests.property.progress.strategies import (
    CONCEPTS,
    LEARNER,
    OUTCOMES,
    at,
    events,
    evidence,
    evidence_records,
    explained,
    independent,
    j1_progresses,
    local_day_of,
    progress_of,
    supported,
)

# --- pt-init ---------------------------------------------------------------------------------------------------------------


@pytest.mark.invariant("LRN-I1", "pt-init")
@given(st.text(alphabet="abcdef0123456789-", min_size=1, max_size=12))
def test_the_initial_state_satisfies_j1(learner_id: str) -> None:
    state = LearnerProgress(learner_id)
    assert oracles.j1(state)
    assert state.version == 0 and dict(state.evidence) == {} and dict(state.concepts) == {} and state.reports == ()
    assert dict(state.resolved_claims()) == {}


# --- pt-step ---------------------------------------------------------------------------------------------------------------


def check_step(old: LearnerProgress, record: Evidence, new: LearnerProgress, result: ApplyResult) -> None:
    """What one ApplyEvidence may do, whatever state it started from."""
    key = (record.event_id, record.concept_id)
    known = old.evidence.get(key)
    if known is not None:
        assert result is (ApplyResult.DUPLICATE if known.evidence == record else ApplyResult.CONFLICT)
        assert new == old, "a record that is already in E changed the state"
        return
    assert result is ApplyResult.APPLIED
    assert new.version == old.version + 1
    assert dict(new.evidence) == {**old.evidence, key: new.evidence[key]}
    assert new.evidence[key].evidence == record and new.evidence[key].seq == new.version
    assert {c: s for c, s in new.concepts.items() if c != record.concept_id} == \
        {c: s for c, s in old.concepts.items() if c != record.concept_id}, "another concept changed"
    assert new.sessions == old.sessions and new.reports == old.reports


@pytest.mark.invariant("LRN-I1", "pt-step")
@given(j1_progresses(), evidence_records())
def test_every_record_preserves_j1(state: LearnerProgress, record: Evidence) -> None:
    assert oracles.j1(state)  # the generator draws only J states
    new, result = state.apply_evidence(record)
    assert oracles.j1(new), (state, record, new)
    check_step(state, record, new, result)
    assert dict(new.resolved_claims()) == oracles.resolved_claims_of(a.evidence for a in new.evidence.values())


@pytest.mark.invariant("LRN-I1", "pt-step")
@given(j1_progresses(min_records=1), st.data())
def test_a_record_already_in_the_set_changes_nothing(state: LearnerProgress, data: st.DataObject) -> None:
    record = data.draw(st.sampled_from([a.evidence for a in state.evidence.values()]))
    new, result = state.apply_evidence(record)
    assert result is ApplyResult.DUPLICATE and new == state and oracles.j1(new)


@pytest.mark.invariant("LRN-I1", "pt-step")
@given(j1_progresses(min_records=1), st.data())
def test_another_record_under_a_known_key_is_a_conflict_and_the_first_stands(state: LearnerProgress, data: st.DataObject) -> None:
    first = data.draw(st.sampled_from([a.evidence for a in state.evidence.values()]))
    other = data.draw(st.sampled_from([o for o in OUTCOMES if o is not first.outcome]))
    second = evidence(first.event_id, other, concept=first.concept_id, session=first.session_id, hours=0)
    new, result = state.apply_evidence(second)
    assert result is ApplyResult.CONFLICT and new == state and oracles.j1(new)


@pytest.mark.invariant("LRN-I1", "pt-step")
@given(j1_progresses(min_records=1), st.data())
def test_an_early_or_late_record_is_folded_where_it_belongs(state: LearnerProgress, data: st.DataObject) -> None:
    """A new record whose key lies before, between or after the stored ones of its concept gives F of the whole set."""
    stored = [a.evidence for a in state.evidence.values()]
    anchor = data.draw(st.sampled_from(stored))
    shift = data.draw(st.sampled_from([-2, -1, 0, 1, 2]))  # hours before or after a stored record, or at the same instant
    outcome = data.draw(st.sampled_from(OUTCOMES))
    hours = (anchor.occurred_at - at(0)).total_seconds() / 3600 + shift
    record = Evidence(f"evt-new-{data.draw(st.integers(0, 3))}", anchor.concept_id, data.draw(st.sampled_from(["sess-1", "sess-9"])),
                      "inq-logic", 1, "claim-1", outcome, at(hours), local_day_of(at(hours)))
    new, result = state.apply_evidence(record)
    assert result is ApplyResult.APPLIED and oracles.j1(new)
    group = [a.evidence for a in new.evidence.values() if a.evidence.concept_id == record.concept_id]
    assert oracles.as_dict(new.concepts[record.concept_id]) == oracles.expected_concept(group)


@pytest.mark.invariant("LRN-I1", "pt-step")
@given(j1_progresses(), events(), st.data())
def test_the_records_of_one_event_preserve_j1_in_any_order(state: LearnerProgress, event: tuple[Evidence, ...], data: st.DataObject) -> None:
    """The records of one resolved question are separate applications of the same case: whichever comes first, J holds after
    each, and the end state does not depend on the order."""
    order = data.draw(st.permutations(event))
    after, other = state, state
    for record in order:
        before = after
        after, result = before.apply_evidence(record)
        assert oracles.j1(after)
        check_step(before, record, after, result)
    for record in event:
        other, _ = other.apply_evidence(record)
    assert after.concepts == other.concepts and dict(after.resolved_claims()) == dict(other.resolved_claims())
    assert {k: v.evidence for k, v in after.evidence.items()} == {k: v.evidence for k, v in other.evidence.items()}


# --- pt-trace --------------------------------------------------------------------------------------------------------------


class FoldTrace(RuleBasedStateMachine):
    """Random deliveries of new and repeated records. `unique` is the ghost record of the first record seen under each key."""

    def __init__(self) -> None:
        super().__init__()
        self.progress = LearnerProgress(LEARNER)
        self.delivered: list[Evidence] = []
        self.unique: dict[tuple[str, str], Evidence] = {}

    def _deliver(self, record: Evidence) -> None:
        old = self.progress
        self.progress, result = old.apply_evidence(record)
        self.delivered.append(record)
        key = (record.event_id, record.concept_id)
        first = self.unique.get(key)
        if first is None:
            self.unique[key] = record
        assert result is (ApplyResult.APPLIED if first is None else
                          ApplyResult.DUPLICATE if first == record else ApplyResult.CONFLICT)
        check_step(old, record, self.progress, result)

    @rule(record=evidence_records())
    def deliver_a_record(self, record: Evidence) -> None:
        self._deliver(record)

    @rule(event=events())
    def deliver_the_records_of_one_event(self, event: tuple[Evidence, ...]) -> None:
        for record in event:
            self._deliver(record)

    @precondition(lambda self: self.delivered)
    @rule(data=st.data())
    def redeliver_a_record_seen_before(self, data: st.DataObject) -> None:
        self._deliver(data.draw(st.sampled_from(self.delivered)))

    @rule(data=st.data())
    def replay_the_same_multiset_permuted_and_duplicated(self, data: st.DataObject) -> None:
        """The same records in another order, some twice, give the same set and the same concept states."""
        records = list(self.unique.values())
        repeats = data.draw(st.lists(st.sampled_from(records), max_size=4)) if records else []
        replay = data.draw(st.permutations(records + repeats))
        other = LearnerProgress(LEARNER)
        for record in replay:
            other, _ = other.apply_evidence(record)
        assert other.concepts == self.progress.concepts
        assert {k: v.evidence for k, v in other.evidence.items()} == {k: v.evidence for k, v in self.progress.evidence.items()}
        assert dict(other.resolved_claims()) == dict(self.progress.resolved_claims())

    @invariant()
    def j1_holds(self) -> None:
        assert oracles.j1(self.progress)

    @invariant()
    def the_state_is_the_fold_of_the_unique_records(self) -> None:
        by_concept = oracles.group_by_concept(self.unique.values())
        assert set(self.progress.concepts) == set(by_concept)
        for concept, group in by_concept.items():
            assert oracles.as_dict(self.progress.concepts[concept]) == oracles.expected_concept(group)
            assert self.progress.concepts[concept] == fold(group)
        assert dict(self.progress.resolved_claims()) == oracles.resolved_claims_of(self.unique.values())


TestFoldTrace = FoldTrace.TestCase
TestFoldTrace.pytestmark = [pytest.mark.invariant("LRN-I1", "pt-trace")]


# --- unit (the examples invariants.md names) -------------------------------------------------------------------------------


@pytest.mark.invariant("LRN-I1", "unit")
def test_two_records_with_the_same_time_in_either_arrival_order() -> None:
    first, second = independent("evt-a", 5), explained("evt-b", 5)
    forward, backward = progress_of(first, second), progress_of(second, first)
    assert forward.concepts == backward.concepts
    concept = forward.concept("c-modus-ponens")
    assert concept.box == 1 and concept.last_key == (at(5), "evt-b", "c-modus-ponens")  # the event id breaks the tie
    assert oracles.j1(forward) and oracles.j1(backward)


@pytest.mark.invariant("LRN-I1", "unit")
def test_two_records_with_the_same_time_and_event_are_ordered_by_concept() -> None:
    a = independent("evt-a", 5, concept="c-a")
    b = independent("evt-a", 5, concept="c-b")
    assert progress_of(a, b).concepts == progress_of(b, a).concepts
    assert [e.concept_id for e in sorted([b, a], key=lambda e: e.key)] == ["c-a", "c-b"]


@pytest.mark.invariant("LRN-I1", "unit")
def test_the_two_records_of_one_event_in_either_order() -> None:
    event = [independent("evt-1", 3, concept="c-a", claim="claim-9"), independent("evt-1", 3, concept="c-b", claim="claim-9")]
    forward, backward = progress_of(*event), progress_of(*reversed(event))
    assert forward.concepts == backward.concepts and forward.version == backward.version == 2
    assert set(forward.evidence) == {("evt-1", "c-a"), ("evt-1", "c-b")}
    assert dict(forward.resolved_claims()) == {"inq-logic": frozenset({"claim-9"})}
    assert [a.seq for a in forward.evidence.values()] == [1, 2] and [a.seq for a in backward.evidence.values()] == [1, 2]


@pytest.mark.invariant("LRN-I1", "unit")
def test_a_late_record_before_an_earlier_articulation() -> None:
    state = progress_of(independent("evt-2", 5), supported("evt-1", 0))
    assert state.concept("c-modus-ponens") == fold([supported("evt-1", 0), independent("evt-2", 5)])
    concept = state.concept("c-modus-ponens")
    assert concept.last_at == at(5) and concept.last_key == (at(5), "evt-2", "c-modus-ponens")


@pytest.mark.invariant("LRN-I1", "unit")
def test_a_duplicate_changes_nothing_not_even_the_version() -> None:
    state = progress_of(supported("evt-1"), independent("evt-2", 1))
    again, result = state.apply_evidence(independent("evt-2", 1))
    assert result is ApplyResult.DUPLICATE and again == state and again.version == 2 == len(state.evidence)


@pytest.mark.invariant("LRN-I1", "unit")
def test_the_same_key_with_other_content_is_a_conflict_and_the_first_record_stands() -> None:
    state = progress_of(independent("evt-1", 1))
    again, result = state.apply_evidence(explained("evt-1", 1))
    assert result is ApplyResult.CONFLICT and again == state
    assert state.evidence[("evt-1", "c-modus-ponens")].evidence.outcome is Outcome.INDEPENDENT


@pytest.mark.invariant("LRN-I1", "unit")
def test_a_record_between_the_last_key_and_a_stored_earlier_one_is_not_folded_after_the_later_one() -> None:
    # the CTI of invariants.md: if lastKey were smaller than a stored key, this record would take the incremental path
    state = progress_of(supported("evt-1", 0), explained("evt-3", 9))
    state, _ = state.apply_evidence(independent("evt-2", 5))
    concept = state.concept("c-modus-ponens")
    assert concept.last_key == (at(9), "evt-3", "c-modus-ponens") and concept.last_articulation.value == "Explained"
    assert concept.box == 1  # supported, independent, then explained: in that order


@pytest.mark.invariant("LRN-I1", "unit")
def test_the_claims_resolved_per_inquiry_are_the_distinct_inquiry_and_claim_pairs_of_the_evidence() -> None:
    state = progress_of(
        independent("e1", 0, inquiry="inq-a", claim="c1"), explained("e2", 1, inquiry="inq-a", claim="c1", concept="c-other"),
        supported("e3", 2, inquiry="inq-a", claim="c2"), independent("e4", 3, inquiry="inq-b", claim="c1"),
        independent("e5", 4, inquiry="inq-a", claim="c3", version=2))
    assert dict(state.resolved_claims()) == {"inq-a": frozenset({"c1", "c2", "c3"}), "inq-b": frozenset({"c1"})}
    assert dict(state.resolved_claims()) == oracles.resolved_claims_of(a.evidence for a in state.evidence.values())


@pytest.mark.invariant("LRN-I1", "unit")
def test_rehydration_recomputes_the_stored_snapshot() -> None:
    state = progress_of(independent("evt-2", 5), supported("evt-1", 0), explained("evt-3", 6), independent("evt-4", 7, concept="c-fallacy"))
    rebuilt = LearnerProgress.rehydrate(LEARNER, state.evidence.values(), state.sessions.values())
    assert rebuilt == state and oracles.j1(rebuilt)
    assert set(rebuilt.concepts) == {"c-modus-ponens", "c-fallacy"} <= set(CONCEPTS)
