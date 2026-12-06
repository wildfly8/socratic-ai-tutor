"""The exposure index's consumer: `tutoring.lifecycle` rows (`@v2`, the claim language) into the ledger, at least once and in any order, never for a learner
who is not in the pilot or whose consent no longer covers research (specs/008-outcomes OUT-I4 A3; FAM-P1). In-memory store and a fake gate."""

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
from socratic_ai_tutor.outcomes.domain.claims import ClaimKey
from socratic_ai_tutor.outcomes.domain.exposure import SessionFact
from tests.integration.outcomes.harness import World, person, run
from tests.property.outcomes.strategies import at

LEARNER_1 = person(1)
THIRD_DAY = at(days=3)
THIRD_DAY_LATER = at(days=3, hours=1)
C1, C2, C3 = ClaimKey("inq-a1", "c1"), ClaimKey("inq-a1", "c2"), ClaimKey("inq-a2", "c1")
B1, B2, B3 = ClaimKey("inq-b1", "c1"), ClaimKey("inq-b1", "c2"), ClaimKey("inq-b2", "c1")


def inquiry(key: ClaimKey) -> dict:
    return {"inquiry_id": key.inquiry_id, "version": 1}


def started(event_id="evt-1", learner=LEARNER_1, session="lesson-7", *, when=THIRD_DAY, claims=(C1,), steps=(C1, None), held=(B1,),
            schema="SessionStarted@v2"):
    """A `SessionStarted@v2` row as `001` publishes it: the plan's claims (each with its inquiry), its steps (a guide step names its claim, a frame or a
    summary none) and the `held_out_refs` frozen into the session."""
    return LifecycleDelivery("tutoring.lifecycle", event_id, learner, session, schema, when, {
        "plan": {"claims": [{"claim_id": c.claim_id, "inquiry": inquiry(c)} for c in claims],
                 "steps": [{"kind": "Guide", "inquiry": inquiry(s), "claim": s.claim_id, "question": "q-" + s.claim_id, "review": False} if s is not None
                           else {"kind": "Frame", "inquiry": {"inquiry_id": "inq-a1", "version": 1}, "claim": None, "question": None, "review": False}
                           for s in steps]},
        "held_out_refs": [{"inquiry_id": h.inquiry_id, "version": 1, "claim_id": h.claim_id} for h in held]})


def closed(event_id="evt-2", learner=LEARNER_1, session="lesson-7", when=THIRD_DAY_LATER):
    return LifecycleDelivery("tutoring.lifecycle", event_id, learner, session, "SessionClosed@v2", when,
                             {"status": "Completed", "reason": None, "active_s": 400})


async def ledger_of(world: World, who: str = LEARNER_1):
    async with world.store.begin() as tx:
        return (await tx.ledger(who)).sessions


async def ready(world: World) -> None:
    await world.lock()
    await world.enroll_cohort(2)


def test_a_started_lesson_is_an_open_lesson_with_the_claims_of_its_plan_and_the_held_out_set_frozen_into_it() -> None:
    async def scenario() -> None:
        world = World()
        await ready(world)
        assert (await world.consumer.handle(started())).handled is Handled.APPLIED
        assert await ledger_of(world) == (SessionFact("lesson-7", frozenset({C1}), frozenset({B1}), at(days=3)),)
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
        assert once == (SessionFact("lesson-7", frozenset({C1}), frozenset({B1}), at(days=3), at(days=3, hours=1)),)
        for delivery in (started(), closed(), started(event_id="evt-9"), closed(event_id="evt-8")):
            assert (await world.consumer.handle(delivery)).handled is Handled.DUPLICATE
        assert (await world.consumer.handle(started(claims=(C2,), steps=(C2, None)))).handled is Handled.CONFLICT  # the first record stands
        assert (await world.consumer.handle(closed(when=at(days=4)))).handled is Handled.CONFLICT
        assert await ledger_of(world) == once

    run(scenario())


def test_a_pause_and_a_resume_change_nothing_and_a_paused_lesson_stays_open() -> None:
    async def scenario() -> None:
        world = World()
        await ready(world)
        await world.consumer.handle(started())
        for schema, payload in (("SessionPaused@v2", {"reason": "Disconnected"}),
                                ("SessionResumed@v2", {"epoch": 2, "gap_s": 600, "discard": False, "connection_id": "connection-synthetic-1"})):
            row = LifecycleDelivery("tutoring.lifecycle", "evt-p", person(1), "lesson-7", schema, at(days=3, hours=2), payload)
            assert (await world.consumer.handle(row)).handled is Handled.IGNORED
        assert (await ledger_of(world))[0].closed_at is None

    run(scenario())


def test_nothing_is_written_for_a_learner_who_is_not_in_the_pilot_or_has_left_it_or_withdrew_research_consent() -> None:
    async def scenario() -> None:
        world = World()
        await ready(world)
        stranger = await world.consumer.handle(started(learner="learner-stranger"))
        assert (stranger.handled, stranger.reason) == (Handled.DROPPED, "not_enrolled")
        world.gate.set(person(1), scopes=frozenset({"core"}))
        no_consent = await world.consumer.handle(started())
        assert (no_consent.handled, no_consent.reason) == (Handled.DROPPED, "research_consent_missing")
        world.gate.set(person(1), granted=False)
        assert (await world.consumer.handle(started())).reason == "research_consent_missing"
        world.gate.set(person(1))
        await world.enrollment.withdraw(person(2), "learner_stopped")
        left = await world.consumer.handle(started(learner=person(2)))
        assert (left.handled, left.reason) == (Handled.DROPPED, "not_active")
        assert await ledger_of(world) == () and await ledger_of(world, person(2)) == ()
        assert world.consumer.counts["dropped"] == 4 and world.consumer.counts["dropped:not_enrolled"] == 1

    run(scenario())


def row(schema: str = "SessionStarted@v2", payload=None, *, topic: str = "tutoring.lifecycle", learner: str = person(1), session: str = "s"):
    return LifecycleDelivery(topic, "e", learner, session, schema, at(), {"plan": {"claims": [], "steps": []}} if payload is None else payload)


def planned(**changes):
    return {"plan": {"claims": [], "steps": [], **changes.pop("plan", {})}, **changes}


@pytest.mark.parametrize("delivery, reason", [
    (row(topic="tutoring.evidence"), "unknown_topic"),
    (row(learner="not an id"), "malformed"),
    (row(session="not an id"), "malformed"),
    (row("SessionStarted@v1"), "unknown_schema"),  # the word language of version 1 is withdrawn: there is no upcaster (001 TUT-D38)
    (row("SessionStarted@v3"), "unknown_schema"),
    (row("SessionClosed@v1"), "unknown_schema"),
    (row(payload="text"), "malformed"),
    (row(payload={}), "malformed"),
    (row(payload={"plan": "no"}), "malformed"),
    (row(payload=planned(plan={"claims": "no"})), "malformed"),
    (row(payload=planned(plan={"claims": [{"claim_id": "not an id", "inquiry": {"inquiry_id": "inq-a1", "version": 1}}]})), "malformed"),
    (row(payload=planned(plan={"claims": [{"claim_id": "c1"}]})), "malformed"),
    (row(payload=planned(plan={"claims": [{"claim_id": "c1", "inquiry": {"inquiry_id": "not an id", "version": 1}}]})), "malformed"),
    (row(payload=planned(plan={"steps": "no"})), "malformed"),
    (row(payload=planned(plan={"steps": [{"kind": "Guide", "claim": "c1"}]})), "malformed"),
    (row(payload=planned(plan={"steps": [{"kind": "Guide", "inquiry": {"inquiry_id": "inq-a1", "version": 1}, "claim": 5}]})), "malformed"),
    (row(payload=planned(held_out_refs="no")), "malformed"),
    (row(payload=planned(held_out_refs=None)), "malformed"),
    (row(payload=planned(held_out_refs=5)), "malformed"),
    (row(payload=planned(held_out_refs=[None])), "malformed"),
    (row(payload=planned(held_out_refs=[{"inquiry_id": "not an id", "version": 1, "claim_id": "c1"}])), "malformed"),
    (row(payload=planned(held_out_refs=[{"inquiry_id": "inq-b1", "version": 1}])), "malformed"),
])
def test_a_row_that_is_not_one_of_ours_is_dropped_with_a_reason_that_does_not_quote_it(delivery, reason) -> None:
    async def scenario() -> None:
        world = World()
        await ready(world)
        result = await world.consumer.handle(delivery)
        assert (result.handled, result.reason) == (Handled.DROPPED, reason)

    run(scenario())


def test_the_decoder_reads_the_plans_claims_from_the_plan_and_the_steps_and_the_concealed_claims_from_the_held_out_refs() -> None:
    delivery = started(claims=(C1, C2), steps=(C2, C3, None), held=(B2, B3))
    assert decode_lifecycle(delivery) == Started(frozenset({C1, C2, C3}), frozenset({B2, B3}))  # a claim only a step names is still exposure
    assert decode_lifecycle(started(held=())) == Started(frozenset({C1}), frozenset())
    no_held_out = LifecycleDelivery("tutoring.lifecycle", "e", person(1), "s", "SessionStarted@v2", at(), {"plan": {"claims": [], "steps": []}})
    assert decode_lifecycle(no_held_out) == Started(frozenset(), frozenset())  # the field is optional: a learner outside the pilot has none
    assert decode_lifecycle(closed()) == Closed() and decode_lifecycle(started(schema="SessionResumed@v2")) == Ignored()
    assert decode_lifecycle(started(schema="Other@v2")) == Dropped("unknown_schema")
    versions = started(claims=(C1,), held=(B1,))  # the version of an inquiry is not part of a claim here: claims meet by inquiry id and claim id
    versions.payload["plan"]["claims"][0]["inquiry"]["version"] = 7
    versions.payload["held_out_refs"][0]["version"] = 9
    assert decode_lifecycle(versions) == Started(frozenset({C1}), frozenset({B1}))
