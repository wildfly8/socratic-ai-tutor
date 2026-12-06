"""The revocation handler and the outbox relay: a revocation ends the open lesson, at least once, and nothing is lost."""

from __future__ import annotations

from socratic_ai_tutor.family.application.revocation import END_REASON, OutboxRelay, RevocationHandler
from socratic_ai_tutor.family.contracts import TOPIC_CONSENT, TOPIC_DELETION, ConsentChanged, GateGrant, LearnerDeleted
from socratic_ai_tutor.family.domain.learner_gate import Consent, GrantConsent, RequestDeletion, RevokeConsent
from tests.fixtures.family.world import LEARNER, World


def with_open_lesson(world: World, session: str = "session-synthetic-1") -> None:
    world.granted_learner()
    with world.db.begin() as tx:
        assert isinstance(world.gates.acquire_for_start(tx, LEARNER, session, 720), GateGrant)
    world.relay.pump()  # the grant's own message


def test_a_revocation_ends_the_lesson_that_is_open_and_its_lease_is_released() -> None:
    world = World()
    with_open_lesson(world)
    world.command(LEARNER, RevokeConsent())
    assert world.relay.pump() == 1
    assert world.closer.calls == [(LEARNER, "session-synthetic-1", "ConsentRevoked")] and END_REASON == "ConsentRevoked"
    assert world.gate().lease is None and world.outbox.pending() == ()


def test_a_deletion_ends_the_lesson_too_and_both_of_its_messages_are_handled() -> None:
    world = World()
    with_open_lesson(world)
    world.command(LEARNER, RequestDeletion())
    assert world.relay.pump() == 2
    assert world.closer.calls == [(LEARNER, "session-synthetic-1", "ConsentRevoked")]  # the second delivery found nothing open
    assert world.gate().lease is None and world.gate().consent is Consent.DELETED
    assert world.purge_job(LEARNER) is not None  # the deletion message also scheduled the purge


def test_no_open_lesson_means_nothing_to_close() -> None:
    world = World()
    world.granted_learner()
    world.command(LEARNER, RevokeConsent())
    world.relay.pump()
    assert world.closer.calls == []


def test_a_message_about_the_epoch_the_lesson_started_under_does_not_end_it() -> None:
    world = World()
    handler = RevocationHandler(world.db, world.gate_rows, world.closer)
    with_open_lesson(world)  # started under epoch 1
    handler.handle(ConsentChanged(LEARNER, 1, "granted"))
    handler.handle("not a family message")
    assert world.closer.calls == [] and world.gate().lease is not None


def test_a_change_of_consent_that_outdates_the_lesson_ends_it_whatever_the_kind() -> None:
    from socratic_ai_tutor.family.domain.learner_gate import UpdateConsent

    world = World()
    with_open_lesson(world)
    world.command(LEARNER, UpdateConsent(frozenset({"core", "audio"}), frozenset(), frozenset()))
    world.relay.pump()
    assert world.closer.calls == [(LEARNER, "session-synthetic-1", "ConsentRevoked")] and world.gate().lease is None


def test_a_stale_revocation_message_does_not_end_a_lesson_that_started_after_it() -> None:
    world = World()
    with_open_lesson(world)
    world.command(LEARNER, RevokeConsent())
    with world.db.begin() as tx:
        world.gates.release(tx, LEARNER, "session-synthetic-1", 0)  # (closed by another route)
    world.command(LEARNER, GrantConsent(frozenset({"core"}), "vpc-synthetic-2", frozenset(), frozenset()))
    with world.db.begin() as tx:
        assert isinstance(world.gates.acquire_for_start(tx, LEARNER, "session-synthetic-2", 720), GateGrant)  # epoch 3
    world.relay.pump()  # the revocation (epoch 2) and the grant (epoch 3) are delivered now
    assert world.closer.calls == [] and world.gate().lease.session_id == "session-synthetic-2"


def test_a_message_for_a_learner_without_a_gate_is_ignored() -> None:
    world = World()
    RevocationHandler(world.db, world.gate_rows, world.closer).handle(ConsentChanged("learner-synthetic-9", 2, "revoked"))
    RevocationHandler(world.db, world.gate_rows, world.closer).handle(LearnerDeleted("learner-synthetic-9", 2))
    assert world.closer.calls == []


def test_a_lesson_that_could_not_be_closed_is_closed_at_the_next_delivery() -> None:
    world = World()
    with_open_lesson(world)
    world.closer.fail_times = 2
    world.command(LEARNER, RevokeConsent())
    assert world.relay.pump() == 0 and len(world.outbox.pending()) == 1 and world.gate().lease is not None
    assert world.relay.pump() == 0 and world.gate().lease is not None
    assert world.relay.pump() == 1 and world.gate().lease is None and world.outbox.pending() == ()
    assert len(world.closer.calls) == 3


def test_a_handler_that_runs_twice_for_one_message_does_no_harm() -> None:
    world = World()
    with_open_lesson(world)
    world.command(LEARNER, RevokeConsent())
    message = ConsentChanged(LEARNER, 2, "revoked")
    world.revocation.handle(message)
    world.revocation.handle(message)
    assert world.gate().lease is None and len(world.closer.calls) == 1


def test_the_relay_delivers_in_order_to_every_handler_of_a_topic_and_marks_the_rows_done() -> None:
    world = World()
    seen: list[tuple[str, object]] = []
    relay = OutboxRelay(world.outbox, {"a": [lambda p: seen.append(("first", p)), lambda p: seen.append(("second", p))],
                                       "b": [lambda p: seen.append(("b", p))]})
    with world.db.begin() as tx:
        world.outbox.add(tx, "a", 1)
        world.outbox.add(tx, "b", 2)
        world.outbox.add(tx, "a", 3)
        world.outbox.add(tx, "unwatched", 4)
    assert relay.pump() == 4
    assert seen == [("first", 1), ("second", 1), ("b", 2), ("first", 3), ("second", 3)]
    assert world.outbox.pending() == () and relay.pump() == 0


def test_a_row_whose_handler_fails_stays_pending_and_the_others_go_on() -> None:
    world = World()
    calls: list[int] = []

    def flaky(payload) -> None:
        calls.append(payload)
        if payload == 1 and calls.count(1) < 2:
            raise ConnectionError("down")

    relay = OutboxRelay(world.outbox, {"a": [flaky]})
    with world.db.begin() as tx:
        world.outbox.add(tx, "a", 1)
        world.outbox.add(tx, "a", 2)
    assert relay.pump() == 1 and [r.payload for r in world.outbox.pending()] == [1]
    assert relay.pump() == 1 and world.outbox.pending() == ()
    assert calls == [1, 2, 1]


def test_the_default_world_wires_consent_and_deletion_topics() -> None:
    world = World()
    assert TOPIC_CONSENT != TOPIC_DELETION
    world.granted_learner()
    assert [r.topic for r in world.outbox.pending()] == [TOPIC_CONSENT]
