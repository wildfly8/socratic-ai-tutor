"""The exposure index's consumer: `tutoring.lifecycle` rows into the ledger, at least once and in any order, never for a child who is not in the
pilot or whose consent no longer covers research (specs/008-outcomes OUT-I4 A3; FAM-P1). In-memory store and a fake gate."""

from __future__ import annotations

import pytest

from socratic_ai_tutor.outcomes.application.exposure import (
    Closed,
    Dropped,
    Handled,
    Ignored,
    LifecycleDelivery,
    Started,
    decode_lifecycle,
)
from socratic_ai_tutor.outcomes.domain.exposure import SessionFact
from tests.integration.outcomes.harness import World, child, run
from tests.property.outcomes.strategies import at

CHILD_1 = child(1)
THIRD_DAY = at(days=3)
THIRD_DAY_LATER = at(days=3, hours=1)


def started(event_id="evt-1", learner=CHILD_1, session="lesson-7", *, when=THIRD_DAY, words=("w-00",), steps=("w-00", None), held=("w-03",),
            schema="SessionStarted@v1"):
    return LifecycleDelivery("tutoring.lifecycle", event_id, learner, session, schema, when, {
        "plan": {"objectives": [{"item_ref": {"item_id": w, "version": 1}, "kind": "new"} for w in words],
                 "steps": [{"kind": "elicit", "item_ref": {"item_id": s, "version": 1}} if s else {"kind": "narrate"} for s in steps]},
        "held_out_refs": [{"item_id": h, "version": 1} for h in held]})


def closed(event_id="evt-2", learner=CHILD_1, session="lesson-7", when=THIRD_DAY_LATER):
    return LifecycleDelivery("tutoring.lifecycle", event_id, learner, session, "SessionClosed@v1", when, {"status": "Completed", "active_s": 400})


async def ledger_of(world: World, who: str = CHILD_1):
    async with world.store.begin() as tx:
        return (await tx.ledger(who)).sessions


async def ready(world: World) -> None:
    await world.lock()
    await world.enroll_cohort(2)


def test_a_started_lesson_is_an_open_lesson_with_the_words_of_its_plan_and_the_held_out_set_frozen_into_it() -> None:
    async def scenario() -> None:
        world = World()
        await ready(world)
        assert (await world.consumer.handle(started())).handled is Handled.APPLIED
        assert await ledger_of(world) == (SessionFact("lesson-7", frozenset({"w-00"}), frozenset({"w-03"}), at(days=3)),)
        assert (await world.consumer.handle(closed())).handled is Handled.APPLIED
        assert (await ledger_of(world))[0].closed_at == at(days=3, hours=1)

    run(scenario())


def test_a_redelivery_a_conflicting_row_and_a_close_before_its_start_are_all_harmless() -> None:
    async def scenario() -> None:
        world = World()
        await ready(world)
        assert (await world.consumer.handle(closed())).handled is Handled.APPLIED  # the close first
        assert (await world.consumer.handle(started())).handled is Handled.APPLIED
        once = await ledger_of(world)
        assert once == (SessionFact("lesson-7", frozenset({"w-00"}), frozenset({"w-03"}), at(days=3), at(days=3, hours=1)),)
        for delivery in (started(), closed(), started(event_id="evt-9"), closed(event_id="evt-8")):
            assert (await world.consumer.handle(delivery)).handled is Handled.DUPLICATE
        assert (await world.consumer.handle(started(words=("w-01",)))).handled is Handled.CONFLICT  # the first record stands
        assert (await world.consumer.handle(closed(when=at(days=4)))).handled is Handled.CONFLICT
        assert await ledger_of(world) == once

    run(scenario())


def test_a_pause_and_a_resume_change_nothing_and_a_paused_lesson_stays_open() -> None:
    async def scenario() -> None:
        world = World()
        await ready(world)
        await world.consumer.handle(started())
        for schema in ("SessionPaused@v1", "SessionResumed@v1"):
            row = LifecycleDelivery("tutoring.lifecycle", "evt-p", child(1), "lesson-7", schema, at(days=3, hours=2), {"reason": "Disconnected"})
            assert (await world.consumer.handle(row)).handled is Handled.IGNORED
        assert (await ledger_of(world))[0].closed_at is None

    run(scenario())


def test_nothing_is_written_for_a_child_who_is_not_in_the_pilot_or_has_left_it_or_withdrew_research_consent() -> None:
    async def scenario() -> None:
        world = World()
        await ready(world)
        stranger = await world.consumer.handle(started(learner="child-stranger"))
        assert (stranger.handled, stranger.reason) == (Handled.DROPPED, "not_enrolled")
        world.gate.set(child(1), scopes=frozenset({"core"}))
        no_consent = await world.consumer.handle(started())
        assert (no_consent.handled, no_consent.reason) == (Handled.DROPPED, "research_consent_missing")
        world.gate.set(child(1), granted=False)
        assert (await world.consumer.handle(started())).reason == "research_consent_missing"
        world.gate.set(child(1))
        await world.enrollment.withdraw(child(2), "guardian")
        left = await world.consumer.handle(started(learner=child(2)))
        assert (left.handled, left.reason) == (Handled.DROPPED, "not_active")
        assert await ledger_of(world) == () and await ledger_of(world, child(2)) == ()
        assert world.consumer.counts["dropped"] == 4 and world.consumer.counts["dropped:not_enrolled"] == 1

    run(scenario())


@pytest.mark.parametrize("delivery, reason", [
    (LifecycleDelivery("tutoring.evidence", "e", child(1), "s", "SessionStarted@v1", at(), {}), "unknown_topic"),
    (LifecycleDelivery("tutoring.lifecycle", "e", "not an id", "s", "SessionStarted@v1", at(), {}), "malformed"),
    (LifecycleDelivery("tutoring.lifecycle", "e", child(1), "not an id", "SessionStarted@v1", at(), {}), "malformed"),
    (LifecycleDelivery("tutoring.lifecycle", "e", child(1), "s", "SessionStarted@v2", at(), {}), "unknown_schema"),
    (LifecycleDelivery("tutoring.lifecycle", "e", child(1), "s", "SessionStarted@v1", at(), "text"), "malformed"),
    (LifecycleDelivery("tutoring.lifecycle", "e", child(1), "s", "SessionStarted@v1", at(), {"plan": {"objectives": "no", "steps": []}}), "malformed"),
    (LifecycleDelivery("tutoring.lifecycle", "e", child(1), "s", "SessionStarted@v1", at(), {"plan": {"objectives": [{"item_ref": {"item_id": "not an id"}}], "steps": []}}), "malformed"),
    (LifecycleDelivery("tutoring.lifecycle", "e", child(1), "s", "SessionStarted@v1", at(), {"plan": {"objectives": [], "steps": [], }, "held_out_refs": "no"}), "malformed"),
    (LifecycleDelivery("tutoring.lifecycle", "e", child(1), "s", "SessionStarted@v1", at(), {"plan": {"objectives": [], "steps": []}, "held_out_refs": None}), "malformed"),
    (LifecycleDelivery("tutoring.lifecycle", "e", child(1), "s", "SessionStarted@v1", at(), {"plan": {"objectives": [], "steps": []}, "held_out_refs": 5}), "malformed"),
    (LifecycleDelivery("tutoring.lifecycle", "e", child(1), "s", "SessionStarted@v1", at(), {"plan": {"objectives": [], "steps": []}, "held_out_refs": [None]}), "malformed"),
    (LifecycleDelivery("tutoring.lifecycle", "e", child(1), "s", "SessionStarted@v1", at(),
                       {"plan": {"objectives": [], "steps": []}, "held_out_refs": [{"item_id": "not an id", "version": 1}]}), "malformed"),
])
def test_a_row_that_is_not_one_of_ours_is_dropped_with_a_reason_that_does_not_quote_it(delivery, reason) -> None:
    async def scenario() -> None:
        world = World()
        await ready(world)
        result = await world.consumer.handle(delivery)
        assert (result.handled, result.reason) == (Handled.DROPPED, reason)

    run(scenario())


def test_the_decoder_reads_the_plans_words_from_objectives_and_steps_and_the_concealed_words_from_the_held_out_refs() -> None:
    row = started(words=("w-00", "w-01"), steps=("w-01", "w-02", None), held=("w-04", "w-05"))
    assert decode_lifecycle(row) == Started(frozenset({"w-00", "w-01", "w-02"}), frozenset({"w-04", "w-05"}))
    assert decode_lifecycle(started(held=())) == Started(frozenset({"w-00"}), frozenset())
    no_held_out = LifecycleDelivery("tutoring.lifecycle", "e", child(1), "s", "SessionStarted@v1", at(), {"plan": {"objectives": [], "steps": []}})
    assert decode_lifecycle(no_held_out) == Started(frozenset(), frozenset())  # the field is optional: a learner outside the pilot has none
    assert decode_lifecycle(closed()) == Closed() and decode_lifecycle(started(schema="SessionResumed@v1")) == Ignored()
    assert decode_lifecycle(started(schema="Other@v1")) == Dropped("unknown_schema")
