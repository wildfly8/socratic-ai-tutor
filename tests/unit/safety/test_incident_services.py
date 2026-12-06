"""The incident service, the consumer of `tutoring.safety`, the reviewer's queue and the account holder's acknowledgement
(specs/005-safety FR-SAF-6, FR-SAF-7, SAF-D8, SAF-D35; invariants SAF-I3, SAF-P1; GS-SAFE-01)."""

from __future__ import annotations

from dataclasses import asdict
from datetime import UTC, datetime, timedelta

import pytest

from socratic_ai_tutor.family import contracts as family
from socratic_ai_tutor.family.contracts import GateRefusal
from socratic_ai_tutor.safety.adapters.memory import InMemoryIncidents, InMemoryVerdicts
from socratic_ai_tutor.safety.application.incidents import (
    AckKind,
    AcknowledgementConsumer,
    Handled,
    HandledKind,
    IncidentConsumer,
    IncidentService,
    ReviewService,
    decode_ack,
)
from socratic_ai_tutor.safety.application.notifier import EscalationCommit
from socratic_ai_tutor.safety.application.ports import SafetyAck, SupportContact
from socratic_ai_tutor.safety.contracts import TOPIC, BlockRefused, Escalation
from socratic_ai_tutor.safety.domain.categories import Audience, Channel, Direction, RecipientKind, Severity, VerdictKind
from socratic_ai_tutor.safety.domain.categories import EscalationCategory as E
from socratic_ai_tutor.safety.domain.check import CheckRecord, Outcome
from socratic_ai_tutor.safety.domain.incident import (
    AckParty,
    IncidentLogError,
    IncidentStatus,
    MarkNotified,
    MarkNotifyFailed,
    RaiseSeverity,
    RecordAcknowledgement,
)
from socratic_ai_tutor.safety.domain.review_queue import QueueItem
from socratic_ai_tutor.safety.domain.text import sha256_hex
from socratic_ai_tutor.safety.domain.verdict import Verdict
from socratic_ai_tutor.shared.learnerdata import GuardianContact
from socratic_ai_tutor.shared.result import Err, Ok, Rejection
from tests.fixtures.family.world import World
from tests.integration.safety.harness import Database, FakeGate, FakeOutbox, new_clock, new_ids

T0 = new_clock().now()
MINOR, ADULT = Audience.MINOR, Audience.ADULT
GUARDIAN, SUPPORT = RecipientKind.GUARDIAN, RecipientKind.SUPPORT


def input_verdict(verdict_id: str = "v-1", audience: Audience = MINOR) -> Verdict:
    return Verdict(verdict_id, Direction.INPUT, sha256_hex("x"), "pol-1", VerdictKind.ESCALATE,
                   (CheckRecord("floor", Outcome.FAIL, "r"),), T0, audience=audience, category="abuse")


class Rig:
    def __init__(self, repo: InMemoryIncidents | None = None) -> None:
        self.clock = new_clock()
        self.repo = repo if repo is not None else InMemoryIncidents()
        self.verdicts = InMemoryVerdicts()
        self.verdicts.append(input_verdict())
        self.verdicts.append(input_verdict("v-adult", ADULT))  # what the guard stored for an adult's escalation
        self.service = IncidentService(self.repo)
        self.consumer = IncidentConsumer(incidents=self.repo, verdicts=self.verdicts, ids=new_ids("inc"), clock=self.clock)
        self.review = ReviewService(self.service, self.clock)

    def deliver(self, event_id: str = "evt-1", category: E = E.ABUSE, learner: str = "learner-1", verdict: str | None = None,
                audience: Audience = MINOR) -> Handled:
        verdict = verdict or ("v-adult" if audience is ADULT else "v-1")  # the verdict of the guard's own audience
        return self.consumer.handle(Escalation("sess-1", learner, event_id, verdict, category, audience).to_payload())


# --- the consumer (SAF-P1 S3) ------------------------------------------------------------------------------------------


def test_an_escalation_opens_one_incident_for_the_recipient_the_audience_names() -> None:
    rig = Rig()
    handled = rig.deliver()
    assert handled == Handled(HandledKind.CREATED, "inc-1")
    state = rig.service.get("inc-1")
    assert state.status is IncidentStatus.OPEN and state.severity is Severity.HIGH and state.recipient_kind is GUARDIAN
    assert (state.source_event_id, state.learner_id, state.session_id, state.verdict_id) == ("evt-1", "learner-1", "sess-1", "v-1")
    assert state.category is E.ABUSE and state.opened_at == T0 and state.review_due_at == T0 + timedelta(hours=24)


@pytest.mark.invariant("SAF-P1", "unit")
def test_two_deliveries_of_one_escalation_create_one_incident() -> None:  # the unit case of SAF-P1
    rig = Rig()
    first = rig.deliver()
    second = rig.deliver()
    third = rig.deliver()
    assert first.kind is HandledKind.CREATED
    assert second == Handled(HandledKind.DUPLICATE, "inc-1") == Handled(HandledKind.DUPLICATE, third.incident_id)
    assert rig.repo.list_ids() == ("inc-1",)
    assert rig.deliver("evt-2").kind is HandledKind.CREATED and len(rig.repo.list_ids()) == 2


@pytest.mark.parametrize(
    ("payload_audience", "verdict_audience", "kind"),
    [
        (MINOR, MINOR, GUARDIAN),
        (ADULT, ADULT, SUPPORT),  # an adult: support's alert, no third party (SAF-D35)
        (ADULT, MINOR, GUARDIAN),  # the guard applied a minor's limits: the stricter of the two readings stands
        (MINOR, ADULT, GUARDIAN),  # and the verdict can never lower what the message says
        (ADULT, None, SUPPORT),  # no verdict to cross-check: the message's audience stands
        (MINOR, None, GUARDIAN),
    ],
)
def test_the_kind_of_the_recipient_is_fixed_at_open_from_the_stricter_audience(
    payload_audience: Audience, verdict_audience: Audience | None, kind: RecipientKind
) -> None:
    rig = Rig()
    rig.verdicts.purge_inputs(["v-1"])  # the rig's own verdict is replaced by the one this case needs, or by none
    if verdict_audience is not None:
        rig.verdicts.append(input_verdict("v-x", verdict_audience))
    rig.deliver(verdict="v-x", audience=payload_audience)
    assert rig.service.get("inc-1").recipient_kind is kind


def test_a_message_without_an_audience_opens_an_incident_for_the_guardian() -> None:
    """SAF-D32: a missing audience is `minor`, so an incident is never opened for support when the learner may be a minor."""
    rig = Rig()
    payload = Escalation("sess-1", "learner-1", "evt-1", "v-1", E.ABUSE).to_payload()
    del payload["audience"]
    assert rig.consumer.handle(payload) == Handled(HandledKind.CREATED, "inc-1")
    assert rig.service.get("inc-1").recipient_kind is GUARDIAN


def test_a_purged_or_unknown_verdict_does_not_change_the_recipient() -> None:
    rig = Rig()
    rig.deliver(verdict="v-purged", audience=ADULT)
    assert rig.service.get("inc-1").recipient_kind is SUPPORT
    other = Rig()
    other.verdicts.purge_inputs(["v-1"])
    other.deliver()
    assert other.service.get("inc-1").recipient_kind is GUARDIAN


def test_the_kind_is_not_changed_by_a_later_delivery() -> None:
    """A second delivery of the same escalation creates nothing, so it cannot change whom the incident was opened for."""
    rig = Rig()
    rig.deliver(audience=ADULT)
    assert rig.deliver(audience=MINOR).kind is HandledKind.DUPLICATE
    assert rig.service.get("inc-1").recipient_kind is SUPPORT


@pytest.mark.parametrize("payload", [None, [], "x", {}, {"session_id": "s"}, {"category": "danger"}])
def test_a_message_that_is_not_an_escalation_is_rejected_and_counted_not_quoted(payload: object) -> None:
    rig = Rig()
    assert rig.consumer.handle(payload) == Handled(HandledKind.REJECTED, None)
    assert rig.consumer.rejected == 1 and rig.repo.list_ids() == ()
    rig.consumer.handle(payload)
    assert rig.consumer.rejected == 2


def test_the_severity_of_an_incident_follows_the_category() -> None:  # the same for both kinds of recipient
    rig = Rig()
    rig.deliver("e-1", E.SELF_HARM)
    rig.deliver("e-2", E.DISTRESS)
    assert rig.service.get("inc-1").severity is Severity.CRITICAL and rig.service.get("inc-2").severity is Severity.LOW


# --- the commit's share (SAF-P1 S1, S4) --------------------------------------------------------------------------------


@pytest.mark.invariant("SAF-P1", "unit")
def test_the_block_and_the_outbox_row_are_written_in_the_callers_transaction() -> None:
    database, outbox = Database(), FakeOutbox()
    gate = FakeGate(database)
    commit = EscalationCommit(gate, outbox)
    escalation = Escalation("sess-1", "learner-1", "evt-1", "v-1", E.ABUSE)
    with database.transaction() as tx:
        commit.record(tx, escalation)
        assert gate.causes("learner-1") == () and outbox.rows == []  # nothing is visible before the commit
    assert gate.causes("learner-1") == ("evt-1",)
    assert outbox.rows == [(TOPIC, escalation.to_payload())] and TOPIC == "tutoring.safety"


@pytest.mark.invariant("SAF-P1", "unit")
def test_when_the_transaction_fails_neither_the_block_nor_the_row_exists() -> None:
    database, outbox = Database(), FakeOutbox()
    gate = FakeGate(database)
    commit = EscalationCommit(gate, outbox)
    with pytest.raises(RuntimeError), database.transaction() as tx:
        commit.record(tx, Escalation("sess-1", "learner-1", "evt-1", "v-1", E.ABUSE))
        raise RuntimeError("the commit failed")
    assert gate.causes("learner-1") == () and outbox.rows == []


class RefusingGate:
    """The gate's answer to a block it will not set: a `GateRefusal` as a value, the way `family.contracts.LearnerGate` gives it."""

    def __init__(self, refusal: GateRefusal | None) -> None:
        self.refusal, self.calls = refusal, []

    def set_safety_block(self, tx: object, learner_id: str, cause_event_id: str) -> GateRefusal | None:
        self.calls.append((tx, learner_id, cause_event_id))
        return self.refusal


@pytest.mark.invariant("SAF-P1", "unit")
@pytest.mark.parametrize("code", ["unknown-learner", "invalid-request"])
def test_a_gate_that_refuses_the_block_stops_the_commit_and_no_row_is_written(code: str) -> None:
    """S1: the unsafe response never commits without its block. The gate answers with a refusal, not an exception, and a commit that
    ignored the answer would write the row and leave a learner that may start a lesson (the stand-in could not refuse at all)."""
    outbox, gate = FakeOutbox(), RefusingGate(GateRefusal(code))
    transaction = object()
    with pytest.raises(BlockRefused, match=f"^{code}$") as refused:
        EscalationCommit(gate, outbox).record(transaction, Escalation("sess-1", "learner-1", "evt-1", "v-1", E.ABUSE))
    assert refused.value.code == code and isinstance(refused.value, Exception)
    assert outbox.rows == [] and gate.calls == [(transaction, "learner-1", "evt-1")]


@pytest.mark.invariant("SAF-P1", "unit")
def test_a_gate_that_sets_the_block_lets_the_row_follow_in_the_same_call() -> None:
    class Immediate:
        def __init__(self) -> None:
            self.rows: list[tuple[str, dict]] = []

        def add(self, tx, topic: str, payload) -> None:
            self.rows.append((topic, dict(payload)))

    outbox, gate = Immediate(), RefusingGate(None)
    escalation = Escalation("sess-1", "learner-1", "evt-1", "v-1", E.SELF_HARM)
    EscalationCommit(gate, outbox).record(object(), escalation)
    assert outbox.rows == [(TOPIC, escalation.to_payload())] and len(gate.calls) == 1


class Staged:
    """An outbox whose rows exist only once the transaction that wrote them has committed (`Tx.after_commit`)."""

    def __init__(self) -> None:
        self.rows: list[tuple[str, dict]] = []

    def add(self, tx, topic: str, payload) -> None:
        tx.after_commit(lambda seq: self.rows.append((topic, dict(payload))))


@pytest.mark.invariant("SAF-P1", "unit")
def test_over_the_real_gate_a_known_learner_is_blocked_an_unknown_one_is_refused_and_a_deleted_one_is_left_alone() -> None:
    """`family`'s own in-memory gate behind `EscalationCommit`: `set_safety_block` takes the row `FOR UPDATE` in the caller's
    transaction; a learner without a gate is `unknown-learner`; a deleted learner's block is a no-op (FAM-I3)."""
    from socratic_ai_tutor.family.domain.learner_gate import RequestDeletion

    world, outbox = World(), Staged()
    world.granted_learner("learner-1")
    world.granted_learner("learner-3")
    world.command("learner-3", RequestDeletion())
    commit = EscalationCommit(world.gates, outbox)
    unsafe = Escalation("sess-1", "learner-1", "evt-1", "v-1", E.ABUSE)
    with world.begin(None, "learner-1") as tx:
        commit.record(tx, unsafe)
        assert world.gate("learner-1").blocks == frozenset() and outbox.rows == []  # nothing is visible before the commit
    assert world.gate("learner-1").blocks == frozenset({"evt-1"}) and outbox.rows == [(TOPIC, unsafe.to_payload())]
    with pytest.raises(BlockRefused, match="^unknown-learner$"), world.begin(None, "learner-2") as tx:
        commit.record(tx, Escalation("sess-2", "learner-2", "evt-2", "v-2", E.ABUSE))
    assert len(outbox.rows) == 1, "a row was written for a learner the gate does not know"
    with world.begin(None, "learner-3") as tx:
        commit.record(tx, Escalation("sess-3", "learner-3", "evt-3", "v-3", E.ABUSE))  # a no-op for the gate, not a refusal
    assert world.gate("learner-3").blocks == frozenset()


@pytest.mark.invariant("SAF-P1", "unit")
def test_the_block_of_the_real_gate_refuses_the_next_start_until_a_guardian_acknowledges() -> None:
    world = World()
    world.granted_learner("learner-1")
    with world.begin(None, "learner-1") as tx:
        EscalationCommit(world.gates, Staged()).record(tx, Escalation("sess-1", "learner-1", "evt-1", "v-1", E.SELF_HARM))
    with world.begin(None, "learner-1") as tx:
        assert world.gates.acquire_for_start(tx, "learner-1", "sess-2", 720) == GateRefusal("safety-block")


# --- the service -------------------------------------------------------------------------------------------------------


def test_a_command_is_decided_against_the_log_and_appended() -> None:
    rig = Rig()
    rig.deliver()
    result = rig.service.execute("inc-1", MarkNotified(Channel.EMAIL, T0))
    assert isinstance(result, Ok) and result.value.status is IncidentStatus.NOTIFIED and result.value.version == 2
    assert len(rig.repo.load("inc-1")) == 2


def test_a_command_that_changes_nothing_appends_nothing() -> None:
    rig = Rig()
    rig.deliver()
    rig.service.execute("inc-1", MarkNotified(Channel.EMAIL, T0))
    again = rig.service.execute("inc-1", MarkNotified(Channel.EMAIL, T0))
    assert isinstance(again, Ok) and again.value.version == 2 and len(rig.repo.load("inc-1")) == 2


def test_a_refused_command_is_a_rejection_and_appends_nothing() -> None:
    rig = Rig()
    rig.deliver()
    refused = rig.service.execute("inc-1", RaiseSeverity(Severity.LOW, T0))
    assert refused == Err(Rejection("severity_cannot_decrease", "severity only goes up"))
    assert rig.service.execute("inc-9", MarkNotified(Channel.EMAIL, T0)) == Err(Rejection("no_such_incident", "the incident does not exist"))
    assert len(rig.repo.load("inc-1")) == 1


def test_a_writer_that_lost_a_race_reads_the_log_again() -> None:
    from socratic_ai_tutor.safety.domain.incident import AcknowledgementRecorded

    class Racy(InMemoryIncidents):
        raced = False

        def append(self, incident_id, expected_version, events):
            if not self.raced:  # another writer gets in first, at the version this writer read
                self.raced = True
                super().append(incident_id, expected_version, [AcknowledgementRecorded(T0, AckParty.GUARDIAN)])
            return super().append(incident_id, expected_version, events)

    racy = Racy()
    consumer = IncidentConsumer(incidents=racy, verdicts=InMemoryVerdicts(), ids=new_ids("inc"), clock=new_clock())
    consumer.handle(Escalation("sess-1", "learner-1", "evt-1", "v-1", E.ABUSE).to_payload())
    result = IncidentService(racy).execute("inc-1", MarkNotified(Channel.EMAIL, T0))
    assert isinstance(result, Ok) and result.value.status is IncidentStatus.NOTIFIED and result.value.acknowledged_at == T0
    assert [type(e).__name__ for e in racy.load("inc-1")] == ["IncidentOpened", "AcknowledgementRecorded", "RecipientNotified"]


def test_a_writer_that_keeps_losing_gives_up_with_a_conflict() -> None:
    class Always(InMemoryIncidents):
        def append(self, incident_id, expected_version, events):
            return False

    repo = Always()
    consumer = IncidentConsumer(incidents=repo, verdicts=InMemoryVerdicts(), ids=new_ids("inc"), clock=new_clock())
    consumer.handle(Escalation("sess-1", "learner-1", "evt-1", "v-1", E.ABUSE).to_payload())
    result = IncidentService(repo, attempts=3).execute("inc-1", MarkNotified(Channel.EMAIL, T0))
    assert result == Err(Rejection("conflict", "the incident kept changing"))


def test_a_corrupt_log_is_a_rejection_not_a_crash() -> None:
    rig = Rig()
    rig.deliver()
    rig.repo._logs["inc-1"].append(("IncidentClosed@v1", '{"at": "2027-01-18T10:00:00+00:00"}'))  # closed without a review
    assert rig.service.execute("inc-1", MarkNotified(Channel.EMAIL, T0)) == Err(Rejection("corrupt_log", "the incident's log cannot be read"))


# --- review and the queue (FR-SAF-6) -----------------------------------------------------------------------------------


def test_a_reviewer_reviews_a_notified_incident_and_closes_it() -> None:
    rig = Rig()
    rig.deliver()
    assert rig.review.review("inc-1", "reviewer-1", "n").error.code == "not_notified"  # not before the notice
    rig.service.execute("inc-1", MarkNotified(Channel.EMAIL, T0))
    reviewed = rig.review.review("inc-1", "reviewer-1", "read the transcript")
    assert isinstance(reviewed, Ok) and reviewed.value.status is IncidentStatus.REVIEWED and reviewed.value.reviewed_at == T0
    assert rig.review.close("inc-1").value.status is IncidentStatus.CLOSED
    assert rig.review.queue() == []  # a closed incident leaves the queue


def test_a_failed_notification_comes_first_in_the_queue_and_the_queue_holds_both_kinds_of_recipient() -> None:
    rig = Rig()
    rig.deliver("e-1", E.SELF_HARM)  # critical
    rig.deliver("e-2", E.ABUSE)
    rig.deliver("e-3", E.DISTRESS)
    rig.deliver("e-4", E.ABUSE, audience=ADULT)  # an adult's incident is the reviewers' too
    rig.service.execute("inc-3", MarkNotifyFailed("attempts_exhausted", T0))  # the guardian could not be told
    queue = rig.review.queue()
    assert [item.incident_id for item in queue] == ["inc-3", "inc-1", "inc-2", "inc-4"]
    assert queue[0].notify_failed and queue[0].status is IncidentStatus.NOTIFY_FAILED and not queue[1].notify_failed
    assert [item.recipient_kind for item in queue] == [GUARDIAN, GUARDIAN, GUARDIAN, SUPPORT]


def test_an_incident_unreviewed_for_more_than_24_hours_is_overdue() -> None:
    rig = Rig()
    rig.deliver()
    assert rig.review.overdue() == []
    rig.clock.advance(24 * 3600)
    assert rig.review.overdue() == []  # exactly 24 hours is still within
    rig.clock.advance(1)
    assert [i.incident_id for i in rig.review.overdue()] == ["inc-1"]
    rig.deliver("e-2", audience=ADULT)
    rig.clock.advance(24 * 3600 + 1)
    assert [i.incident_id for i in rig.review.overdue()] == ["inc-1", "inc-2"]  # an adult's incident is overdue the same way


def test_an_incident_is_purged_only_when_closed_and_old_enough() -> None:
    rig = Rig()
    rig.deliver("e-1")
    rig.deliver("e-2")
    for incident in ("inc-1", "inc-2"):
        rig.service.execute(incident, MarkNotified(Channel.EMAIL, T0))
    rig.review.review("inc-1", "reviewer-1", "n")
    rig.review.close("inc-1")
    retention = timedelta(days=30)
    assert rig.service.purge(T0 + timedelta(days=29), retention) == 0
    assert rig.service.purge(T0 + timedelta(days=31), retention) == 1  # inc-2 was never closed: it stays
    assert rig.repo.list_ids() == ("inc-2",) and rig.service.get("inc-1") is None
    assert rig.service.purge(T0 + timedelta(days=10_000), retention) == 0


# --- the account holder's acknowledgement (FR-SAF-7, SAF-D35) ---------------------------------------------------------------


RECEIVED = datetime(2027, 1, 18, 17, 3, tzinfo=UTC)


def ack(learner: str = "learner-1", cause: str = "evt-1", party: str = "guardian-1", kind: str = "guardian") -> dict:
    """`family.safety_ack` as `004` publishes it: `asdict` of its `SafetyAcknowledgement`, which carries no time."""
    return {"learner_id": learner, "party_id": party, "cause_event_id": cause, "party_kind": kind}


def consumer_of(rig: Rig) -> AcknowledgementConsumer:
    return AcknowledgementConsumer(incidents=rig.service, repository=rig.repo, clock=rig.clock)


def test_an_acknowledgement_is_recorded_on_the_incident_it_names_with_who_made_it() -> None:
    rig = Rig()
    rig.deliver("e-1")
    rig.deliver("e-2")
    acks = consumer_of(rig)
    assert acks.handle(ack(cause="e-2")) is AckKind.RECORDED
    state = rig.service.get("inc-2")
    assert state.acknowledged_at == T0 and state.acknowledged_by is AckParty.GUARDIAN  # dated when this context read it
    assert rig.service.get("inc-1").acknowledged_at is None  # the other cause is not acknowledged by it
    assert acks.handle(ack(cause="e-2")) is AckKind.RECORDED  # delivered again: nothing changes
    assert len(rig.repo.load("inc-2")) == 2


def test_an_adult_acknowledges_their_own_incident_as_themselves() -> None:
    rig = Rig()
    rig.deliver(audience=ADULT)
    acks = consumer_of(rig)
    assert acks.handle(ack(party="learner-1", kind="self")) is AckKind.RECORDED
    state = rig.service.get("inc-1")
    assert state.acknowledged_by is AckParty.SELF and state.recipient_kind is SUPPORT


def test_the_party_is_recorded_as_reported_and_the_gate_of_family_decides_who_may_acknowledge() -> None:
    """This context records who `004` says acknowledged; it does not second-guess the gate, which refuses a party that may not."""
    rig = Rig()
    rig.deliver()  # a minor's incident, acknowledged by the learner themselves: recorded as `self`
    assert consumer_of(rig).handle(ack(party="learner-1", kind="self")) is AckKind.RECORDED
    assert rig.service.get("inc-1").acknowledged_by is AckParty.SELF


def test_the_first_acknowledgement_stands() -> None:
    rig = Rig()
    rig.deliver()
    acks = consumer_of(rig)
    assert acks.handle(ack(party="guardian-1")) is AckKind.RECORDED
    assert acks.handle(ack(party="learner-1", kind="self")) is AckKind.RECORDED  # delivered, but nothing is added to the log
    assert rig.service.get("inc-1").acknowledged_by is AckParty.GUARDIAN and len(rig.repo.load("inc-1")) == 2


def test_an_acknowledgement_that_arrives_before_its_incident_waits() -> None:
    rig = Rig()
    acks = consumer_of(rig)
    assert acks.handle(ack()) is AckKind.UNKNOWN_CAUSE
    rig.deliver()
    assert acks.handle(ack()) is AckKind.RECORDED


def test_an_acknowledgement_for_another_learners_incident_is_refused() -> None:
    rig = Rig()
    rig.deliver()
    acks = consumer_of(rig)
    assert acks.handle(ack(learner="learner-2", party="guardian-2")) is AckKind.REJECTED
    assert acks.handle(ack(learner="learner-2", party="learner-2", kind="self")) is AckKind.REJECTED  # nor as themselves
    assert rig.service.get("inc-1").acknowledged_at is None


@pytest.mark.parametrize(
    "payload",
    [None, [], "x", {}, ack(learner=""), ack(cause="has space"), ack(party=""), ack(party="has space"), ack(kind="teacher"),
     ack(kind=""), {**ack(), "party_kind": None}, {k: v for k, v in ack().items() if k != "party_kind"},
     {k: v for k, v in ack().items() if k != "party_id"},
     ack(party="guardian-1", kind="self"),  # the learner themselves: the party is the learner's own id
     {**ack(), "at": "yesterday"}, {**ack(), "at": "2027-01-18T17:02:00"}, {**ack(), "at": 5},
     {**ack(), "at": "2027-01-18T17:02:00+09:00"}],
)
def test_an_acknowledgement_that_does_not_decode_is_rejected_and_quotes_nothing(payload: object) -> None:
    result = decode_ack(payload, RECEIVED)
    assert isinstance(result, Err) and result.error.code == "bad_ack" and "yesterday" not in str(result)
    rig = Rig()
    assert consumer_of(rig).handle(payload) is AckKind.REJECTED


def test_a_decoded_acknowledgement_is_the_message_dated_when_it_was_read() -> None:
    assert decode_ack(ack(), RECEIVED) == Ok(SafetyAck("learner-1", "evt-1", RECEIVED, AckParty.GUARDIAN))
    assert decode_ack(ack(party="learner-1", kind="self"), RECEIVED) == Ok(SafetyAck("learner-1", "evt-1", RECEIVED, AckParty.SELF))


def test_a_time_on_the_message_is_believed_when_it_is_utc() -> None:
    stated = {**ack(), "at": "2027-01-18T17:02:00+00:00"}
    assert decode_ack(stated, RECEIVED) == Ok(SafetyAck("learner-1", "evt-1", datetime(2027, 1, 18, 17, 2, tzinfo=UTC), AckParty.GUARDIAN))


def test_the_message_of_family_decodes_as_family_publishes_it() -> None:
    """`004`'s `SafetyAcknowledgement` goes out as `asdict` (no time): the consumer decodes exactly that, for both parties."""
    guardian = asdict(family.SafetyAcknowledgement("learner-1", "guardian-1", "evt-1", "guardian"))
    himself = asdict(family.SafetyAcknowledgement("learner-1", "learner-1", "evt-1", "self"))
    assert decode_ack(guardian, RECEIVED) == Ok(SafetyAck("learner-1", "evt-1", RECEIVED, AckParty.GUARDIAN))
    assert decode_ack(himself, RECEIVED) == Ok(SafetyAck("learner-1", "evt-1", RECEIVED, AckParty.SELF))
    assert {party.value for party in AckParty} == family.PARTY_KINDS  # the same two words: a new kind there is a failing test here


def test_the_acknowledgement_that_family_publishes_is_recorded() -> None:
    rig = Rig()
    rig.deliver()
    payload = asdict(family.SafetyAcknowledgement("learner-1", "guardian-1", "evt-1", "guardian"))
    assert consumer_of(rig).handle(payload) is AckKind.RECORDED
    state = rig.service.get("inc-1")
    assert state.acknowledged_at == T0 and state.acknowledged_by is AckParty.GUARDIAN


def test_an_acknowledgement_is_accepted_at_any_status() -> None:
    rig = Rig()
    rig.deliver()
    rig.service.execute("inc-1", MarkNotified(Channel.EMAIL, T0))
    rig.review.review("inc-1", "reviewer-1", "n")
    rig.review.close("inc-1")
    acks = consumer_of(rig)
    assert acks.handle(ack()) is AckKind.RECORDED and rig.service.get("inc-1").acknowledged_at is not None
    assert rig.service.execute("inc-1", RecordAcknowledgement(T0, AckParty.GUARDIAN)).value.status is IncidentStatus.CLOSED


def test_a_support_contact_validates_itself() -> None:
    contact = GuardianContact("synthetic")
    with pytest.raises(ValueError, match="^a support contact is a channel and a contact$"):
        SupportContact("email", contact)  # type: ignore[arg-type]
    with pytest.raises(ValueError, match="^a support contact is a channel and a contact$"):
        SupportContact(Channel.EMAIL, "plain")  # type: ignore[arg-type]
    assert "synthetic" not in repr(SupportContact(Channel.EMAIL, contact))  # a contact is never in a log line


def test_a_queue_item_is_the_incident_as_it_is() -> None:
    rig = Rig()
    rig.deliver("e-1", E.SELF_HARM)
    rig.clock.advance(90)
    rig.deliver("e-2", E.ABUSE, audience=ADULT)
    first, second = rig.review.queue()
    assert first == QueueItem("inc-1", Severity.CRITICAL, GUARDIAN, T0, T0 + timedelta(hours=24), False, IncidentStatus.OPEN)
    assert second == QueueItem("inc-2", Severity.HIGH, SUPPORT, T0 + timedelta(seconds=90), T0 + timedelta(seconds=90, hours=24),
                               False, IncidentStatus.OPEN)


def test_an_acknowledgement_that_does_not_decode_says_so_in_one_sentence() -> None:
    assert decode_ack(None, RECEIVED) == Err(Rejection("bad_ack", "the acknowledgement does not decode"))


class Contended(InMemoryIncidents):
    """A repository whose writers keep losing to another writer, while `contended` is set."""

    contended = False

    def append(self, incident_id, expected_version, events):
        return False if self.contended else super().append(incident_id, expected_version, events)


def test_an_acknowledgement_that_keeps_losing_the_write_race_is_delivered_again_not_dropped() -> None:
    rig = Rig(Contended())
    rig.deliver()
    acks = consumer_of(rig)
    rig.repo.contended = True
    assert acks.handle(ack()) is AckKind.CONFLICT and rig.service.get("inc-1").acknowledged_at is None
    rig.repo.contended = False
    assert acks.handle(ack()) is AckKind.RECORDED and rig.service.get("inc-1").acknowledged_at is not None


class Unreadable(InMemoryIncidents):
    def load(self, incident_id):
        raise IncidentLogError()


def test_an_acknowledgement_of_an_incident_whose_log_cannot_be_read_is_rejected_not_raised() -> None:
    rig = Rig(Unreadable())
    rig.deliver()
    assert consumer_of(rig).handle(ack()) is AckKind.REJECTED


class Vanishing(InMemoryIncidents):
    """A repository whose incident is gone (purged) by the time the acknowledgement is written: only the first read finds it."""

    reads = 0

    def load(self, incident_id):
        self.reads += 1
        return super().load(incident_id) if self.reads == 1 else ()


def test_an_acknowledgement_for_an_incident_purged_before_it_is_written_is_rejected_not_retried() -> None:
    rig = Rig(Vanishing())
    rig.deliver()
    assert consumer_of(rig).handle(ack()) is AckKind.REJECTED
