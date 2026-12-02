"""A whole class in memory: the room runner over the fake conference, with scripted participants (006-voice T055). Synthetic only."""

from __future__ import annotations

import hashlib
from collections.abc import Callable

from arkacademy.voice.adapters.energy_vad import EnergyVad
from arkacademy.voice.adapters.room_fake import (
    BYTES_PER_MS,
    EnvelopeEchoReference,
    FakeConference,
    FakeRoomVoice,
    FakeSecondVoice,
    RecordingLink,
    ScriptedDiarizer,
    ScriptedRecognizer,
    mix,
    silence,
    tone,
)
from arkacademy.voice.application.room_runner import RoomRunner, RoomRunnerConfig
from arkacademy.voice.domain.room import RoomConfig, RoomConnection, RosterEntry
from arkacademy.voice.domain.speech import SpeakMessage

__all__ = ["BYTES_PER_MS", "RoomRig", "mix", "silence", "speak_message", "tone"]


def speak_message(number: int, text: str, kind: str = "Allow") -> SpeakMessage:
    return SpeakMessage("session-synthetic", f"event-{number}", text, hashlib.sha256(text.encode()).hexdigest(), "policy-synthetic", kind)


class RoomRig:
    def __init__(
        self,
        roster: tuple[RosterEntry, ...],
        *,
        words: dict[str, list[str]] | None = None,
        tau: float = 0.8,
        yield_to_children: bool = False,
        diarizer: ScriptedDiarizer | None = None,
        second_voice: FakeSecondVoice | None = None,
        reference: bool = True,
        sink_delay_ms: int = 0,
        config: RoomConfig | None = None,
        refuse_holders: frozenset[str] = frozenset(),
        runner_config: RoomRunnerConfig | None = None,
        auto_ack: bool = True,
    ) -> None:
        self.now = 0
        self.conference = FakeConference(lambda: self.now, sink_delay_ms=sink_delay_ms)
        self.link = RecordingLink()
        self.recognizer = ScriptedRecognizer(words or {}, refuse_holders=refuse_holders)
        self.counter = 0
        self.runner = RoomRunner(
            RoomConnection("room-conn-synthetic", "class-synthetic", "room-synthetic", config or RoomConfig()),
            transport=self.conference, link=self.link, vad_factory=EnergyVad, recognizer=self.recognizer, voice=FakeRoomVoice(),
            new_id=self._new_id, diarizer=diarizer, echo_reference=EnvelopeEchoReference() if reference else None,
            second_voice=second_voice, config=runner_config or RoomRunnerConfig(),
        )
        if auto_ack:  # the facilitation runner acknowledges with its next command: here, at once
            self.link.on_observed = lambda message: self.runner.ack(str(message["utterance_id"]), self.now)
        self.runner.open(1, tau, roster, yield_to_children=yield_to_children, at=0)

    def _new_id(self) -> str:
        self.counter += 1
        return f"utt-{self.counter}"

    def publish(self, track_id: str, kind: str, identity: str) -> None:
        self.conference.publish(track_id, kind, identity)
        self.drain()

    def drain(self) -> None:
        for event in self.conference.events():
            self.runner.on_event(event)

    def say(self, track_id: str, pcm: bytes, start: int, *, tail_ms: int = 1300) -> int:
        """A participant speaks `pcm` from `start` and then is silent for `tail_ms` (enough to end the utterance)."""
        end = self.conference.speak_on(track_id, pcm + silence(tail_ms), start)
        self.now = max(self.now, end)
        self.drain()
        return end

    def lumi_says(self, text: str, at: int, number: int = 1) -> None:
        self.now = at
        self.runner.speak(speak_message(number, text), at)

    def play(self, until: int, *, step: int = 10, mic: Callable[[int], dict[str, bytes]] | None = None) -> None:
        """Let time pass in `step` ms: the pacer sends what the lead allows, and `mic(t)` gives what each track hears in `[t, t + step)`."""
        t = self.now
        while t < until:
            self.now = t
            self.runner.pump(t)
            for track_id, pcm in (mic(t) if mic else {}).items():
                self.conference.frame(track_id, pcm, t)
            self.drain()
            t += step
        self.now = until
        self.runner.pump(until)
