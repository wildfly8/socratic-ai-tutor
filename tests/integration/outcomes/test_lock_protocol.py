"""The locks that every service takes, in what order and in what mode (specs/008-outcomes invariants.md A3; ports.py, `OutcomesTransaction`): the register
first and then a child, never the other way round; a child's lock *shared* by a lesson's start reading the held-out set and *exclusive* by everything that
writes for the child, an administration, the delay-window job and the consumers. OUT-P1 S1 and OUT-I4 S3 stand on exactly this: the job takes the child's
lock exclusively, so a start that holds it shared either finishes first or waits, and an administration reads the exposure index under the lock that keeps
a lesson from starting. A store that records the locks is run through every use case, so that a service that took the wrong one fails here, whatever the
timing of the tests that race them. Synthetic data only."""

from __future__ import annotations

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from datetime import timedelta
from typing import Any

import pytest

from socratic_ai_tutor.outcomes.adapters.memory import InMemoryOutcomesStore
from socratic_ai_tutor.outcomes.application.exposure import Handled, LifecycleDelivery
from socratic_ai_tutor.outcomes.domain import assessment as A
from socratic_ai_tutor.outcomes.domain.owner import OwnerAction
from socratic_ai_tutor.outcomes.domain.schedule import AssessmentKind
from tests.integration.outcomes.harness import DELAYED_DAY, PRE_DAY, World, child, ready, run
from tests.integration.outcomes.pilot import WINDOW_DAY
from tests.property.outcomes.strategies import at, owner

REGISTER = ("register",)


def shared(who: str) -> tuple[str, str, bool]:
    return ("child", who, False)


def exclusive(who: str) -> tuple[str, str, bool]:
    return ("child", who, True)


class RecordingTransaction:
    """A transaction that says which lock it was asked for and does everything else as the in-memory one does."""

    def __init__(self, inner: Any, calls: list[tuple]) -> None:
        self._inner, self._calls = inner, calls

    async def lock_register(self) -> None:
        self._calls.append(REGISTER)
        await self._inner.lock_register()

    async def lock_child(self, child_id: str, *, exclusive: bool) -> None:
        self._calls.append(("child", child_id, exclusive))
        await self._inner.lock_child(child_id, exclusive=exclusive)

    def __getattr__(self, name: str) -> Any:
        return getattr(self._inner, name)


class RecordingStore(InMemoryOutcomesStore):
    def __init__(self) -> None:
        super().__init__()
        self.calls: list[tuple] = []

    @asynccontextmanager
    async def begin(self) -> AsyncIterator[Any]:  # type: ignore[override]
        async with super().begin() as inner:
            yield RecordingTransaction(inner, self.calls)

    async def locks_of(self, awaitable: Any) -> list[tuple]:
        """The locks that one use case took, in order."""
        self.calls.clear()
        await awaitable
        return list(self.calls)


@pytest.mark.invariant("OUT-I3", "integration")
def test_the_register_is_locked_for_what_changes_it_and_a_child_is_locked_exclusively_by_everything_that_writes_for_the_child() -> None:
    async def scenario() -> None:
        store = RecordingStore()
        world = World(store=store)
        await world.protocol.draft(world.content)
        await world.protocol.lock(owner(OwnerAction.LOCK_PROTOCOL))
        assert await store.locks_of(world.enrollment.open_register()) == [REGISTER]
        for n in (1, 2, 3):
            assert await store.locks_of(world.enrollment.enroll(
                child(n), age_months=60, placement_ok=True, stratum="typical", assent_at=world.clock.now(),
                word=owner(OwnerAction.ENROLL))) == [REGISTER, exclusive(child(n))]  # the register first, then the child, never the other way round
        assert await store.locks_of(world.enrollment.withdraw(child(3), "guardian")) == [REGISTER]
        assert await store.locks_of(world.enrollment.register()) == []  # a read takes none
        assert await store.locks_of(world.protocol.current()) == []

    run(scenario())


@pytest.mark.invariant("OUT-P1", "integration")
def test_a_lessons_start_holds_the_childs_lock_shared_and_the_delay_window_job_holds_it_exclusively() -> None:
    """S1 of OUT-P1: the start's read of the held-out set shares the lock (many starts at once), and the job's exclusive hold waits for them all."""
    async def scenario() -> None:
        store = RecordingStore()
        world = World(store=store)
        await ready(world, 2)
        assert await store.locks_of(world.held_out.held_out(child(1))) == [shared(child(1))]
        async with world.store.begin() as tx:  # a start that has its own transaction takes the same lock and keeps it until the transaction ends
            store.calls.clear()
            await world.held_out.held_out_in(tx, child(2))
            assert store.calls == [shared(child(2))]
        assert world.sync_held_out is not None
        store.calls.clear()
        assert world.sync_held_out.held_out(child(2)) and store.calls == []  # the in-memory synchronous port opens no transaction and takes no lock
        world.go_to(WINDOW_DAY)
        assert await store.locks_of(world.window.run_for(child(1))) == [REGISTER, exclusive(child(1))]  # it opens the window under both
        assert await store.locks_of(world.window.run_for(child(1))) == [REGISTER, exclusive(child(1))]  # and takes them to find that it is open already
        assert await store.locks_of(world.window.run_for("child-stranger")) == [REGISTER, exclusive("child-stranger")]
        results = await store.locks_of(world.window.run_all())  # the list is read in a transaction of its own, then one transaction for each child
        assert results == [REGISTER, exclusive(child(1)), REGISTER, exclusive(child(2))]
        assert await store.locks_of(world.enrollment.complete(child(1))) == [REGISTER]

    run(scenario())


@pytest.mark.invariant("OUT-I4", "integration")
def test_an_administration_locks_the_child_exclusively_and_the_end_of_a_test_locks_the_register_first_because_it_may_complete_the_enrollment() -> None:
    async def scenario() -> None:
        store = RecordingStore()
        world = World(store=store)
        await ready(world, 1)
        world.go_to(PRE_DAY)
        who = child(1)
        session = await store.locks_of(world.assessment.begin(who, AssessmentKind.PRE))
        assert session == [exclusive(who)]
        opened = [s for s in world.store.logs if s.startswith("assessment:")]
        assert len(opened) == 1
        session_id = opened[0].rsplit(":", 1)[-1]
        assert await store.locks_of(world.assessment.prompt(who, session_id)) == [exclusive(who)]
        assert await store.locks_of(world.assessment.repeat(who, session_id)) == [exclusive(who)]
        assert await store.locks_of(world.assessment.respond(who, session_id, outcome=A.Outcome.NO_RESPONSE)) == [exclusive(who)]
        assert await store.locks_of(world.assessment.withdraw(who, session_id)) == [exclusive(who)]
        again = await world.assessment.begin(who, AssessmentKind.PRE)
        for _ in again.items:
            world.clock.advance(10)
            await world.assessment.prompt(who, again.session_id)
            await world.assessment.respond(who, again.session_id, outcome=A.Outcome.NO_RESPONSE)
        assert await store.locks_of(world.assessment.end(who, again.session_id)) == [REGISTER, exclusive(who)]

    run(scenario())


def test_the_consumer_the_offers_and_the_surveys_lock_the_child_exclusively_and_the_register_not_at_all() -> None:
    async def scenario() -> None:
        store = RecordingStore()
        world = World(store=store)
        await ready(world, 2)
        who = child(1)
        started = LifecycleDelivery("tutoring.lifecycle", "evt-1", who, "lesson-1", "SessionStarted@v1", at(days=3), {
            "plan": {"objectives": [{"item_ref": {"item_id": "w-00", "version": 1}}], "steps": []}, "held_out_refs": []})
        reply = None

        async def deliver() -> None:
            nonlocal reply
            reply = await world.consumer.handle(started)

        assert await store.locks_of(deliver()) == [exclusive(who)] and reply.handled is Handled.APPLIED
        stranger = LifecycleDelivery("tutoring.lifecycle", "evt-2", "child-stranger", "lesson-2", "SessionStarted@v1", at(days=3), started.payload)
        assert await store.locks_of(world.consumer.handle(stranger)) == [exclusive("child-stranger")]  # it looks, finds nobody and writes nothing
        ignored = LifecycleDelivery("tutoring.lifecycle", "evt-3", who, "lesson-1", "SessionPaused@v1", at(days=3), {})
        assert await store.locks_of(world.consumer.handle(ignored)) == []  # a delivery that is dropped before it is read takes no lock
        closed = LifecycleDelivery("tutoring.lifecycle", "evt-4", who, "lesson-1", "SessionClosed@v1", at(days=3, hours=1), {"status": "Completed"})
        assert await store.locks_of(world.consumer.handle(closed)) == [exclusive(who)]  # the lesson is over: the delayed test may be given a week later
        end = {"satisfaction": 5, "would_continue": True, "recommend": 10, "price_too_cheap": 2000, "price_cheap": 5000, "price_expensive": 15000,
               "price_too_expensive": 30000, "outside_exposure": False}
        assert await store.locks_of(world.surveys.submit(who, "end", end)) == [exclusive(who)]
        # a family that completed the pilot, for the offer
        world.go_to(WINDOW_DAY)
        await world.window.run_for(who)
        world.go_to(DELAYED_DAY)
        session = await world.assessment.begin(who, AssessmentKind.DELAYED)
        for _ in session.items:
            world.clock.advance(10)
            await world.assessment.prompt(who, session.session_id)
            await world.assessment.respond(who, session.session_id, outcome=A.Outcome.NO_RESPONSE)
        assert (await world.assessment.end(who, session.session_id)).status is A.Status.ENDED  # the family has completed the pilot
        word_offer, word_import = owner(OwnerAction.RECORD_OFFER), owner(OwnerAction.IMPORT_ACCEPTANCE)
        assert await store.locks_of(world.offers.record_offer(who, "terms-1", word_offer)) == [exclusive(who)]
        assert (await world.offers.offer_of(who)) is not None  # recorded, not refused for want of a completed family
        assert await store.locks_of(world.offers.import_acceptance(who, "billing-1", world.clock.now() + timedelta(days=1), word_import)) == [exclusive(who)]
        assert await store.locks_of(world.offers.import_decline(who, world.clock.now(), word_import)) == [exclusive(who)]  # refused: it still held the lock
        assert await store.locks_of(world.offers.expire_due()) == [exclusive(who)]  # one lock for each offer there is
        assert await store.locks_of(world.offers.offer_of(who)) == []

    run(scenario())
