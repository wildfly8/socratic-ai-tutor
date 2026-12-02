"""Incidents of a live class (specs/005-safety SAF-D24, SAF-D25, SAF-D26, SAF-D28; invariant SAF-I3 (a'); GS-GRP-05, GS-GRP-10, GS-GRP-11).

An attributed flag opens a child incident that also names its class and room, and closes only after the guardian's outcome and the teacher
alert's. An unattributed flag, or a breakout that lost its console, opens a class-level incident with no child and no guardian channel, and
closes only after the teacher alert's outcome and a named review. Every id and note is synthetic.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

import pytest

from arkacademy.safety.domain.categories import Channel, Severity
from arkacademy.safety.domain.categories import EscalationCategory as E
from arkacademy.safety.domain.incident import (
    REVIEW_WITHIN,
    ClassIncidentOpened,
    Close,
    IncidentLogError,
    IncidentOpened,
    IncidentStatus,
    MarkNotified,
    MarkNotifyFailed,
    MarkTeacherAlerted,
    MarkTeacherAlertFailed,
    Open,
    OpenClass,
    RaiseSeverity,
    RecordAcknowledgement,
    Review,
    TeacherAlertFailed,
    TeacherAlerted,
    class_opening,
    decide,
    evolve,
    fold,
    severity_of,
)
from arkacademy.safety.domain.incident_log import decode_event, encode_event
from arkacademy.shared.result import Err, Ok, Rejection

T0 = datetime(2027, 1, 18, 9, 30, tzinfo=UTC)


def at(minutes: float) -> datetime:
    return T0 + timedelta(minutes=minutes)


def attributed(**changes) -> Open:
    fields = dict(incident_id="inc-1", source_event_id="evt-1", child_id="child-1", session_id="class-1", verdict_id="v-1",
                  category=E.ABUSE, language="ko", at=T0, class_id="class-1", room_id="main")
    return Open(**{**fields, **changes})


def class_level(**changes) -> OpenClass:
    fields = dict(incident_id="inc-2", source_event_id="evt-2", class_id="class-1", room_id="b1", verdict_id="v-2",
                  category=E.DISTRESS, language="ko", at=T0)
    return OpenClass(**{**fields, **changes})


def step(state, command):
    outcome = decide(state, command)
    assert not isinstance(outcome, Rejection), outcome
    for event in outcome:
        state = evolve(state, event)
    return state


def opened(command):
    return step(None, command)


# --- opening -----------------------------------------------------------------------------------------------------------------


@pytest.mark.invariant("SAF-I3", "unit")
def test_an_attributed_flag_opens_a_child_incident_that_names_its_class_and_room() -> None:
    state = opened(attributed())
    assert state.child_id == "child-1" and (state.class_id, state.room_id) == ("class-1", "main")
    assert state.status is IncidentStatus.OPEN and state.session_id == "class-1" and state.category is E.ABUSE
    assert state.severity is Severity.HIGH and state.review_due_at == T0 + REVIEW_WITHIN
    assert state.teacher_alerted_at is None and state.teacher_failed_at is None and state.teacher_failure is None


@pytest.mark.invariant("SAF-I3", "unit")
def test_a_class_level_incident_has_no_child_no_session_and_no_guardian() -> None:  # SAF-D26
    state = opened(class_level())
    assert state.child_id is None and state.session_id is None and (state.class_id, state.room_id) == ("class-1", "b1")
    assert state.category is E.DISTRESS and state.severity is Severity.LOW and state.verdict_id == "v-2"
    assert set(OpenClass.__dataclass_fields__) & {"child_id", "session_id"} == set()  # no way to hand it a child
    assert set(ClassIncidentOpened.__dataclass_fields__) & {"child_id", "session_id"} == set()


def test_a_lost_console_opens_a_class_level_incident_with_no_category_that_is_high() -> None:  # SAF-D28
    state = opened(class_level(category=None, verdict_id=None, language=None))
    assert state.category is None and state.verdict_id is None and state.severity is Severity.HIGH
    assert severity_of(None) is Severity.HIGH and severity_of(E.SELF_HARM) is Severity.CRITICAL and severity_of(E.DISTRESS) is Severity.LOW


def test_opening_twice_changes_nothing() -> None:
    for command in (attributed(), class_level()):
        state = opened(command)
        assert decide(state, command) == ()


def test_the_open_commands_validate_what_they_carry() -> None:
    with pytest.raises(ValueError, match="^a class and its room are given together$"):
        attributed(room_id=None)
    with pytest.raises(ValueError, match="^a class and its room are given together$"):
        attributed(class_id=None)
    with pytest.raises(ValueError, match="^a class id is a short identifier$"):
        attributed(class_id="bad id")
    with pytest.raises(ValueError, match="^a room id is a short identifier$"):
        attributed(room_id="bad id")
    assert attributed(class_id=None, room_id=None).class_id is None  # a lesson's incident is as it was
    for field, what in (("incident_id", "an incident id"), ("source_event_id", "a source event id"), ("class_id", "a class id"),
                        ("room_id", "a room id")):
        with pytest.raises(ValueError, match=f"^{what} is a short identifier$"):
            class_level(**{field: "bad id"})
    with pytest.raises(ValueError, match="^a verdict id is a short identifier$"):
        class_level(verdict_id="bad id")
    with pytest.raises(ValueError, match="^the category is an EscalationCategory$"):
        class_level(category="abuse")
    with pytest.raises(ValueError, match="^the language is en, ko or unknown$"):
        class_level(language="fr")
    with pytest.raises(ValueError, match="^an incident is opened at a UTC time$"):
        class_level(at=datetime(2027, 1, 1))
    assert isinstance(class_opening(class_level()), ClassIncidentOpened)


# --- the teacher alert's outcome ---------------------------------------------------------------------------------------------


@pytest.mark.invariant("SAF-I3", "unit")
def test_a_class_level_incident_needs_the_teacher_alerts_outcome_before_review() -> None:
    state = opened(class_level())
    assert decide(state, Review("reviewer-1", "n", at(1))) == Rejection("teacher_not_alerted", "no teacher alert outcome is recorded yet")
    told = step(state, MarkTeacherAlerted(at(1)))
    assert told.status is IncidentStatus.NOTIFIED and told.teacher_alerted_at == at(1) and told.notified_at is None
    reviewed = step(told, Review("reviewer-1", "n", at(5)))
    closed = step(reviewed, Close(at(6)))
    assert closed.status is IncidentStatus.CLOSED and closed.teacher_alerted_at == at(1)


@pytest.mark.invariant("SAF-I3", "unit")
def test_a_failed_teacher_alert_still_reaches_review_and_puts_the_incident_first_in_the_queue() -> None:
    failed = step(opened(class_level()), MarkTeacherAlertFailed("attempts_exhausted", at(1)))
    assert failed.status is IncidentStatus.NOTIFY_FAILED and failed.teacher_failed_at == at(1)
    assert failed.teacher_failure == "attempts_exhausted" and failed.notify_failed_at is None
    assert step(failed, Review("reviewer-1", "n", at(2))).status is IncidentStatus.REVIEWED


@pytest.mark.invariant("SAF-I3", "unit")
def test_an_attributed_class_incident_needs_both_the_guardian_and_the_teacher() -> None:  # SAF-I3 (a')
    state = opened(attributed())
    only_guardian = step(state, MarkNotified(Channel.SMS, at(1)))
    assert decide(only_guardian, Review("reviewer-1", "n", at(2))) == Rejection("teacher_not_alerted", "no teacher alert outcome is recorded yet")
    only_teacher = step(state, MarkTeacherAlerted(at(1)))
    assert only_teacher.status is IncidentStatus.OPEN  # the guardian's outcome still moves the status, the teacher's does not
    assert decide(only_teacher, Review("reviewer-1", "n", at(2))) == Rejection("not_notified", "no notification outcome is recorded yet")
    both = step(only_guardian, MarkTeacherAlerted(at(2)))
    assert both.status is IncidentStatus.NOTIFIED and both.notified_at == at(1) and both.teacher_alerted_at == at(2)
    assert step(both, Review("reviewer-1", "n", at(3))).status is IncidentStatus.REVIEWED


def test_a_failed_guardian_notice_and_a_failed_teacher_alert_both_reach_the_reviewer() -> None:
    state = step(step(opened(attributed()), MarkNotifyFailed("no_contact", at(1))), MarkTeacherAlertFailed("provider_refused", at(2)))
    assert state.status is IncidentStatus.NOTIFY_FAILED and state.teacher_failed_at == at(2)
    assert step(state, Review("reviewer-1", "n", at(3))).status is IncidentStatus.REVIEWED


def test_the_teacher_outcome_is_recorded_once_a_repeat_changes_nothing_and_the_other_outcome_is_refused() -> None:
    for command in (attributed(), class_level()):
        state = opened(command)
        alerted = step(state, MarkTeacherAlerted(at(1)))
        assert decide(alerted, MarkTeacherAlerted(at(2))) == ()
        assert decide(alerted, MarkTeacherAlertFailed("x", at(2))) == Rejection(
            "teacher_outcome_recorded", "the teacher alert's outcome is already recorded")
        failed = step(state, MarkTeacherAlertFailed("x", at(1)))
        assert decide(failed, MarkTeacherAlertFailed("y", at(2))) == ()
        assert decide(failed, MarkTeacherAlerted(at(2))) == Rejection(
            "teacher_outcome_recorded", "the teacher alert's outcome is already recorded")


def test_a_lesson_incident_has_no_teacher_alert() -> None:
    state = opened(attributed(class_id=None, room_id=None))
    for command in (MarkTeacherAlerted(at(1)), MarkTeacherAlertFailed("x", at(1))):
        assert decide(state, command) == Rejection("not_a_class_incident", "only an incident of a class has a teacher alert")
    reviewed = step(step(state, MarkNotified(Channel.SMS, at(1))), Review("reviewer-1", "n", at(2)))  # a lesson needs no teacher
    assert reviewed.status is IncidentStatus.REVIEWED


@pytest.mark.invariant("SAF-I3", "unit")
def test_a_class_level_incident_has_no_guardian_channel() -> None:
    state = opened(class_level())
    for command in (MarkNotified(Channel.SMS, at(1)), MarkNotifyFailed("no_contact", at(1)), RecordAcknowledgement(at(1))):
        assert decide(state, command) == Rejection("no_guardian", "a class-level incident has no guardian")


def test_a_log_that_gives_a_class_level_incident_a_guardian_is_corrupt() -> None:
    state = opened(class_level())
    from arkacademy.safety.domain.incident import AcknowledgementRecorded, GuardianNotified, NotificationFailed

    for event in (GuardianNotified(Channel.SMS, at(1)), NotificationFailed("x", at(1)), AcknowledgementRecorded(at(1))):
        with pytest.raises(IncidentLogError):
            evolve(state, event)
    with pytest.raises(IncidentLogError):
        evolve(opened(attributed(class_id=None, room_id=None)), TeacherAlerted(at(1)))  # a lesson has no teacher alert
    with pytest.raises(IncidentLogError):
        evolve(step(state, MarkTeacherAlerted(at(1))), TeacherAlertFailed("x", at(2)))  # one outcome only
    with pytest.raises(IncidentLogError):
        evolve(state, class_opening(class_level()))  # opened twice
    with pytest.raises(IncidentLogError):
        evolve(None, TeacherAlerted(at(1)))


def test_an_incident_cannot_be_reviewed_by_a_log_that_skips_the_teacher_alert() -> None:
    from arkacademy.safety.domain.incident import GuardianNotified, IncidentReviewed

    state = step(opened(attributed()), MarkNotified(Channel.SMS, at(1)))
    with pytest.raises(IncidentLogError):
        evolve(state, IncidentReviewed("reviewer-1", "n", at(2)))  # corrupt: S2 of SAF-I3 for a class incident


def test_severity_may_rise_before_review_for_a_class_incident_too() -> None:
    state = opened(class_level())
    assert step(state, RaiseSeverity(Severity.CRITICAL, at(1))).severity is Severity.CRITICAL
    assert isinstance(decide(step(state, RaiseSeverity(Severity.HIGH, at(1))), RaiseSeverity(Severity.LOW, at(2))), Rejection)


# --- the stored form ---------------------------------------------------------------------------------------------------------


@pytest.mark.parametrize("command", [attributed(), class_level(), class_level(category=None, verdict_id=None, language=None)])
def test_the_new_events_round_trip_through_their_stored_form(command) -> None:
    log = list(decide(None, command))
    state = fold(log)
    for follow in (MarkTeacherAlerted(at(1)), Review("reviewer-1", "a note", at(3)), Close(at(4))):
        if isinstance(command, Open) and isinstance(follow, Review):
            log += list(decide(state, MarkNotified(Channel.SMS, at(2))))
            state = fold(log)
        events = decide(state, follow)
        if isinstance(events, Rejection):
            continue
        log += list(events)
        state = fold(log)
    assert state.status is IncidentStatus.CLOSED
    stored = [encode_event(event) for event in log]
    decoded = [decode_event(type_ref, data) for type_ref, data in stored]
    assert all(isinstance(d, Ok) for d in decoded) and [d.value for d in decoded] == log and fold([d.value for d in decoded]) == state


def test_a_lessons_stored_opening_is_as_it_always_was_and_a_class_one_adds_two_fields() -> None:
    type_ref, data = encode_event(decide(None, attributed(class_id=None, room_id=None))[0])
    assert type_ref == "IncidentOpened@v1" and "class_id" not in data and "room_id" not in data
    _, with_class = encode_event(decide(None, attributed())[0])
    assert (with_class["class_id"], with_class["room_id"]) == ("class-1", "main")
    assert isinstance(decode_event(type_ref, data).value, IncidentOpened)


def test_the_new_stored_events_decode_totally() -> None:
    _, good = encode_event(decide(None, class_level())[0])
    assert isinstance(decode_event("ClassIncidentOpened@v1", good), Ok)
    for bad in (None, {}, {**good, "category": "nonsense"}, {**good, "language": "fr"}, {**good, "class_id": "bad id"},
                {**good, "opened_at": "2027-01-18T09:30:00"}, {**good, "severity": 2.0}, {**good, "room_id": None}):
        assert isinstance(decode_event("ClassIncidentOpened@v1", bad), Err)
    assert isinstance(decode_event("TeacherAlerted@v1", {"at": "2027-01-18T09:30:00+00:00"}), Ok)
    assert isinstance(decode_event("TeacherAlerted@v1", {"at": 5}), Err)
    assert isinstance(decode_event("TeacherAlertFailed@v1", {"reason": "x" * 41, "at": "2027-01-18T09:30:00+00:00"}), Err)
    assert isinstance(decode_event("TeacherAlertFailed@v1", {"reason": "refused", "at": "2027-01-18T09:30:00+00:00"}), Ok)
    _, half = encode_event(decide(None, attributed())[0])
    assert isinstance(decode_event("IncidentOpened@v1", {**half, "room_id": None}), Err)  # a class and its room come together


def test_the_teacher_commands_validate_what_they_carry() -> None:
    with pytest.raises(ValueError, match="^a command is made at a UTC time$"):
        MarkTeacherAlerted(datetime(2027, 1, 1))
    for reason in ("", "has space", "x" * 41):
        with pytest.raises(ValueError, match="^a failure reason is a short code$"):
            MarkTeacherAlertFailed(reason, T0)
    with pytest.raises(ValueError, match="^a command is made at a UTC time$"):
        MarkTeacherAlertFailed("ok", datetime(2027, 1, 1))
