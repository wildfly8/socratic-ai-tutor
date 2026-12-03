"""The due-review query and the progress view through the application layer (FR-LRN-4; LRN-I3 integration): what `001-tutoring`'s
lesson assembly reads, over the in-memory store with a fake child gate."""

from __future__ import annotations

from datetime import timedelta

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

from socratic_ai_tutor.progress.application.queries import ProgressQueries
from socratic_ai_tutor.progress.contracts import ItemRef, ProgressView, WordProgress
from socratic_ai_tutor.progress.domain.evidence import Outcome
from socratic_ai_tutor.shared.clock import ManualClock
from tests.integration.progress.fakes import DELETED, NONE, REVOKED
from tests.integration.progress.harness import World, evidence_row, run
from tests.property.progress import oracles
from tests.property.progress.strategies import BASE, LEARNER, at, evidence_lists, intro, recall

I = Outcome.INDEPENDENT


async def seed(world: World, *records, learner: str = LEARNER) -> None:
    for record in records:
        await world.consumer.handle(evidence_row(record, learner=learner))


def queries(world: World, hours: float) -> ProgressQueries:
    clock = ManualClock(BASE)
    clock.advance(hours * 3600)
    return ProgressQueries(world.uow, clock)


@pytest.mark.invariant("LRN-I3", "integration")
def test_the_due_reviews_are_the_words_whose_next_review_time_has_come_most_overdue_first_at_most_two() -> None:
    async def scenario() -> None:
        world = World()
        await seed(world, intro("evt-1", 0, item="item-dog"), intro("evt-2", 1, item="item-calm"), intro("evt-3", 2, item="item-brave"),
                   recall("evt-4", I, 3, item="item-moon"))  # moon: box 2, due at hour 27
        assert await queries(world, 2).due_reviews(LEARNER) == [ItemRef("item-dog", 1), ItemRef("item-calm", 1)]
        assert await queries(world, 2).due_reviews(LEARNER, 3) == [ItemRef("item-dog", 1), ItemRef("item-calm", 1), ItemRef("item-brave", 1)]
        assert await queries(world, 2).due_reviews(LEARNER, 0) == []
        assert [r.item_id for r in await queries(world, 100).due_reviews(LEARNER, 10)] == ["item-dog", "item-calm", "item-brave", "item-moon"]

    run(scenario())


@pytest.mark.invariant("LRN-I3", "integration")
def test_a_word_is_due_at_the_very_time_and_not_before() -> None:
    async def scenario() -> None:
        world = World()
        await seed(world, intro("evt-1", 0), recall("evt-2", I, 1))  # box 2: next review one day after hour 1
        assert await queries(world, 24.99).due_reviews(LEARNER) == []
        assert await queries(world, 25).due_reviews(LEARNER) == [ItemRef("item-brave", 1)]

    run(scenario())


@pytest.mark.invariant("LRN-I3", "integration")
def test_the_item_version_is_the_one_the_child_last_met() -> None:
    async def scenario() -> None:
        world = World()
        await seed(world, intro("evt-1", 0, version=1), recall("evt-2", I, 1, version=4))
        assert await queries(world, 100).due_reviews(LEARNER) == [ItemRef("item-brave", 4)]

    run(scenario())


@pytest.mark.invariant("LRN-I3", "integration")
def test_a_learner_with_no_progress_has_nothing_due_and_an_empty_view() -> None:
    async def scenario() -> None:
        world = World()
        assert await queries(world, 100).due_reviews("child-synthetic-9") == []
        assert await queries(world, 100).progress_view("child-synthetic-9") == ProgressView("child-synthetic-9", ())

    run(scenario())


@pytest.mark.invariant("LRN-I3", "integration")
@pytest.mark.parametrize("status", [REVOKED, DELETED, NONE])
def test_nothing_is_served_for_a_learner_whose_consent_is_not_active(status: str) -> None:
    async def scenario() -> None:
        world = World()
        await seed(world, intro("evt-1", 0))
        await world.gate.change(LEARNER, status=status)
        assert await queries(world, 100).due_reviews(LEARNER) == []
        assert await queries(world, 100).progress_view(LEARNER) == ProgressView(LEARNER, ())

    run(scenario())


@pytest.mark.invariant("LRN-I3", "integration")
def test_the_queries_read_one_snapshot_and_take_neither_lock_nor_write() -> None:
    async def scenario() -> None:
        world = World()
        await seed(world, intro("evt-1", 0))
        locks = world.gate.share_locks_taken
        await queries(world, 100).due_reviews(LEARNER)
        await queries(world, 100).progress_view(LEARNER)
        assert world.gate.share_locks_taken == locks  # read-only transactions: no share lock
        async with world.store.begin(LEARNER, read_only=True) as tx:
            with pytest.raises(Exception, match="read-only"):
                await tx.save(await tx.load())

    run(scenario())


@pytest.mark.invariant("LRN-I3", "integration")
def test_the_progress_view_lists_every_word_with_its_state_box_and_schedule() -> None:
    async def scenario() -> None:
        world = World()
        await seed(world, intro("evt-1", 0), recall("evt-2", I, 1, session="sess-1"), recall("evt-3", I, 25, session="sess-2"),
                   intro("evt-4", 2, item="item-calm", version=2))
        view = await queries(world, 100).progress_view(LEARNER)
        assert view == ProgressView(LEARNER, (
            WordProgress("item-brave", 1, "Mastered", 3, at(25), at(25) + timedelta(days=2)),
            WordProgress("item-calm", 2, "Introduced", 1, at(2), at(2))))
        assert view.met() == {"item-brave", "item-calm"} and view.mastered() == {"item-brave"}
        assert view.word("item-calm").state == "Introduced" and view.word("item-dog") is None

    run(scenario())


@pytest.mark.invariant("LRN-I3", "integration")
@settings(max_examples=40)
@given(evidence_lists(max_size=8), st.sampled_from([0, 5, 30, 55, 80, 200]))
def test_the_due_query_returns_exactly_the_words_with_a_next_review_time_not_after_now(records, hours: float) -> None:
    async def scenario() -> None:
        world = World()
        await seed(world, *records)
        by_item = oracles.records_by_item(await world.progress())
        expected = sorted((oracles.expected_word(group)["next_at"], item) for item, group in by_item.items())
        due = [item for next_at, item in expected if next_at <= at(hours)]
        got = await queries(world, hours).due_reviews(LEARNER, 100)
        assert [r.item_id for r in got] == due

    run(scenario())
