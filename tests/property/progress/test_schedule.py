"""LRN-I3: schedule well-formedness (specs/002-learner-progress invariants.md).

For every word with evidence, the box lies in 1..5 and the next review time is the last evidence time plus the box's interval;
an unseen word has no box and no schedule. J = P: the snapshots generated for `pt-step` satisfy only that, whatever their
other fields say.
"""

from __future__ import annotations

from datetime import date, timedelta

import pytest
from hypothesis import given
from hypothesis import strategies as st
from hypothesis.stateful import RuleBasedStateMachine, invariant, rule

from socratic_ai_tutor.progress.domain.evidence import Evidence, Kind, Outcome
from socratic_ai_tutor.progress.domain.progress import LearnerProgress
from socratic_ai_tutor.progress.domain.word import UNSEEN, LastRecall, WordSnapshot, WordState, step
from tests.property.progress import oracles
from tests.property.progress.strategies import (
    HOURS,
    LEARNER,
    SESSIONS,
    at,
    evidence,
    evidence_records,
    j1_progresses,
    progress_of,
    recall,
)

I, U, S, F = Outcome.INDEPENDENT, Outcome.UNVERIFIED, Outcome.SUPPORTED, Outcome.FAILED


@st.composite
def schedule_snapshots(draw) -> WordSnapshot:
    """A word snapshot that satisfies P of LRN-I3 and nothing else: every box, every state and arbitrary history fields."""
    if draw(st.integers(0, 6)) == 0:
        return UNSEEN
    box = draw(st.integers(1, 5))
    last_at = at(draw(st.integers(0, 200)))
    sessions = frozenset(draw(st.lists(st.sampled_from(SESSIONS), max_size=3)))
    days = frozenset(date(2027, 1, 18) + timedelta(days=n) for n in draw(st.lists(st.integers(0, 4), max_size=3)))
    return WordSnapshot(
        state=draw(st.sampled_from([WordState.INTRODUCED, WordState.PRACTICING, WordState.MASTERED])), box=box,
        last_at=last_at, next_at=last_at + timedelta(days=oracles.INTERVAL_DAYS[box]),
        indep_sessions=sessions, indep_days=days, last_recall=draw(st.none() | st.sampled_from(list(LastRecall))),
        last_key=(last_at, "evt-old"), last_version=draw(st.integers(1, 3)))


# --- pt-init ---------------------------------------------------------------------------------------------------------------


@pytest.mark.invariant("LRN-I3", "pt-init")
@given(st.text(alphabet="abcdef0123456789-", min_size=1, max_size=12))
def test_the_initial_state_has_no_box_and_no_schedule(learner_id: str) -> None:
    state = LearnerProgress(learner_id)
    assert oracles.i3_p(state) and dict(state.words) == {}
    assert oracles.snapshot_i3(UNSEEN)


# --- pt-step ---------------------------------------------------------------------------------------------------------------


@pytest.mark.invariant("LRN-I3", "pt-step")
@given(schedule_snapshots(), evidence_records())
def test_one_step_of_the_fold_preserves_p_from_any_snapshot_that_satisfies_it(word: WordSnapshot, record: Evidence) -> None:
    assert oracles.snapshot_i3(word)
    after = step(word, record)
    assert oracles.snapshot_i3(after), (word, record, after)
    assert after.state is not WordState.UNSEEN and after.last_at == record.occurred_at


@pytest.mark.invariant("LRN-I3", "pt-step")
@given(schedule_snapshots(), st.sampled_from([I, U, S, F]), HOURS)
def test_every_box_and_every_recall_outcome_leads_to_a_well_formed_box(word: WordSnapshot, outcome: Outcome, hours: float) -> None:
    record = evidence("evt-new", Kind.RECALL, outcome, hours=hours)
    after = step(word, record)
    assert after.box in (1, 2, 3, 4, 5) and after.next_at == after.last_at + timedelta(days=oracles.INTERVAL_DAYS[after.box])
    if word.box is None:  # a word met for the first time through a recall starts in box 1, and an independent recall moves it up
        assert after.box == (2 if outcome is I else 1)
    elif outcome is I:
        assert after.box == min(word.box + 1, 5)
    elif outcome is F:
        assert after.box == 1
    else:
        assert after.box == word.box


@pytest.mark.invariant("LRN-I3", "pt-step")
@given(j1_progresses(), evidence_records())
def test_applying_a_record_to_a_learner_preserves_p(state: LearnerProgress, record: Evidence) -> None:
    assert oracles.i3_p(state)
    new, _ = state.apply_evidence(record)
    assert oracles.i3_p(new)


# --- pt-trace --------------------------------------------------------------------------------------------------------------


class ScheduleTrace(RuleBasedStateMachine):
    """Long runs, mostly of independent recalls, so that boxes reach the cap; every recall outcome and every order."""

    def __init__(self) -> None:
        super().__init__()
        self.progress = LearnerProgress(LEARNER)
        self.counter = 0
        self.hours = 0

    def _apply(self, kind: Kind, outcome: Outcome, hours: float) -> None:
        self.counter += 1
        self.progress, _ = self.progress.apply_evidence(
            evidence(f"evt-{self.counter:03d}", kind, outcome, hours=hours))

    @rule(gap=st.integers(1, 30))
    def independent_recall_later(self, gap: int) -> None:
        self.hours += gap
        self._apply(Kind.RECALL, I, self.hours)

    @rule(gap=st.integers(1, 30))
    def independent_recall_later_again(self, gap: int) -> None:
        self.hours += gap
        self._apply(Kind.RECALL, I, self.hours)

    @rule(outcome=st.sampled_from([U, S, F]), gap=st.integers(1, 30))
    def other_recall_later(self, outcome: Outcome, gap: int) -> None:
        self.hours += gap
        self._apply(Kind.RECALL, outcome, self.hours)

    @rule(hours=HOURS, outcome=st.sampled_from([I, U, S, F]))
    def recall_at_any_time(self, hours: float, outcome: Outcome) -> None:
        self._apply(Kind.RECALL, outcome, hours)

    @rule(hours=HOURS)
    def introduction_at_any_time(self, hours: float) -> None:
        self._apply(Kind.INTRODUCTION, Outcome.ANSWERED, hours)

    @invariant()
    def p_holds(self) -> None:
        assert oracles.i3_p(self.progress) and oracles.j1(self.progress)
        for word in self.progress.words.values():
            assert 1 <= word.box <= 5


TestScheduleTrace = ScheduleTrace.TestCase
TestScheduleTrace.pytestmark = [pytest.mark.invariant("LRN-I3", "pt-trace")]


# --- unit ------------------------------------------------------------------------------------------------------------------


@pytest.mark.invariant("LRN-I3", "unit")
def test_six_independent_recalls_stay_in_box_five() -> None:
    state = progress_of(*[recall(f"evt-{n}", I, n) for n in range(1, 7)])
    assert state.word("item-brave").box == 5 and oracles.i3_p(state)


@pytest.mark.invariant("LRN-I3", "unit")
@pytest.mark.parametrize("recalls,box,days", [(0, 1, 0), (1, 2, 1), (2, 3, 2), (3, 4, 4), (4, 5, 7), (5, 5, 7)])
def test_the_interval_of_each_box(recalls: int, box: int, days: int) -> None:
    # a supported recall first meets the word (box 1); then `recalls` independent recalls move it up, to box 5 at most
    state = progress_of(recall("evt-first", S, 0), *[recall(f"evt-{n}", I, n) for n in range(1, recalls + 1)])
    word = state.word("item-brave")
    assert (word.box, word.next_at - word.last_at) == (box, timedelta(days=days))


@pytest.mark.invariant("LRN-I3", "unit")
def test_a_failed_recall_returns_a_word_to_box_one_and_makes_it_due_at_once() -> None:
    state = progress_of(*[recall(f"evt-{n}", I, n) for n in range(1, 6)], recall("evt-9", F, 9))
    word = state.word("item-brave")
    assert word.box == 1 and word.next_at == at(9)


@pytest.mark.invariant("LRN-I3", "unit")
def test_the_schedule_follows_the_last_record_in_canonical_order_not_the_last_to_arrive() -> None:
    state = progress_of(recall("evt-2", I, 5), recall("evt-1", I, 1))  # the earlier record arrives last
    word = state.word("item-brave")
    assert word.last_at == at(5) and word.next_at == at(5) + timedelta(days=oracles.INTERVAL_DAYS[word.box])
