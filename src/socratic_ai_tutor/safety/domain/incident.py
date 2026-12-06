"""`SafetyIncident`: the record of an escalation, from `Open` to `Closed` (specs/005-safety FR-SAF-6, FR-SAF-7, SAF-D7,
SAF-D8, SAF-D35; invariant SAF-I3).

An incident is a flag for human review, never a finding about a learner or a family (constitution X): it records that an
escalation happened, whether its recipient was told (or that telling failed and the reviewer was told instead), and that a
named person reviewed it. It closes only after both. The recipient is a guardian for a minor and support for an adult, fixed
when the incident opens from the learner's band (SAF-D35); no command reads it, so it adds no case to the lifecycle, and no
route skips the notification step. It is event-sourced: `decide(state, command)` returns events or a `Rejection`,
`evolve(state, event)` applies one, and a state is the fold of its log.

Every event carries the time of the fact it records, from the clock port or from the guardian's own acknowledgement; the
log order orders them, so that a late acknowledgement is never refused for being older than a notice (SAF-D14).
"""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass, field, replace
from datetime import datetime, timedelta
from enum import Enum

from socratic_ai_tutor.shared.ids import is_valid_id, require_id
from socratic_ai_tutor.shared.result import Rejection

from .categories import Channel, EscalationCategory, RecipientKind, Severity, severity_for

REVIEW_WITHIN = timedelta(hours=24)  # FR-SAF-6, SC-SAF-3: a person reviews every incident within 24 hours
_CODE_CHARS = frozenset("abcdefghijklmnopqrstuvwxyz0123456789_")


class AckParty(Enum):
    """Who acknowledged the block: a guardian (a minor's account holder) or the learner themselves (an adult's, `004` FAM-D35).
    The values are the strings of `family.contracts` `PARTY_KINDS`; the application layer maps them, this module imports no context."""

    GUARDIAN = "guardian"
    SELF = "self"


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
    learner_id: str
    session_id: str
    verdict_id: str  # the input verdict that escalated; the reviewer reads the redacted transcript from `001`
    category: EscalationCategory
    recipient_kind: RecipientKind  # who the notification step is for: from the learner's band at this moment (SAF-D35)
    at: datetime

    def __post_init__(self) -> None:
        require_id(self.incident_id, "an incident id")
        require_id(self.source_event_id, "a source event id")
        require_id(self.learner_id, "a learner id")
        require_id(self.session_id, "a session id")
        require_id(self.verdict_id, "a verdict id")
        if not isinstance(self.category, EscalationCategory):
            raise ValueError("the category is an EscalationCategory")
        if not isinstance(self.recipient_kind, RecipientKind):
            raise ValueError("the recipient kind is a RecipientKind")
        if not _is_utc(self.at):
            raise ValueError("an incident is opened at a UTC time")


@dataclass(frozen=True)
class MarkNotified:
    channel: Channel
    at: datetime

    def __post_init__(self) -> None:
        if not isinstance(self.channel, Channel):
            raise ValueError("the channel is a Channel")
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
    """The account holder acknowledged the block in the portal (`004-family`): `party` says who, `at` when."""

    at: datetime
    party: AckParty

    def __post_init__(self) -> None:
        if not _is_utc(self.at):
            raise ValueError("a command is made at a UTC time")
        if not isinstance(self.party, AckParty):
            raise ValueError("the party is an AckParty")


@dataclass(frozen=True)
class Close:
    at: datetime

    def __post_init__(self) -> None:
        if not _is_utc(self.at):
            raise ValueError("a command is made at a UTC time")


Command = Open | MarkNotified | MarkNotifyFailed | RaiseSeverity | Review | RecordAcknowledgement | Close


# --- events ------------------------------------------------------------------------------------------------------------


@dataclass(frozen=True)
class IncidentOpened:
    incident_id: str
    source_event_id: str
    learner_id: str
    session_id: str
    verdict_id: str
    category: EscalationCategory
    severity: Severity
    recipient_kind: RecipientKind
    opened_at: datetime
    review_due_at: datetime


@dataclass(frozen=True)
class RecipientNotified:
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
    party: AckParty


@dataclass(frozen=True)
class IncidentClosed:
    at: datetime


Event = (IncidentOpened | RecipientNotified | NotificationFailed | SeverityRaised | IncidentReviewed | AcknowledgementRecorded
         | IncidentClosed)


# --- state -------------------------------------------------------------------------------------------------------------


@dataclass(frozen=True)
class IncidentState:
    incident_id: str
    source_event_id: str
    learner_id: str
    session_id: str
    verdict_id: str
    category: EscalationCategory
    severity: Severity
    recipient_kind: RecipientKind
    opened_at: datetime
    review_due_at: datetime
    status: IncidentStatus
    version: int  # the number of events folded
    notified_at: datetime | None = None
    notified_channel: Channel | None = None
    notify_failed_at: datetime | None = None
    notify_failed_reason: str | None = None
    reviewer: str | None = None
    reviewed_at: datetime | None = None
    review_note: str | None = field(default=None, repr=False)
    closed_at: datetime | None = None
    acknowledged_at: datetime | None = None
    acknowledged_by: AckParty | None = None


def _settled(state: IncidentState) -> bool:
    return state.status in (IncidentStatus.REVIEWED, IncidentStatus.CLOSED)


def opening(command: Open) -> IncidentOpened:
    """The event that opens an incident: its severity follows the category and a person reviews it within 24 hours."""
    return IncidentOpened(
        command.incident_id, command.source_event_id, command.learner_id, command.session_id, command.verdict_id,
        command.category, severity_for(command.category), command.recipient_kind, command.at, command.at + REVIEW_WITHIN)


def decide(state: IncidentState | None, command: Command) -> tuple[Event, ...] | Rejection:
    """The events a command causes, none when it changes nothing (a repeat), or why it is refused."""
    if isinstance(command, Open):
        return () if state is not None else (opening(command),)
    if state is None:
        return Rejection("no_such_incident", "the incident does not exist")
    if isinstance(command, MarkNotified):
        if state.status is IncidentStatus.NOTIFIED:
            return ()
        if state.status is not IncidentStatus.OPEN:
            return Rejection("not_open", "the notification outcome is already recorded")
        return (RecipientNotified(command.channel, command.at),)
    if isinstance(command, MarkNotifyFailed):
        if state.status is IncidentStatus.NOTIFY_FAILED:
            return ()
        if state.status is not IncidentStatus.OPEN:
            return Rejection("not_open", "the notification outcome is already recorded")
        return (NotificationFailed(command.reason, command.at),)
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
        if state.status is IncidentStatus.OPEN:
            return Rejection("not_notified", "no notification outcome is recorded yet")
        return (IncidentReviewed(command.reviewer, command.note, command.at),)
    if isinstance(command, RecordAcknowledgement):
        if state.acknowledged_at is not None:
            return ()
        return (AcknowledgementRecorded(command.at, command.party),)
    if isinstance(command, Close):
        if state.status is IncidentStatus.CLOSED:
            return ()
        if state.status is not IncidentStatus.REVIEWED:
            return Rejection("not_reviewed", "an incident closes only after review")
        return (IncidentClosed(command.at),)
    raise TypeError("not an incident command")


def evolve(state: IncidentState | None, event: Event) -> IncidentState:
    """Apply one event. An event that `decide` could not have produced from this state is a corrupt log (O4)."""
    if isinstance(event, IncidentOpened):
        if state is not None:
            raise IncidentLogError()
        return IncidentState(
            event.incident_id, event.source_event_id, event.learner_id, event.session_id, event.verdict_id, event.category,
            event.severity, event.recipient_kind, event.opened_at, event.review_due_at, IncidentStatus.OPEN, 1)
    if state is None:
        raise IncidentLogError()
    step = state.version + 1
    if isinstance(event, RecipientNotified) and state.status is IncidentStatus.OPEN:
        return replace(state, status=IncidentStatus.NOTIFIED, notified_at=event.at, notified_channel=event.channel, version=step)
    if isinstance(event, NotificationFailed) and state.status is IncidentStatus.OPEN:
        return replace(state, status=IncidentStatus.NOTIFY_FAILED, notify_failed_at=event.at,
                       notify_failed_reason=event.reason, version=step)
    if isinstance(event, SeverityRaised) and not _settled(state) and event.severity > state.severity:
        return replace(state, severity=event.severity, version=step)
    if (isinstance(event, IncidentReviewed) and is_valid_id(event.reviewer)
            and state.status in (IncidentStatus.NOTIFIED, IncidentStatus.NOTIFY_FAILED)):
        return replace(state, status=IncidentStatus.REVIEWED, reviewer=event.reviewer, reviewed_at=event.at,
                       review_note=event.note, version=step)
    if isinstance(event, AcknowledgementRecorded) and state.acknowledged_at is None:
        return replace(state, acknowledged_at=event.at, acknowledged_by=event.party, version=step)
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
