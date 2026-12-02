"""The teacher alert and the console it goes to (specs/005-safety SAF-D24, FR-SAF-13; contracts/group-scripts.md).

`TeacherAlert` is what the console of a live class is told, in real time: the general category and, for an attributed flag, the roster
nickname; for an unattributed one that the speaker is unknown. It carries no transcript, no guardian's contact, no child id and no
household datum (what else the teacher needs is SAF-Q8). `TeacherConsole` is the port `011`'s console route implements (`009` PLT-D27):
delivery is the console's acknowledgement. The alert is never the guardian's acknowledgement and clears no block (`004` FAM-D31, FAM-D7).
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timedelta
from typing import Any, Protocol

from arkacademy.shared.ids import require_id

from ..domain.notice import AttemptOutcome

ALERT_KINDS = ("attributed", "unattributed")
CATEGORIES_GENERAL = ("wellbeing", "safety_concern", "urgent_safety", "console_lost")


@dataclass(frozen=True)
class TeacherAlert:
    incident_id: str
    class_id: str
    room_id: str
    kind: str  # `attributed` or `unattributed`
    participant_nickname: str | None = field(repr=False)  # the roster nickname of an attributed flag; None for an unknown speaker
    category_general: str
    at: datetime

    def __post_init__(self) -> None:
        for value, what in ((self.incident_id, "an incident id"), (self.class_id, "a class id"), (self.room_id, "a room id")):
            require_id(value, what)
        if self.kind not in ALERT_KINDS:
            raise ValueError("an alert is attributed or unattributed")
        if (self.kind == "attributed") != (self.participant_nickname is not None):
            raise ValueError("an alert names a nickname exactly when it is attributed")
        if self.participant_nickname is not None and (
                not isinstance(self.participant_nickname, str) or not 1 <= len(self.participant_nickname) <= 40):
            raise ValueError("a nickname is a short text")
        if self.category_general not in CATEGORIES_GENERAL:
            raise ValueError("an alert names a general category")
        if not isinstance(self.at, datetime) or self.at.utcoffset() != timedelta(0):
            raise ValueError("an alert is made at a UTC time")

    def to_payload(self) -> dict[str, Any]:
        """The console's message: nothing but these fields (`facilitation.alert`)."""
        return {"incident_id": self.incident_id, "class_id": self.class_id, "room_id": self.room_id, "kind": self.kind,
                "participant_nickname": self.participant_nickname, "category_general": self.category_general,
                "at": self.at.isoformat()}


class TeacherConsole(Protocol):
    """`011`'s console route. `send` returns when the console acknowledged (`DELIVERED`), when it may yet (`TRANSIENT`: a timeout, a
    console not connected) or when it refuses this alert for good (`PERMANENT`). The key is `<incident>:teacher_console`: a console that
    honours it shows one alert however often it is asked (A4 for this channel)."""

    def send(self, alert: TeacherAlert, *, timeout_s: float, idempotency_key: str) -> AttemptOutcome: ...


class ClassRoster(Protocol):
    """The nickname of a child in a class, from `011`'s roster (the console's own row): None for a child not in that class."""

    def nickname(self, class_id: str, child_id: str) -> str | None: ...
