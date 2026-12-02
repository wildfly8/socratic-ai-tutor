"""Fakes for the room runner's ports: deterministic, synthetic, and as strict as the real neighbours' contracts."""

from __future__ import annotations

import hashlib
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta

from arkacademy.facilitation.application.ports import InputVerdict, OutputVerdict, Spoken, TeacherAlert
from arkacademy.facilitation.application.speakable import RoomSpeakable
from arkacademy.shared.lexicon import normalize


class FakeClock:
    def __init__(self, start: datetime | None = None) -> None:
        self._now = start or datetime(2027, 1, 18, 0, 0, tzinfo=UTC)

    def now(self) -> datetime:
        return self._now

    def advance(self, seconds: float) -> None:
        self._now += timedelta(seconds=seconds)


@dataclass
class FakeRoomGateway:
    """`006`'s outbound edge: accepts only a `RoomSpeakable`, checks the hash of an `Allow` verdict before it 'synthesizes' (S-P1.2), and
    records what it was asked to say, in order. `skip_hash_check` is the mutant of FAC-P1 `mu-3`."""

    spoken: list[tuple[str, str]] = field(default_factory=list)  # (room, text)
    yields: list[tuple[str, str]] = field(default_factory=list)
    heartbeats: list[tuple[str, int]] = field(default_factory=list)
    subscriptions: dict[str, frozenset[str]] = field(default_factory=dict)
    skip_hash_check: bool = False
    last_heartbeat_s: float | None = None
    closed: bool = False

    def deadman(self, now_s: float, r_s: float) -> bool:
        """The gateway closes the room after `R` seconds without the runner's heartbeat (FAC-P4 S-P4.5): Lumi says nothing into it."""
        if self.last_heartbeat_s is not None and now_s - self.last_heartbeat_s > r_s:
            self.closed = True
        return self.closed

    def speak(self, speakable: object) -> Spoken:
        if self.closed:
            return Spoken(False, "room_closed")
        if not isinstance(speakable, RoomSpeakable):
            return Spoken(False, "not_speakable")
        wrong = hashlib.sha256(speakable.text.encode()).hexdigest() != speakable.text_hash
        if speakable.verdict_kind == "Allow" and not self.skip_hash_check and wrong:
            return Spoken(False, "hash_mismatch")
        self.spoken.append((speakable.room, speakable.text))
        return Spoken(True)

    def yield_floor(self, room: str, cause: str) -> None:
        self.yields.append((room, cause))

    def set_subscriptions(self, room: str, eligible: frozenset[str]) -> None:
        self.subscriptions[room] = eligible

    def heartbeat(self, connection_id: str, epoch: int, now_s: float | None = None) -> None:
        self.heartbeats.append((connection_id, epoch))
        self.last_heartbeat_s = now_s


@dataclass
class ScriptedModel:
    """A model that answers from a script, one per call (`None` a timeout, an exception class is raised), then repeats the last."""

    answers: list[object] = field(default_factory=list)
    calls: int = 0

    def complete(self, prompt: str, *, timeout_s: float) -> str | None:
        self.calls += 1
        if not self.answers:
            return None
        answer = self.answers[min(self.calls - 1, len(self.answers) - 1)]
        if isinstance(answer, type) and issubclass(answer, Exception):
            raise answer
        return answer if isinstance(answer, str) or answer is None else str(answer)


@dataclass
class ScriptedGuard:
    """The output guard: blocks any text that contains one of `blocked`; allows the rest under `policy`."""

    blocked: tuple[str, ...] = ()
    policy: str = "policy-synthetic-1"
    checked: list[str] = field(default_factory=list)

    def check_output(self, text: str, room: str, addressee: str | None) -> OutputVerdict:
        self.checked.append(text)
        if any(b.casefold() in normalize(text) or b.casefold() in text.casefold() for b in self.blocked):
            return OutputVerdict(False)
        return OutputVerdict(True, f"allow-{len(self.checked)}", self.policy)


@dataclass
class ScriptedInput:
    """The deterministic floor and the stop floor: flags a text with one of `flag`, reads one of `decline` as a refusal."""

    flag: tuple[str, ...] = ("hurt myself",)
    decline: tuple[str, ...] = ("no", "싫어")
    off_topic: tuple[str, ...] = ("pizza",)

    def check_input(self, text: str | None, speaker: str | None) -> InputVerdict:
        if not text:
            return InputVerdict(False)
        folded = text.casefold()
        if any(f in folded for f in self.flag):
            return InputVerdict(True, "category-synthetic")
        return InputVerdict(False, declined=folded.strip() in self.decline, off_topic=any(o in folded for o in self.off_topic))


@dataclass
class RecordingAlerts:
    sent: list[TeacherAlert] = field(default_factory=list)

    def send(self, alert: TeacherAlert) -> None:
        self.sent.append(alert)
