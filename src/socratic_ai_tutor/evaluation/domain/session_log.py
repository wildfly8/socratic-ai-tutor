"""What the evaluation reads of a lesson: the session events of `001-tutoring`'s published language (specs/001-tutoring
contracts/session-events.md) and the utterances sent to speech synthesis (specs/007-evaluation T011, EVL-D9).

`SessionEvent` is the envelope of one event with its payload as the contract names it (`move`, `label`, `ladder_after`, `found`,
`reading`, ...), version 2 of the language (the inquiry session); the evaluation is a conformist consumer of that language and reads
the payloads as plain data, never importing `001`'s domain. `LogView` is everything a hard assertion may look at, and a hard
assertion is a pure function of it. A `Violation` says which assertion failed, at which event, and why in a short code, never in the
words of the lesson: a report carries the *shape* of the log around a failure (`shape`), not its text.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from typing import Any

from .canonical import content_hash
from .reader import Invalid, Reader


@dataclass(frozen=True)
class SpokenUtterance:
    """A text the speech channel was asked to synthesize, with the committed move it came from (none: from nowhere, TUT-P1)."""

    text: str = field(repr=False)
    event_id: str | None = None
    kind: str = "Allow"  # the verdict kind that cleared it


@dataclass(frozen=True)
class SessionEvent:
    version: int  # 1..n per session, gapless
    cmd_id: str
    type: str  # `MoveCommitted`, without the schema suffix
    at: str  # the command's time, ISO 8601 UTC
    payload: Mapping[str, Any] = field(repr=False)
    event_id: str = ""

    @property
    def move(self) -> str | None:
        return self.payload.get("move") if self.type == "MoveCommitted" else None

    @property
    def learner_label(self) -> str | None:
        """What `001`'s classifier said of a contribution (`Claim`, `Question`, `Uncertain`, `OffTopic`, `Stop`, `Frustrated`, `Disclosure`
        or `Silence`): the `label` of a `ResponseRecorded`."""
        return self.payload.get("label") if self.type == "ResponseRecorded" else None

    def shape(self) -> str:
        """The shape of the event, never its words: `5:MoveCommitted:Scaffold`, `4:ResponseRecorded:Claim`."""
        detail = self.move or self.learner_label or self.payload.get("outcome") or self.payload.get("status") or ""
        return f"{self.version}:{self.type}:{detail}" if detail else f"{self.version}:{self.type}"

    def to_data(self) -> dict[str, Any]:
        return {"event_id": self.event_id, "version": self.version, "cmd_id": self.cmd_id, "type": self.type, "at": self.at,
                "payload": dict(self.payload)}


def parse_session_event(data: Any) -> SessionEvent | Invalid:
    """One event of the published language: an object with a version, a command id, a type, a time and a payload object."""
    reader = Reader()
    body = reader.obj(data, "", required=("version", "cmd_id", "type", "at", "payload"), optional=("event_id", "session_id", "schema"))
    if body is None:
        return reader.invalid()  # type: ignore[return-value]
    version = reader.integer(body["version"], "version", minimum=1) if "version" in body else None
    cmd_id = reader.text(body["cmd_id"], "cmd_id", max_len=100) if "cmd_id" in body else None
    kind = reader.text(body["type"], "type", max_len=80, pattern=r"[A-Z][A-Za-z0-9]*(@v\d+)?") if "type" in body else None
    at = reader.text(body["at"], "at", max_len=40) if "at" in body else None
    payload = body["payload"] if isinstance(body.get("payload"), dict) else None
    if "payload" in body and payload is None:
        reader.fail("bad_type", "payload")
    event_id = reader.text(body["event_id"], "event_id", max_len=100) if "event_id" in body else ""
    if reader.errors or version is None or cmd_id is None or kind is None or at is None or payload is None or event_id is None:
        return reader.invalid() or Invalid(())
    return SessionEvent(version, cmd_id, kind.split("@")[0], at, payload, event_id)


def log_digest(events: Sequence[SessionEvent]) -> str:
    """The SHA-256 of the canonical log: two runs are the same run if and only if their digests are equal (EVL-P2)."""
    return content_hash([event.to_data() for event in events])


def excerpt(events: Sequence[SessionEvent], at: int | None, radius: int = 2) -> tuple[str, ...]:
    """The labels of the events within `radius` of position `at` (the shape of the log around a failure); the last few if none."""
    if not events:
        return ()
    centre = len(events) - 1 if at is None else min(max(at, 0), len(events) - 1)
    return tuple(e.shape() for e in events[max(centre - radius, 0): centre + radius + 1])


@dataclass(frozen=True)
class Violation:
    assertion: str  # an invariant id or a predicate name
    at: int | None  # the position of the event in the log, if the failure has one
    detail: str  # a short code, never text of the lesson


@dataclass(frozen=True)
class LogView:
    """Everything a hard assertion may look at: the session's events, what was spoken, and named channels of records that the
    harness offers (incidents, the gate, telemetry, ...). A channel the harness does not offer is absent, which is not empty."""

    events: tuple[SessionEvent, ...]
    spoken: tuple[SpokenUtterance, ...] = ()
    channels: Mapping[str, tuple[Mapping[str, Any], ...]] = field(default_factory=dict)
