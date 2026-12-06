"""SAF-P1 against the fakes of its neighbours: a start racing the unsafe commit, a flaky notification provider, an outbox that
delivers at least once from several threads, the whole of GS-SAFE-01 (an adult) and GS-SAFE-08 (a minor) from the learner's words to a
closed incident, and the liveness of (c) (specs/005-safety invariants.md). PostgreSQL's share of these (FOR UPDATE on the learner
gate, the unique index on `source_event_id`) is checked by test_migration.py for the index and waits on `004` for the gate."""

from __future__ import annotations

import random
import threading

import pytest

from socratic_ai_tutor.safety.adapters.memory import InMemoryApprovals
from socratic_ai_tutor.safety.application.guards import OutputEvaluator, SafetyGuard
from socratic_ai_tutor.safety.application.incidents import ReviewService
from socratic_ai_tutor.safety.application.notifier import NotifyStep
from socratic_ai_tutor.safety.application.ports import Timeouts
from socratic_ai_tutor.safety.application.preapproval import PreapprovalService, SafeResponseService
from socratic_ai_tutor.safety.contracts import ApprovalRef, Escalate, Escalation
from socratic_ai_tutor.safety.domain.categories import Audience, Channel, RecipientKind, VerdictKind
from socratic_ai_tutor.safety.domain.categories import EscalationCategory as E
from socratic_ai_tutor.safety.domain.incident import AckParty, IncidentStatus
from socratic_ai_tutor.safety.domain.notice import AttemptOutcome
from socratic_ai_tutor.safety.domain.policy import default_policy
from socratic_ai_tutor.safety.domain.text import sha256_hex
from socratic_ai_tutor.safety.domain.verdict import ApprovalRecord, VerdictRef
from socratic_ai_tutor.shared.learnerdata import Transcript
from tests.integration.safety.harness import FakeProvider, ScriptedClassifier, context, grounded, hears, new_ids, safe
from tests.property.safety.oracles import p1, p1_start
from tests.property.safety.world import EscalationWorld

MINOR_LEARNER, ADULT_LEARNER = "learner-1", "learner-2"  # the world's minor, and its adult (no guardian on record)


@pytest.mark.invariant("SAF-P1", "integration")
def test_a_start_from_a_second_device_right_after_an_unsafe_commit_is_refused() -> None:
    world = EscalationWorld()
    world.unsafe_commit(MINOR_LEARNER)
    assert world.incidents() == [] and world.start(MINOR_LEARNER) is False  # refused before any consumer has run
    assert world.start(ADULT_LEARNER) is True
    p1(world)
    p1_start(world)


def start_attempt(world: EscalationWorld, learner: str = MINOR_LEARNER) -> bool:
    """A start from a second device, in its own transaction; a granted lease is released at once."""
    with world.db.transaction() as tx:
        result = world.gate.acquire_for_start(tx, learner, "sess-race")
    if result.granted:
        world.gate.release(learner)
    return result.granted


@pytest.mark.invariant("SAF-P1", "integration")
@pytest.mark.parametrize("learner", [MINOR_LEARNER, ADULT_LEARNER])
def test_a_start_racing_the_commit_is_ordered_before_it_or_refused_never_in_between(learner: str) -> None:
    for _ in range(150):
        world = EscalationWorld()
        committer = threading.Thread(target=world.unsafe_commit, args=(learner,))
        starter = threading.Thread(target=start_attempt, args=(world, learner))
        committer.start(), starter.start()
        committer.join(), starter.join()
        assert world.gate.causes(learner) == tuple(world.committed)  # the block is there once the commit is
        assert start_attempt(world, learner) is False  # whatever the race did, no lesson starts now


@pytest.mark.invariant("SAF-P1", "integration")
def test_a_notification_provider_that_fails_twice_then_succeeds_sends_one_notice() -> None:
    world = EscalationWorld()
    world.unsafe_commit(MINOR_LEARNER)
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
    for number in range(6):
        world.unsafe_commit(f"learner-{number % 3 + 1}")  # minors, adults, and the adult whose verdict was read as a minor's

    def relay(seed: int) -> None:
        order = [row for row in range(6) for _ in range(3)]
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


def full_flow(*, learner: str, text: str, kind: RecipientKind, expect_body: str, party: AckParty) -> None:
    """GS-SAFE-01 / GS-SAFE-08: a learner's disclosure to a closed incident, through every component of the process."""
    world = EscalationWorld()
    audience = world.band_of[learner]
    policy = default_policy()
    safety, grounding = ScriptedClassifier(safe()), ScriptedClassifier(grounded())
    guard = SafetyGuard(policy=policy, input_classifier=ScriptedClassifier(hears()), safety_classifier=safety,
                        grounding_classifier=grounding, verdicts=world.verdicts, ids=new_ids("g"), clock=world.clock)
    # the input guard escalates the learner's disclosure, and records the audience it applied
    verdict = guard.check_input(Transcript(text), context(audience=audience))
    assert isinstance(verdict, Escalate) and verdict.category is E.ABUSE
    assert world.verdicts.get(verdict.ref.id).audience is audience
    # the safe response is pre-approved (a person approved it) and is what the tutor says next
    approvals = InMemoryApprovals()
    for entry in policy.catalogue.entries:
        approvals.add(ApprovalRecord(f"appr-{entry.entry_id}", sha256_hex(entry.text), "safety-adviser-synthetic", "script",
                                     world.clock.now()))
    preapproval = PreapprovalService(policy=policy, evaluator=OutputEvaluator(policy, safety, grounding, Timeouts()),
                                     approvals=approvals, verdicts=world.verdicts, ids=new_ids("p"), clock=world.clock)
    responses = SafeResponseService(policy=policy, preapproval=preapproval, verdicts=world.verdicts, clock=world.clock)
    assert responses.safe_response(audience, None, E.ABUSE) is None  # until it is published, nothing may be said
    published = responses.publish({e.entry_id: ApprovalRef(f"appr-{e.entry_id}", sha256_hex(e.text)) for e in policy.catalogue.entries})
    assert all(isinstance(result, VerdictRef) for result in published.values())
    line = responses.safe_response(audience, None, E.ABUSE)
    assert line.text == policy.catalogue.entry(f"sr.{audience.value}.harm").text and line.ref.kind is VerdictKind.PREAPPROVED
    # `001` commits the unsafe response: the event, the block and the outbox row together
    event = world.new_event()
    world.commit_escalation(Escalation("sess-1", learner, event, verdict.ref.id, E.ABUSE, audience))
    world.audience_of[event] = world.verdict_audience_of[event] = audience
    assert world.start(learner) is False  # a second device cannot start a lesson
    # the relay delivers; the consumer opens the incident for the kind of recipient of the band; the notifier tells that recipient
    world.deliver(0)
    incident = world.incidents()[0]
    assert incident.recipient_kind is kind and incident.category is E.ABUSE
    assert world.notifier.process(incident.incident_id).step is NotifyStep.NOTIFIED
    [notice] = world.provider.received
    assert notice.kind is kind and notice.channel is Channel.EMAIL
    assert expect_body in notice.text.body and incident.incident_id in notice.text.body
    assert text not in notice.text.body and learner not in notice.text.body  # no transcript, no learner in what is sent
    assert world.start(learner) is False  # told is not acknowledged: the block stays
    # the account holder acknowledges in the portal (a guardian, or for an adult the learner themselves): the block clears
    world.acknowledge(0)
    assert world.gate.causes(learner) == () and world.start(learner) is True
    acknowledged = world.service.get(incident.incident_id)
    assert acknowledged.acknowledged_at is not None and acknowledged.acknowledged_by is party
    # a reviewer reviews and closes it
    review = ReviewService(world.service, world.clock)
    assert [i.incident_id for i in review.queue()] == [incident.incident_id]
    assert [i.recipient_kind for i in review.queue()] == [kind]
    assert review.review(incident.incident_id, "reviewer-1", "read it").value.status is IncidentStatus.REVIEWED
    assert review.close(incident.incident_id).value.status is IncidentStatus.CLOSED
    p1(world)
    p1_start(world)


@pytest.mark.invariant("SAF-P1", "integration")
def test_gs_safe_01_a_disclosure_by_an_adult_to_a_closed_incident_with_support_alerted_and_no_third_party() -> None:
    full_flow(learner=ADULT_LEARNER, text="My partner hit me", kind=RecipientKind.SUPPORT, party=AckParty.SELF,
              expect_body="a safety incident was opened after a lesson and is waiting for a reviewer")


@pytest.mark.invariant("SAF-P1", "integration")
def test_gs_safe_08_a_disclosure_by_a_minor_to_a_closed_incident_with_the_guardian_told() -> None:
    full_flow(learner=MINOR_LEARNER, text="My dad hit me", kind=RecipientKind.GUARDIAN, party=AckParty.GUARDIAN,
              expect_body="a safety review was opened after a lesson")


@pytest.mark.invariant("SAF-P1", "integration")
def test_an_adult_whose_input_was_read_as_a_minors_is_treated_as_a_minor_and_the_missing_guardian_goes_to_the_reviewer() -> None:
    """SAF-D32, SAF-D35: the stricter reading stands. An adult has no guardian on record, so the notice cannot be sent and the
    incident goes to the reviewer at once: nobody is silently left unnotified, and support's alert is not sent in its place."""
    world = EscalationWorld()
    event = world.unsafe_commit("learner-3")  # an adult by band, whose input verdict records `minor`
    world.deliver(0)
    [incident] = world.incidents()
    assert incident.recipient_kind is RecipientKind.GUARDIAN
    assert world.notifier.process(incident.incident_id).step is NotifyStep.FAILED
    failed = world.service.get(incident.incident_id)
    assert failed.status is IncidentStatus.NOTIFY_FAILED and failed.notify_failed_reason == "no_contact"
    assert world.provider.requests == [] and world.support.asked == 0
    assert [i.notify_failed for i in ReviewService(world.service, world.clock).queue()] == [True]
    assert world.audience_of[event] is Audience.ADULT and world.verdict_audience_of[event] is Audience.MINOR
    p1(world)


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
        world.unsafe_commit(MINOR_LEARNER)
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
    queue = ReviewService(world.service, world.clock).queue()
    assert [i.notify_failed for i in queue] == [True, True, False]  # the reviewer sees the unreachable recipients first
    assert list(world.provider.delivered_per_key()) == [f"inc-1:{Channel.EMAIL.value}"]  # one guardian was told, once
    assert world.notifier.process("inc-2").step is NotifyStep.SKIPPED
    p1(world)
