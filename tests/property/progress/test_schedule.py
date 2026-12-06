"""LRN-I3: schedule well-formedness (specs/002-learner-progress invariants.md).

For every concept with evidence, the box lies in 1..5 and the next review time is the last evidence time plus the box's interval;
an unseen concept has no box and no schedule. J = P: the snapshots generated for `pt-step` satisfy only that, whatever their
other fields say.
"""

from __future__ import annotations

from datetime import date, timedelta

import pytest
from hypothesis import given
from hypothesis import strategies as st
from hypothesis.stateful import RuleBasedStateMachine, invariant, rule

from socratic_ai_tutor.progress.domain.concept import UNSEEN, Articulation, ConceptSnapshot, ConceptState, step
from socratic_ai_tutor.progress.domain.evidence import Evidence, Outcome
from socratic_ai_tutor.progress.domain.progress import LearnerProgress
from tests.property.progress import oracles
from tests.property.progress.strategies import (
    HOURS,
    INQUIRIES,
    LEARNER,
    OUTCOMES,
    SESSIONS,
    at,
    evidence,
    evidence_records,
    explained,
    independent,
    j1_progresses,
    progress_of,
    supported,
)

IND, U, S, X = Outcome.INDEPENDENT, Outcome.UNVERIFIED, Outcome.SUPPORTED, Outcome.EXPLAINED


@st.composite
def schedule_snapshots(draw: st.DrawFn) -> ConceptSnapshot:
    """A concept snapshot that satisfies P of LRN-I3 and nothing else: every box, every state and arbitrary history fields."""
    if draw(st.integers(0, 6)) == 0:
        return UNSEEN
    box = draw(st.integers(1, 5))
    last_at = at(draw(st.integers(0, 200)))
    sessions = frozenset(draw(st.lists(st.sampled_from(SESSIONS), max_size=3)))
    days = frozenset(date(2027, 1, 18) + timedelta(days=n) for n in draw(st.lists(st.integers(0, 4), max_size=3)))
    return ConceptSnapshot(
        state=draw(st.sampled_from([ConceptState.MET, ConceptState.PRACTICING, ConceptState.UNDERSTOOD])), box=box,
        last_at=last_at, next_at=last_at + timedelta(days=oracles.INTERVAL_DAYS[box]),
        indep_sessions=sessions, indep_days=days, last_articulation=draw(st.none() | st.sampled_from(list(Articulation))),
        last_key=(last_at, "evt-old", "c-modus-ponens"), last_inquiry=(draw(st.sampled_from(INQUIRIES)), draw(st.integers(1, 3))))


# --- pt-init ---------------------------------------------------------------------------------------------------------------


@pytest.mark.invariant("LRN-I3", "pt-init")
@given(st.text(alphabet="abcdef0123456789-", min_size=1, max_size=12))
def test_the_initial_state_has_no_box_and_no_schedule(learner_id: str) -> None:
    state = LearnerProgress(learner_id)
    assert oracles.i3_p(state) and dict(state.concepts) == {}
    assert oracles.snapshot_i3(UNSEEN)


# --- pt-step ---------------------------------------------------------------------------------------------------------------


@pytest.mark.invariant("LRN-I3", "pt-step")
@given(schedule_snapshots(), evidence_records())
def test_one_step_of_the_fold_preserves_p_from_any_snapshot_that_satisfies_it(concept: ConceptSnapshot, record: Evidence) -> None:
    assert oracles.snapshot_i3(concept)
    after = step(concept, record)
    assert oracles.snapshot_i3(after), (concept, record, after)
    assert after.state is not ConceptState.UNSEEN and after.last_at == record.occurred_at


@pytest.mark.invariant("LRN-I3", "pt-step")
@given(schedule_snapshots(), st.sampled_from(OUTCOMES), HOURS)
def test_every_box_and_every_outcome_leads_to_a_well_formed_box(concept: ConceptSnapshot, outcome: Outcome, hours: float) -> None:
    after = step(concept, evidence("evt-new", outcome, hours=hours))
    assert after.box in (1, 2, 3, 4, 5) and after.next_at == after.last_at + timedelta(days=oracles.INTERVAL_DAYS[after.box])
    if concept.box is None:  # a concept met for the first time starts in box 1, and an independent articulation moves it up
        assert after.box == (2 if outcome is IND else 1)
    elif outcome is IND:
        assert after.box == min(concept.box + 1, 5)
    elif outcome is X:
        assert after.box == 1
    else:
        assert after.box == concept.box


@pytest.mark.invariant("LRN-I3", "pt-step")
@given(j1_progresses(), evidence_records())
def test_applying_a_record_to_a_learner_preserves_p(state: LearnerProgress, record: Evidence) -> None:
    assert oracles.i3_p(state)
    new, _ = state.apply_evidence(record)
    assert oracles.i3_p(new)


# --- pt-trace --------------------------------------------------------------------------------------------------------------


class ScheduleTrace(RuleBasedStateMachine):
    """Long runs, mostly of independent articulations, so that boxes reach the cap; every outcome and every order."""

    def __init__(self) -> None:
        super().__init__()
        self.progress = LearnerProgress(LEARNER)
        self.counter = 0
        self.hours = 0

    def _apply(self, outcome: Outcome, hours: float, concept: str = "c-modus-ponens") -> None:
        self.counter += 1
        self.progress, _ = self.progress.apply_evidence(evidence(f"evt-{self.counter:03d}", outcome, concept=concept, hours=hours))

    @rule(gap=st.integers(1, 30))
    def independent_later(self, gap: int) -> None:
        self.hours += gap
        self._apply(IND, self.hours)

    @rule(gap=st.integers(1, 30))
    def independent_later_again(self, gap: int) -> None:
        self.hours += gap
        self._apply(IND, self.hours)

    @rule(outcome=st.sampled_from([U, S, X]), gap=st.integers(1, 30))
    def other_outcome_later(self, outcome: Outcome, gap: int) -> None:
        self.hours += gap
        self._apply(outcome, self.hours)

    @rule(hours=HOURS, outcome=st.sampled_from(OUTCOMES))
    def any_outcome_at_any_time(self, hours: float, outcome: Outcome) -> None:
        self._apply(outcome, hours)

    @rule(hours=HOURS, outcome=st.sampled_from(OUTCOMES))
    def another_concept_at_any_time(self, hours: float, outcome: Outcome) -> None:
        self._apply(outcome, hours, concept="c-fallacy")

    @invariant()
    def p_holds(self) -> None:
        assert oracles.i3_p(self.progress) and oracles.j1(self.progress)
        for concept in self.progress.concepts.values():
            assert 1 <= concept.box <= 5


TestScheduleTrace = ScheduleTrace.TestCase
TestScheduleTrace.pytestmark = [pytest.mark.invariant("LRN-I3", "pt-trace")]


# --- unit ------------------------------------------------------------------------------------------------------------------


@pytest.mark.invariant("LRN-I3", "unit")
def test_six_independent_articulations_stay_in_box_five() -> None:
    state = progress_of(*[independent(f"evt-{n}", n) for n in range(1, 7)])
    assert state.concept("c-modus-ponens").box == 5 and oracles.i3_p(state)


@pytest.mark.invariant("LRN-I3", "unit")
@pytest.mark.parametrize("articulations,box,days", [(0, 1, 0), (1, 2, 1), (2, 3, 2), (3, 4, 4), (4, 5, 7), (5, 5, 7)])
def test_the_interval_of_each_box(articulations: int, box: int, days: int) -> None:
    # a supported record first meets the concept (box 1); then `articulations` independent ones move it up, to box 5 at most
    state = progress_of(supported("evt-first", 0), *[independent(f"evt-{n}", n) for n in range(1, articulations + 1)])
    concept = state.concept("c-modus-ponens")
    assert (concept.box, concept.next_at - concept.last_at) == (box, timedelta(days=days))


@pytest.mark.invariant("LRN-I3", "unit")
def test_an_explanation_returns_a_concept_to_box_one_and_makes_it_due_at_once() -> None:
    state = progress_of(*[independent(f"evt-{n}", n) for n in range(1, 6)], explained("evt-9", 9))
    concept = state.concept("c-modus-ponens")
    assert concept.box == 1 and concept.next_at == at(9)


@pytest.mark.invariant("LRN-I3", "unit")
def test_a_supported_or_an_unverified_record_keeps_the_box_but_moves_the_schedule() -> None:
    state = progress_of(*[independent(f"evt-{n}", n) for n in range(1, 4)])
    before = state.concept("c-modus-ponens")
    for outcome in (S, U):
        after, _ = state.apply_evidence(evidence("evt-later", outcome, hours=10))
        concept = after.concept("c-modus-ponens")
        assert concept.box == before.box == 4 and concept.last_at == at(10)
        assert concept.next_at == at(10) + timedelta(days=4)


@pytest.mark.invariant("LRN-I3", "unit")
def test_the_schedule_follows_the_last_record_in_canonical_order_not_the_last_to_arrive() -> None:
    state = progress_of(independent("evt-2", 5), independent("evt-1", 1))  # the earlier record arrives last
    concept = state.concept("c-modus-ponens")
    assert concept.last_at == at(5) and concept.next_at == at(5) + timedelta(days=oracles.INTERVAL_DAYS[concept.box])
