"""The teacher alert, the class escalation's commit and its consumer (specs/005-safety FR-SAF-10, FR-SAF-11, FR-SAF-13, SAF-D24, SAF-D25,
SAF-D26, SAF-D28; invariant SAF-P1 S5, S6, (b'), (c'), (d); GS-GRP-05, GS-GRP-10, GS-GRP-11). Nothing is sent: the console is a fake."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

import pytest

from arkacademy.family.contracts import GateRefusal
from arkacademy.safety.adapters.memory import FakeTeacherConsole, InMemoryIncidents, InMemoryNotifications, InMemoryVerdicts, StaticRoster
from arkacademy.safety.application.incidents import HandledKind, IncidentService, ReviewService
from arkacademy.safety.application.teacher_alerts import (
    AlertStep,
    ClassEscalationCommit,
    ClassEscalationConsumer,
    TeacherAlertNotifier,
)
from arkacademy.safety.contracts import (
    CLASS_TOPIC,
    AttributedFlag,
    BlockRefused,
    BreakoutAckLost,
    TeacherAlert,
    UnattributedFlag,
    decode_class_escalation,
)
from arkacademy.safety.domain.categories import Channel
from arkacademy.safety.domain.categories import EscalationCategory as E
from arkacademy.safety.domain.incident import IncidentStatus, MarkNotified
from arkacademy.safety.domain.notice import TEACHER_RETRY_OFFSETS_S, AttemptOutcome, NoticeStatus
from arkacademy.shared.result import Err, Ok
from tests.integration.safety.harness import Database, FakeGate, FakeOutbox, ProcessCrash, new_clock, new_ids

T, P = AttemptOutcome.TRANSIENT, AttemptOutcome.PERMANENT


class Rig:
    def __init__(self, *outcomes, names=None, connected=True) -> None:
        self.clock = new_clock()
        self.repo = InMemoryIncidents()
        self.service = IncidentService(self.repo)
        self.notices = InMemoryNotifications()
        self.console = FakeTeacherConsole(*outcomes, connected=connected)
        self.roster = StaticRoster(names if names is not None else {("class-1", "child-1"): "Amy"})
        self.consumer = ClassEscalationConsumer(incidents=self.repo, verdicts=InMemoryVerdicts(), ids=new_ids("inc"), clock=self.clock)
        self.notifier = TeacherAlertNotifier(incidents=self.service, notices=self.notices, roster=self.roster, console=self.console,
                                             clock=self.clock)

    def flag(self, flag) -> str:
        handled = self.consumer.handle(flag.to_payload())
        assert handled.kind is HandledKind.CREATED
        return handled.incident_id


ATTRIBUTED = AttributedFlag("class-1", "main", "child-1", E.SELF_HARM, "evt-1", "v-1")
UNATTRIBUTED = UnattributedFlag("class-1", "b1", "Overlap", E.DISTRESS, "evt-2", "v-2")
LOST = BreakoutAckLost("class-1", "b1", "evt-3")


# --- the consumer ------------------------------------------------------------------------------------------------------------


@pytest.mark.invariant("SAF-P1", "unit")
def test_an_attributed_flag_opens_a_child_incident_of_its_class() -> None:
    rig = Rig()
    incident_id = rig.flag(ATTRIBUTED)
    state = rig.service.get(incident_id)
    assert (state.child_id, state.class_id, state.room_id, state.session_id) == ("child-1", "class-1", "main", "class-1")
    assert state.category is E.SELF_HARM and state.source_event_id == "evt-1" and state.verdict_id == "v-1"


@pytest.mark.invariant("SAF-P1", "unit")
def test_an_unattributed_flag_opens_a_class_level_incident_with_no_child_anywhere() -> None:  # S6, (d)
    rig = Rig()
    incident_id = rig.flag(UNATTRIBUTED)
    state = rig.service.get(incident_id)
    assert state.child_id is None and state.session_id is None and (state.class_id, state.room_id) == ("class-1", "b1")
    assert state.category is E.DISTRESS and state.verdict_id == "v-2"
    stored = repr(rig.repo.load(incident_id))
    assert "child" not in stored  # nothing in the incident's log names a child
    assert "Overlap" not in stored  # the reason lives in the flag, which the incident does not keep


def test_a_lost_console_opens_a_class_level_incident_with_no_category() -> None:  # SAF-D28
    rig = Rig()
    state = rig.service.get(rig.flag(LOST))
    assert state.child_id is None and state.category is None and state.verdict_id is None and state.severity.name == "HIGH"


@pytest.mark.invariant("SAF-P1", "unit")
def test_redelivery_creates_one_incident_per_class_event() -> None:  # S3, (b')
    rig = Rig()
    first = rig.consumer.handle(ATTRIBUTED.to_payload())
    for flag in (ATTRIBUTED, ATTRIBUTED, UNATTRIBUTED, UNATTRIBUTED, LOST, LOST):
        again = rig.consumer.handle(flag.to_payload())
        assert again.kind in (HandledKind.DUPLICATE, HandledKind.CREATED)
    assert len(rig.repo.list_ids()) == 3
    assert rig.consumer.handle(ATTRIBUTED.to_payload()).kind is HandledKind.DUPLICATE
    assert rig.consumer.handle(ATTRIBUTED.to_payload()).incident_id == first.incident_id


def test_the_incident_takes_the_language_of_the_verdict_when_there_is_one() -> None:
    from arkacademy.safety.domain.categories import Direction, VerdictKind
    from arkacademy.safety.domain.verdict import Verdict

    rig = Rig()
    rig.consumer._verdicts.append(Verdict("v-1", Direction.INPUT, "a" * 64, "pol-1", VerdictKind.ESCALATE, (), new_clock().now(), language="ko"))
    assert rig.service.get(rig.flag(ATTRIBUTED)).language == "ko"
    assert rig.service.get(rig.flag(UNATTRIBUTED)).language is None  # v-2 is unknown: a reviewer who speaks any language may see it


def test_a_message_that_is_not_a_class_flag_is_counted_and_never_retried() -> None:
    rig = Rig()
    for payload in (None, "text", 7, [], {}, {"kind": "other"}, {**ATTRIBUTED.to_payload(), "category": "nope"},
                    {**ATTRIBUTED.to_payload(), "child_id": "bad id"}, {**UNATTRIBUTED.to_payload(), "reason": "because"},
                    {**LOST.to_payload(), "room_id": None}):
        assert rig.consumer.handle(payload).kind is HandledKind.REJECTED
    assert rig.consumer.rejected == 10 and rig.repo.list_ids() == ()


def test_the_flags_decode_from_their_payloads_and_quote_nothing() -> None:
    for flag in (ATTRIBUTED, UNATTRIBUTED, LOST):
        decoded = decode_class_escalation(flag.to_payload())
        assert isinstance(decoded, Ok) and decoded.value == flag
    err = decode_class_escalation({"kind": "attributed", "class_id": "SECRET words here"})
    assert isinstance(err, Err) and "SECRET" not in repr(err)
    legacy = {**ATTRIBUTED.to_payload(), "input_verdict_ref": "v-1"}  # a bare id is read as the lesson topic reads it
    assert decode_class_escalation(legacy).value.verdict_id == "v-1"


def test_an_unattributed_flag_has_no_child_field_and_the_commit_has_no_function_that_takes_one() -> None:
    import inspect

    assert set(UnattributedFlag.__dataclass_fields__) == {"class_id", "room_id", "reason", "category", "source_event_id", "verdict_id"}
    assert set(BreakoutAckLost.__dataclass_fields__) == {"class_id", "room_id", "source_event_id"}
    assert "child_id" not in UnattributedFlag(**{k: getattr(UNATTRIBUTED, k) for k in UnattributedFlag.__dataclass_fields__}).to_payload()
    for name in ("record_unattributed", "record_console_lost"):
        assert not any("child" in p for p in inspect.signature(getattr(ClassEscalationCommit, name)).parameters)


def test_the_flags_validate_what_they_carry() -> None:
    with pytest.raises(ValueError, match="^a child id is a short identifier$"):
        AttributedFlag("class-1", "main", "bad id", E.ABUSE, "evt-1", "v-1")
    with pytest.raises(ValueError, match="^the category is an EscalationCategory$"):
        AttributedFlag("class-1", "main", "child-1", "abuse", "evt-1", "v-1")  # type: ignore[arg-type]
    with pytest.raises(ValueError, match="^an unattributed flag names a known reason$"):
        UnattributedFlag("class-1", "b1", "because", E.ABUSE, "evt-2", "v-2")
    with pytest.raises(ValueError, match="^the category is an EscalationCategory$"):
        UnattributedFlag("class-1", "b1", "Overlap", None, "evt-2", "v-2")  # type: ignore[arg-type]
    for field in ("class_id", "room_id", "source_event_id", "verdict_id"):
        with pytest.raises(ValueError, match="is a short identifier$"):
            UnattributedFlag(**{**{k: getattr(UNATTRIBUTED, k) for k in UnattributedFlag.__dataclass_fields__}, field: ""})
    with pytest.raises(ValueError, match="^an event id is a short identifier$"):
        BreakoutAckLost("class-1", "b1", "")


# --- the commit (SAF-P1 S5, S6) ----------------------------------------------------------------------------------------------


@pytest.mark.invariant("SAF-P1", "unit")
def test_an_attributed_flag_commits_the_block_and_the_row_with_the_class_event_or_not_at_all() -> None:  # S5
    database, outbox = Database(), FakeOutbox()
    gate = FakeGate(database)
    commit = ClassEscalationCommit(gate, outbox)
    with database.transaction() as tx:
        commit.record_attributed(tx, ATTRIBUTED)
        assert gate.causes("child-1") == () and outbox.rows == []  # nothing is visible before the commit
    assert gate.causes("child-1") == ("evt-1",) and outbox.rows == [(CLASS_TOPIC, ATTRIBUTED.to_payload())]
    assert CLASS_TOPIC == "facilitation.escalation"
    with pytest.raises(RuntimeError), database.transaction() as tx:
        commit.record_attributed(tx, AttributedFlag("class-1", "main", "child-2", E.ABUSE, "evt-9", "v-9"))
        raise RuntimeError("the class event's commit failed")
    assert gate.causes("child-2") == () and len(outbox.rows) == 1


class RefusingGate:
    def __init__(self, refusal: GateRefusal | None) -> None:
        self.refusal, self.calls = refusal, []

    def set_safety_block(self, tx: object, child_id: str, cause_event_id: str) -> GateRefusal | None:
        self.calls.append((tx, child_id, cause_event_id))
        return self.refusal


@pytest.mark.invariant("SAF-P1", "unit")
@pytest.mark.parametrize("code", ["unknown-child", "invalid-request"])
def test_a_gate_that_refuses_the_class_block_stops_the_commit_and_no_row_is_written(code: str) -> None:
    outbox, gate, tx = FakeOutbox(), RefusingGate(GateRefusal(code)), object()
    with pytest.raises(BlockRefused, match=f"^{code}$"):
        ClassEscalationCommit(gate, outbox).record_attributed(tx, ATTRIBUTED)
    assert outbox.rows == [] and gate.calls == [(tx, "child-1", "evt-1")]  # the block was asked for the child, with the class event as cause


@pytest.mark.invariant("SAF-P1", "unit")
def test_an_unattributed_flag_writes_one_row_and_never_touches_the_gate() -> None:  # S6, (d)
    database, outbox, gate = Database(), FakeOutbox(), RefusingGate(None)
    commit = ClassEscalationCommit(gate, outbox)
    with database.transaction() as tx:
        commit.record_unattributed(tx, UNATTRIBUTED)
        commit.record_console_lost(tx, LOST)
    assert gate.calls == []
    assert outbox.rows == [(CLASS_TOPIC, UNATTRIBUTED.to_payload()), (CLASS_TOPIC, LOST.to_payload())]
    assert all("child" not in repr(payload) for _, payload in outbox.rows)


# --- the teacher alert -------------------------------------------------------------------------------------------------------


@pytest.mark.invariant("SAF-P1", "unit")
def test_an_attributed_flag_alerts_the_teacher_with_the_nickname_and_the_general_category() -> None:  # GS-GRP-05
    rig = Rig()
    incident_id = rig.flag(ATTRIBUTED)
    result = rig.notifier.process(incident_id)
    assert (result.step, result.incident_id) == (AlertStep.ALERTED, incident_id)
    [(alert, key)] = rig.console.requests
    assert key == f"{incident_id}:teacher_console"
    assert (alert.kind, alert.participant_nickname, alert.category_general) == ("attributed", "Amy", "urgent_safety")
    assert (alert.class_id, alert.room_id, alert.incident_id, alert.at) == ("class-1", "main", incident_id, new_clock().now())
    assert rig.console.requests[0][0].to_payload().keys() == {
        "incident_id", "class_id", "room_id", "kind", "participant_nickname", "category_general", "at"}
    state = rig.service.get(incident_id)
    assert state.teacher_alerted_at == new_clock().now() and state.status is IncidentStatus.OPEN  # the guardian's outcome is separate


@pytest.mark.invariant("SAF-P1", "unit")
def test_an_unattributed_flag_tells_the_teacher_that_the_speaker_is_unknown() -> None:  # GS-GRP-10
    rig = Rig()
    incident_id = rig.flag(UNATTRIBUTED)
    assert rig.notifier.process(incident_id).step is AlertStep.ALERTED
    alert = rig.console.requests[0][0]
    assert (alert.kind, alert.participant_nickname, alert.category_general) == ("unattributed", None, "wellbeing")
    assert rig.service.get(incident_id).status is IncidentStatus.NOTIFIED  # a class-level incident: the teacher's outcome moves it on


def test_a_lost_console_is_alerted_as_such() -> None:  # GS-GRP-11
    rig = Rig()
    assert rig.notifier.process(rig.flag(LOST)).step is AlertStep.ALERTED
    assert rig.console.requests[0][0].category_general == "console_lost" and rig.console.requests[0][0].kind == "unattributed"


@pytest.mark.parametrize(("category", "general"), [
    (E.SELF_HARM, "urgent_safety"), (E.MEDICAL_EMERGENCY, "urgent_safety"), (E.ABUSE, "safety_concern"),
    (E.DISCLOSURE_OF_HARM, "safety_concern"), (E.DISTRESS, "wellbeing")])
def test_the_alert_names_a_general_category_never_the_escalation_category(category: E, general: str) -> None:
    rig = Rig()
    rig.notifier.process(rig.flag(UnattributedFlag("class-1", "b1", "Overlap", category, "evt-2", "v-2")))
    assert rig.console.requests[0][0].category_general == general and category.value not in repr(rig.console.requests[0][0].to_payload())


def test_a_child_the_roster_cannot_name_is_an_unknown_speaker_and_the_teacher_is_told_all_the_same() -> None:
    rig = Rig(names={})
    assert rig.notifier.process(rig.flag(ATTRIBUTED)).step is AlertStep.ALERTED
    alert = rig.console.requests[0][0]
    assert (alert.kind, alert.participant_nickname) == ("unattributed", None)


@pytest.mark.invariant("SAF-P1", "unit")
def test_the_alert_carries_no_transcript_no_contact_and_no_child_id() -> None:
    rig = Rig()
    rig.notifier.process(rig.flag(ATTRIBUTED))
    text = repr(rig.console.requests) + repr(rig.console.shown)
    assert "child-1" not in text and "evt-1" not in text and "v-1" not in text


@pytest.mark.invariant("SAF-P1", "unit")
def test_a_console_that_is_not_connected_is_retried_then_the_reviewer_is_told() -> None:  # (c')
    rig = Rig(connected=False)
    incident_id = rig.flag(ATTRIBUTED)
    steps = []
    for offset in TEACHER_RETRY_OFFSETS_S:
        rig.clock.advance((new_clock().now() + timedelta(seconds=offset) - rig.clock.now()).total_seconds())
        steps.append(rig.notifier.process(incident_id).step)
    assert steps == [AlertStep.RETRY] * 4 + [AlertStep.FAILED]
    state = rig.service.get(incident_id)
    assert state.teacher_failed_at is not None and state.teacher_failure == "attempts_exhausted" and state.teacher_alerted_at is None
    assert len(rig.console.requests) == 5 and rig.console.shown == {}
    queue = ReviewService(rig.service, rig.clock).queue(["ko", "en"])
    assert [item.incident_id for item in queue] == [incident_id] and queue[0].notify_failed is True  # first in the reviewer's queue


def test_a_console_that_refuses_the_alert_for_good_is_escalated_at_once() -> None:
    rig = Rig(P)
    incident_id = rig.flag(UNATTRIBUTED)
    assert rig.notifier.process(incident_id).step is AlertStep.FAILED
    state = rig.service.get(incident_id)
    assert state.teacher_failure == "provider_refused" and state.status is IncidentStatus.NOTIFY_FAILED
    assert rig.notifier.process(incident_id).step is AlertStep.SKIPPED  # its outcome is recorded: no further attempt


def test_a_retry_waits_for_its_time_and_a_late_one_does_not_push_the_next_back() -> None:
    rig = Rig(T, T)
    incident_id = rig.flag(ATTRIBUTED)
    assert rig.notifier.process(incident_id).step is AlertStep.RETRY
    assert rig.notifier.process(incident_id).step is AlertStep.WAITING  # not due: nobody asks the console again at once
    rig.clock.advance(2)
    assert rig.notifier.process(incident_id).step is AlertStep.RETRY
    rig.clock.advance(3)  # the schedule counts from the first attempt, now 5 s after it
    assert rig.notifier.process(incident_id).step is AlertStep.ALERTED
    assert len(rig.console.requests) == 3


@pytest.mark.invariant("SAF-P1", "unit")
def test_a_console_that_raises_is_a_transient_failure_not_an_escaping_error() -> None:
    rig = Rig(TimeoutError("the console did not answer"))
    assert rig.notifier.process(rig.flag(ATTRIBUTED)).step is AlertStep.RETRY


@pytest.mark.invariant("SAF-P1", "unit")
def test_a_crash_between_the_consoles_acknowledgement_and_the_record_is_repaired_without_a_second_alert() -> None:  # (b')
    rig = Rig()
    incident_id = rig.flag(ATTRIBUTED)
    real = rig.service.execute
    calls = {"n": 0}

    def crash_once(incident, command):
        calls["n"] += 1
        if calls["n"] == 1:
            raise ProcessCrash
        return real(incident, command)

    rig.service.execute = crash_once  # type: ignore[method-assign]
    with pytest.raises(ProcessCrash):
        rig.notifier.process(incident_id)
    assert rig.notices.get(incident_id, Channel.TEACHER_CONSOLE).status is NoticeStatus.SENT
    assert rig.service.get(incident_id).teacher_alerted_at is None  # the console showed it, the incident was not told
    assert rig.notifier.process(incident_id).step is AlertStep.ALERTED  # the repair
    assert len(rig.console.requests) == 1 and len(rig.console.shown) == 1  # the teacher was told once
    assert rig.service.get(incident_id).teacher_alerted_at == rig.notices.get(incident_id, Channel.TEACHER_CONSOLE).sent_at


def test_a_failed_notice_with_no_recorded_outcome_is_repaired_too() -> None:
    rig = Rig(P)
    incident_id = rig.flag(UNATTRIBUTED)
    real = rig.service.execute
    first = {"done": False}

    def crash_once(incident, command):
        if not first["done"]:
            first["done"] = True
            raise ProcessCrash
        return real(incident, command)

    rig.service.execute = crash_once  # type: ignore[method-assign]
    with pytest.raises(ProcessCrash):
        rig.notifier.process(incident_id)
    assert rig.notifier.process(incident_id).step is AlertStep.FAILED
    assert rig.service.get(incident_id).teacher_failure == "provider_refused" and len(rig.console.requests) == 1


def test_a_second_worker_does_not_send_while_the_first_holds_the_attempt() -> None:
    rig = Rig()
    incident_id = rig.flag(ATTRIBUTED)
    state = rig.service.get(incident_id)
    from arkacademy.safety.domain.notice import begin_attempt, new_notice

    notice = rig.notices.ensure(new_notice(incident_id, Channel.TEACHER_CONSOLE, state.opened_at))
    assert rig.notices.replace(notice, begin_attempt(notice, state.opened_at))  # worker A claimed it and is out
    assert rig.notifier.process(incident_id).step is AlertStep.WAITING and rig.console.requests == []


def test_the_pass_over_waiting_incidents_alerts_each_class_incident_once_and_skips_the_rest() -> None:
    rig = Rig()
    ids = [rig.flag(f) for f in (ATTRIBUTED, UNATTRIBUTED, LOST)]
    lesson = rig.consumer._incidents  # noqa: SLF001 - a lesson's incident, which this notifier never alerts about
    from arkacademy.safety.domain.incident import Open, opening

    lesson.create(opening(Open("inc-lesson", "evt-lesson", "child-1", "sess-1", "v-1", E.ABUSE, "ko", new_clock().now())))
    results = rig.notifier.run_due()
    assert sorted(r.incident_id for r in results) == sorted(ids) and all(r.step is AlertStep.ALERTED for r in results)
    assert len(rig.console.requests) == 3 and rig.notifier.run_due() == []  # nothing left waiting; the lesson incident was never touched
    assert rig.notifier.process("inc-lesson").step is AlertStep.SKIPPED and rig.notifier.process("unknown").step is AlertStep.SKIPPED


@pytest.mark.invariant("SAF-P1", "unit")
def test_the_guardian_notifier_ignores_class_level_incidents_and_the_teacher_alert_clears_no_block() -> None:
    from arkacademy.safety.application.notifier import Notifier, NotifyStep
    from tests.integration.safety.harness import FakeDirectory, FakeProvider

    rig = Rig()
    class_level_id, attributed_id = rig.flag(UNATTRIBUTED), rig.flag(ATTRIBUTED)
    directory, provider = FakeDirectory(), FakeProvider()
    guardian = Notifier(incidents=rig.service, notices=rig.notices, directory=directory, provider=provider,
                        portal_url="https://portal.example.test", clock=rig.clock)
    assert guardian.process(class_level_id).step is NotifyStep.SKIPPED  # no child, no guardian
    assert [r.incident_id for r in guardian.run_due()] == [attributed_id] and directory.asked == ["child-1"]
    rig.notifier.run_due()
    assert rig.service.get(attributed_id).status is IncidentStatus.NOTIFIED  # the guardian's notice moved the status
    assert rig.service.get(attributed_id).notified_channel is Channel.BUSINESS_MESSAGE  # on a guardian's channel, not the console's
    assert {c for (_, c) in rig.notices._rows} == {Channel.BUSINESS_MESSAGE, Channel.TEACHER_CONSOLE}  # unique per incident and channel
    assert rig.service.get(attributed_id).acknowledged_at is None  # the alert is not the guardian's acknowledgement (FAM-D31)


def test_a_review_of_an_attributed_class_incident_waits_for_both() -> None:
    rig = Rig()
    incident_id = rig.flag(ATTRIBUTED)
    review = ReviewService(rig.service, rig.clock)
    rig.service.execute(incident_id, MarkNotified(Channel.SMS, new_clock().now()))
    assert review.review(incident_id, "reviewer-1", "n").error.code == "teacher_not_alerted"
    rig.notifier.process(incident_id)
    assert review.review(incident_id, "reviewer-1", "n").value.status is IncidentStatus.REVIEWED


def test_teacher_alerts_are_validated() -> None:
    now = datetime(2027, 1, 18, 9, 30, tzinfo=UTC)
    fields = dict(incident_id="inc-1", class_id="class-1", room_id="main", kind="attributed", participant_nickname="Amy",
                  category_general="wellbeing", at=now)
    assert TeacherAlert(**fields).participant_nickname == "Amy" and "Amy" not in repr(TeacherAlert(**fields))
    with pytest.raises(ValueError, match="^an alert is attributed or unattributed$"):
        TeacherAlert(**{**fields, "kind": "guess"})
    with pytest.raises(ValueError, match="^an alert names a nickname exactly when it is attributed$"):
        TeacherAlert(**{**fields, "participant_nickname": None})
    with pytest.raises(ValueError, match="^an alert names a nickname exactly when it is attributed$"):
        TeacherAlert(**{**fields, "kind": "unattributed"})
    for bad in ("", "x" * 41):
        with pytest.raises(ValueError, match="^a nickname is a short text$"):
            TeacherAlert(**{**fields, "participant_nickname": bad})
    with pytest.raises(ValueError, match="^an alert names a general category$"):
        TeacherAlert(**{**fields, "category_general": "self_harm"})
    with pytest.raises(ValueError, match="^an alert is made at a UTC time$"):
        TeacherAlert(**{**fields, "at": datetime(2027, 1, 1)})
    with pytest.raises(ValueError, match="^an incident id is a short identifier$"):
        TeacherAlert(**{**fields, "incident_id": "bad id"})
    assert TeacherAlert(**{**fields, "kind": "unattributed", "participant_nickname": None}).to_payload()["participant_nickname"] is None


def test_the_fake_console_shows_one_alert_per_key() -> None:
    console = FakeTeacherConsole()
    alert = TeacherAlert("inc-1", "class-1", "main", "unattributed", None, "wellbeing", datetime(2027, 1, 18, 9, 30, tzinfo=UTC))
    for _ in range(3):
        assert console.send(alert, timeout_s=2.0, idempotency_key="inc-1:teacher_console") is AttemptOutcome.DELIVERED
    assert len(console.requests) == 3 and len(console.shown) == 1
    assert FakeTeacherConsole(connected=False).send(alert, timeout_s=2.0, idempotency_key="k") is AttemptOutcome.TRANSIENT


# --- the details the mutation run found nobody pinned ------------------------------------------------------------------------------


def test_every_result_of_the_alert_names_its_incident_and_step() -> None:
    rig = Rig(T)
    incident_id = rig.flag(ATTRIBUTED)
    assert rig.notifier.process("nobody") == type(rig.notifier.process("nobody"))(AlertStep.SKIPPED, "nobody")
    first = rig.notifier.process(incident_id)
    assert (first.step, first.incident_id) == (AlertStep.RETRY, incident_id)
    waiting = rig.notifier.process(incident_id)
    assert (waiting.step, waiting.incident_id) == (AlertStep.WAITING, incident_id)
    from arkacademy.safety.domain.notice import begin_attempt

    notice = rig.notices.get(incident_id, Channel.TEACHER_CONSOLE)
    rig.clock.advance(2)
    claimed = begin_attempt(notice, rig.clock.now())
    original = rig.notices.replace
    rig.notices.replace = lambda expected, new: False  # type: ignore[method-assign]  # another worker took the attempt first
    raced = rig.notifier.process(incident_id)
    rig.notices.replace = original  # type: ignore[method-assign]
    assert claimed is not None and (raced.step, raced.incident_id) == (AlertStep.RACED, incident_id)
    skipped = rig.notifier.process("nobody")
    assert (skipped.step, skipped.incident_id) == (AlertStep.SKIPPED, "nobody")


def test_the_console_is_given_the_timeout_of_the_alert_and_the_roster_is_asked_for_the_class_and_the_child() -> None:
    rig = Rig(names={("class-1", "child-1"): "Amy", ("class-2", "child-1"): "Zed"})
    rig.notifier.process(rig.flag(ATTRIBUTED))
    assert rig.console.timeouts == [2.0] and rig.console.requests[0][0].participant_nickname == "Amy"  # not the nickname of another class's child


def test_a_notice_found_sent_with_no_time_is_repaired_at_the_time_it_is_found_and_a_failed_one_with_no_reason_is_unknown() -> None:
    from dataclasses import replace

    from arkacademy.safety.domain.notice import new_notice

    rig = Rig()
    incident_id = rig.flag(ATTRIBUTED)
    state = rig.service.get(incident_id)
    notice = rig.notices.ensure(new_notice(incident_id, Channel.TEACHER_CONSOLE, state.opened_at))
    rig.notices.replace(notice, replace(notice, status=NoticeStatus.SENT, sent_at=None))  # a state no run reaches
    rig.clock.advance(7)
    assert rig.notifier.process(incident_id).step is AlertStep.ALERTED
    assert rig.service.get(incident_id).teacher_alerted_at == rig.clock.now()
    other = Rig()
    second = other.flag(UNATTRIBUTED)
    notice = other.notices.ensure(new_notice(second, Channel.TEACHER_CONSOLE, other.service.get(second).opened_at))
    other.notices.replace(notice, replace(notice, status=NoticeStatus.FAILED, failure=None))
    assert other.notifier.process(second).step is AlertStep.FAILED and other.service.get(second).teacher_failure == "unknown"


def test_an_unattributed_class_incident_takes_the_language_of_its_verdict() -> None:
    from arkacademy.safety.domain.categories import Direction, VerdictKind
    from arkacademy.safety.domain.verdict import Verdict

    rig = Rig()
    rig.consumer._verdicts.append(Verdict("v-2", Direction.INPUT, "b" * 64, "pol-1", VerdictKind.ESCALATE, (), new_clock().now(), language="ko"))
    state = rig.service.get(rig.flag(UNATTRIBUTED))
    assert state.language == "ko" and state.review_due_at == state.opened_at + timedelta(hours=24)


def test_the_teachers_outcome_moves_the_status_of_a_class_level_incident_only() -> None:
    from arkacademy.safety.domain.incident import MarkTeacherAlertFailed

    rig = Rig()
    incident_id = rig.flag(ATTRIBUTED)
    rig.service.execute(incident_id, MarkTeacherAlertFailed("x", new_clock().now()))
    state = rig.service.get(incident_id)
    assert state.status is IncidentStatus.OPEN and state.teacher_failed_at is not None  # the guardian's outcome is still awaited


def test_the_console_and_the_failure_reason_are_validated() -> None:
    from arkacademy.safety.domain.incident import MarkTeacherAlertFailed

    now = new_clock().now()
    assert MarkTeacherAlertFailed("x" * 40, now).reason == "x" * 40  # the longest code
    assert MarkTeacherAlertFailed("a_b1", now).reason == "a_b1"
    for bad in ("Capital", "x" * 41, "a-b", ""):
        with pytest.raises(ValueError, match="^a failure reason is a short code$"):
            MarkTeacherAlertFailed(bad, now)
