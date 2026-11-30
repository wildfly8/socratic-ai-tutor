"""`ConnectionRunner`: performs the effects of a `VoiceConnection` against the tablet, the speech vendors and `001`.

It is what the Pipecat frame processors of the gateway call (006-voice VOX-D8, VOX-D9; the pipeline is T031). One lock
makes every input an atomic step of the aggregate, even though performing its effects awaits I/O.

The ordering rule of VOX-I1 lives in `_step`: a stream is stopped before the state that lets captured audio through is
installed, so that the tutor's own voice never reaches recognition.

Every call to a speech vendor takes its permit from the child's gate for the length of that call and no longer (VOX-D20, 004 FAM-P2):
one block of `PermitSource.permit()` around each recognition and around each synthesis stream. The permit is the gate's token, bound to
a transaction that holds the child's gate row shared, so a revocation waits for the call and the call after it is refused; a gate that
cannot be read is a failed call and nothing is sent.
"""

from __future__ import annotations

import asyncio
import contextlib
from collections.abc import Callable, Sequence

from ..domain.audio import MAX_UTTERANCE_SECONDS, SAMPLE_RATE, AudioSegment
from ..domain.connection import (
    CloseConnection,
    Effect,
    Refused,
    SendState,
    SendTranscript,
    StartSynthesis,
    Step,
    StopSynthesis,
    Transcript,
    VoiceConnection,
)
from ..domain.recognition import Recognition, keyterms_of
from ..domain.speech import ENGLISH, SpeakMessage, VerifiedSpeech
from .ports import (
    AudioNotPermitted,
    AudioSink,
    PermitSource,
    Recognizer,
    SpeechError,
    Synthesizer,
    TabletPort,
    TutoringChannel,
)

_MAX_PCM_BYTES = MAX_UTTERANCE_SECONDS * SAMPLE_RATE * 2


class ConnectionRunner:
    def __init__(
        self,
        connection: VoiceConnection,
        *,
        tablet: TabletPort,
        channel: TutoringChannel,
        recognizer: Recognizer,
        synthesizer: Synthesizer,
        permits: PermitSource,
        audio: AudioSink,
        new_utterance_id: Callable[[], str],
        redact: Callable[[str], str],
        clock: Callable[[], float],
        language: str = ENGLISH,
    ) -> None:
        self._conn = connection
        self._tablet, self._channel = tablet, channel
        self._recognizer, self._synthesizer, self._permits = recognizer, synthesizer, permits
        self._audio: AudioSink | None = audio
        self._new_utterance_id, self._redact, self._clock = new_utterance_id, redact, clock
        self._language = language
        self._keyterms: tuple[str, ...] = ()
        self._lock = asyncio.Lock()
        self._stream: asyncio.Task[None] | None = None
        self._pcm = bytearray()
        self._segments = 0
        # counts only: no text, no audio (constitution VIII)
        self.refused = 0
        self.speech_failures = 0
        self.recognition_failures = 0
        self.send_failures = 0
        self.audio_stopped = False  # the audio scope was refused once; nothing more is written on this connection

    @property
    def connection(self) -> VoiceConnection:
        return self._conn

    @property
    def speaking(self) -> bool:
        """Whether a synthesis stream is in flight."""
        return self._stream is not None

    # --- inputs ----------------------------------------------------------------------------------------------------

    async def on_opened(self, epoch: int) -> None:
        async with self._lock:
            await self._step(self._conn.opened(epoch))

    async def on_audio_frame(self, frame: bytes) -> None:
        """Captured audio goes to recognition only while the aggregate says so; otherwise it is dropped."""
        if self._conn.forwarding and len(self._pcm) < _MAX_PCM_BYTES:
            self._pcm.extend(frame)

    async def on_keyterms(self, terms: Sequence[str]) -> None:
        """The open question's target, variants and distractors; they stay until the next list replaces them."""
        self._keyterms = keyterms_of(terms)

    async def on_vad_start(self) -> None:
        async with self._lock:
            await self._step(self._conn.vad_start())

    async def on_end_of_speech(self) -> None:
        async with self._lock:
            pcm, self._pcm = bytes(self._pcm), bytearray()
            index = self._segments
            if pcm:
                self._segments += 1
        if not pcm:
            return
        await self._keep_audio(index, pcm)
        try:
            async with self._permits.permit() as permit:  # one permit for this one call (VOX-D20)
                recognition = await self._recognizer.recognize(
                    pcm, sample_rate=SAMPLE_RATE, language=self._language, permit=permit, keyterms=self._keyterms
                )
        except SpeechError:  # a refusal, a gate that could not be read and a vendor's failure alike: nothing is recognized
            self.recognition_failures += 1
            return
        transcript = self._transcript_of(recognition)
        if transcript is None:
            return
        async with self._lock:
            await self._step(self._conn.finalize(transcript, self._new_utterance_id()))
        await self.retry_deliveries()

    async def on_speak(self, message: SpeakMessage) -> None:
        async with self._lock:
            await self._step(self._conn.speak(message))

    async def on_ack(self, utterance_id: str) -> None:
        async with self._lock:
            await self._step(self._conn.ack(utterance_id))

    async def retry_deliveries(self) -> None:
        """Deliver the oldest unacknowledged transcript again; a timer calls this until the acknowledgement arrives."""
        async with self._lock:
            await self._step(self._conn.deliver())

    async def on_fence(self, epoch: int) -> None:
        async with self._lock:
            await self._step(self._conn.fence(epoch))

    async def on_disconnect(self, reason: str = "ended") -> None:
        async with self._lock:
            await self._step(self._conn.disconnect(reason))

    async def aclose(self) -> None:
        await self._cancel_stream()

    # --- effects ---------------------------------------------------------------------------------------------------

    async def _step(self, step: Step) -> None:
        new, effects = step
        for effect in effects:
            if isinstance(effect, (StopSynthesis, CloseConnection)):
                await self._perform(effect)  # the stream is stopped before audio may flow again (VOX-I1)
        self._conn = new
        for effect in effects:
            if not isinstance(effect, (StopSynthesis, CloseConnection)):
                await self._perform(effect)

    async def _perform(self, effect: Effect) -> None:
        if isinstance(effect, StartSynthesis):
            self._stream = asyncio.create_task(self._play(effect.speech))
        elif isinstance(effect, StopSynthesis):
            await self._cancel_stream()
        elif isinstance(effect, SendState):
            await self._tablet.send_state(effect.state)
        elif isinstance(effect, SendTranscript):
            try:
                await self._channel.send_transcript(
                    session_id=self._conn.session_id,
                    connection_id=self._conn.connection_id,
                    epoch=effect.epoch,
                    utterance_id=effect.utterance_id,
                    transcript=effect.transcript,
                )
            except Exception:  # the channel failed: the transcript stays pending and the next retry sends it again
                self.send_failures += 1
        elif isinstance(effect, CloseConnection):
            await self._cancel_stream()
            await self._tablet.close(effect.reason)
        elif isinstance(effect, Refused):
            self.refused += 1

    async def _play(self, speech: VerifiedSpeech) -> None:
        try:
            async with self._permits.permit() as permit:  # held for the length of the stream, and no longer (VOX-D20)
                async for chunk in self._synthesizer.stream(speech, permit=permit):
                    await self._tablet.send_audio(chunk)
        except Exception:  # a failing vendor must not leave the connection speaking for ever
            self.speech_failures += 1
        async with self._lock:
            if self._conn.tts is speech:
                self._stream = None
                await self._step(self._conn.tts_done(speech.event_id))

    async def _cancel_stream(self) -> None:
        task, self._stream = self._stream, None
        if task is not None and not task.done() and task is not asyncio.current_task():
            task.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await task

    # --- audio and transcripts ---------------------------------------------------------------------------------------

    async def _keep_audio(self, index: int, pcm: bytes) -> None:
        if self._audio is None:
            return
        segment = AudioSegment(self._conn.session_id, self._conn.connection_id, index, pcm, self._clock())
        try:
            await asyncio.to_thread(self._audio.write, segment)
        except AudioNotPermitted:
            self.audio_stopped = True
            self._audio = None  # the scope is gone: stop asking until a new connection

    def _transcript_of(self, recognition: Recognition) -> Transcript | None:
        if recognition.best is None:  # a `Recognition` has hypotheses exactly when it is RECOGNIZED
            return None
        hypotheses = [(self._redact(h.display), h.vendor_confidence) for h in recognition.hypotheses]
        if any(not text.strip() for text, _ in hypotheses[:1]):
            return None
        hypotheses = [(text, confidence) for text, confidence in hypotheses if text.strip()]
        return Transcript(
            text=hypotheses[0][0],
            hypotheses=tuple(hypotheses),
            asr_confidence=recognition.best.vendor_confidence,
            languages=(recognition.language.split("-")[0],),
            at=self._clock(),
        )
