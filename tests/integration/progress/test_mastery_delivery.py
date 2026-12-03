"""LRN-I2 through the application layer: mastery from deliveries of `001`'s events, in any order, with the grade that intake reads
(a doubtful answer is not independent recall: GS-ASR-04; two sessions on two days: GS-LEARN-03). Synthetic data only."""

from __future__ import annotations

import itertools

import pytest

from socratic_ai_tutor.progress.application.ports import Handled
from socratic_ai_tutor.progress.domain.evidence import Outcome
from socratic_ai_tutor.progress.domain.word import WordState
from tests.integration.progress.harness import World, evidence_row, run
from tests.property.progress import oracles
from tests.property.progress.strategies import intro, recall

I, U = Outcome.INDEPENDENT, Outcome.UNVERIFIED


async def state_after(*records) -> WordState:
    world = World()
    for record in records:
        await world.consumer.handle(evidence_row(record))
    state = await world.progress()
    assert oracles.j2(state) and oracles.i2_converse(state)
    return state.word("item-brave").state


@pytest.mark.invariant("LRN-I2", "integration")
def test_two_confident_recalls_in_two_sessions_on_two_days_master_the_word_whatever_the_delivery_order() -> None:
    async def scenario() -> None:
        records = [intro("e1", 0), recall("e2", I, 1, session="sess-1"), recall("e3", I, 25, session="sess-2")]
        for order in itertools.permutations(records):
            assert await state_after(*order) is WordState.MASTERED, [r.event_id for r in order]

    run(scenario())


@pytest.mark.invariant("LRN-I2", "integration")
def test_a_doubtful_grade_read_at_intake_never_counts_toward_mastery() -> None:
    async def scenario() -> None:
        records = [intro("e1", 0), recall("e2", I, 1, session="sess-1"), recall("e3", U, 25, session="sess-2")]
        for order in itertools.permutations(records):
            assert await state_after(*order) is WordState.PRACTICING, [r.event_id for r in order]
        world = World()  # the published event says Correct with a Doubtful grade and no hint: GS-ASR-04
        row = evidence_row(recall("e3", U, 25, session="sess-2"))
        assert row.payload["grade"] == "Doubtful" and row.payload["hint"] == 0 and row.payload["outcome"] == "Correct"
        assert (await world.consumer.handle(row)).handled is Handled.APPLIED
        assert (await world.progress()).evidence["e3"].evidence.outcome is U

    run(scenario())


@pytest.mark.invariant("LRN-I2", "integration")
def test_a_failed_recall_delivered_late_but_dated_last_demotes_the_word_and_a_later_independent_one_masters_it_again() -> None:
    async def scenario() -> None:
        base = [intro("e1", 0), recall("e2", I, 1, session="sess-1"), recall("e3", I, 25, session="sess-2")]
        failed = recall("e4", Outcome.FAILED, 49)
        again = recall("e5", I, 73, session="sess-3")
        assert await state_after(*base) is WordState.MASTERED
        assert await state_after(*base, failed) is WordState.PRACTICING
        assert await state_after(failed, *base) is WordState.PRACTICING  # delivered first, dated last
        assert await state_after(*base, failed, again) is WordState.MASTERED
        assert await state_after(again, failed, *reversed(base)) is WordState.MASTERED

    run(scenario())
