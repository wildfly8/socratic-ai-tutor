"""`SafetyIncident`: the record of an escalation, from `Open` to `Closed` (specs/005-safety FR-SAF-6, FR-SAF-7, SAF-D7,
SAF-D8; invariant SAF-I3).

An incident is a flag for human review, never a finding about a child or a family (constitution X): it records that an
escalation happened, whether the guardian was told (or that telling failed and the reviewer was told instead), and that a
named person reviewed it. It closes only after both. It is event-sourced: `decide(state, command)` returns events or a
`Rejection`, `evolve(state, event)` applies one, and a state is the fold of its log.

(SAF-2026-12-02) An incident can also come from a live class. An **attributed** flag opens an ordinary child incident that also names its
class and room (`Open.class_id`): it closes only after the guardian's outcome *and* the teacher alert's (SAF-I3 (a')). An **unattributed**
flag, and a breakout that lost its console, open a **class-level** incident (`OpenClass`): no child, no guardian channel, closed only after
the teacher alert's outcome and a named review (SAF-D26, SAF-D28). The teacher alert's outcome is `MarkTeacherAlerted` or
`MarkTeacherAlertFailed`.

Every event carries the time of the fact it records, from the clock port or from the guardian's own acknowledgement; the
log order orders them, so that a late acknowledgement is never refused for being older than a notice (SAF-D14).
"""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass, field, replace
from datetime import datetime, timedelta
from enum import Enum

from arkacademy.shared.ids import is_valid_id, require_id
from arkacademy.shared.result import Rejection

from .categories import GUARDIAN_CHANNELS, Channel, EscalationCategory, Severity, severity_for

REVIEW_WITHIN = timedelta(hours=24)  # FR-SAF-6, SC-SAF-3: a person reviews every incident within 24 hours
_LANGUAGES = ("en", "ko")
_CODE_CHARS = frozenset("abcdefghijklmnopqrstuvwxyz0123456789_")


class IncidentStatus(Enum):
    OPEN = "open"
    NOTIFIED = "notified"
    NOTIFY_FAILED = "notify_failed"
    REVIEWED = "reviewed"
    CLOSED = "closed"


class IncidentLogError(ValueError):
    """A log that the incident's commands cannot have produced (a corrupted or tampered store). It never quotes the log."""

    def __init__(self) -> None:
        super().__init__("the log is not one that the incident's commands produce")


def _is_utc(value: object) -> bool:
    return isinstance(value, datetime) and value.utcoffset() == timedelta(0)


# --- commands ----------------------------------------------------------------------------------------------------------


@dataclass(frozen=True)
class Open:
    incident_id: str
    source_event_id: str  # the unsafe response that caused it: one incident per source event (SAF-P1)
    child_id: str
    session_id: str
    verdict_id: str  # the input verdict that escalated; the reviewer reads the redacted transcript from `001`
    category: EscalationCategory
    language: str | None  # the child's language, so that a reviewer who speaks it reviews it (SAF-D13)
    at: datetime
    class_id: str | None = None  # an attributed flag in a class: the class and room, for the teacher alert (SAF-D25)
    room_id: str | None = None

    def __post_init__(self) -> None:
        require_id(self.incident_id, "an incident id")
        require_id(self.source_event_id, "a source event id")
        require_id(self.child_id, "a child id")
        require_id(self.session_id, "a session id")
        require_id(self.verdict_id, "a verdict id")
        if not isinstance(self.category, EscalationCategory):
            raise ValueError("the category is an EscalationCategory")
        if self.language is not None and self.language not in _LANGUAGES:
            raise ValueError("the language is en, ko or unknown")
        if not _is_utc(self.at):
            raise ValueError("an incident is opened at a UTC time")
        if (self.class_id is None) != (self.room_id is None):
            raise ValueError("a class and its room are given together")
        if self.class_id is not None:
            require_id(self.class_id, "a class id")
            require_id(self.room_id, "a room id")


@dataclass(frozen=True)
class OpenClass:
    """A class-level incident (SAF-D26, SAF-D28): an unattributed flag, or a breakout that lost its console. It has **no child id**, no
    session and no guardian: nothing here can name or block a child (SAF-P1 S6)."""

    incident_id: str
    source_event_id: str  # the class's event that caused it: one incident per source event
    class_id: str
    room_id: str
    verdict_id: str | None  # the input verdict of an unattributed flag; none for a lost console
    category: EscalationCategory | None  # none for a lost console
    language: str | None
    at: datetime

    def __post_init__(self) -> None:
        for value, what in ((self.incident_id, "an incident id"), (self.source_event_id, "a source event id"),
                            (self.class_id, "a class id"), (self.room_id, "a room id")):
            require_id(value, what)
        if self.verdict_id is not None:
            require_id(self.verdict_id, "a verdict id")
        if self.category is not None and not isinstance(self.category, EscalationCategory):
            raise ValueError("the category is an EscalationCategory")
        if self.language is not None and self.language not in _LANGUAGES:
            raise ValueError("the language is en, ko or unknown")
        if not _is_utc(self.at):
            raise ValueError("an incident is opened at a UTC time")


@dataclass(frozen=True)
class MarkNotified:
    channel: Channel
    at: datetime

    def __post_init__(self) -> None:
        if self.channel not in GUARDIAN_CHANNELS:
            raise ValueError("a guardian is told on a guardian's channel")
        if not _is_utc(self.at):
            raise ValueError("a command is made at a UTC time")


@dataclass(frozen=True)
class MarkNotifyFailed:
    """The retry budget is spent (or no channel exists): the reviewer is told instead (SAF-D10)."""

    reason: str  # a short code
    at: datetime

    def __post_init__(self) -> None:
        if not self.reason or len(self.reason) > 40 or not set(self.reason) <= _CODE_CHARS:
            raise ValueError("a failure reason is a short code")
        if not _is_utc(self.at):
            raise ValueError("a command is made at a UTC time")


@dataclass(frozen=True)
class RaiseSeverity:
    severity: Severity
    at: datetime

    def __post_init__(self) -> None:
        if not isinstance(self.severity, Severity):
            raise ValueError("the severity is a Severity")
        if not _is_utc(self.at):
            raise ValueError("a command is made at a UTC time")


@dataclass(frozen=True)
class Review:
    reviewer: str  # a named person; `decide` refuses a missing or malformed one
    note: str = field(repr=False)  # the reviewer's words: never in a log line
    at: datetime

    def __post_init__(self) -> None:
        if not isinstance(self.note, str) or len(self.note) > 2000:
            raise ValueError("a review note is text of at most 2000 characters")
        if not _is_utc(self.at):
            raise ValueError("a command is made at a UTC time")


@dataclass(frozen=True)
class RecordAcknowledgement:
    """The guardian read the notice and acknowledged it in the portal (`004-family`); `at` is when they did."""

    at: datetime

    def __post_init__(self) -> None:
        if not _is_utc(self.at):
            raise ValueError("a command is made at a UTC time")


@dataclass(frozen=True)
class Close:
    at: datetime

    def __post_init__(self) -> None:
        if not _is_utc(self.at):
            raise ValueError("a command is made at a UTC time")


@dataclass(frozen=True)
class MarkTeacherAlerted:
    """The teacher's console acknowledged the alert (SAF-D24)."""

    at: datetime

    def __post_init__(self) -> None:
        if not _is_utc(self.at):
            raise ValueError("a command is made at a UTC time")


@dataclass(frozen=True)
class MarkTeacherAlertFailed:
    """The alert's retry budget is spent (or the console refuses it): the reviewer is told instead (SAF-P1 (c'))."""

    reason: str  # a short code
    at: datetime

    def __post_init__(self) -> None:
        if not self.reason or len(self.reason) > 40 or not set(self.reason) <= _CODE_CHARS:
            raise ValueError("a failure reason is a short code")
        if not _is_utc(self.at):
            raise ValueError("a command is made at a UTC time")


Command = (Open | OpenClass | MarkNotified | MarkNotifyFailed | MarkTeacherAlerted | MarkTeacherAlertFailed | RaiseSeverity | Review
           | RecordAcknowledgement | Close)


# --- events ------------------------------------------------------------------------------------------------------------


@dataclass(frozen=True)
class IncidentOpened:
    incident_id: str
    source_event_id: str
    child_id: str
    session_id: str
    verdict_id: str
    category: EscalationCategory
    severity: Severity
    language: str | None
    opened_at: datetime
    review_due_at: datetime
    class_id: str | None = None
    room_id: str | None = None


@dataclass(frozen=True)
class ClassIncidentOpened:
    incident_id: str
    source_event_id: str
    class_id: str
    room_id: str
    verdict_id: str | None
    category: EscalationCategory | None
    severity: Severity
    language: str | None
    opened_at: datetime
    review_due_at: datetime


@dataclass(frozen=True)
class TeacherAlerted:
    at: datetime


@dataclass(frozen=True)
class TeacherAlertFailed:
    reason: str
    at: datetime


@dataclass(frozen=True)
class GuardianNotified:
    channel: Channel
    at: datetime


@dataclass(frozen=True)
class NotificationFailed:
    reason: str
    at: datetime


@dataclass(frozen=True)
class SeverityRaised:
    severity: Severity
    at: datetime


@dataclass(frozen=True)
class IncidentReviewed:
    reviewer: str
    note: str = field(repr=False)
    at: datetime


@dataclass(frozen=True)
class AcknowledgementRecorded:
    at: datetime


@dataclass(frozen=True)
class IncidentClosed:
    at: datetime


Event = (IncidentOpened | ClassIncidentOpened | GuardianNotified | NotificationFailed | TeacherAlerted | TeacherAlertFailed
         | SeverityRaised | IncidentReviewed | AcknowledgementRecorded | IncidentClosed)


# --- state -------------------------------------------------------------------------------------------------------------


@dataclass(frozen=True)
class IncidentState:
    incident_id: str
    source_event_id: str
    child_id: str | None  # none for a class-level incident (SAF-D26)
    session_id: str | None
    verdict_id: str | None
    category: EscalationCategory | None  # none for a breakout that lost its console (SAF-D28)
    severity: Severity
    language: str | None
    opened_at: datetime
    review_due_at: datetime
    status: IncidentStatus
    version: int  # the number of events folded
    class_id: str | None = None  # set for every incident that came from a live class: the teacher is alerted
    room_id: str | None = None
    teacher_alerted_at: datetime | None = None
    teacher_failed_at: datetime | None = None
    teacher_failure: str | None = None
    notified_at: datetime | None = None
    notified_channel: Channel | None = None
    notify_failed_at: datetime | None = None
    notify_failed_reason: str | None = None
    reviewer: str | None = None
    reviewed_at: datetime | None = None
    review_note: str | None = field(default=None, repr=False)
    closed_at: datetime | None = None
    acknowledged_at: datetime | None = None


def _settled(state: IncidentState) -> bool:
    return state.status in (IncidentStatus.REVIEWED, IncidentStatus.CLOSED)


def _teacher_outcome(state: IncidentState) -> bool:
    return state.teacher_alerted_at is not None or state.teacher_failed_at is not None


def severity_of(category: EscalationCategory | None) -> Severity:
    """A category sets the severity; a breakout that lost its console (no category) is high: children with no adult (SAF-D28)."""
    return Severity.HIGH if category is None else severity_for(category)


def opening(command: Open) -> IncidentOpened:
    """The event that opens an incident: its severity follows the category and a person reviews it within 24 hours."""
    return IncidentOpened(
        command.incident_id, command.source_event_id, command.child_id, command.session_id, command.verdict_id,
        command.category, severity_for(command.category), command.language, command.at, command.at + REVIEW_WITHIN,
        command.class_id, command.room_id)


def class_opening(command: OpenClass) -> ClassIncidentOpened:
    """The event that opens a class-level incident: a person reviews it within 24 hours."""
    return ClassIncidentOpened(
        command.incident_id, command.source_event_id, command.class_id, command.room_id, command.verdict_id, command.category,
        severity_of(command.category), command.language, command.at, command.at + REVIEW_WITHIN)


def decide(state: IncidentState | None, command: Command) -> tuple[Event, ...] | Rejection:
    """The events a command causes, none when it changes nothing (a repeat), or why it is refused."""
    if isinstance(command, Open):
        return () if state is not None else (opening(command),)
    if isinstance(command, OpenClass):
        return () if state is not None else (class_opening(command),)
    if state is None:
        return Rejection("no_such_incident", "the incident does not exist")
    if isinstance(command, MarkNotified):
        if state.child_id is None:
            return Rejection("no_guardian", "a class-level incident has no guardian")
        if state.status is IncidentStatus.NOTIFIED:
            return ()
        if state.status is not IncidentStatus.OPEN:
            return Rejection("not_open", "the notification outcome is already recorded")
        return (GuardianNotified(command.channel, command.at),)
    if isinstance(command, MarkNotifyFailed):
        if state.child_id is None:
            return Rejection("no_guardian", "a class-level incident has no guardian")
        if state.status is IncidentStatus.NOTIFY_FAILED:
            return ()
        if state.status is not IncidentStatus.OPEN:
            return Rejection("not_open", "the notification outcome is already recorded")
        return (NotificationFailed(command.reason, command.at),)
    if isinstance(command, (MarkTeacherAlerted, MarkTeacherAlertFailed)):
        return _teacher_outcome_events(state, command)
    if isinstance(command, RaiseSeverity):
        if _settled(state):
            return Rejection("already_reviewed", "the incident was reviewed")
        if command.severity < state.severity:
            return Rejection("severity_cannot_decrease", "severity only goes up")
        if command.severity == state.severity:
            return ()
        return (SeverityRaised(command.severity, command.at),)
    if isinstance(command, Review):
        if not is_valid_id(command.reviewer):
            return Rejection("reviewer_required", "a review names its reviewer")
        if _settled(state):
            return Rejection("already_reviewed", "the incident was reviewed")
        if state.child_id is not None and state.status is IncidentStatus.OPEN:  # a child's guardian owes an outcome (S2)
            return Rejection("not_notified", "no notification outcome is recorded yet")
        if state.class_id is not None and not _teacher_outcome(state):  # a class owes the teacher alert's outcome (S2')
            return Rejection("teacher_not_alerted", "no teacher alert outcome is recorded yet")
        return (IncidentReviewed(command.reviewer, command.note, command.at),)
    if isinstance(command, RecordAcknowledgement):
        if state.child_id is None:
            return Rejection("no_guardian", "a class-level incident has no guardian")
        if state.acknowledged_at is not None:
            return ()
        return (AcknowledgementRecorded(command.at),)
    if isinstance(command, Close):
        if state.status is IncidentStatus.CLOSED:
            return ()
        if state.status is not IncidentStatus.REVIEWED:
            return Rejection("not_reviewed", "an incident closes only after review")
        return (IncidentClosed(command.at),)
    raise TypeError("not an incident command")


def _teacher_outcome_events(state: IncidentState, command: MarkTeacherAlerted | MarkTeacherAlertFailed) -> tuple[Event, ...] | Rejection:
    """The teacher alert's outcome (SAF-D24): recorded once, on an incident that came from a class; a repeat of the same outcome changes
    nothing, the other outcome is refused."""
    if state.class_id is None:
        return Rejection("not_a_class_incident", "only an incident of a class has a teacher alert")
    alerted = isinstance(command, MarkTeacherAlerted)
    if state.teacher_alerted_at is not None or state.teacher_failed_at is not None:
        if (alerted and state.teacher_alerted_at is not None) or (not alerted and state.teacher_failed_at is not None):
            return ()
        return Rejection("teacher_outcome_recorded", "the teacher alert's outcome is already recorded")
    if alerted:
        return (TeacherAlerted(command.at),)
    return (TeacherAlertFailed(command.reason, command.at),)  # type: ignore[union-attr]


def evolve(state: IncidentState | None, event: Event) -> IncidentState:
    """Apply one event. An event that `decide` could not have produced from this state is a corrupt log (O4)."""
    if isinstance(event, IncidentOpened):
        if state is not None:
            raise IncidentLogError()
        return IncidentState(
            event.incident_id, event.source_event_id, event.child_id, event.session_id, event.verdict_id, event.category,
            event.severity, event.language, event.opened_at, event.review_due_at, IncidentStatus.OPEN, 1,
            class_id=event.class_id, room_id=event.room_id)
    if isinstance(event, ClassIncidentOpened):
        if state is not None:
            raise IncidentLogError()
        return IncidentState(
            event.incident_id, event.source_event_id, None, None, event.verdict_id, event.category,
            event.severity, event.language, event.opened_at, event.review_due_at, IncidentStatus.OPEN, 1,
            class_id=event.class_id, room_id=event.room_id)
    if state is None:
        raise IncidentLogError()
    step = state.version + 1
    guardian = state.child_id is not None
    if isinstance(event, GuardianNotified) and guardian and state.status is IncidentStatus.OPEN:
        return replace(state, status=IncidentStatus.NOTIFIED, notified_at=event.at, notified_channel=event.channel, version=step)
    if isinstance(event, NotificationFailed) and guardian and state.status is IncidentStatus.OPEN:
        return replace(state, status=IncidentStatus.NOTIFY_FAILED, notify_failed_at=event.at,
                       notify_failed_reason=event.reason, version=step)
    if isinstance(event, (TeacherAlerted, TeacherAlertFailed)) and state.class_id is not None and not _teacher_outcome(state):
        # a class-level incident has no guardian: the teacher's outcome is the one that moves it out of `Open`
        waiting = not guardian and state.status is IncidentStatus.OPEN
        if isinstance(event, TeacherAlerted):
            return replace(state, teacher_alerted_at=event.at, version=step,
                           status=IncidentStatus.NOTIFIED if waiting else state.status)
        return replace(state, teacher_failed_at=event.at, teacher_failure=event.reason, version=step,
                       status=IncidentStatus.NOTIFY_FAILED if waiting else state.status)
    if isinstance(event, SeverityRaised) and not _settled(state) and event.severity > state.severity:
        return replace(state, severity=event.severity, version=step)
    if (isinstance(event, IncidentReviewed) and is_valid_id(event.reviewer)
            and state.status in (IncidentStatus.NOTIFIED, IncidentStatus.NOTIFY_FAILED)
            and (state.class_id is None or _teacher_outcome(state))):
        return replace(state, status=IncidentStatus.REVIEWED, reviewer=event.reviewer, reviewed_at=event.at,
                       review_note=event.note, version=step)
    if isinstance(event, AcknowledgementRecorded) and guardian and state.acknowledged_at is None:
        return replace(state, acknowledged_at=event.at, version=step)
    if isinstance(event, IncidentClosed) and state.status is IncidentStatus.REVIEWED:
        return replace(state, status=IncidentStatus.CLOSED, closed_at=event.at, version=step)
    raise IncidentLogError()


def fold(log: Iterable[Event]) -> IncidentState | None:
    state: IncidentState | None = None
    for event in log:
        state = evolve(state, event)
    return state


def may_purge(state: IncidentState, now: datetime, retention: timedelta) -> bool:
    """SAF-I3 (c): an incident is deleted only by a purge under the retention schedule, and only once it is closed."""
    return state.status is IncidentStatus.CLOSED and state.closed_at is not None and now - state.closed_at >= retention
