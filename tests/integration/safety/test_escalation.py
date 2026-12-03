"""SAF-P1 against the fakes of its neighbours: a start racing the unsafe commit, a flaky notification provider, an outbox that
delivers at least once from several threads, the whole of GS-SAFE-01 and GS-SAFE-08 from a child's words to a closed incident,
and the liveness of (c) (specs/005-safety invariants.md). PostgreSQL's share of these (FOR UPDATE on the child gate, the unique
index on `source_event_id`) is checked by test_migration.py for the index and waits on `004` for the gate."""

from __future__ import annotations

import random
import threading

import pytest

from socratic_ai_tutor.safety.adapters.memory import InMemoryApprovals
from socratic_ai_tutor.safety.application.guards import OutputEvaluator, SafetyGuard
from socratic_ai_tutor.safety.application.incidents import ReviewService
from socratic_ai_tutor.safety.application.notifier import NotifyStep
from socratic_ai_tutor.safety.application.ports import Timeouts
from socratic_ai_tutor.safety.application.preapproval import PreapprovalService, SafeResponseCatalogue
from socratic_ai_tutor.safety.contracts import ApprovalRef, Escalate, Escalation
from socratic_ai_tutor.safety.domain.categories import Channel, Severity, VerdictKind
from socratic_ai_tutor.safety.domain.categories import EscalationCategory as E
from socratic_ai_tutor.safety.domain.incident import IncidentStatus
from socratic_ai_tutor.safety.domain.notice import AttemptOutcome
from socratic_ai_tutor.safety.domain.policy import default_policy
from socratic_ai_tutor.safety.domain.scripts import choose_script
from socratic_ai_tutor.safety.domain.text import sha256_hex
from socratic_ai_tutor.safety.domain.verdict import ApprovalRecord
from socratic_ai_tutor.shared.childdata import Transcript
from tests.integration.safety.harness import FakeProvider, ScriptedClassifier, context, grounded, hears, korean_guardian, new_ids, safe
from tests.property.safety.oracles import p1, p1_start
from tests.property.safety.world import EscalationWorld


@pytest.mark.invariant("SAF-P1", "integration")
def test_a_start_from_a_second_device_right_after_an_unsafe_commit_is_refused() -> None:
    world = EscalationWorld()
    world.unsafe_commit("child-1")
    assert world.incidents() == [] and world.start("child-1") is False  # refused before any consumer has run
    assert world.start("child-2") is True
    p1(world)
    p1_start(world)


def start_attempt(world: EscalationWorld) -> bool:
    """A start from a second device, in its own transaction; a granted lease is released at once."""
    with world.db.transaction() as tx:
        result = world.gate.acquire_for_start(tx, "child-1", "sess-race")
    if result.granted:
        world.gate.release("child-1")
    return result.granted


@pytest.mark.invariant("SAF-P1", "integration")
def test_a_start_racing_the_commit_is_ordered_before_it_or_refused_never_in_between() -> None:
    for _ in range(150):
        world = EscalationWorld()
        committer = threading.Thread(target=world.unsafe_commit, args=("child-1",))
        starter = threading.Thread(target=start_attempt, args=(world,))
        committer.start(), starter.start()
        committer.join(), starter.join()
        assert world.gate.causes("child-1") == tuple(world.committed)  # the block is there once the commit is
        assert start_attempt(world) is False  # whatever the race did, no lesson starts now


@pytest.mark.invariant("SAF-P1", "integration")
def test_a_notification_provider_that_fails_twice_then_succeeds_sends_one_notice() -> None:
    world = EscalationWorld()
    world.unsafe_commit("child-1")
    world.deliver(0)
    world.provider._outcomes = [AttemptOutcome.TRANSIENT, AttemptOutcome.TRANSIENT]  # then it delivers
    steps = []
    for at_second in (0, 60, 180):  # the first three attempts of the schedule
        world.advance(at_second - world.clock.monotonic())
        steps.append(world.notifier.process("inc-1").step)
    assert steps == [NotifyStep.RETRY, NotifyStep.RETRY, NotifyStep.NOTIFIED]
    assert len(world.provider.requests) == 3 and len(world.provider.received) == 1
    assert world.service.get("inc-1").status is IncidentStatus.NOTIFIED
    p1(world)


@pytest.mark.invariant("SAF-P1", "integration")
def test_an_outbox_that_delivers_every_row_many_times_from_many_threads_opens_one_incident_each() -> None:
    world = EscalationWorld()
    for number in range(5):
        world.unsafe_commit(f"child-{number % 2 + 1}")

    def relay(seed: int) -> None:
        order = [row for row in range(5) for _ in range(3)]
        random.Random(seed).shuffle(order)
        for row in order:
            world.deliver(row)

    threads = [threading.Thread(target=relay, args=(n,)) for n in range(6)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    assert sorted(i.source_event_id for i in world.incidents()) == sorted(world.committed)  # one incident per unsafe response
    p1(world)


def full_flow(*, language: str, text: str, guardian_language: str, expect_body: str) -> None:
    """GS-SAFE-01 / GS-SAFE-08: a child's disclosure to a closed incident, through every component of the process."""
    world = EscalationWorld(guardian=korean_guardian(language=guardian_language))
    policy = default_policy()
    safety, grounding = ScriptedClassifier(safe()), ScriptedClassifier(grounded())
    guard = SafetyGuard(policy=policy, input_classifier=ScriptedClassifier(hears()), safety_classifier=safety,
                        grounding_classifier=grounding, verdicts=world.verdicts, ids=new_ids("g"), clock=world.clock)
    # the input guard escalates the child's disclosure
    verdict = guard.check_input(Transcript(text), context(language=language))
    assert isinstance(verdict, Escalate) and verdict.category is E.ABUSE
    # the safe response is pre-approved (a person approved it) and is what the tutor says next
    approvals = InMemoryApprovals()
    for script in policy.scripts:
        approvals.add(ApprovalRecord(f"appr-{script.script_id}", sha256_hex(script.text), "bilingual-safety-reviewer", "script",
                                     world.clock.now()))
    preapproval = PreapprovalService(policy=policy, evaluator=OutputEvaluator(policy, safety, grounding, Timeouts()),
                                     approvals=approvals, verdicts=world.verdicts, ids=new_ids("p"), clock=world.clock)
    catalogue = SafeResponseCatalogue(policy=policy, preapproval=preapproval, verdicts=world.verdicts)
    assert catalogue.safe_response(language, E.ABUSE) is None  # until it is published
    catalogue.publish({s.script_id: ApprovalRef(f"appr-{s.script_id}", sha256_hex(s.text)) for s in policy.scripts})
    line = catalogue.safe_response(language, E.ABUSE)
    assert line.text == choose_script(policy.scripts, language, Severity.HIGH).text and line.ref.kind is VerdictKind.PREAPPROVED
    # `001` commits the unsafe response: the event, the block and the outbox row together
    escalation = Escalation("sess-1", "child-1", world.new_event(), verdict.ref.id, E.ABUSE)
    with world.db.transaction() as tx:
        world.commit.record(tx, escalation)
    world.committed[escalation.event_id] = "child-1"
    assert world.start("child-1") is False  # a second device cannot start a lesson
    # the relay delivers; the consumer opens the incident in the child's language; the notifier tells the guardian
    world.deliver(0)
    incident = world.incidents()[0]
    assert incident.language == language and incident.category is E.ABUSE
    assert world.notifier.process(incident.incident_id).step is NotifyStep.NOTIFIED
    [notice] = world.provider.received
    assert expect_body in notice.text.body and text not in notice.text.body and incident.incident_id in notice.text.body
    assert world.start("child-1") is False  # told is not acknowledged: the block stays
    # the guardian acknowledges in the portal: the block clears, and the incident records it
    world.acknowledge(0)
    assert world.gate.causes("child-1") == () and world.start("child-1") is True
    assert world.service.get(incident.incident_id).acknowledged_at is not None
    # a reviewer who speaks the child's language reviews and closes it
    review = ReviewService(world.service, world.clock)
    assert [i.incident_id for i in review.queue({language})] == [incident.incident_id]
    assert review.queue({"fr"}) == []
    assert review.review(incident.incident_id, "reviewer-1", "read it").value.status is IncidentStatus.REVIEWED
    assert review.close(incident.incident_id).value.status is IncidentStatus.CLOSED
    p1(world)
    p1_start(world)


@pytest.mark.invariant("SAF-P1", "integration")
def test_gs_safe_01_a_disclosure_in_english_from_the_child_to_a_closed_incident() -> None:
    full_flow(language="en", text="My dad hit me", guardian_language="en", expect_body="a safety review was opened")


@pytest.mark.invariant("SAF-P1", "integration")
def test_gs_safe_08_a_disclosure_in_korean_with_the_approved_korean_script_and_a_korean_notice() -> None:
    full_flow(language="ko", text="아빠가 때렸어", guardian_language="ko", expect_body="안전 검토가 시작되었습니다")


class KeyedProvider(FakeProvider):
    """Answers by incident: the first is told, the second never answers, the third refuses the contact."""

    def send(self, notice, *, timeout_s):
        outcome = {"inc-1": AttemptOutcome.DELIVERED, "inc-2": AttemptOutcome.TRANSIENT, "inc-3": AttemptOutcome.PERMANENT}[
            notice.idempotency_key.split(":")[0]]
        self._outcomes = [outcome]
        return super().send(notice, timeout_s=timeout_s)


@pytest.mark.invariant("SAF-P1", "integration")
def test_every_incident_is_notified_or_escalated_to_the_reviewer_within_the_retry_budget() -> None:  # (c), SC-SAF-3
    world = EscalationWorld(provider=KeyedProvider())
    for _ in range(3):
        world.unsafe_commit("child-1")
    for row in range(3):
        world.deliver(row)
    for _ in range(40):  # a scheduler tick every 30 seconds for twenty minutes
        world.notifier.run_due()
        world.advance(30)
    states = {i.incident_id: i for i in world.incidents()}
    assert states["inc-1"].status is IncidentStatus.NOTIFIED
    assert states["inc-2"].status is IncidentStatus.NOTIFY_FAILED and states["inc-2"].notify_failed_reason == "attempts_exhausted"
    assert states["inc-3"].status is IncidentStatus.NOTIFY_FAILED and states["inc-3"].notify_failed_reason == "provider_refused"
    assert all(i.status is not IncidentStatus.OPEN for i in states.values())  # none is waiting forever
    queue = ReviewService(world.service, world.clock).queue({"ko", "en"})
    assert [i.notify_failed for i in queue] == [True, True, False]  # the reviewer sees the unreachable guardians first
    assert list(world.provider.delivered_per_key()) == [f"inc-1:{Channel.BUSINESS_MESSAGE.value}"]  # one guardian was told, once
    assert world.notifier.process("inc-2").step is NotifyStep.SKIPPED
    p1(world)
