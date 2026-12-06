"""In-memory stand-ins for the voice gateway's neighbours: the learner gate and object store of `004` and `009`, the client,
the speech vendors and the tutoring service. Synthetic data only."""

from __future__ import annotations

import asyncio
import struct
import threading
import time
from collections.abc import AsyncIterator, Callable, Sequence
from contextlib import contextmanager
from dataclasses import dataclass, field

from socratic_ai_tutor.voice.application.ports import GateToken, ProcessorPermit, SpeechUnavailable
from socratic_ai_tutor.voice.domain.connection import Transcript
from socratic_ai_tutor.voice.domain.recognition import Hypothesis, Recognition, RecognitionStatus
from socratic_ai_tutor.voice.domain.speech import VerifiedSpeech

FRAME_SAMPLES = 160  # 10 ms of 16 kHz audio


def frame(number: int) -> bytes:
    """One 10 ms frame whose samples all carry its number, so the audio a recognizer received can be decoded."""
    return struct.pack("<h", number) * FRAME_SAMPLES


def frames_in(pcm: bytes) -> list[int]:
    step = FRAME_SAMPLES * 2
    return [struct.unpack("<h", pcm[i:i + 2])[0] for i in range(0, len(pcm), step)]


# --- the learner gate (004) and the object store (009) ---------------------------------------------------------------


class FakeGate:
    """`004`'s learner gate: a transaction holds the share lock, a change of consent holds the exclusive one (FAM-P1)."""

    def __init__(self, scopes: set[str] | None = None, *, consent: bool = True) -> None:
        self.scopes = set(scopes or set())
        self.consent = consent
        self.epoch = 1
        self.transactions = 0
        self.in_transaction = False
        self._lock = threading.RLock()

    @contextmanager
    def transaction(self):
        with self._lock:
            self.transactions += 1
            self.in_transaction = True
            try:
                yield GateToken(self.consent, frozenset(self.scopes), self.epoch)
            finally:
                self.in_transaction = False

    def change(self, *, grant: str | None = None, revoke: str | None = None, consent: bool | None = None) -> None:
        with self._lock:
            if grant:
                self.scopes.add(grant)
            if revoke:
                self.scopes.discard(revoke)
            if consent is not None:
                self.consent = consent
            self.epoch += 1

    def audio_granted_now(self) -> bool:
        return self.consent and "audio" in self.scopes


@dataclass(frozen=True)
class PutRecord:
    key: str
    size: int
    expires_in_days: int
    in_transaction: bool  # the write happened inside a gate transaction (S1)
    granted: bool  # the gate's `audio` scope was granted at the moment of the write (P)


class FakeObjectStore:
    """Records, for every write, what the gate said at that very moment."""

    def __init__(self, gate: FakeGate) -> None:
        self.gate = gate
        self.puts: list[PutRecord] = []

    def put(self, key: str, data: bytes, *, expires_in_days: int) -> None:
        self.puts.append(
            PutRecord(key, len(data), expires_in_days, self.gate.in_transaction, self.gate.audio_granted_now())
        )


# --- the client, the speech vendors ------------------------------------------------------------------------------------


class FakeTablet:
    """The client as the runner sees it: what the screen was told (states, captions), the tutor's audio, and how it was closed."""

    def __init__(self) -> None:
        self.states: list[str] = []
        self.captions: list[tuple[str, str, str, str | None]] = []  # (speaker, id, text, modality)
        self.audio: list[bytes] = []
        self.closed: list[str] = []

    async def send_state(self, state: str) -> None:
        self.states.append(state)

    async def send_caption(self, speaker: str, caption_id: str, text: str, modality: str | None) -> None:
        self.captions.append((speaker, caption_id, text, modality))

    async def send_audio(self, chunk: bytes) -> None:
        self.audio.append(chunk)

    async def close(self, reason: str) -> None:
        self.closed.append(reason)


class FakeSynthesizer:
    """Streams `chunks` chunks per utterance; stopping takes `stop_delay_s`, during which the stream still counts as playing."""

    def __init__(self, *, chunks: int = 8, chunk_delay_s: float = 0.004, stop_delay_s: float = 0.0,
                 fail_after: int | None = None) -> None:
        self.chunks, self.chunk_delay_s, self.stop_delay_s = chunks, chunk_delay_s, stop_delay_s
        self.fail_after = fail_after  # the vendor fails after this many chunks
        self.permits: list[ProcessorPermit] = []
        self.playing: list[str] = []
        self.started: list[str] = []
        self.stopped_at: dict[str, float] = {}
        self.max_concurrent = 0

    async def stream(self, speech: VerifiedSpeech, *, permit: ProcessorPermit) -> AsyncIterator[bytes]:
        if not isinstance(speech, VerifiedSpeech):
            raise TypeError("the synthesizer accepts only VerifiedSpeech")
        self.permits.append(permit)
        self.playing.append(speech.event_id)
        self.started.append(speech.event_id)
        self.max_concurrent = max(self.max_concurrent, len(self.playing))
        try:
            for index in range(self.chunks):
                await asyncio.sleep(self.chunk_delay_s)
                if self.fail_after is not None and index >= self.fail_after:
                    raise SpeechUnavailable("simulated vendor failure")
                yield b"\x01\x00" * 160
        finally:
            if self.stop_delay_s:
                await asyncio.sleep(self.stop_delay_s)
            self.playing.remove(speech.event_id)
            self.stopped_at[speech.event_id] = time.monotonic()

    async def synthesize(self, speech: VerifiedSpeech, *, permit: ProcessorPermit) -> bytes:
        return b"".join([chunk async for chunk in self.stream(speech, permit=permit)])


class FakeRecognizer:
    """Answers with scripted words and remembers the audio it was given."""

    def __init__(self, *words: str, fail: int = 0) -> None:
        self.words = list(words)
        self.fail = fail  # the first `fail` calls raise a vendor failure
        self.received: list[bytes] = []
        self.calls: list[dict] = []

    async def recognize(self, pcm16: bytes, *, sample_rate: int, permit: ProcessorPermit,
                        keyterms: Sequence[str] = ()) -> Recognition:
        self.received.append(pcm16)
        self.calls.append({"sample_rate": sample_rate, "permit": permit, "keyterms": tuple(keyterms)})
        if self.fail > 0:
            self.fail -= 1
            raise SpeechUnavailable("simulated vendor failure")
        if not self.words:
            return Recognition(RecognitionStatus.NO_MATCH, ())
        word = self.words.pop(0)
        return Recognition(
            RecognitionStatus.RECOGNIZED,
            (Hypothesis(word, word.capitalize() + ".", 0.9), Hypothesis(word + "s", word.capitalize() + "s.", 0.4)),
            biased=bool(keyterms),  # this fake vendor honours keyterms
        )


# --- the tutoring service (001) -------------------------------------------------------------------------------------------


@dataclass
class FakeTutoring:
    """What `001-tutoring` does at the edge: commands are idempotent by `utteranceId`, a newer epoch fences older
    connections, and a delivery with an old epoch is rejected (TUT-I2). Acknowledgements travel on their own, later,
    and can be dropped; `flush_acks` delivers the ones that were not."""

    drop_acks: int = 0
    fail_sends: int = 0  # the first deliveries fail on the wire
    session_epoch: int = 0
    responses: dict[str, Transcript] = field(default_factory=dict)
    deliveries: list[tuple[str, int]] = field(default_factory=list)
    rejected_stale: int = 0
    connections: dict[str, object] = field(default_factory=dict)  # connection id -> runner
    outbox: list[tuple[str, str]] = field(default_factory=list)  # (connection id, utterance id) acknowledgements
    calls: list[dict] = field(default_factory=list)  # every delivery, field by field
    probe: Callable[[], object] | None = None  # looked at the moment each delivery arrives; its answer is `calls[i]["probe"]`

    def open(self, connection_id: str, runner: object) -> int:
        self.session_epoch += 1
        self.connections[connection_id] = runner
        return self.session_epoch

    def channel_for(self, connection_id: str, session_id: str) -> FakeTutoringChannel:
        return FakeTutoringChannel(self, connection_id, session_id)

    async def fence_older(self) -> None:
        for runner in list(self.connections.values()):
            await runner.on_fence(self.session_epoch)  # type: ignore[attr-defined]

    async def flush_acks(self) -> None:
        outbox, self.outbox = self.outbox, []
        for connection_id, utterance_id in outbox:
            await self.connections[connection_id].on_ack(utterance_id)  # type: ignore[attr-defined]


@dataclass
class FakeTutoringChannel:
    tutoring: FakeTutoring
    connection_id: str
    session_id: str

    async def send_transcript(self, *, session_id: str, connection_id: str, epoch: int, utterance_id: str,
                              transcript: Transcript) -> None:
        tutoring = self.tutoring
        if tutoring.fail_sends > 0:
            tutoring.fail_sends -= 1
            raise ConnectionError("simulated wire failure")
        tutoring.calls.append(dict(session_id=session_id, connection_id=connection_id, epoch=epoch,
                                   utterance_id=utterance_id, transcript=transcript,
                                   probe=tutoring.probe() if tutoring.probe is not None else None))
        tutoring.deliveries.append((utterance_id, epoch))
        if epoch < tutoring.session_epoch:
            tutoring.rejected_stale += 1
            return
        tutoring.responses.setdefault(utterance_id, transcript)  # applied once, whatever the number of deliveries
        if tutoring.drop_acks > 0:
            tutoring.drop_acks -= 1
            return
        tutoring.outbox.append((connection_id, utterance_id))
