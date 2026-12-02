"""`SafetyIncident`: the record of an escalation, from `Open` to `Closed` (specs/005-safety FR-SAF-6, FR-SAF-7, SAF-D7,
SAF-D8; invariant SAF-I3; GS-SAFE-01). Every id and note is synthetic."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta, timezone

import pytest

from arkacademy.safety.domain.categories import Channel, Severity
from arkacademy.safety.domain.categories import EscalationCategory as E
from arkacademy.safety.domain.incident import (
    REVIEW_WITHIN,
    AcknowledgementRecorded,
    Close,
    GuardianNotified,
    IncidentClosed,
    IncidentLogError,
    IncidentOpened,
    IncidentReviewed,
    IncidentState,
    IncidentStatus,
    MarkNotified,
    MarkNotifyFailed,
    NotificationFailed,
    Open,
    RaiseSeverity,
    RecordAcknowledgement,
    Review,
    SeverityRaised,
    decide,
    evolve,
    fold,
    may_purge,
)
from arkacademy.safety.domain.incident_log import decode_event, encode_event
from arkacademy.shared.result import Err, Ok, Rejection

T0 = datetime(2027, 1, 18, 9, 30, tzinfo=UTC)


def at(minutes: float) -> datetime:
    return T0 + timedelta(minutes=minutes)


def open_command(category: E = E.ABUSE, **changes) -> Open:
    fields = dict(incident_id="inc-1", source_event_id="evt-1", child_id="child-1", session_id="sess-1",
                  verdict_id="v-1", category=category, language="ko", at=T0)
    return Open(**{**fields, **changes})


def apply(state, command):
    """Decide, then evolve: the aggregate's step. Returns (new state, events)."""
    outcome = decide(state, command)
    assert not isinstance(outcome, Rejection), outcome
    for event in outcome:
        state = evolve(state, event)
    return state, outcome


def opened(category: E = E.ABUSE) -> IncidentState:
    return apply(None, open_command(category))[0]


def notified() -> IncidentState:
    return apply(opened(), MarkNotified(Channel.SMS, at(1)))[0]


def failed() -> IncidentState:
    return apply(opened(), MarkNotifyFailed("provider_unavailable", at(15)))[0]


def reviewed(base=None) -> IncidentState:
    return apply(base or notified(), Review("reviewer-1", "read the transcript", at(60)))[0]


def closed() -> IncidentState:
    return apply(reviewed(), Close(at(90)))[0]


# --- Open --------------------------------------------------------------------------------------------------------------


def test_opening_records_the_escalation_its_severity_and_the_review_deadline() -> None:
    state, events = apply(None, open_command())
    assert events == (IncidentOpened(
        incident_id="inc-1", source_event_id="evt-1", child_id="child-1", session_id="sess-1", verdict_id="v-1",
        category=E.ABUSE, severity=Severity.HIGH, language="ko", opened_at=T0, review_due_at=T0 + REVIEW_WITHIN),)
    assert timedelta(hours=24) == REVIEW_WITHIN  # FR-SAF-6: queued for review within 24 hours
    assert state.status is IncidentStatus.OPEN and state.severity is Severity.HIGH and state.reviewer is None
    assert state.acknowledged_at is None and state.notified_at is None and state.notify_failed_at is None
    assert (state.incident_id, state.source_event_id, state.child_id, state.session_id) == ("inc-1", "evt-1", "child-1", "sess-1")
    assert state.verdict_id == "v-1" and state.language == "ko" and state.category is E.ABUSE
    assert state.opened_at == T0 and state.review_due_at == at(24 * 60) and state.version == 1


@pytest.mark.parametrize(
    ("category", "severity"),
    [(E.SELF_HARM, Severity.CRITICAL), (E.MEDICAL_EMERGENCY, Severity.CRITICAL), (E.ABUSE, Severity.HIGH),
     (E.DISCLOSURE_OF_HARM, Severity.HIGH), (E.DISTRESS, Severity.LOW)],
)
def test_the_first_severity_follows_the_category(category: E, severity: Severity) -> None:
    assert opened(category).severity is severity


def test_opening_twice_is_a_no_op() -> None:
    state = opened()
    assert decide(state, open_command(category=E.SELF_HARM, source_event_id="evt-2")) == ()
    assert decide(notified(), open_command()) == ()  # whatever the status


def test_a_command_other_than_open_needs_an_incident() -> None:
    for command in (MarkNotified(Channel.SMS, T0), MarkNotifyFailed("x", T0), RaiseSeverity(Severity.CRITICAL, T0),
                    Review("r", "n", T0), RecordAcknowledgement(T0), Close(T0)):
        assert decide(None, command) == Rejection("no_such_incident", "the incident does not exist")


# --- notification ------------------------------------------------------------------------------------------------------


def test_a_delivered_notice_marks_the_incident_notified() -> None:
    state, events = apply(opened(), MarkNotified(Channel.BUSINESS_MESSAGE, at(2)))
    assert events == (GuardianNotified(Channel.BUSINESS_MESSAGE, at(2)),)
    assert state.status is IncidentStatus.NOTIFIED and state.notified_at == at(2) and state.notified_channel is Channel.BUSINESS_MESSAGE
    assert state.notify_failed_at is None and state.version == 2


def test_a_failed_notice_marks_the_incident_notify_failed_and_escalates_it_to_the_reviewer() -> None:
    state, events = apply(opened(), MarkNotifyFailed("attempts_exhausted", at(15)))
    assert events == (NotificationFailed("attempts_exhausted", at(15)),)
    assert state.status is IncidentStatus.NOTIFY_FAILED and state.notify_failed_at == at(15)
    assert state.notify_failed_reason == "attempts_exhausted" and state.notified_at is None


def test_marking_the_same_outcome_again_is_a_no_op() -> None:
    assert decide(notified(), MarkNotified(Channel.SMS, at(5))) == ()
    assert decide(failed(), MarkNotifyFailed("again", at(30))) == ()


@pytest.mark.parametrize("other", [failed, reviewed, closed])
def test_a_delivered_notice_is_refused_once_the_incident_has_moved_on(other) -> None:
    assert decide(other(), MarkNotified(Channel.SMS, at(100))) == Rejection("not_open", "the notification outcome is already recorded")


@pytest.mark.parametrize("other", [notified, reviewed, closed])
def test_a_failure_is_refused_once_the_incident_has_moved_on(other) -> None:
    assert decide(other(), MarkNotifyFailed("x", at(100))) == Rejection("not_open", "the notification outcome is already recorded")


# --- severity (SAF-I3 (b)) ---------------------------------------------------------------------------------------------


def test_severity_can_be_raised_before_review() -> None:
    for start in (opened, notified, failed):
        state, events = apply(start(E.DISTRESS) if start is opened else start(), RaiseSeverity(Severity.CRITICAL, at(3)))
        assert state.severity is Severity.CRITICAL and events == (SeverityRaised(Severity.CRITICAL, at(3)),)
    state, _ = apply(opened(E.DISTRESS), RaiseSeverity(Severity.HIGH, at(3)))
    assert state.severity is Severity.HIGH


def test_severity_never_decreases() -> None:
    state = opened(E.SELF_HARM)  # critical
    for lower in (Severity.HIGH, Severity.LOW):
        assert decide(state, RaiseSeverity(lower, at(3))) == Rejection("severity_cannot_decrease", "severity only goes up")
    assert decide(opened(E.ABUSE), RaiseSeverity(Severity.LOW, at(3))) == Rejection("severity_cannot_decrease", "severity only goes up")


def test_raising_to_the_same_severity_is_a_no_op() -> None:
    assert decide(opened(E.ABUSE), RaiseSeverity(Severity.HIGH, at(3))) == ()


@pytest.mark.parametrize("late", [reviewed, closed])
def test_severity_is_fixed_by_the_review(late) -> None:
    assert decide(late(), RaiseSeverity(Severity.CRITICAL, at(200))) == Rejection("already_reviewed", "the incident was reviewed")


# --- review ------------------------------------------------------------------------------------------------------------


def test_a_named_reviewer_reviews_a_notified_incident() -> None:
    state, events = apply(notified(), Review("reviewer-1", "no further action", at(60)))
    assert events == (IncidentReviewed("reviewer-1", "no further action", at(60)),)
    assert state.status is IncidentStatus.REVIEWED and state.reviewer == "reviewer-1" and state.reviewed_at == at(60)
    assert state.review_note == "no further action"


@pytest.mark.invariant("SAF-I3", "unit")
def test_a_failed_notification_still_reaches_review() -> None:
    state = reviewed(failed())
    assert state.status is IncidentStatus.REVIEWED and state.notify_failed_at is not None and state.reviewer == "reviewer-1"


def test_an_incident_cannot_be_reviewed_before_its_notification_outcome() -> None:
    assert decide(opened(), Review("reviewer-1", "n", at(5))) == Rejection("not_notified", "no notification outcome is recorded yet")


@pytest.mark.parametrize("reviewer", ["", "   ", None, "has space", "x" * 101, 5])
def test_a_review_needs_a_named_reviewer(reviewer) -> None:
    for state in (notified(), failed(), opened()):
        assert decide(state, Review(reviewer, "n", at(5))) == Rejection("reviewer_required", "a review names its reviewer")


def test_an_incident_is_reviewed_once() -> None:
    rejection = Rejection("already_reviewed", "the incident was reviewed")
    assert decide(reviewed(), Review("reviewer-2", "again", at(70))) == rejection
    assert decide(closed(), Review("reviewer-2", "again", at(100))) == rejection


# --- close (SAF-I3 (a)) ------------------------------------------------------------------------------------------------


def test_only_a_reviewed_incident_closes() -> None:
    state, events = apply(reviewed(), Close(at(90)))
    assert events == (IncidentClosed(at(90)),) and state.status is IncidentStatus.CLOSED and state.closed_at == at(90)
    assert state.reviewer == "reviewer-1"  # the named reviewer stays on the record


@pytest.mark.invariant("SAF-I3", "unit")
@pytest.mark.parametrize("early", [opened, notified, failed])
def test_closing_an_unreviewed_incident_is_refused(early) -> None:
    assert decide(early(), Close(at(90))) == Rejection("not_reviewed", "an incident closes only after review")


def test_closing_twice_is_a_no_op() -> None:
    assert decide(closed(), Close(at(120))) == ()


# --- acknowledgement (FR-SAF-7) ----------------------------------------------------------------------------------------


@pytest.mark.parametrize("state", [opened, notified, failed, reviewed, closed])
def test_a_guardian_can_acknowledge_at_any_time(state) -> None:
    after, events = apply(state(), RecordAcknowledgement(at(45)))
    assert events == (AcknowledgementRecorded(at(45)),) and after.acknowledged_at == at(45)
    assert after.status is state().status  # the status does not move


def test_the_first_acknowledgement_is_kept() -> None:
    after, _ = apply(opened(), RecordAcknowledgement(at(45)))
    assert decide(after, RecordAcknowledgement(at(50))) == ()
    assert after.acknowledged_at == at(45)


# --- folding a log (O4) ------------------------------------------------------------------------------------------------


def test_a_state_is_the_fold_of_its_log() -> None:
    log: list = []
    state = None
    for command in (open_command(), MarkNotified(Channel.SMS, at(1)), RaiseSeverity(Severity.CRITICAL, at(2)),
                    RecordAcknowledgement(at(3)), Review("reviewer-1", "n", at(60)), Close(at(90))):
        state, events = apply(state, command)
        log.extend(events)
    assert fold(log) == state and state.version == len(log) == 6
    assert state.status is IncidentStatus.CLOSED and state.severity is Severity.CRITICAL


def test_a_log_that_decide_could_not_have_produced_is_refused() -> None:
    opened_event = decide(None, open_command())[0]
    for bad in (
        [GuardianNotified(Channel.SMS, T0)],  # no `IncidentOpened` first
        [opened_event, opened_event],  # opened twice
        [opened_event, IncidentClosed(T0)],  # closed without a review
        [opened_event, IncidentReviewed("r", "n", T0)],  # reviewed without a notification outcome
        [opened_event, GuardianNotified(Channel.SMS, T0), GuardianNotified(Channel.SMS, T0)],
        [opened_event, SeverityRaised(Severity.LOW, T0)],  # a lowering
    ):
        with pytest.raises(IncidentLogError):
            fold(bad)
    assert fold([]) is None


def test_the_log_error_never_quotes_the_log() -> None:
    with pytest.raises(IncidentLogError, match="^the log is not one that the incident's commands produce$") as raised:
        fold([IncidentClosed(T0)])
    assert "Closed" not in str(raised.value)


# --- purge (SAF-I3 (c)) ------------------------------------------------------------------------------------------------


def test_only_a_closed_incident_old_enough_is_purged() -> None:
    retention = timedelta(days=365)
    done = closed()
    assert not may_purge(done, done.closed_at + retention - timedelta(seconds=1), retention)
    assert may_purge(done, done.closed_at + retention, retention)
    for early in (opened(), notified(), failed(), reviewed()):
        assert not may_purge(early, T0 + timedelta(days=10_000), retention)


# --- validation --------------------------------------------------------------------------------------------------------


def test_commands_validate_what_they_carry() -> None:
    with pytest.raises(ValueError, match="^an incident id is a short identifier$"):
        open_command(incident_id="")
    with pytest.raises(ValueError, match="^a source event id is a short identifier$"):
        open_command(source_event_id="has space")
    with pytest.raises(ValueError, match="^a child id is a short identifier$"):
        open_command(child_id="")
    with pytest.raises(ValueError, match="^a session id is a short identifier$"):
        open_command(session_id="")
    with pytest.raises(ValueError, match="^a verdict id is a short identifier$"):
        open_command(verdict_id="")
    with pytest.raises(ValueError, match="^the category is an EscalationCategory$"):
        open_command(category="abuse")
    with pytest.raises(ValueError, match="^the language is en, ko or unknown$"):
        open_command(language="fr")
    assert open_command(language=None).language is None
    with pytest.raises(ValueError, match="^an incident is opened at a UTC time$"):
        open_command(at=datetime(2027, 1, 1))
    with pytest.raises(ValueError, match="^a guardian is told on a guardian's channel$"):
        MarkNotified("sms", T0)  # type: ignore[arg-type]
    with pytest.raises(ValueError, match="^a guardian is told on a guardian's channel$"):
        MarkNotified(Channel.TEACHER_CONSOLE, T0)  # the teacher's console is not a guardian's channel (SAF-D24)
    with pytest.raises(ValueError, match="^a failure reason is a short code$"):
        MarkNotifyFailed("", T0)
    with pytest.raises(ValueError, match="^a failure reason is a short code$"):
        MarkNotifyFailed("has space", T0)
    with pytest.raises(ValueError, match="^the severity is a Severity$"):
        RaiseSeverity(3, T0)  # type: ignore[arg-type]
    with pytest.raises(ValueError, match="^a command is made at a UTC time$"):
        Close(datetime(2027, 1, 1))
    with pytest.raises(ValueError, match="^a command is made at a UTC time$"):
        RecordAcknowledgement(datetime(2027, 1, 1, tzinfo=timezone(timedelta(hours=9))))


def test_a_review_note_stays_out_of_representations() -> None:
    assert "sensitive words" not in repr(Review("reviewer-1", "sensitive words", T0))
    assert "sensitive words" not in repr(IncidentReviewed("reviewer-1", "sensitive words", T0))
    state = reviewed()
    assert "read the transcript" not in repr(state)


# --- the codec of the change log ---------------------------------------------------------------------------------------

EVERY_EVENT = [
    decide(None, open_command())[0],
    GuardianNotified(Channel.BUSINESS_MESSAGE, at(1)),
    NotificationFailed("attempts_exhausted", at(15)),
    SeverityRaised(Severity.CRITICAL, at(2)),
    IncidentReviewed("reviewer-1", "한국어 메모 and a note", at(60)),
    AcknowledgementRecorded(at(30)),
    IncidentClosed(at(90)),
]


@pytest.mark.parametrize("event", EVERY_EVENT, ids=lambda e: type(e).__name__)
def test_every_event_round_trips_through_its_stored_form(event) -> None:
    type_ref, data = encode_event(event)
    assert type_ref.endswith("@v1") and isinstance(data, dict)
    import json

    assert json.loads(json.dumps(data, ensure_ascii=False)) == data  # JSON-safe
    assert decode_event(type_ref, data) == Ok(event)


def test_the_stored_type_names_are_stable() -> None:
    assert [encode_event(e)[0] for e in EVERY_EVENT] == [
        "IncidentOpened@v1", "GuardianNotified@v1", "NotificationFailed@v1", "SeverityRaised@v1", "IncidentReviewed@v1",
        "AcknowledgementRecorded@v1", "IncidentClosed@v1"]


@pytest.mark.parametrize(
    ("type_ref", "data"),
    [
        ("Unknown@v1", {}),
        ("IncidentClosed@v2", {"at": T0.isoformat()}),
        ("IncidentClosed", {"at": T0.isoformat()}),
        ("IncidentClosed@v1", {}),
        ("IncidentClosed@v1", {"at": "yesterday"}),
        ("IncidentClosed@v1", {"at": 5}),
        ("IncidentClosed@v1", {"at": "2027-01-18T09:30:00"}),  # naive
        ("GuardianNotified@v1", {"channel": "pigeon", "at": T0.isoformat()}),
        ("SeverityRaised@v1", {"severity": 9, "at": T0.isoformat()}),
        ("SeverityRaised@v1", {"severity": "high", "at": T0.isoformat()}),
        ("IncidentReviewed@v1", {"reviewer": "", "note": "n", "at": T0.isoformat()}),
        ("IncidentReviewed@v1", {"reviewer": "r", "note": 5, "at": T0.isoformat()}),
        ("IncidentOpened@v1", {"incident_id": "inc-1"}),
        ("NotificationFailed@v1", {"reason": ["x"], "at": T0.isoformat()}),
    ],
)
def test_a_stored_event_that_does_not_decode_is_a_typed_error_that_quotes_nothing(type_ref: str, data: dict) -> None:
    result = decode_event(type_ref, data)
    assert isinstance(result, Err) and result.error.code == "bad_event"
    assert "yesterday" not in str(result) and "pigeon" not in str(result)


def test_decoding_is_total_for_hostile_input() -> None:
    for type_ref, data in ((None, None), (5, []), ("IncidentClosed@v1", None), ("IncidentClosed@v1", "x"), ("", {}), ("@v1", {})):
        assert isinstance(decode_event(type_ref, data), Err)  # type: ignore[arg-type]


def test_a_command_or_event_of_another_kind_is_a_programming_error() -> None:
    with pytest.raises(TypeError, match="^not an incident command$"):
        decide(opened(), "close")  # type: ignore[arg-type]
    with pytest.raises(TypeError, match="^not an incident event$"):
        encode_event("closed")  # type: ignore[arg-type]
