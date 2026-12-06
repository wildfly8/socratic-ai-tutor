"""The locks that every service takes, in what order and in what mode (specs/008-outcomes invariants.md A3; ports.py, `OutcomesTransaction`): the register
first and then a learner, never the other way round; a learner's lock *shared* by a lesson's start reading the held-out set and *exclusive* by everything that
writes for the learner, an administration, the delay-window job and the consumers. OUT-P1 S1 and OUT-I4 S3 stand on exactly this: the job takes the learner's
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
from tests.integration.outcomes.harness import DELAYED_DAY, PRE_DAY, World, person, ready, run
from tests.integration.outcomes.pilot import WINDOW_DAY
from tests.integration.outcomes.test_exposure_consumer import closed as lifecycle_closed
from tests.integration.outcomes.test_exposure_consumer import started as lifecycle_started
from tests.property.outcomes.strategies import at, owner

REGISTER = ("register",)


def shared(who: str) -> tuple[str, str, bool]:
    return ("learner", who, False)


def exclusive(who: str) -> tuple[str, str, bool]:
    return ("learner", who, True)


class RecordingTransaction:
    """A transaction that says which lock it was asked for and does everything else as the in-memory one does."""

    def __init__(self, inner: Any, calls: list[tuple]) -> None:
        self._inner, self._calls = inner, calls

    async def lock_register(self) -> None:
        self._calls.append(REGISTER)
        await self._inner.lock_register()

    async def lock_learner(self, learner_id: str, *, exclusive: bool) -> None:
        self._calls.append(("learner", learner_id, exclusive))
        await self._inner.lock_learner(learner_id, exclusive=exclusive)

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
def test_the_register_is_locked_for_what_changes_it_and_a_learner_is_locked_exclusively_by_everything_that_writes_for_the_learner() -> None:
    async def scenario() -> None:
        store = RecordingStore()
        world = World(store=store)
        await world.protocol.draft(world.content)
        await world.protocol.lock(owner(OwnerAction.LOCK_PROTOCOL))
        assert await store.locks_of(world.enrollment.open_register()) == [REGISTER]
        for n in (1, 2, 3):
            assert await store.locks_of(world.enrollment.enroll(
                person(n), placement_ok=True, stratum="typical", assent_at=None,
                word=owner(OwnerAction.ENROLL))) == [REGISTER, exclusive(person(n))]  # the register first, then the learner, never the other way round
        assert await store.locks_of(world.enrollment.withdraw(person(3), "learner_stopped")) == [REGISTER]
        assert await store.locks_of(world.enrollment.register()) == []  # a read takes none
        assert await store.locks_of(world.protocol.current()) == []

    run(scenario())


@pytest.mark.invariant("OUT-P1", "integration")
def test_a_lessons_start_holds_the_learners_lock_shared_and_the_delay_window_job_holds_it_exclusively() -> None:
    """S1 of OUT-P1: the start's read of the held-out set shares the lock (many starts at once), and the job's exclusive hold waits for them all."""
    async def scenario() -> None:
        store = RecordingStore()
        world = World(store=store)
        await ready(world, 2)
        assert await store.locks_of(world.held_out.held_out(person(1))) == [shared(person(1))]
        async with world.store.begin() as tx:  # a start that has its own transaction takes the same lock and keeps it until the transaction ends
            store.calls.clear()
            await world.held_out.held_out_in(tx, person(2))
            assert store.calls == [shared(person(2))]
        assert world.sync_held_out is not None
        store.calls.clear()
        assert world.sync_held_out.held_out(person(2)) and store.calls == []  # the in-memory synchronous port opens no transaction and takes no lock
        world.go_to(WINDOW_DAY)
        assert await store.locks_of(world.window.run_for(person(1))) == [REGISTER, exclusive(person(1))]  # it opens the window under both
        assert await store.locks_of(world.window.run_for(person(1))) == [REGISTER, exclusive(person(1))]  # and takes them to find that it is open already
        assert await store.locks_of(world.window.run_for("learner-stranger")) == [REGISTER, exclusive("learner-stranger")]
        results = await store.locks_of(world.window.run_all())  # the list is read in a transaction of its own, then one transaction for each learner
        assert results == [REGISTER, exclusive(person(1)), REGISTER, exclusive(person(2))]
        assert await store.locks_of(world.enrollment.complete(person(1))) == [REGISTER]

    run(scenario())


@pytest.mark.invariant("OUT-I4", "integration")
def test_an_administration_locks_the_learner_exclusively_and_the_end_of_a_test_locks_the_register_first_because_it_may_complete_the_enrollment() -> None:
    async def scenario() -> None:
        store = RecordingStore()
        world = World(store=store)
        await ready(world, 1)
        world.go_to(PRE_DAY)
        who = person(1)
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


def test_the_consumer_the_offers_and_the_surveys_lock_the_learner_exclusively_and_the_register_not_at_all() -> None:
    async def scenario() -> None:
        store = RecordingStore()
        world = World(store=store)
        await ready(world, 2)
        who = person(1)
        started = lifecycle_started("evt-1", who, "lesson-1", when=at(days=3), held=())
        reply = None

        async def deliver() -> None:
            nonlocal reply
            reply = await world.consumer.handle(started)

        assert await store.locks_of(deliver()) == [exclusive(who)] and reply.handled is Handled.APPLIED
        stranger = lifecycle_started("evt-2", "learner-stranger", "lesson-2", when=at(days=3), held=())
        assert await store.locks_of(world.consumer.handle(stranger)) == [exclusive("learner-stranger")]  # it looks, finds nobody and writes nothing
        ignored = LifecycleDelivery("tutoring.lifecycle", "evt-3", who, "lesson-1", "SessionPaused@v2", at(days=3), {"reason": "Disconnected"})
        assert await store.locks_of(world.consumer.handle(ignored)) == []  # a delivery that is dropped before it is read takes no lock
        closing = lifecycle_closed("evt-4", who, "lesson-1", when=at(days=3, hours=1))
        assert await store.locks_of(world.consumer.handle(closing)) == [exclusive(who)]  # the lesson is over: the delayed test may be given a week later
        end = {"satisfaction": 5, "would_continue": True, "recommend": 10, "outside_exposure": False}  # no price is asked (OUT-D12)
        assert await store.locks_of(world.surveys.submit(who, "end", end)) == [exclusive(who)]
        # a learner who completed the pilot, for the offer record (dormant: nothing in the pilot makes an offer)
        world.go_to(WINDOW_DAY)
        await world.window.run_for(who)
        world.go_to(DELAYED_DAY)
        session = await world.assessment.begin(who, AssessmentKind.DELAYED)
        for _ in session.items:
            world.clock.advance(10)
            await world.assessment.prompt(who, session.session_id)
            await world.assessment.respond(who, session.session_id, outcome=A.Outcome.NO_RESPONSE)
        assert (await world.assessment.end(who, session.session_id)).status is A.Status.ENDED  # the learner has completed the pilot
        word_offer, word_import = owner(OwnerAction.RECORD_OFFER), owner(OwnerAction.IMPORT_ACCEPTANCE)
        assert await store.locks_of(world.offers.record_offer(who, "terms-1", word_offer)) == [exclusive(who)]
        assert (await world.offers.offer_of(who)) is not None  # recorded, not refused for want of a completed learner
        assert await store.locks_of(world.offers.import_acceptance(who, "billing-1", world.clock.now() + timedelta(days=1), word_import)) == [exclusive(who)]
        assert await store.locks_of(world.offers.import_decline(who, world.clock.now(), word_import)) == [exclusive(who)]  # refused: it still held the lock
        assert await store.locks_of(world.offers.expire_due()) == [exclusive(who)]  # one lock for each offer there is
        assert await store.locks_of(world.offers.offer_of(who)) == []

    run(scenario())
