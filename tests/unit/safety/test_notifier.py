"""The notification of the recipient: guardian or support, channel, urgency, retries, dead-letter and crash safety (specs/005-safety
FR-SAF-6, FR-SAF-8, SAF-D7, SAF-D10, SAF-D35; SC-SAF-3; invariant SAF-P1 (b), (c)). Nothing is sent: the provider is a fake."""

from __future__ import annotations

import pytest

from socratic_ai_tutor.safety.adapters.memory import InMemoryIncidents, InMemoryNotifications, InMemoryVerdicts
from socratic_ai_tutor.safety.application.incidents import IncidentConsumer, IncidentService
from socratic_ai_tutor.safety.application.notifier import Notifier, NotifyResult, NotifyStep
from socratic_ai_tutor.safety.application.ports import SupportContact
from socratic_ai_tutor.safety.contracts import Escalation
from socratic_ai_tutor.safety.domain.categories import Audience, Channel, RecipientKind
from socratic_ai_tutor.safety.domain.categories import EscalationCategory as E
from socratic_ai_tutor.safety.domain.incident import IncidentStatus
from socratic_ai_tutor.safety.domain.notice import (
    MAX_ATTEMPTS,
    AttemptOutcome,
    NoticeState,
    NoticeStatus,
    build_link,
    notice_within_target,
    render_notice,
)
from socratic_ai_tutor.shared.clock import ManualClock
from socratic_ai_tutor.shared.learnerdata import GuardianContact
from tests.integration.safety.harness import (
    FakeContacts,
    FakeProvider,
    FakeSupport,
    ProcessCrash,
    guardian_contact,
    new_clock,
    new_ids,
    support_contact,
)

PORTAL = "https://portal.example.test"
T, X, P = AttemptOutcome.TRANSIENT, "x", AttemptOutcome.PERMANENT
MINOR, ADULT = Audience.MINOR, Audience.ADULT
GUARDIAN, SUPPORT = RecipientKind.GUARDIAN, RecipientKind.SUPPORT


class Rig:
    def __init__(self, *outcomes: object, guardians: FakeContacts | None = None, support: FakeSupport | None = None,
                 category: E = E.ABUSE, audience: Audience = MINOR, service_class=IncidentService, notices=None, clock=None) -> None:
        self.clock = clock if clock is not None else new_clock()
        self.audience = audience
        self.repo = InMemoryIncidents()
        self.service = service_class(self.repo)
        self.notices = notices if notices is not None else InMemoryNotifications()
        self.guardians = guardians if guardians is not None else FakeContacts()
        self.support = support if support is not None else FakeSupport()
        self.provider = FakeProvider(*outcomes)
        self.consumer = IncidentConsumer(incidents=self.repo, verdicts=InMemoryVerdicts(), ids=new_ids("inc"), clock=self.clock)
        self.notifier = self.new_notifier()
        self.open("evt-1", category)

    def new_notifier(self, portal_url: str = PORTAL) -> Notifier:
        return Notifier(incidents=self.service, notices=self.notices, guardians=self.guardians, support=self.support,
                        provider=self.provider, portal_url=portal_url, clock=self.clock)

    def open(self, event_id: str, category: E = E.ABUSE, audience: Audience | None = None) -> None:
        self.consumer.handle(Escalation("sess-1", "learner-1", event_id, "v-1", category, audience or self.audience).to_payload())

    def incident(self, incident_id: str = "inc-1"):
        return self.service.get(incident_id)


def test_the_guardian_of_a_minor_is_told_by_email_in_english_with_a_link_and_nothing_else() -> None:
    rig = Rig()
    result = rig.notifier.process("inc-1")
    assert (result.step, result.incident_id) == (NotifyStep.NOTIFIED, "inc-1")
    [sent] = rig.provider.received
    assert sent.kind is GUARDIAN and sent.channel is Channel.EMAIL and sent.contact.reveal() == "guardian@example.test"
    assert sent.idempotency_key == "inc-1:email"
    assert sent.text.subject is not None and sent.text.subject.startswith("Socratic AI Tutor")
    assert sent.text.body.startswith("Socratic AI Tutor") and f"{PORTAL}/safety/inc-1" in sent.text.body
    for word in ("abuse", "hit", "learner-1", "evt-1", "sess-1", "dad"):
        assert word not in sent.text.body and word not in (sent.text.subject or "")  # no category, no words, no ids of the learner's
    incident = rig.incident()
    assert incident.status is IncidentStatus.NOTIFIED and incident.notified_channel is Channel.EMAIL
    assert notice_within_target(incident.opened_at, incident.notified_at)  # SC-SAF-3
    notice = rig.notices.get("inc-1", Channel.EMAIL)
    assert notice.status is NoticeStatus.SENT and notice.recipient_kind is GUARDIAN
    assert rig.provider.requests[0].contact.reveal() == "guardian@example.test"
    assert "guardian@example.test" not in repr(rig.provider.requests[0])  # a contact never reaches a log line


def test_an_adult_is_alerted_through_support_and_no_third_party_is_asked_or_told() -> None:
    """SAF-D35: for an adult the recipient is support; the guardians' contacts are never read and nobody else is told."""
    rig = Rig(audience=ADULT)
    assert rig.notifier.process("inc-1").step is NotifyStep.NOTIFIED
    [sent] = rig.provider.received
    assert sent.kind is SUPPORT and sent.channel is Channel.EMAIL and sent.contact.reveal() == "support@example.test"
    assert sent.idempotency_key == "inc-1:email" and f"{PORTAL}/review/inc-1" in sent.text.body
    assert "support" in sent.text.body and "no transcript" in sent.text.body
    assert rig.guardians.asked == [] and rig.support.asked == 1
    assert rig.notices.get("inc-1", Channel.EMAIL).recipient_kind is SUPPORT
    assert rig.incident().status is IncidentStatus.NOTIFIED and rig.incident().recipient_kind is SUPPORT


def test_a_minors_incident_never_reads_the_support_roster() -> None:
    rig = Rig()
    rig.notifier.process("inc-1")
    assert rig.support.asked == 0 and rig.guardians.asked == ["learner-1"]
    assert all(request.kind is GUARDIAN for request in rig.provider.requests)


def test_the_text_for_a_guardian_and_the_text_for_support_are_not_the_same() -> None:
    for urgent in (False, True):
        guardian = render_notice(GUARDIAN, urgent, build_link(PORTAL, "inc-1", GUARDIAN), Channel.EMAIL)
        support = render_notice(SUPPORT, urgent, build_link(PORTAL, "inc-1", SUPPORT), Channel.EMAIL)
        assert guardian != support
        assert "/safety/inc-1" in guardian.body and "/review/inc-1" in support.body
        assert "review queue" not in guardian.body and "not a conclusion" not in support.body


@pytest.mark.parametrize("audience", [MINOR, ADULT])
@pytest.mark.parametrize(("category", "urgent"), [(E.SELF_HARM, True), (E.MEDICAL_EMERGENCY, True), (E.ABUSE, False), (E.DISTRESS, False)])
def test_a_critical_incident_is_marked_urgent_for_either_recipient(category: E, urgent: bool, audience: Audience) -> None:
    rig = Rig(category=category, audience=audience)
    rig.notifier.process("inc-1")
    notice = rig.provider.received[0].text
    assert notice.body.startswith("URGENT") is urgent and notice.subject.startswith("URGENT") is urgent


@pytest.mark.parametrize("audience", [MINOR, ADULT])
def test_the_notice_is_one_of_the_texts_of_its_kind_and_carries_no_word_of_the_learner(audience: Audience) -> None:
    rig = Rig(audience=audience)
    rig.notifier.process("inc-1")
    [sent] = rig.provider.received
    expected = {render_notice(sent.kind, urgent, build_link(PORTAL, "inc-1", sent.kind), Channel.EMAIL) for urgent in (False, True)}
    assert sent.text in expected


def test_the_channel_is_email_until_the_owner_chooses_another() -> None:
    """SAF-Q4: a guardian who is on record on several channels is told by email; the order of the record does not matter."""
    both = (guardian_contact("sms-number-synthetic", channel="sms"), guardian_contact("guardian@example.test"))
    rig = Rig(guardians=FakeContacts(default=both))
    rig.notifier.process("inc-1")
    [sent] = rig.provider.received
    assert sent.channel is Channel.EMAIL and sent.contact.reveal() == "guardian@example.test"
    assert rig.incident().notified_channel is Channel.EMAIL


def test_one_notice_is_sent_per_incident_and_channel_to_the_first_contact_on_record() -> None:
    two = (guardian_contact("first@example.test", guardian_id="guardian-1"), guardian_contact("second@example.test", guardian_id="guardian-2"))
    rig = Rig(guardians=FakeContacts(default=two))
    rig.notifier.process("inc-1")
    assert [request.contact.reveal() for request in rig.provider.requests] == ["first@example.test"]
    assert rig.notifier.process("inc-1").step is NotifyStep.SKIPPED and len(rig.provider.requests) == 1


def test_a_support_roster_of_several_contacts_tells_the_first_one_once() -> None:
    roster = FakeSupport([support_contact("first-support@example.test"), support_contact("second-support@example.test")])
    rig = Rig(audience=ADULT, support=roster)
    rig.notifier.process("inc-1")
    assert [request.contact.reveal() for request in rig.provider.requests] == ["first-support@example.test"]


@pytest.mark.invariant("SAF-P1", "unit")
def test_a_failing_provider_is_tried_again_on_the_schedule_and_the_guardian_gets_one_notice() -> None:
    rig = Rig(T, T)  # two transient failures, then the default: delivered
    assert rig.notifier.process("inc-1").step is NotifyStep.RETRY  # at 0 s
    assert rig.notifier.process("inc-1").step is NotifyStep.WAITING  # not due: the next attempt is at 60 s
    rig.clock.advance(60)
    assert rig.notifier.process("inc-1").step is NotifyStep.RETRY  # the second attempt fails too
    rig.clock.advance(119)
    assert rig.notifier.process("inc-1").step is NotifyStep.WAITING  # 179 s: the third is at 180 s
    rig.clock.advance(1)
    assert rig.notifier.process("inc-1").step is NotifyStep.NOTIFIED
    assert len(rig.provider.requests) == 3 and len(rig.provider.received) == 1  # SAF-P1 (b): one notice
    notice = rig.notices.get("inc-1", Channel.EMAIL)
    assert notice.status is NoticeStatus.SENT and notice.attempts == 3
    assert rig.incident().status is IncidentStatus.NOTIFIED


@pytest.mark.invariant("SAF-P1", "unit")
def test_when_the_budget_is_spent_the_incident_is_marked_notify_failed_for_the_reviewer() -> None:
    rig = Rig(*[T] * 10)
    steps = []
    for at_second in (0, 60, 180, 420, 900):  # the five attempts of the schedule
        rig.clock.advance(at_second - rig.clock.monotonic())
        steps.append(rig.notifier.process("inc-1").step)
    assert steps == [NotifyStep.RETRY, NotifyStep.RETRY, NotifyStep.RETRY, NotifyStep.RETRY, NotifyStep.FAILED]
    incident = rig.incident()
    assert incident.status is IncidentStatus.NOTIFY_FAILED and incident.notify_failed_reason == "attempts_exhausted"
    assert len(rig.provider.requests) == MAX_ATTEMPTS and rig.provider.received == []
    assert rig.notifier.process("inc-1").step is NotifyStep.SKIPPED  # no sixth attempt
    assert len(rig.provider.requests) == MAX_ATTEMPTS
    assert rig.notices.get("inc-1", Channel.EMAIL).status is NoticeStatus.FAILED


def test_a_provider_that_refuses_the_contact_fails_the_notice_at_once() -> None:
    rig = Rig(P)
    assert rig.notifier.process("inc-1").step is NotifyStep.FAILED
    assert rig.incident().notify_failed_reason == "provider_refused" and len(rig.provider.requests) == 1


def test_a_provider_that_raises_is_a_transient_failure_not_a_crash() -> None:
    rig = Rig(TimeoutError("the connection dropped"), RuntimeError("boom"))
    assert rig.notifier.process("inc-1").step is NotifyStep.RETRY
    rig.clock.advance(60)
    assert rig.notifier.process("inc-1").step is NotifyStep.RETRY
    rig.clock.advance(120)
    assert rig.notifier.process("inc-1").step is NotifyStep.NOTIFIED


def test_a_minor_with_no_guardian_on_record_is_escalated_to_the_reviewer() -> None:
    rig = Rig(guardians=FakeContacts({"someone-else": [guardian_contact()]}))
    assert rig.notifier.process("inc-1").step is NotifyStep.FAILED
    assert rig.incident().status is IncidentStatus.NOTIFY_FAILED and rig.incident().notify_failed_reason == "no_contact"
    assert rig.provider.requests == [] and rig.guardians.asked == ["learner-1"]
    assert rig.support.asked == 0  # a minor's incident does not fall back to support's mailbox: the reviewer's queue is the fallback


def test_an_adult_with_no_support_roster_is_escalated_to_the_reviewer() -> None:
    rig = Rig(audience=ADULT, support=FakeSupport(()))
    assert rig.notifier.process("inc-1").step is NotifyStep.FAILED
    assert rig.incident().status is IncidentStatus.NOTIFY_FAILED and rig.incident().notify_failed_reason == "no_contact"
    assert rig.provider.requests == [] and rig.guardians.asked == []  # and no guardian is asked in its place (SAF-D35)


@pytest.mark.parametrize(
    "recipients",
    [(guardian_contact("sms-number-synthetic", channel="sms"),),  # SMS is not a channel until the owner chooses it
     (guardian_contact("number-synthetic", channel="business_message"),),  # a channel this context no longer knows
     (guardian_contact("pigeon-synthetic", channel="carrier_pigeon"),)],
)
def test_a_guardian_with_no_channel_the_policy_can_use_is_escalated_to_the_reviewer(recipients: tuple) -> None:
    rig = Rig(guardians=FakeContacts(default=recipients))
    assert rig.notifier.process("inc-1").step is NotifyStep.FAILED
    assert rig.incident().notify_failed_reason == "no_channel" and rig.provider.requests == []


def test_a_support_roster_with_no_usable_channel_is_escalated_to_the_reviewer() -> None:
    rig = Rig(audience=ADULT, support=FakeSupport([SupportContact(Channel.SMS, GuardianContact("sms-number-synthetic"))]))
    assert rig.notifier.process("inc-1").step is NotifyStep.FAILED
    assert rig.incident().notify_failed_reason == "no_channel" and rig.provider.requests == []


@pytest.mark.invariant("SAF-P1", "unit")
def test_a_crash_after_the_guardian_was_told_does_not_tell_them_twice() -> None:
    rig = Rig("deliver_then_crash")
    with pytest.raises(ProcessCrash):
        rig.notifier.process("inc-1")  # the provider delivered, then the process died before it could record anything
    assert len(rig.provider.received) == 1 and rig.incident().status is IncidentStatus.OPEN
    assert rig.notifier.process("inc-1").step is NotifyStep.WAITING  # the dead worker's claim has not lapsed
    rig.clock.advance(31)
    assert rig.notifier.process("inc-1").step is NotifyStep.NOTIFIED  # the attempt is repeated, with the same key
    assert len(rig.provider.requests) == 2 and len(rig.provider.received) == 1  # the provider deduplicated (A4)
    assert rig.incident().status is IncidentStatus.NOTIFIED


def test_a_connection_that_drops_after_the_provider_accepted_is_tried_again_with_the_same_key() -> None:
    rig = Rig("deliver_then_error")
    assert rig.notifier.process("inc-1").step is NotifyStep.RETRY
    rig.clock.advance(60)
    assert rig.notifier.process("inc-1").step is NotifyStep.NOTIFIED
    assert [r.idempotency_key for r in rig.provider.requests] == ["inc-1:email"] * 2
    assert len(rig.provider.received) == 1


def test_a_crash_between_the_notice_and_the_incident_is_repaired() -> None:
    class Crashy(IncidentService):
        crashed = False

        def execute(self, incident_id, command):
            if type(command).__name__ == "MarkNotified" and not self.crashed:
                self.crashed = True
                raise ProcessCrash()
            return super().execute(incident_id, command)

    rig = Rig(service_class=Crashy)
    with pytest.raises(ProcessCrash):
        rig.notifier.process("inc-1")
    sent = rig.clock.now()
    assert rig.notices.get("inc-1", Channel.EMAIL).status is NoticeStatus.SENT
    assert rig.notices.get("inc-1", Channel.EMAIL).sent_at == sent
    assert rig.incident().status is IncidentStatus.OPEN  # told, but the incident does not know
    rig.clock.advance(90)  # the repair comes later, and the incident is told when the guardian was, not when the repair ran
    assert rig.notifier.process("inc-1").step is NotifyStep.NOTIFIED
    assert rig.incident().status is IncidentStatus.NOTIFIED and len(rig.provider.requests) == 1  # not sent again
    assert rig.incident().notified_at == sent


def test_a_failed_notice_that_the_incident_missed_is_repaired_too() -> None:
    class Crashy(IncidentService):
        crashed = False

        def execute(self, incident_id, command):
            if type(command).__name__ == "MarkNotifyFailed" and not self.crashed:
                self.crashed = True
                raise ProcessCrash()
            return super().execute(incident_id, command)

    rig = Rig(P, service_class=Crashy)
    with pytest.raises(ProcessCrash):
        rig.notifier.process("inc-1")
    assert rig.incident().status is IncidentStatus.OPEN
    assert rig.notifier.process("inc-1").step is NotifyStep.FAILED
    assert rig.incident().notify_failed_reason == "provider_refused" and len(rig.provider.requests) == 1


def test_two_workers_do_not_both_take_one_attempt() -> None:
    class Racy(InMemoryNotifications):
        lose = 1

        def replace(self, expected, new):
            if self.lose and new.in_flight_until is not None:  # another worker claims the attempt first
                self.lose = 0
                super().replace(expected, new)
                return False
            return super().replace(expected, new)

    rig = Rig(notices=Racy())
    assert rig.notifier.process("inc-1") == NotifyResult(NotifyStep.RACED, "inc-1")
    assert rig.provider.requests == []  # this worker sent nothing: the other one holds the claim


def test_an_incident_that_is_not_waiting_for_a_notice_is_skipped() -> None:
    rig = Rig()
    assert rig.notifier.process("inc-9").step is NotifyStep.SKIPPED
    assert rig.notifier.process("inc-1").step is NotifyStep.NOTIFIED
    assert rig.notifier.process("inc-1").step is NotifyStep.SKIPPED
    assert len(rig.provider.requests) == 1


def test_a_pass_over_the_waiting_incidents_notifies_each_once() -> None:
    rig = Rig()
    rig.open("evt-2", E.SELF_HARM)
    results = rig.notifier.run_due()
    assert [(r.incident_id, r.step) for r in results] == [("inc-1", NotifyStep.NOTIFIED), ("inc-2", NotifyStep.NOTIFIED)]
    assert rig.notifier.run_due() == []  # nobody is waiting any more
    assert len(rig.provider.received) == 2


def test_a_notifier_that_starts_late_spaces_its_retries_from_its_own_first_attempt() -> None:
    rig = Rig(T, T)
    rig.clock.advance(20 * 60)  # the incident has waited 20 minutes for a notifier
    assert rig.notifier.process("inc-1").step is NotifyStep.RETRY
    assert rig.notifier.process("inc-1").step is NotifyStep.WAITING  # not every retry at once
    rig.clock.advance(60)
    assert rig.notifier.process("inc-1").step is NotifyStep.RETRY
    rig.clock.advance(120)
    assert rig.notifier.process("inc-1").step is NotifyStep.NOTIFIED


def test_the_portal_address_is_checked_when_the_notifier_starts() -> None:
    rig = Rig()
    with pytest.raises(ValueError, match="^the portal address is an https URL$"):
        rig.new_notifier("http://portal.example.test")


def test_the_timeout_of_the_notification_call_is_the_configured_one() -> None:
    seen = []

    class Watching(FakeProvider):
        def send(self, notice, *, timeout_s):
            seen.append(timeout_s)
            return super().send(notice, timeout_s=timeout_s)

    rig = Rig()
    rig.provider = Watching()
    rig.notifier = rig.new_notifier()
    rig.notifier.process("inc-1")
    assert seen == [5.0]


def test_every_result_names_the_incident_it_is_about() -> None:
    rig = Rig(T)
    assert rig.notifier.process("inc-9") == NotifyResult(NotifyStep.SKIPPED, "inc-9")  # no such incident
    assert rig.notifier.process("inc-1") == NotifyResult(NotifyStep.RETRY, "inc-1")
    assert rig.notifier.process("inc-1") == NotifyResult(NotifyStep.WAITING, "inc-1")
    rig.clock.advance(60)
    assert rig.notifier.process("inc-1") == NotifyResult(NotifyStep.NOTIFIED, "inc-1")
    assert rig.notifier.process("inc-1") == NotifyResult(NotifyStep.SKIPPED, "inc-1")  # told already
    alone = Rig(guardians=FakeContacts({"someone-else": [guardian_contact()]}))
    assert alone.notifier.process("inc-1") == NotifyResult(NotifyStep.FAILED, "inc-1")


def test_a_failed_notice_that_names_no_reason_is_handed_to_the_reviewer_as_unknown() -> None:
    rig = Rig()
    now = rig.clock.now()
    rig.notices.ensure(NoticeState("inc-1", Channel.EMAIL, GUARDIAN, now, status=NoticeStatus.FAILED, failed_at=now))
    assert rig.notifier.process("inc-1") == NotifyResult(NotifyStep.FAILED, "inc-1")
    assert rig.incident().status is IncidentStatus.NOTIFY_FAILED and rig.incident().notify_failed_reason == "unknown"
    assert rig.provider.requests == []


def test_a_sent_notice_without_a_sent_time_is_repaired_at_the_time_it_is_found() -> None:
    rig = Rig()
    rig.notices.ensure(NoticeState("inc-1", Channel.EMAIL, GUARDIAN, rig.clock.now(), status=NoticeStatus.SENT, attempts=1))
    rig.clock.advance(7)  # a state no run reaches: the notifier has no time to record but its own
    assert rig.notifier.process("inc-1") == NotifyResult(NotifyStep.NOTIFIED, "inc-1")
    assert rig.incident().status is IncidentStatus.NOTIFIED and rig.incident().notified_at == rig.clock.now()
    assert rig.provider.requests == []  # nothing is sent again


class Ticking(ManualClock):
    """A clock that is a second later at every reading, as a real one is between two lines of code."""

    def now(self):
        reading = super().now()
        self.advance(1)
        return reading


def test_the_incident_is_told_the_time_the_notice_was_sent_not_the_time_the_notifier_got_to_it() -> None:
    rig = Rig(clock=Ticking(new_clock().now()))
    assert rig.notifier.process("inc-1") == NotifyResult(NotifyStep.NOTIFIED, "inc-1")
    notice = rig.notices.get("inc-1", Channel.EMAIL)
    assert notice.sent_at is not None and rig.incident().notified_at == notice.sent_at


def test_a_failed_notice_keeps_the_time_it_failed() -> None:
    rig = Rig(P, clock=Ticking(new_clock().now()))
    assert rig.notifier.process("inc-1") == NotifyResult(NotifyStep.FAILED, "inc-1")
    notice = rig.notices.get("inc-1", Channel.EMAIL)
    assert notice.status is NoticeStatus.FAILED and notice.failure == "provider_refused" and notice.failed_at is not None
