"""A gateway hub wired to fakes: a client socket, the vendors, and a tutoring service that speaks the JSON contract on its own.

Audio is synthetic: a loud tone stands for the learner speaking, zeros for a quiet room. No real voice, no real learner.
"""

from __future__ import annotations

import asyncio
import itertools
import json
import math
import struct
import time
from collections.abc import Callable
from dataclasses import dataclass, field

from socratic_ai_tutor.voice.adapters.audio_store import NullAudioStore
from socratic_ai_tutor.voice.adapters.energy_vad import EnergyVad
from socratic_ai_tutor.voice.application.gateway import GatewayConfig, GatewayHub, TabletConnection
from socratic_ai_tutor.voice.application.ports import AuthFailed
from socratic_ai_tutor.voice.domain.endpointer import DEFAULT_END_SILENCE_MS
from tests.fakes_voice import FakeRecognizer, FakeSynthesizer
from tests.integration.voice.harness import FixedPermits

HASH_OF = __import__("hashlib").sha256
WINDOW_MS = DEFAULT_END_SILENCE_MS  # the silence window of the gateway's default configuration (VOX-D23)


def tone(ms: int, *, amplitude: int = 8000) -> bytes:
    samples = ms * 16
    return b"".join(struct.pack("<h", int(amplitude * math.sin(2 * math.pi * 440 * i / 16_000))) for i in range(samples))


def quiet(ms: int) -> bytes:
    return b"\x00\x00" * (ms * 16)


def frames(pcm: bytes, ms: int = 20) -> list[bytes]:
    step = ms * 32
    return [pcm[i:i + step] for i in range(0, len(pcm), step)]


TOKENS = {"tok-1": "session-1", "tok-2": "session-1", "tok-3": "session-3"}  # the product's tokens the rig's verifier knows, and each one's session


class TokenVerifier:
    def __init__(self, tokens: dict[str, str]) -> None:
        self.tokens = tokens

    def verify(self, token: str) -> str:
        try:
            return self.tokens[token]
        except KeyError:
            raise AuthFailed("unknown token") from None


class FakeTabletSocket:
    def __init__(self) -> None:
        self.texts: list[dict] = []
        self.audio: list[bytes] = []
        self.closed = False

    async def send_text(self, text: str) -> None:
        self.texts.append(json.loads(text))

    async def send_bytes(self, data: bytes) -> None:
        self.audio.append(data)

    async def close(self) -> None:
        self.closed = True

    def of_type(self, kind: str) -> list[dict]:
        return [m for m in self.texts if m["type"] == kind]

    def states(self) -> list[str]:
        return [m["state"] for m in self.of_type("state")]

    def captions(self) -> list[tuple[str, str, str, str | None]]:
        """(speaker, id, text, modality) of every caption, in the order they were sent."""
        return [(m["speaker"], m["id"], m["text"], m.get("modality")) for m in self.of_type("caption")]


@dataclass
class LoopbackTutoring:
    """The tutoring service's side of the internal channel. It answers `connection_opened` with an epoch if told to."""

    hub: GatewayHub | None = None
    auto_open: bool = True
    epochs: dict[str, int] = field(default_factory=dict)  # per session
    sent: list[dict] = field(default_factory=list)

    async def send(self, text: str) -> None:
        message = json.loads(text)
        self.sent.append(message)
        if message["type"] == "connection_opened" and self.auto_open:
            epoch = self.epochs.get(message["session_id"], 0) + 1
            self.epochs[message["session_id"]] = epoch
            await self.say(type="opened", connection_id=message["connection_id"], epoch=epoch)

    async def say(self, **fields) -> None:
        await self.hub.on_tutoring_text(json.dumps(fields))

    def of_type(self, kind: str) -> list[dict]:
        return [m for m in self.sent if m["type"] == kind]

    async def speak(self, session_id: str, text: str, *, event: str = "e-1", kind: str = "Allow") -> None:
        digest = HASH_OF(text.encode()).hexdigest()
        await self.say(type="speak", session_id=session_id, event_id=event, text=text,
                       verdict={"text_hash": digest, "policy_version": "pol-1", "kind": kind})

    async def ack_all(self) -> None:
        for message in self.of_type("transcript_final"):
            await self.say(type="ack", utterance_id=message["utterance_id"])


@dataclass
class Rig:
    hub: GatewayHub
    tutoring: LoopbackTutoring
    recognizer: FakeRecognizer
    synthesizer: FakeSynthesizer
    permit_calls: list = field(default_factory=list)  # the session ids the hub asked a permit for
    audio_calls: list = field(default_factory=list)  # the (session id, connection id) pairs it asked an audio sink for

    async def open_tablet(self, connection_id: str = "conn-1", token: str = "tok-1") -> tuple[TabletConnection, FakeTabletSocket]:
        socket = FakeTabletSocket()
        connection = self.hub.connect(socket)
        await connection.on_text(json.dumps({"type": "hello", "session_token": token, "connection_id": connection_id}))
        return connection, socket


def make_rig(
    *,
    words: tuple[str, ...] = ("brave", "brain", "grave"),
    synthesizer: FakeSynthesizer | None = None,
    tutoring: LoopbackTutoring | None = None,
    config: GatewayConfig | None = None,
    clock: Callable[[], float] = time.monotonic,
) -> Rig:
    tutoring = tutoring or LoopbackTutoring()
    recognizer = FakeRecognizer(*words)
    synthesizer = synthesizer or FakeSynthesizer()
    numbers = itertools.count(1)
    permit_calls: list = []
    audio_calls: list = []

    def permit_for(session: str):
        permit_calls.append(session)
        return FixedPermits()

    def audio_for(session: str, connection: str):
        audio_calls.append((session, connection))
        return NullAudioStore()

    hub = GatewayHub(
        verifier=TokenVerifier(dict(TOKENS)),
        tutoring_for=lambda session: tutoring,
        recognizer=recognizer,
        synthesizer=synthesizer,
        permit_for=permit_for,
        audio_for=audio_for,
        new_utterance_id=lambda: f"utt-{next(numbers)}",
        redact=lambda text: text,
        clock=clock,
        new_vad=lambda: EnergyVad(),
        config=config or GatewayConfig(retry_interval_s=0.02, open_timeout_s=0.3),
    )
    tutoring.hub = hub
    return Rig(hub, tutoring, recognizer, synthesizer, permit_calls, audio_calls)


async def push(connection: TabletConnection, pcm: bytes, *, ms: int = 20) -> None:
    for chunk in frames(pcm, ms):
        await connection.on_binary(chunk)


async def type_text(connection: TabletConnection, text: str, *, pasted: bool = False) -> None:
    """The learner submits a typed message."""
    await connection.on_text(json.dumps({"type": "text", "text": text, "pasted": pasted}))


async def press_stop(connection: TabletConnection) -> None:
    """The learner presses Stop."""
    await connection.on_text(json.dumps({"type": "stop"}))


async def eventually(predicate: Callable[[], bool], *, timeout_s: float = 1.0) -> None:
    deadline = time.monotonic() + timeout_s
    while not predicate():
        if time.monotonic() > deadline:
            raise AssertionError("the condition did not become true in time")
        await asyncio.sleep(0.002)
