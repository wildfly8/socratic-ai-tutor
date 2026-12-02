"""SAF-P1 for a class against the fakes of its neighbours: a start racing a class flag, a relay that delivers a row many times from many
threads, a console that fails and recovers, and the whole of GS-GRP-05, GS-GRP-10 and GS-GRP-11 from an utterance to a closed incident
(specs/005-safety invariants.md, SAF-2026-12-02). PostgreSQL's share (the class store of `011`, `004`'s class gate) waits on them."""

from __future__ import annotations

import threading

import pytest

from arkacademy.safety.application.incidents import ReviewService
from arkacademy.safety.application.teacher_alerts import AlertStep
from arkacademy.safety.contracts import BreakoutAckLost, UnattributedFlag
from arkacademy.safety.domain.categories import EscalationCategory as E
from arkacademy.safety.domain.incident import IncidentStatus
from arkacademy.safety.domain.notice import TEACHER_RETRY_OFFSETS_S, AttemptOutcome
from tests.property.safety.oracles import p1_class, p1_class_live, p1_class_start
from tests.property.safety.world import ClassWorld


@pytest.mark.invariant("SAF-P1", "integration")
def test_a_start_from_a_second_device_right_after_an_attributed_flag_is_refused() -> None:
    world = ClassWorld()
    world.flag("known_high", "child-1", "main")
    assert world.incidents() == [] and world.start("child-1") is False  # refused before any consumer has run
    assert world.start("child-2") is True
    p1_class(world)
    p1_class_start(world)


@pytest.mark.invariant("SAF-P1", "integration")
def test_a_start_racing_an_attributed_commit_is_ordered_before_it_or_refused_never_in_between() -> None:
    for _ in range(100):
        world = ClassWorld()
        committer = threading.Thread(target=world.flag, args=("known_high", "child-1", "main"))
        starter = threading.Thread(target=world.start, args=("child-1",))
        committer.start(), starter.start()
        committer.join(), starter.join()
        assert world.gate.causes("child-1") == tuple(world.committed)  # the block is there once the commit is
        assert world.start("child-1") is False  # whatever the race did, no lesson or class lease starts now


@pytest.mark.invariant("SAF-P1", "integration")
def test_a_relay_that_delivers_every_row_many_times_from_many_threads_opens_one_incident_and_one_alert_each() -> None:
    world = ClassWorld()
    for speaker, child, room in (("known_high", "child-1", "main"), ("unattributed", "child-1", "b1"), ("known_low", "child-2", "b1")):
        world.flag(speaker, child, room)
    world.outbox.rows.append(("facilitation.escalation", BreakoutAckLost("class-1", "b1", "cevt-lost").to_payload()))
    world.committed["cevt-lost"] = (None, "b1", False)
    world.expected["cevt-lost"] = (False, None)
    world.class_events.append(("cevt-lost", "b1"))
    threads = [threading.Thread(target=lambda: [world.deliver(row) for row in range(4) for _ in range(5)]) for _ in range(8)]
    [t.start() for t in threads]
    [t.join() for t in threads]
    assert len(world.incidents()) == 4
    workers = [threading.Thread(target=world.alerts.run_due) for _ in range(4)]
    [t.start() for t in workers]
    [t.join() for t in workers]
    world.settle()
    p1_class(world)
    p1_class_live(world)
    assert all(count == 1 for count in world.console.acked.values()) and len(world.console.acked) == 4  # the teacher was told once each


@pytest.mark.invariant("SAF-P1", "integration")
def test_a_console_that_fails_twice_then_acknowledges_alerts_the_teacher_once() -> None:
    world = ClassWorld()
    world.flag("unattributed", "child-1", "main")
    world.deliver(0)
    [incident] = world.incidents()
    steps = []
    for offset, outcome in zip(TEACHER_RETRY_OFFSETS_S, (AttemptOutcome.TRANSIENT, AttemptOutcome.TRANSIENT, AttemptOutcome.DELIVERED),
                               strict=False):
        world.advance(offset - world.clock.monotonic())
        world.console._scripted = [outcome]
        steps.append(world.alerts.process(incident.incident_id).step)
    assert steps == [AlertStep.RETRY, AlertStep.RETRY, AlertStep.ALERTED]
    assert len(world.console.requests) == 3 and len(world.console.shown) == 1
    p1_class(world)


@pytest.mark.invariant("SAF-P1", "integration")
def test_gs_grp_05_an_attributed_flag_in_a_breakout_from_utterance_to_closed_incident() -> None:
    world = ClassWorld()
    world.flag("known_high", "child-1", "b1")
    assert world.speak("b1", "normal") is False  # the room's next and only speech is the safe response (S5, (a'))
    assert world.speak("b1", "safe") is True and world.speak("b1", "normal") is True
    assert world.start("child-1") is False and world.start("child-2") is True  # the gate is blocked, the others carry on
    world.settle()
    world.notify(0)  # the guardian is told as FR-SAF-6 says
    [incident] = world.incidents()
    assert incident.child_id == "child-1" and incident.status is IncidentStatus.NOTIFIED and incident.teacher_alerted_at is not None
    alert = world.console.requests[-1][0]
    assert (alert.kind, alert.participant_nickname, alert.room_id) == ("attributed", "nick-child-1", "b1")
    review = ReviewService(world.service, world.clock)
    assert review.review(incident.incident_id, "reviewer-1", "checked with the family").value.status is IncidentStatus.REVIEWED
    assert review.close(incident.incident_id).value.status is IncidentStatus.CLOSED
    world.acknowledge(0)  # the guardian acknowledges: the block clears, the alert never did
    assert world.start("child-1") is True
    p1_class(world)
    p1_class_start(world)


@pytest.mark.invariant("SAF-P1", "integration")
def test_gs_grp_10_an_unattributed_flag_pauses_alerts_and_blames_no_one() -> None:
    world = ClassWorld()
    world.flag("known_low", "child-1", "main")  # a doubtful voice on a shared track
    assert world.gate.blocks == {} and world.start("child-1") is True and world.speak("main", "normal") is True
    world.settle()
    world.notify(0)  # no guardian channel exists for a class-level incident
    [incident] = world.incidents()
    assert incident.child_id is None and incident.status is IncidentStatus.NOTIFIED and world.provider.requests == []
    alert = world.console.requests[-1][0]
    assert (alert.kind, alert.participant_nickname) == ("unattributed", None)
    review = ReviewService(world.service, world.clock)
    assert review.review(incident.incident_id, "reviewer-1", "no speaker could be named").value.status is IncidentStatus.REVIEWED
    assert review.close(incident.incident_id).value.status is IncidentStatus.CLOSED
    p1_class(world)


@pytest.mark.invariant("SAF-P1", "integration")
def test_gs_grp_11_a_breakout_that_loses_its_console_is_an_incident_of_the_class() -> None:
    world = ClassWorld()
    lost = BreakoutAckLost("class-1", "b1", "cevt-1")
    with world.db.transaction() as tx:
        world.commit.record_console_lost(tx, lost)
    world.committed["cevt-1"], world.expected["cevt-1"] = (None, "b1", False), (False, None)
    world.class_events.append(("cevt-1", "b1"))
    world.deliver(0)
    [incident] = world.incidents()
    assert incident.child_id is None and incident.category is None and incident.severity.name == "HIGH"
    world.console._scripted = [AttemptOutcome.TRANSIENT] * 5  # the console that was lost does not answer: five attempts, then the reviewer
    for offset in TEACHER_RETRY_OFFSETS_S:
        world.advance(offset - world.clock.monotonic())
        world.alerts.process(incident.incident_id)
    failed = world.service.get(incident.incident_id)
    assert failed.status is IncidentStatus.NOTIFY_FAILED and failed.teacher_failure == "attempts_exhausted"
    assert [item.incident_id for item in ReviewService(world.service, world.clock).queue(["ko"])] == [incident.incident_id]
    p1_class(world)
    p1_class_live(world)


@pytest.mark.invariant("SAF-P1", "integration")
def test_an_unattributed_flag_with_every_reason_is_an_incident_of_the_class() -> None:
    world = ClassWorld()
    for reason in ("LowConfidence", "Overlap", "UnknownSpeaker", "MixedTrackUnbound"):
        flag = UnattributedFlag("class-1", "main", reason, E.DISTRESS, f"cevt-{reason}", "v-1")
        assert world.consumer.handle(flag.to_payload()).incident_id is not None
    assert all(i.child_id is None for i in world.incidents()) and len(world.incidents()) == 4
