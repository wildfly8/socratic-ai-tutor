"""The guardian notification: channel, language, urgency, retries, dead-letter and crash safety (specs/005-safety FR-SAF-6,
FR-SAF-8, SAF-D7, SAF-D10; SC-SAF-3; invariant SAF-P1 (b), (c)). Nothing is sent: the provider is a fake."""

from __future__ import annotations

import pytest

from socratic_ai_tutor.safety.adapters.memory import InMemoryIncidents, InMemoryNotifications, InMemoryVerdicts
from socratic_ai_tutor.safety.application.incidents import IncidentConsumer, IncidentService
from socratic_ai_tutor.safety.application.notifier import Notifier, NotifyResult, NotifyStep
from socratic_ai_tutor.safety.application.ports import NoticeTarget
from socratic_ai_tutor.safety.contracts import Escalation
from socratic_ai_tutor.safety.domain.categories import Channel
from socratic_ai_tutor.safety.domain.categories import EscalationCategory as E
from socratic_ai_tutor.safety.domain.incident import IncidentStatus
from socratic_ai_tutor.safety.domain.notice import MAX_ATTEMPTS, AttemptOutcome, NoticeState, NoticeStatus, notice_within_target
from socratic_ai_tutor.shared.childdata import GuardianContact
from socratic_ai_tutor.shared.clock import ManualClock
from tests.integration.safety.harness import (
    FakeDirectory,
    FakeProvider,
    ProcessCrash,
    american_guardian,
    korean_guardian,
    new_clock,
    new_ids,
)

PORTAL = "https://portal.example.test"
T, X, P = AttemptOutcome.TRANSIENT, "x", AttemptOutcome.PERMANENT


class Rig:
    def __init__(self, *outcomes: object, target: NoticeTarget | None = None, directory: FakeDirectory | None = None,
                 category: E = E.ABUSE, service_class=IncidentService, notices=None, clock=None) -> None:
        self.clock = clock if clock is not None else new_clock()
        self.repo = InMemoryIncidents()
        self.service = service_class(self.repo)
        self.notices = notices if notices is not None else InMemoryNotifications()
        self.directory = directory or FakeDirectory(default=target or korean_guardian())
        self.provider = FakeProvider(*outcomes)
        self.consumer = IncidentConsumer(incidents=self.repo, verdicts=InMemoryVerdicts(), ids=new_ids("inc"), clock=self.clock)
        self.notifier = Notifier(incidents=self.service, notices=self.notices, directory=self.directory,
                                 provider=self.provider, portal_url=PORTAL, clock=self.clock)
        self.open("evt-1", category)

    def open(self, event_id: str, category: E = E.ABUSE) -> None:
        self.consumer.handle(Escalation("sess-1", "child-1", event_id, "v-1", category).to_payload())

    def incident(self, incident_id: str = "inc-1"):
        return self.service.get(incident_id)


def test_the_guardian_is_told_on_their_channel_in_their_language_with_a_link_and_nothing_else() -> None:
    rig = Rig()
    result = rig.notifier.process("inc-1")
    assert (result.step, result.incident_id) == (NotifyStep.NOTIFIED, "inc-1")
    [sent] = rig.provider.received
    assert sent.channel is Channel.BUSINESS_MESSAGE and sent.contact.reveal() == "synthetic-business-contact"
    assert sent.idempotency_key == "inc-1:business_message"
    assert sent.text.body.startswith("[소크라틱 AI 튜터]") and f"{PORTAL}/safety/inc-1" in sent.text.body
    assert sent.text.template_key == "safety_notice" and sent.text.subject is None
    for word in ("abuse", "학대", "hit", "때렸", "child-1", "evt-1", "sess-1"):
        assert word not in sent.text.body  # no category, no words, no ids of the child's
    incident = rig.incident()
    assert incident.status is IncidentStatus.NOTIFIED and incident.notified_channel is Channel.BUSINESS_MESSAGE
    assert notice_within_target(incident.opened_at, incident.notified_at)  # SC-SAF-3
    assert rig.notices.get("inc-1", Channel.BUSINESS_MESSAGE).status is NoticeStatus.SENT
    assert rig.provider.requests[0].contact.reveal() == "synthetic-business-contact"
    assert "synthetic" not in repr(rig.provider.requests[0])  # a contact never reaches a log line


@pytest.mark.parametrize(("category", "urgent"), [(E.SELF_HARM, True), (E.MEDICAL_EMERGENCY, True), (E.ABUSE, False), (E.DISTRESS, False)])
def test_a_critical_incident_is_marked_urgent(category: E, urgent: bool) -> None:
    rig = Rig(category=category)
    rig.notifier.process("inc-1")
    notice = rig.provider.received[0].text
    assert notice.template_key == ("safety_notice_urgent" if urgent else "safety_notice")
    assert ("[긴급]" in notice.body) is urgent


def test_a_us_guardian_gets_an_email_in_english() -> None:
    rig = Rig(target=american_guardian())
    rig.notifier.process("inc-1")
    [sent] = rig.provider.received
    assert sent.channel is Channel.EMAIL and sent.text.subject is not None and sent.text.body.startswith("Socratic AI Tutor")
    assert sent.idempotency_key == "inc-1:email" and rig.incident().notified_channel is Channel.EMAIL


def test_a_korean_guardian_with_only_sms_gets_a_text_message() -> None:
    rig = Rig(target=korean_guardian(business=False))
    rig.notifier.process("inc-1")
    assert rig.provider.received[0].channel is Channel.SMS and rig.incident().notified_channel is Channel.SMS


def test_an_english_speaking_guardian_in_korea_gets_english_on_a_korean_channel() -> None:
    rig = Rig(target=korean_guardian(language="en"))
    rig.notifier.process("inc-1")
    [received] = rig.provider.received
    assert received.text.body.startswith("Socratic AI Tutor") and received.channel is Channel.BUSINESS_MESSAGE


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
    notice = rig.notices.get("inc-1", Channel.BUSINESS_MESSAGE)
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
    assert rig.notices.get("inc-1", Channel.BUSINESS_MESSAGE).status is NoticeStatus.FAILED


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


def test_a_child_with_no_guardian_on_record_is_escalated_to_the_reviewer() -> None:
    rig = Rig(directory=FakeDirectory({"someone-else": korean_guardian()}))
    assert rig.notifier.process("inc-1").step is NotifyStep.FAILED
    assert rig.incident().status is IncidentStatus.NOTIFY_FAILED and rig.incident().notify_failed_reason == "no_contact"
    assert rig.provider.requests == [] and rig.directory.asked == ["child-1"]


@pytest.mark.parametrize(
    "target",
    [NoticeTarget("KR", "ko", ((Channel.EMAIL, GuardianContact("g@example.test")),)),  # email is not a Korean channel
     NoticeTarget("JP", "en", ((Channel.SMS, GuardianContact("synthetic-sms-contact")),)),  # no channel decided for JP
     NoticeTarget("US", "en", ((Channel.SMS, GuardianContact("synthetic-sms-contact")),)),
     NoticeTarget("KR", "ko", ())],
)
def test_a_guardian_the_policy_has_no_channel_for_is_escalated_to_the_reviewer(target: NoticeTarget) -> None:
    rig = Rig(target=target)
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
    assert [r.idempotency_key for r in rig.provider.requests] == ["inc-1:business_message"] * 2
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
    assert rig.notices.get("inc-1", Channel.BUSINESS_MESSAGE).status is NoticeStatus.SENT
    assert rig.notices.get("inc-1", Channel.BUSINESS_MESSAGE).sent_at == sent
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
        Notifier(incidents=rig.service, notices=rig.notices, directory=rig.directory, provider=rig.provider,
                 portal_url="http://portal.example.test", clock=rig.clock)


def test_the_timeout_of_the_notification_call_is_the_configured_one() -> None:
    seen = []

    class Watching(FakeProvider):
        def send(self, notice, *, timeout_s):
            seen.append(timeout_s)
            return super().send(notice, timeout_s=timeout_s)

    rig = Rig()
    rig.provider = Watching()
    rig.notifier = Notifier(incidents=rig.service, notices=rig.notices, directory=rig.directory, provider=rig.provider,
                            portal_url=PORTAL, clock=rig.clock)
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
    alone = Rig(directory=FakeDirectory({"someone-else": korean_guardian()}))
    assert alone.notifier.process("inc-1") == NotifyResult(NotifyStep.FAILED, "inc-1")


def test_a_failed_notice_that_names_no_reason_is_handed_to_the_reviewer_as_unknown() -> None:
    rig = Rig()
    now = rig.clock.now()
    rig.notices.ensure(NoticeState("inc-1", Channel.BUSINESS_MESSAGE, now, status=NoticeStatus.FAILED, failed_at=now))
    assert rig.notifier.process("inc-1") == NotifyResult(NotifyStep.FAILED, "inc-1")
    assert rig.incident().status is IncidentStatus.NOTIFY_FAILED and rig.incident().notify_failed_reason == "unknown"
    assert rig.provider.requests == []


def test_a_sent_notice_without_a_sent_time_is_repaired_at_the_time_it_is_found() -> None:
    rig = Rig()
    rig.notices.ensure(NoticeState("inc-1", Channel.BUSINESS_MESSAGE, rig.clock.now(), status=NoticeStatus.SENT, attempts=1))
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
    notice = rig.notices.get("inc-1", Channel.BUSINESS_MESSAGE)
    assert notice.sent_at is not None and rig.incident().notified_at == notice.sent_at


def test_a_failed_notice_keeps_the_time_it_failed() -> None:
    rig = Rig(P, clock=Ticking(new_clock().now()))
    assert rig.notifier.process("inc-1") == NotifyResult(NotifyStep.FAILED, "inc-1")
    notice = rig.notices.get("inc-1", Channel.BUSINESS_MESSAGE)
    assert notice.status is NoticeStatus.FAILED and notice.failure == "provider_refused" and notice.failed_at is not None
