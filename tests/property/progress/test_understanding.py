"""LRN-I2: understanding soundness (specs/002-learner-progress invariants.md).

A concept is `Understood` only with independent, confidently heard articulations from two sessions on two days, the latest record
that is not unverified being independent; the confidence is high only when that latest record is independent; an unverified,
supported or explained record never makes a concept understood or its confidence high. The oracles read P (a) and (b) from the
evidence alone.
"""

from __future__ import annotations

import pytest
from hypothesis import given
from hypothesis import strategies as st
from hypothesis.stateful import RuleBasedStateMachine, invariant, rule

from socratic_ai_tutor.progress.domain.concept import ConceptState, Confidence, confidence
from socratic_ai_tutor.progress.domain.evidence import Evidence, Outcome
from socratic_ai_tutor.progress.domain.progress import LearnerProgress
from tests.property.progress import oracles
from tests.property.progress.strategies import (
    CONCEPTS,
    HOURS,
    LEARNER,
    SESSIONS,
    evidence,
    evidence_records,
    explained,
    independent,
    j1_progresses,
    progress_of,
    supported,
    unverified,
)

IND, U, S, X = Outcome.INDEPENDENT, Outcome.UNVERIFIED, Outcome.SUPPORTED, Outcome.EXPLAINED

# --- pt-init ---------------------------------------------------------------------------------------------------------------


@pytest.mark.invariant("LRN-I2", "pt-init")
@given(st.text(alphabet="abcdef0123456789-", min_size=1, max_size=12))
def test_no_concept_is_understood_and_no_confidence_is_high_in_the_initial_state(learner_id: str) -> None:
    state = LearnerProgress(learner_id)
    assert oracles.j2(state) and oracles.i2_converse(state)
    assert all(c.state is not ConceptState.UNDERSTOOD for c in state.concepts.values())
    assert state.concept("c-modus-ponens").state is ConceptState.UNSEEN
    assert confidence(state.concept("c-modus-ponens")) is Confidence.NONE


# --- pt-step ---------------------------------------------------------------------------------------------------------------

any_articulation = st.tuples(st.sampled_from([IND, U, S, X]), st.sampled_from(SESSIONS), HOURS, st.sampled_from(CONCEPTS))


@pytest.mark.invariant("LRN-I2", "pt-step")
@given(j1_progresses(), any_articulation)
def test_one_more_record_of_any_outcome_preserves_j2(state: LearnerProgress, new_record: tuple) -> None:
    outcome, session, hours, concept = new_record
    assert oracles.j2(state) and oracles.i2_converse(state)  # the generator draws only J states
    record = evidence("evt-new", outcome, concept=concept, session=session, hours=hours)
    new, _ = state.apply_evidence(record)
    assert oracles.j2(new), (state, record, new)
    assert oracles.i2_converse(new)


@pytest.mark.invariant("LRN-I2", "pt-step")
@given(j1_progresses(), evidence_records())
def test_any_record_preserves_j2(state: LearnerProgress, record: Evidence) -> None:
    new, _ = state.apply_evidence(record)
    assert oracles.j2(new) and oracles.i2_converse(new)


@pytest.mark.invariant("LRN-I2", "pt-step")
@given(j1_progresses(min_records=1), any_articulation)
def test_an_unverified_record_never_changes_what_counts_toward_understanding_or_the_confidence(
        state: LearnerProgress, new_record: tuple) -> None:
    """Wherever it falls in the canonical order: the first evidence of a concept meets it, and nothing else is moved."""
    _, session, hours, concept = new_record
    before = state.concept(concept)
    after, _ = state.apply_evidence(evidence("evt-doubtful", U, concept=concept, session=session, hours=hours))
    changed = after.concept(concept)
    if before.state is ConceptState.UNSEEN:
        assert changed.state is ConceptState.MET and changed.box == 1  # first evidence of the concept: it was met, nothing more
        assert confidence(changed) is Confidence.LOW and changed.last_articulation is None
        return
    assert (changed.state, changed.box, changed.last_articulation) == (before.state, before.box, before.last_articulation)
    assert (changed.indep_sessions, changed.indep_days) == (before.indep_sessions, before.indep_days)
    assert confidence(changed) is confidence(before)


@pytest.mark.invariant("LRN-I2", "pt-step")
@given(j1_progresses(min_records=1), st.sampled_from([IND, S, X]), st.sampled_from(SESSIONS), HOURS)
def test_only_an_independent_record_adds_to_the_counts(state: LearnerProgress, outcome: Outcome, session: str, hours: float) -> None:
    concept = next(iter(state.concepts))
    before = state.concept(concept)
    after, _ = state.apply_evidence(evidence("evt-new", outcome, concept=concept, session=session, hours=hours))
    grew = (after.concept(concept).indep_sessions, after.concept(concept).indep_days) != (before.indep_sessions, before.indep_days)
    assert grew <= (outcome is IND)


@pytest.mark.invariant("LRN-I2", "pt-step")
@given(j1_progresses(min_records=1), st.sampled_from([U, S, X]), st.sampled_from(SESSIONS), HOURS)
def test_a_record_that_is_not_independent_never_makes_a_concept_understood_or_its_confidence_high(
        state: LearnerProgress, outcome: Outcome, session: str, hours: float) -> None:
    concept = next(iter(state.concepts))
    after, _ = state.apply_evidence(evidence("evt-new", outcome, concept=concept, session=session, hours=hours))
    latest = oracles.last_verified(oracles.records_by_concept(after)[concept])
    if latest is not None and latest.outcome is not IND:  # the latest verified record is a supported or an explained one
        assert after.concept(concept).state is not ConceptState.UNDERSTOOD
        assert confidence(after.concept(concept)) is Confidence.LOW


# --- pt-trace --------------------------------------------------------------------------------------------------------------


class UnderstandingTrace(RuleBasedStateMachine):
    """Random records of one concept in random order, sessions and days: P holds after every step, and so does its converse."""

    def __init__(self) -> None:
        super().__init__()
        self.progress = LearnerProgress(LEARNER)
        self.counter = 0

    def _record(self, outcome: Outcome, session: str, hours: float) -> None:
        self.counter += 1
        self.progress, _ = self.progress.apply_evidence(
            evidence(f"evt-{self.counter:03d}", outcome, session=session, hours=hours))

    @rule(session=st.sampled_from(SESSIONS), hours=HOURS)
    def put_into_their_own_words(self, session: str, hours: float) -> None:
        self._record(IND, session, hours)

    @rule(session=st.sampled_from(SESSIONS), hours=HOURS)
    def heard_doubtfully(self, session: str, hours: float) -> None:
        self._record(U, session, hours)

    @rule(session=st.sampled_from(SESSIONS), hours=HOURS)
    def stated_after_an_example(self, session: str, hours: float) -> None:
        self._record(S, session, hours)

    @rule(session=st.sampled_from(SESSIONS), hours=HOURS)
    def explained_by_the_tutor(self, session: str, hours: float) -> None:
        self._record(X, session, hours)

    @invariant()
    def j2_holds(self) -> None:
        assert oracles.j2(self.progress) and oracles.i2_converse(self.progress)


TestUnderstandingTrace = UnderstandingTrace.TestCase
TestUnderstandingTrace.pytestmark = [pytest.mark.invariant("LRN-I2", "pt-trace")]


# --- unit (the examples invariants.md names) -------------------------------------------------------------------------------


def state_of(*records: Evidence) -> ConceptState:
    return progress_of(*records).concept("c-modus-ponens").state


def confidence_of(*records: Evidence) -> Confidence:
    return confidence(progress_of(*records).concept("c-modus-ponens"))


@pytest.mark.invariant("LRN-I2", "unit")
def test_two_sessions_on_one_day_are_practicing() -> None:
    assert state_of(independent("e1", 1, session="sess-1"), independent("e2", 2, session="sess-2")) is ConceptState.PRACTICING


@pytest.mark.invariant("LRN-I2", "unit")
def test_two_sessions_on_two_days_are_understood() -> None:
    assert state_of(independent("e1", 1, session="sess-1"), independent("e2", 25, session="sess-2")) is ConceptState.UNDERSTOOD


@pytest.mark.invariant("LRN-I2", "unit")
def test_two_independent_articulations_in_one_session_across_midnight_are_not_understood() -> None:
    records = [independent("e1", 23, session="sess-1"), independent("e2", 25, session="sess-1")]
    state = progress_of(*records).concept("c-modus-ponens")
    assert state.state is ConceptState.PRACTICING and len(state.indep_days) == 2 and len(state.indep_sessions) == 1


@pytest.mark.invariant("LRN-I2", "unit")
def test_understood_then_explained_is_practicing_and_the_confidence_is_low() -> None:
    records = [independent("e1", 1, session="sess-1"), independent("e2", 25, session="sess-2")]
    assert state_of(*records, explained("e3", 49)) is ConceptState.PRACTICING
    assert confidence_of(*records, explained("e3", 49)) is Confidence.LOW
    assert confidence_of(*records) is Confidence.HIGH


@pytest.mark.invariant("LRN-I2", "unit")
def test_understood_then_supported_is_practicing() -> None:
    records = [independent("e1", 1, session="sess-1"), independent("e2", 25, session="sess-2")]
    assert state_of(*records, supported("e3", 49)) is ConceptState.PRACTICING
    assert confidence_of(*records, supported("e3", 49)) is Confidence.LOW


@pytest.mark.invariant("LRN-I2", "unit")
def test_one_independent_and_one_unverified_articulation_on_two_days_are_not_understood() -> None:
    assert state_of(independent("e1", 1, session="sess-1"), unverified("e2", 25, session="sess-2")) is not ConceptState.UNDERSTOOD
    assert state_of(unverified("e2", 1, session="sess-2"), independent("e1", 25, session="sess-1")) is not ConceptState.UNDERSTOOD


@pytest.mark.invariant("LRN-I2", "unit")
def test_an_unverified_record_after_an_independent_one_leaves_the_confidence_high() -> None:
    assert confidence_of(independent("e1", 1), unverified("e2", 2)) is Confidence.HIGH
    assert confidence_of(independent("e1", 1), explained("e2", 2), unverified("e3", 3)) is Confidence.LOW


@pytest.mark.invariant("LRN-I2", "unit")
def test_an_unverified_record_makes_an_understood_concept_neither_less_nor_more_understood() -> None:
    records = [independent("e1", 1, session="sess-1"), independent("e2", 25, session="sess-2")]
    assert state_of(*records, unverified("e3", 49, session="sess-3")) is ConceptState.UNDERSTOOD
    assert state_of(unverified("e1", 1, session="sess-1"), unverified("e2", 25, session="sess-2"),
                    unverified("e3", 49, session="sess-3")) is ConceptState.MET


@pytest.mark.invariant("LRN-I2", "unit")
def test_a_concept_met_only_through_unverified_evidence_has_a_low_confidence() -> None:
    assert confidence_of(unverified("e1", 1)) is Confidence.LOW and confidence_of() is Confidence.NONE


@pytest.mark.invariant("LRN-I2", "unit")
def test_a_late_explained_record_demotes_only_when_it_falls_after_the_last_independent_one() -> None:
    state = progress_of(independent("e1", 1, session="sess-1"), independent("e3", 25, session="sess-2"))
    assert state.concept("c-modus-ponens").state is ConceptState.UNDERSTOOD
    state, _ = state.apply_evidence(explained("e2", 12))  # arrives late but happened between the two independent records
    assert state.concept("c-modus-ponens").state is ConceptState.UNDERSTOOD  # the last verified record in canonical order is independent
    state, _ = state.apply_evidence(explained("e4", 40))
    assert state.concept("c-modus-ponens").state is ConceptState.PRACTICING and oracles.j2(state)


@pytest.mark.invariant("LRN-I2", "unit")
def test_the_counts_of_an_understood_concept_are_the_sessions_and_days_of_its_independent_records() -> None:
    state = progress_of(independent("e1", 1, session="sess-1"), independent("e2", 25, session="sess-2"),
                        supported("e3", 26, session="sess-3"), unverified("e4", 27, session="sess-4"))
    concept = state.concept("c-modus-ponens")
    assert concept.indep_sessions == {"sess-1", "sess-2"} and len(concept.indep_days) == 2
    assert oracles.j2(state)
