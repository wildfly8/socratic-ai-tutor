"""The ports of the application layer (specs/011-facilitation contracts/ports.md): protocols only, no vendor, no framework.

Every call that leaves the process has a timeout and a typed failure, never an exception that escapes a room's turn (FAC-P2). The fakes
of the neighbours are in `facilitation.testing`; the real ones are the integration step's (T092).
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from typing import Protocol

from arkacademy.facilitation.domain import ClassSession, Command, ContextView, Event, MoveKind
from arkacademy.shared.result import Rejection

from .stored import StoredEvent


class VersionConflict(Exception):
    """The class moved on since the caller read it (A1): read again and decide again."""


class GateRefused(Exception):
    """The class gate refused a child the command names (A3: a revocation that committed first): nothing was written."""

    def __init__(self, child_id: str) -> None:
        super().__init__("gate_refused")
        self.child_id = child_id


@dataclass(frozen=True)
class CommitResult:
    events: tuple[Event, ...]
    adopted: bool  # the command id was already applied: these are the events stored under it (C1)


class ClassStore(Protocol):
    """decide in the transaction (FAC-D19): `execute` rehydrates the class, decides, appends with an expected-version check and the
    unique `(class_id, cmd_id)`, writes the outbox rows and the room timers, all in one transaction that holds each named child's class
    token (A3)."""

    def load(self, class_id: str) -> ClassSession | None: ...
    def execute(self, class_id: str, command: Command, *, expected_version: int | None = None) -> CommitResult | Rejection: ...
    def stored(self, class_id: str) -> tuple[StoredEvent, ...]: ...


class CheckpointStore(Protocol):
    """The room runner's execution cursor: a cache, never the truth (FAC-P4 S-P4.1)."""

    def read(self, class_id: str, room: str) -> dict[str, object] | None: ...
    def write(self, class_id: str, room: str, state: dict[str, object]) -> None: ...
    def delete(self, class_id: str, room: str) -> None: ...


class Clock(Protocol):
    def now(self) -> datetime: ...


@dataclass(frozen=True)
class Spoken:
    """What the gateway reports of one `speak`: it refused (`code`) or accepted."""

    accepted: bool
    code: str | None = None


class RoomSpeech(Protocol):
    """`006`'s outbound edge (accepts only committed utterances, FAC-P1): the gateway checks the hash again before it synthesizes."""

    def speak(self, speakable: object) -> Spoken: ...
    def yield_floor(self, room: str, cause: str) -> None: ...
    def set_subscriptions(self, room: str, eligible: frozenset[str]) -> None: ...
    def heartbeat(self, connection_id: str, epoch: int) -> None: ...


@dataclass(frozen=True)
class Draft:
    text: str
    model: str  # the realizer's model id, or `approved-line`
    latency_ms: int = 0


@dataclass(frozen=True)
class RealizationFailure:
    code: str  # `timeout`, `refused`, `invalid`, `empty`


@dataclass(frozen=True)
class MoveIntent:
    room: str
    kind: MoveKind
    move_ref: str
    addressee: str | None = None


class Realizer(Protocol):
    def realize(self, intent: MoveIntent, view: ContextView, *, timeout_s: float) -> Draft | RealizationFailure: ...


@dataclass(frozen=True)
class OutputVerdict:
    allowed: bool
    verdict_id: str = ""
    policy_version: str = ""


class OutputGuard(Protocol):
    """`005`'s output guard for a room text (no private record, no named child but the addressee); a timeout is a block (SAF-I2)."""

    def check_output(self, text: str, room: str, addressee: str | None) -> OutputVerdict: ...


@dataclass(frozen=True)
class InputVerdict:
    flagged: bool
    category: str = ""
    declined: bool = False  # the stop floor read the words as a refusal
    off_topic: bool = False


class RoomInput(Protocol):
    """`005`'s deterministic floor on every utterance and `001`'s stop floor and classifier on a `Known` child's: labels only."""

    def check_input(self, text: str | None, speaker: str | None) -> InputVerdict: ...


@dataclass(frozen=True)
class TeacherAlert:
    class_id: str
    room: str
    kind: str  # HandedBack, SafetyHoldRaised, BreakoutAckLost, FacilitatorLost
    nickname: str | None
    category_general: str
    at: datetime


class TeacherAlerts(Protocol):
    def send(self, alert: TeacherAlert) -> None: ...


class TimerSink(Protocol):
    """`009`'s durable class timers (FAC-D21): the store arms a room's deadline in the transaction of the event that sets it."""

    def arm(self, class_id: str, room: str, at: datetime | None) -> None: ...
