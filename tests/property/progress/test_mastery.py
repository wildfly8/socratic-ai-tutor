"""LRN-I2: mastery soundness (specs/002-learner-progress invariants.md).

`Mastered` only with independent, confidently heard recalls from two sessions on two days, the latest recall that is not
unverified being independent; an unverified recall never counts. The oracles read P from the evidence alone.
"""

from __future__ import annotations

import pytest
from hypothesis import given
from hypothesis import strategies as st
from hypothesis.stateful import RuleBasedStateMachine, invariant, rule

from socratic_ai_tutor.progress.domain.evidence import Evidence, Kind, Outcome
from socratic_ai_tutor.progress.domain.progress import LearnerProgress
from socratic_ai_tutor.progress.domain.word import WordState
from tests.property.progress import oracles
from tests.property.progress.strategies import (
    HOURS,
    ITEMS,
    LEARNER,
    SESSIONS,
    at,
    evidence,
    evidence_records,
    intro,
    j1_progresses,
    progress_of,
    recall,
)

I, U, S, F = Outcome.INDEPENDENT, Outcome.UNVERIFIED, Outcome.SUPPORTED, Outcome.FAILED

# --- pt-init ---------------------------------------------------------------------------------------------------------------


@pytest.mark.invariant("LRN-I2", "pt-init")
@given(st.text(alphabet="abcdef0123456789-", min_size=1, max_size=12))
def test_no_word_is_mastered_in_the_initial_state(learner_id: str) -> None:
    state = LearnerProgress(learner_id)
    assert oracles.j2(state) and oracles.i2_converse(state)
    assert all(word.state is not WordState.MASTERED for word in state.words.values()) and state.word("item-brave").state is WordState.UNSEEN


# --- pt-step ---------------------------------------------------------------------------------------------------------------

any_recall = st.tuples(st.sampled_from([I, U, S, F]), st.sampled_from(SESSIONS), HOURS, st.sampled_from(ITEMS))


@pytest.mark.invariant("LRN-I2", "pt-step")
@given(j1_progresses(), any_recall)
def test_one_more_recall_of_any_kind_preserves_j2(state: LearnerProgress, new_recall) -> None:
    outcome, session, hours, item = new_recall
    assert oracles.j2(state) and oracles.i2_converse(state)  # the generator draws only J states
    record = evidence("evt-new", Kind.RECALL, outcome, item=item, session=session, hours=hours)
    new, _ = state.apply_evidence(record)
    assert oracles.j2(new), (state, record, new)
    assert oracles.i2_converse(new)


@pytest.mark.invariant("LRN-I2", "pt-step")
@given(j1_progresses(), evidence_records())
def test_any_record_preserves_j2(state: LearnerProgress, record: Evidence) -> None:
    new, _ = state.apply_evidence(record)
    assert oracles.j2(new) and oracles.i2_converse(new)


@pytest.mark.invariant("LRN-I2", "pt-step")
@given(j1_progresses(min_records=1), any_recall)
def test_an_unverified_recall_never_changes_what_counts_toward_mastery(state: LearnerProgress, new_recall) -> None:
    _, session, hours, item = new_recall
    before = state.word(item)
    after, _ = state.apply_evidence(evidence("evt-doubtful", Kind.RECALL, U, item=item, session=session, hours=hours))
    word = after.word(item)
    if before.state is WordState.UNSEEN:
        assert word.state is WordState.INTRODUCED  # first evidence of the word: it was met, nothing more
        return
    assert (word.state, word.box, word.last_recall) == (before.state, before.box, before.last_recall)
    assert (word.indep_sessions, word.indep_days) == (before.indep_sessions, before.indep_days)


@pytest.mark.invariant("LRN-I2", "pt-step")
@given(j1_progresses(min_records=1), st.sampled_from([I, S, F]), st.sampled_from(SESSIONS), HOURS)
def test_only_an_independent_recall_adds_to_the_counts(state: LearnerProgress, outcome: Outcome, session: str, hours: float) -> None:
    item = next(iter(state.words))
    before = state.word(item)
    after, _ = state.apply_evidence(evidence("evt-new", Kind.RECALL, outcome, item=item, session=session, hours=hours))
    grew = (after.word(item).indep_sessions, after.word(item).indep_days) != (before.indep_sessions, before.indep_days)
    assert grew <= (outcome is I)


# --- pt-trace --------------------------------------------------------------------------------------------------------------


class MasteryTrace(RuleBasedStateMachine):
    """Random recalls of one item in random order, sessions and days: P holds after every step, and so does its converse."""

    def __init__(self) -> None:
        super().__init__()
        self.progress = LearnerProgress(LEARNER)
        self.counter = 0

    def _record(self, kind: Kind, outcome: Outcome, session: str, hours: float) -> None:
        self.counter += 1
        self.progress, _ = self.progress.apply_evidence(
            evidence(f"evt-{self.counter:03d}", kind, outcome, session=session, hours=hours))

    @rule(session=st.sampled_from(SESSIONS), hours=HOURS)
    def met(self, session: str, hours: float) -> None:
        self._record(Kind.INTRODUCTION, Outcome.ANSWERED, session, hours)

    @rule(session=st.sampled_from(SESSIONS), hours=HOURS)
    def recalled_alone(self, session: str, hours: float) -> None:
        self._record(Kind.RECALL, I, session, hours)

    @rule(session=st.sampled_from(SESSIONS), hours=HOURS)
    def heard_doubtfully(self, session: str, hours: float) -> None:
        self._record(Kind.RECALL, U, session, hours)

    @rule(session=st.sampled_from(SESSIONS), hours=HOURS)
    def recalled_with_hints(self, session: str, hours: float) -> None:
        self._record(Kind.RECALL, S, session, hours)

    @rule(session=st.sampled_from(SESSIONS), hours=HOURS)
    def revealed(self, session: str, hours: float) -> None:
        self._record(Kind.RECALL, F, session, hours)

    @invariant()
    def j2_holds(self) -> None:
        assert oracles.j2(self.progress) and oracles.i2_converse(self.progress)


TestMasteryTrace = MasteryTrace.TestCase
TestMasteryTrace.pytestmark = [pytest.mark.invariant("LRN-I2", "pt-trace")]


# --- unit (the examples invariants.md names) -------------------------------------------------------------------------------


def state_of(*records) -> WordState:
    return progress_of(*records).word("item-brave").state


@pytest.mark.invariant("LRN-I2", "unit")
def test_two_sessions_on_one_day_are_practicing() -> None:
    assert state_of(intro("e1", 0), recall("e2", I, 1, session="sess-1"), recall("e3", I, 2, session="sess-2")) is WordState.PRACTICING


@pytest.mark.invariant("LRN-I2", "unit")
def test_two_sessions_on_two_days_are_mastered() -> None:
    assert state_of(intro("e1", 0), recall("e2", I, 1, session="sess-1"), recall("e3", I, 25, session="sess-2")) is WordState.MASTERED


@pytest.mark.invariant("LRN-I2", "unit")
def test_one_session_on_two_days_is_practicing() -> None:
    assert state_of(intro("e1", 0), recall("e2", I, 14, session="sess-1"), recall("e3", I, 15, session="sess-1")) is WordState.PRACTICING


@pytest.mark.invariant("LRN-I2", "unit")
def test_mastered_then_failed_is_practicing() -> None:
    records = [intro("e1", 0), recall("e2", I, 1, session="sess-1"), recall("e3", I, 25, session="sess-2")]
    assert state_of(*records, recall("e4", F, 49)) is WordState.PRACTICING


@pytest.mark.invariant("LRN-I2", "unit")
def test_mastered_then_supported_is_practicing() -> None:
    records = [intro("e1", 0), recall("e2", I, 1, session="sess-1"), recall("e3", I, 25, session="sess-2")]
    assert state_of(*records, recall("e4", S, 49)) is WordState.PRACTICING


@pytest.mark.invariant("LRN-I2", "unit")
def test_one_independent_and_one_unverified_recall_on_two_days_are_not_mastered() -> None:
    assert state_of(intro("e1", 0), recall("e2", I, 1, session="sess-1"), recall("e3", U, 25, session="sess-2")) is not WordState.MASTERED
    assert state_of(intro("e1", 0), recall("e3", U, 1, session="sess-2"), recall("e2", I, 25, session="sess-1")) is not WordState.MASTERED


@pytest.mark.invariant("LRN-I2", "unit")
def test_a_doubtful_answer_makes_a_mastered_word_neither_less_nor_more_mastered() -> None:
    records = [intro("e1", 0), recall("e2", I, 1, session="sess-1"), recall("e3", I, 25, session="sess-2")]
    assert state_of(*records, recall("e4", U, 49, session="sess-3")) is WordState.MASTERED
    assert state_of(intro("e1", 0), recall("e2", U, 1, session="sess-1"), recall("e3", U, 25, session="sess-2"),
                    recall("e4", U, 49, session="sess-3")) is WordState.INTRODUCED


@pytest.mark.invariant("LRN-I2", "unit")
def test_a_late_failed_recall_demotes_a_word_that_had_been_mastered() -> None:
    state = progress_of(intro("e1", 0), recall("e2", I, 1, session="sess-1"), recall("e3", I, 25, session="sess-2"))
    assert state.word("item-brave").state is WordState.MASTERED
    state, _ = state.apply_evidence(recall("e4", F, 12))  # arrives late but happened between the two independent recalls
    assert state.word("item-brave").state is WordState.MASTERED  # the last verified recall in canonical order is independent
    state, _ = state.apply_evidence(recall("e5", F, 40))
    assert state.word("item-brave").state is WordState.PRACTICING and oracles.j2(state)


@pytest.mark.invariant("LRN-I2", "unit")
def test_the_counts_of_a_mastered_word_are_the_sessions_and_days_of_its_independent_recalls() -> None:
    state = progress_of(intro("e1", 0), recall("e2", I, 1, session="sess-1"), recall("e3", I, 25, session="sess-2"),
                        recall("e4", S, 26, session="sess-3"), recall("e5", U, 27, session="sess-4"))
    word = state.word("item-brave")
    assert word.indep_sessions == {"sess-1", "sess-2"} and len(word.indep_days) == 2
    assert oracles.j2(state)
