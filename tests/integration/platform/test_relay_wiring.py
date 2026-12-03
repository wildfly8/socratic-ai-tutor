"""The first consumer on the relay: `002-learner-progress`'s evidence consumer registered as a handler of `tutoring.evidence` and
`tutoring.lifecycle`, fed with rows in the shape of `specs/001-tutoring/contracts/session-events.md` (the outbox row carries the envelope
and the learner's id). It is the wiring that progress's task T036 asks for, as a test: a redelivery and a different order change nothing
(LRN-P1 through the platform's relay). Synthetic data only."""

from __future__ import annotations

import asyncio
from datetime import datetime
from typing import Any

from socratic_ai_tutor.platform.application.relay import Relay
from socratic_ai_tutor.platform.contracts.outbox import GiveUp, OutboxRow
from socratic_ai_tutor.platform.domain.outbox import OutboxSource, RetryPolicy
from socratic_ai_tutor.progress.application.intake import EVIDENCE_TOPIC, LIFECYCLE_TOPIC, Delivery
from socratic_ai_tutor.shared.clock import ManualClock
from tests.integration.progress.harness import KST, World, closed_row, evidence_row
from tests.property.progress.strategies import LEARNER
from tests.unit.platform.doubles import MemoryRelayStore

SOURCE = OutboxSource("tutoring.outbox")


def published(delivery: Delivery) -> dict[str, Any]:
    """The outbox row's payload as `001` writes it: the envelope, the learner, and the event's own payload."""
    return {"event_id": delivery.event_id, "session_id": delivery.session_id, "learner_id": delivery.learner_id,
            "schema": delivery.schema, "at": delivery.at.isoformat(), "payload": delivery.payload}


class ProgressHandler:
    """What `progress`'s composition root writes to wire its consumer to the relay: an outbox row into a `Delivery`."""

    def __init__(self, world: World, *, crash_after_first: bool = False) -> None:
        self._world = world
        self._crash = crash_after_first
        self.handled: list[str] = []

    async def handle(self, row: OutboxRow) -> None:
        body = row.payload
        try:
            delivery = Delivery(row.topic, body["event_id"], body["learner_id"], body["session_id"], body["schema"],
                                datetime.fromisoformat(body["at"]), body["payload"])
        except (KeyError, ValueError) as error:
            raise GiveUp("malformed_envelope") from error
        result = await self._world.consumer.handle(delivery)
        self.handled.append(result.handled.value)
        if self._crash:
            self._crash = False
            raise ConnectionError("the acknowledgement was lost")  # the delivery happened, the relay is told it failed


def wire(world: World, handler: ProgressHandler) -> tuple[Relay, MemoryRelayStore, ManualClock]:
    store, clock = MemoryRelayStore(), ManualClock()
    relay = Relay(store, clock, policy=RetryPolicy(max_attempts=4, base_delay_s=1.0))
    relay.register(SOURCE, EVIDENCE_TOPIC, "progress.evidence", handler)
    relay.register(SOURCE, LIFECYCLE_TOPIC, "progress.lifecycle", handler)
    return relay, store, clock


def test_a_redelivery_and_a_different_order_leave_progress_as_one_in_order_delivery_would() -> None:
    from socratic_ai_tutor.progress.domain.evidence import Evidence, Kind, LessonFact, Outcome

    first = Evidence("evt-1", "sess-1", "item-brave", 1, Kind.INTRODUCTION, Outcome.ANSWERED, datetime.fromisoformat("2027-01-18T03:00:00+00:00"),
                     datetime.fromisoformat("2027-01-18T03:00:00+00:00").astimezone(KST).date())
    second = Evidence("evt-2", "sess-1", "item-brave", 1, Kind.RECALL, Outcome.INDEPENDENT, datetime.fromisoformat("2027-01-18T03:05:00+00:00"),
                      datetime.fromisoformat("2027-01-18T03:05:00+00:00").astimezone(KST).date())
    lesson = LessonFact("evt-3", "sess-1", datetime.fromisoformat("2027-01-18T03:10:00+00:00"),
                        datetime.fromisoformat("2027-01-18T03:10:00+00:00").astimezone(KST).date(), True, 600)
    rows = [evidence_row(first), evidence_row(second), closed_row(lesson)]

    reference = World()
    for delivery in rows:
        asyncio.run(reference.consumer.handle(delivery))
    expected = asyncio.run(reference.progress(LEARNER))

    world = World()
    handler = ProgressHandler(world, crash_after_first=True)
    relay, store, clock = wire(world, handler)
    for delivery in reversed(rows):  # published in the opposite order
        store.add("tutoring.outbox", delivery.topic, published(delivery))
    asyncio.run(relay.run_once())  # the first delivery is applied and its acknowledgement is lost
    clock.advance(1.0)
    asyncio.run(relay.run_once())  # redelivered: a duplicate
    assert sorted(handler.handled) == ["applied", "applied", "applied", "duplicate"]
    got = asyncio.run(world.progress(LEARNER))
    # the state of each word and the sets of evidence and lessons are the fold of what arrived (LRN-I1); the version each record was
    # applied at is the order it arrived in, which is the one thing a different order is allowed to change
    assert got.words == expected.words and got.version == expected.version == 3
    assert {k: v.evidence for k, v in got.evidence.items()} == {k: v.evidence for k, v in expected.evidence.items()}
    assert {k: v.fact for k, v in got.lessons.items()} == {k: v.fact for k, v in expected.lessons.items()}
    assert store.done("tutoring.outbox") == ["1", "2", "3"] and store.dead_letters == []


def test_a_row_that_cannot_be_read_is_given_up_on_and_a_row_the_consumer_drops_is_still_a_delivery() -> None:
    world = World()
    handler = ProgressHandler(world)
    relay, store, _ = wire(world, handler)
    store.add("tutoring.outbox", EVIDENCE_TOPIC, {"event_id": "evt-9"})  # no learner, no envelope
    unknown = evidence_row(_sample())
    unknown = Delivery(unknown.topic, "evt-10", unknown.learner_id, unknown.session_id, "QuestionResolved@v9", unknown.at, unknown.payload)
    store.add("tutoring.outbox", EVIDENCE_TOPIC, published(unknown))
    counts = asyncio.run(relay.run_once())
    assert (counts.rows, counts.delivered, counts.dead, counts.finished) == (2, 1, 1, 2)
    assert store.dead_letters[0][5] == "malformed_envelope" and handler.handled == ["dropped"]


def _sample():
    from socratic_ai_tutor.progress.domain.evidence import Evidence, Kind, Outcome

    at = datetime.fromisoformat("2027-01-18T03:00:00+00:00")
    return Evidence("evt-x", "sess-1", "item-kind", 1, Kind.INTRODUCTION, Outcome.ANSWERED, at, at.astimezone(KST).date())
