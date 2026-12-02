"""The stored form of an incident's events: `Type@v1` and a JSON-safe object (specs/005-safety; constitution, Domain Modelling
Rules: events are immutable and versioned).

`encode_event` and `decode_event` are what a change-log table (`safety.incidents`, T002) writes and reads. Decoding is
total: any input is an event or a typed `bad_event` rejection that does not quote the input (a stored event is data, and it
may hold a reviewer's words).
"""

from __future__ import annotations

from collections.abc import Callable
from datetime import datetime, timedelta
from typing import Any

from arkacademy.shared.ids import require_id
from arkacademy.shared.result import Err, Ok, Rejection

from .categories import Channel, EscalationCategory, Severity
from .incident import (
    AcknowledgementRecorded,
    ClassIncidentOpened,
    Event,
    GuardianNotified,
    IncidentClosed,
    IncidentOpened,
    IncidentReviewed,
    NotificationFailed,
    SeverityRaised,
    TeacherAlerted,
    TeacherAlertFailed,
)

_BAD = Rejection("bad_event", "the stored event does not decode")


def _time(value: object) -> datetime:
    if not isinstance(value, str):
        raise ValueError  # a time is text
    parsed = datetime.fromisoformat(value)
    if parsed.utcoffset() != timedelta(0):
        raise ValueError  # and UTC
    return parsed


def _text(value: object, longest: int) -> str:
    if not isinstance(value, str) or len(value) > longest:
        raise ValueError  # a text is short enough
    return value


def _severity(value: object) -> Severity:
    if isinstance(value, bool) or not isinstance(value, int):
        raise ValueError  # a severity is a whole number: not a bool, not 2.0
    return Severity(value)


def encode_event(event: Event) -> tuple[str, dict[str, Any]]:
    """The stored type (`Name@v1`) and a JSON-safe payload."""
    if isinstance(event, IncidentOpened):
        data: dict[str, Any] = {
            "incident_id": event.incident_id, "source_event_id": event.source_event_id, "child_id": event.child_id,
            "session_id": event.session_id, "verdict_id": event.verdict_id, "category": event.category.value,
            "severity": int(event.severity), "language": event.language, "opened_at": event.opened_at.isoformat(),
            "review_due_at": event.review_due_at.isoformat()}
        if event.class_id is not None:  # an additive field of `@v1` (O5): an incident of a lesson is stored as it always was
            data.update(class_id=event.class_id, room_id=event.room_id)
        return "IncidentOpened@v1", data
    if isinstance(event, ClassIncidentOpened):
        return "ClassIncidentOpened@v1", {
            "incident_id": event.incident_id, "source_event_id": event.source_event_id, "class_id": event.class_id,
            "room_id": event.room_id, "verdict_id": event.verdict_id,
            "category": None if event.category is None else event.category.value, "severity": int(event.severity),
            "language": event.language, "opened_at": event.opened_at.isoformat(), "review_due_at": event.review_due_at.isoformat()}
    if isinstance(event, TeacherAlerted):
        return "TeacherAlerted@v1", {"at": event.at.isoformat()}
    if isinstance(event, TeacherAlertFailed):
        return "TeacherAlertFailed@v1", {"reason": event.reason, "at": event.at.isoformat()}
    if isinstance(event, GuardianNotified):
        return "GuardianNotified@v1", {"channel": event.channel.value, "at": event.at.isoformat()}
    if isinstance(event, NotificationFailed):
        return "NotificationFailed@v1", {"reason": event.reason, "at": event.at.isoformat()}
    if isinstance(event, SeverityRaised):
        return "SeverityRaised@v1", {"severity": int(event.severity), "at": event.at.isoformat()}
    if isinstance(event, IncidentReviewed):
        return "IncidentReviewed@v1", {"reviewer": event.reviewer, "note": event.note, "at": event.at.isoformat()}
    if isinstance(event, AcknowledgementRecorded):
        return "AcknowledgementRecorded@v1", {"at": event.at.isoformat()}
    if isinstance(event, IncidentClosed):
        return "IncidentClosed@v1", {"at": event.at.isoformat()}
    raise TypeError("not an incident event")


def _opened(data: dict[str, Any]) -> Event:
    language = data["language"]
    if language is not None and language not in ("en", "ko"):
        raise ValueError  # a language is en, ko or unknown
    class_id, room_id = data.get("class_id"), data.get("room_id")
    if (class_id is None) != (room_id is None):
        raise ValueError  # a class and its room come together
    return IncidentOpened(
        require_id(data["incident_id"]), require_id(data["source_event_id"]), require_id(data["child_id"]),
        require_id(data["session_id"]), require_id(data["verdict_id"]), EscalationCategory(data["category"]),
        _severity(data["severity"]), language, _time(data["opened_at"]), _time(data["review_due_at"]),
        None if class_id is None else require_id(class_id), None if room_id is None else require_id(room_id))


def _class_opened(data: dict[str, Any]) -> Event:
    language, category, verdict = data["language"], data["category"], data["verdict_id"]
    if language is not None and language not in ("en", "ko"):
        raise ValueError
    return ClassIncidentOpened(
        require_id(data["incident_id"]), require_id(data["source_event_id"]), require_id(data["class_id"]),
        require_id(data["room_id"]), None if verdict is None else require_id(verdict),
        None if category is None else EscalationCategory(category), _severity(data["severity"]), language,
        _time(data["opened_at"]), _time(data["review_due_at"]))


_DECODERS: dict[Any, Callable[[Any], Event]] = {  # by the stored type, which names its version; what is stored is untrusted
    "IncidentOpened@v1": _opened,
    "ClassIncidentOpened@v1": _class_opened,
    "TeacherAlerted@v1": lambda d: TeacherAlerted(_time(d["at"])),
    "TeacherAlertFailed@v1": lambda d: TeacherAlertFailed(_text(d["reason"], 40), _time(d["at"])),
    "GuardianNotified@v1": lambda d: GuardianNotified(Channel(d["channel"]), _time(d["at"])),
    "NotificationFailed@v1": lambda d: NotificationFailed(_text(d["reason"], 40), _time(d["at"])),
    "SeverityRaised@v1": lambda d: SeverityRaised(_severity(d["severity"]), _time(d["at"])),
    "IncidentReviewed@v1": lambda d: IncidentReviewed(require_id(d["reviewer"]), _text(d["note"], 2000), _time(d["at"])),
    "AcknowledgementRecorded@v1": lambda d: AcknowledgementRecorded(_time(d["at"])),
    "IncidentClosed@v1": lambda d: IncidentClosed(_time(d["at"])),
}


def decode_event(type_ref: object, data: object) -> Ok[Event] | Err[Rejection]:
    """Total. A type this code does not know, a payload that is not an object, a missing or mistyped field: `bad_event`."""
    try:
        return Ok(_DECODERS[type_ref](data))  # a wrong shape is a typed error below
    except (KeyError, TypeError, ValueError, AttributeError):
        return Err(_BAD)
