"""A connection runner wired to in-memory neighbours (the tablet, the speech vendors, the tutoring service, the gate)."""

from __future__ import annotations

import asyncio
import itertools
import time
from collections.abc import Callable
from dataclasses import dataclass

from arkacademy.voice.adapters.audio_store import audio_store_for
from arkacademy.voice.application.runner import ConnectionRunner
from arkacademy.voice.domain.connection import VoiceConnection
from tests.fakes_voice import (
    FakeGate,
    FakeObjectStore,
    FakeRecognizer,
    FakeSynthesizer,
    FakeTablet,
    FakeTutoring,
    frame,
)
from tests.support import SyntheticDataOnly


@dataclass
class Rig:
    runner: ConnectionRunner
    tablet: FakeTablet
    synth: FakeSynthesizer
    recognizer: FakeRecognizer
    tutoring: FakeTutoring
    gate: FakeGate
    objects: FakeObjectStore
    epoch: int


async def make_rig(
    connection_id: str = "conn-1",
    *,
    tutoring: FakeTutoring | None = None,
    gate: FakeGate | None = None,
    words: tuple[str, ...] = ("brave",),
    scopes: frozenset[str] = frozenset({"core"}),
    stop_delay_s: float = 0.0,
    fail_after: int | None = None,
    fail_recognitions: int = 0,
    redact: Callable[[str], str] = lambda text: text,
    clock: Callable[[], float] = time.monotonic,
) -> Rig:
    tutoring = tutoring if tutoring is not None else FakeTutoring()
    gate = gate if gate is not None else FakeGate(set(scopes))
    objects = FakeObjectStore(gate)
    tablet = FakeTablet()
    synth = FakeSynthesizer(stop_delay_s=stop_delay_s, fail_after=fail_after)
    recognizer = FakeRecognizer(*words, fail=fail_recognitions)
    numbers = itertools.count(1)
    runner = ConnectionRunner(
        VoiceConnection(connection_id, "session-synthetic"),
        tablet=tablet,
        channel=tutoring.channel_for(connection_id, "session-synthetic"),
        recognizer=recognizer,
        synthesizer=synth,
        permit=SyntheticDataOnly(),
        audio=audio_store_for(gate, objects, granted_at_connect=gate.audio_granted_now()),
        new_utterance_id=lambda: f"{connection_id}-utt-{next(numbers)}",
        redact=redact,
        clock=clock,
    )
    epoch = tutoring.open(connection_id, runner)
    await runner.on_opened(epoch)
    return Rig(runner, tablet, synth, recognizer, tutoring, gate, objects, epoch)


async def eventually(predicate: Callable[[], bool], *, timeout_s: float = 1.0) -> None:
    """Wait, with a bound, until `predicate()` holds; a test that waits for ever would hide the defect it is looking for."""
    deadline = time.monotonic() + timeout_s
    while not predicate():
        if time.monotonic() > deadline:
            raise AssertionError("the condition did not become true in time")
        await asyncio.sleep(0.002)


class Microphone:
    """Offers numbered 10 ms frames to the runner and notes which were offered while a stream was playing."""

    def __init__(self, rig: Rig, *, start: int = 0, interval_s: float = 0.002) -> None:
        self.rig, self.next, self.interval_s = rig, start, interval_s
        self.offered_while_playing: set[int] = set()
        self.offered: list[int] = []

    async def push(self, count: int) -> None:
        for _ in range(count):
            number = self.next
            self.next += 1
            if self.rig.synth.playing:
                self.offered_while_playing.add(number)
            self.offered.append(number)
            await self.rig.runner.on_audio_frame(frame(number))
            await asyncio.sleep(self.interval_s)
