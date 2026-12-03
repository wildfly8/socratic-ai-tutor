"""A connection runner wired to in-memory neighbours (the tablet, the speech vendors, the tutoring service, the gate)."""

from __future__ import annotations

import asyncio
import itertools
import threading
import time
from collections.abc import AsyncIterator, Callable
from contextlib import asynccontextmanager
from dataclasses import dataclass

from socratic_ai_tutor.voice.adapters.audio_store import audio_store_for
from socratic_ai_tutor.voice.application.ports import PermitSource
from socratic_ai_tutor.voice.application.runner import ConnectionRunner
from socratic_ai_tutor.voice.domain.connection import VoiceConnection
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


class InMemoryObjects:
    """The object store of `009` as far as audio goes: `put` keeps what was written and for how long, `delete_prefix` removes what a
    deletion manifest names and says how many it removed. Called from threads (the audio store writes off the event loop)."""

    def __init__(self) -> None:
        self.items: dict[str, tuple[int, int]] = {}  # key -> (bytes, days to keep)
        self._lock = threading.Lock()

    def put(self, key: str, data: bytes, *, expires_in_days: int) -> None:
        with self._lock:
            self.items[key] = (len(data), expires_in_days)

    def delete_prefix(self, prefix: str) -> int:
        with self._lock:
            doomed = [key for key in self.items if key.startswith(prefix)]
            for key in doomed:
                del self.items[key]
            return len(doomed)

    def keys(self) -> list[str]:
        with self._lock:
            return sorted(self.items)


class FixedPermits:
    """A `PermitSource` for tests whose vendors are fakes: the same synthetic-only permit for every call, and the count of the calls
    that took one (`taken`) and of the blocks that are open now (`open`). The gate's own is `GatePermits` (VOX-D20)."""

    def __init__(self, permit: object | None = None) -> None:
        self._permit = SyntheticDataOnly() if permit is None else permit
        self.taken = 0
        self.open = 0

    @asynccontextmanager
    async def permit(self) -> AsyncIterator[object]:
        self.taken += 1
        self.open += 1
        try:
            yield self._permit
        finally:
            self.open -= 1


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
    permits: PermitSource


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
    permits: PermitSource | None = None,
    recognizer: FakeRecognizer | None = None,
    synthesizer: FakeSynthesizer | None = None,
) -> Rig:
    tutoring = tutoring if tutoring is not None else FakeTutoring()
    permits = permits if permits is not None else FixedPermits()
    gate = gate if gate is not None else FakeGate(set(scopes))
    objects = FakeObjectStore(gate)
    tablet = FakeTablet()
    synth = synthesizer if synthesizer is not None else FakeSynthesizer(stop_delay_s=stop_delay_s, fail_after=fail_after)
    recognizer = recognizer if recognizer is not None else FakeRecognizer(*words, fail=fail_recognitions)
    numbers = itertools.count(1)
    runner = ConnectionRunner(
        VoiceConnection(connection_id, "session-synthetic"),
        tablet=tablet,
        channel=tutoring.channel_for(connection_id, "session-synthetic"),
        recognizer=recognizer,
        synthesizer=synth,
        permits=permits,
        audio=audio_store_for(gate, objects, granted_at_connect=gate.audio_granted_now()),
        new_utterance_id=lambda: f"{connection_id}-utt-{next(numbers)}",
        redact=redact,
        clock=clock,
    )
    epoch = tutoring.open(connection_id, runner)
    await runner.on_opened(epoch)
    return Rig(runner, tablet, synth, recognizer, tutoring, gate, objects, epoch, permits)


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
