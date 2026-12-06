"""`ConnectionRunner`: performs the effects of a `VoiceConnection` against the client, the speech vendors and `001`.

It is what the Pipecat frame processors of the gateway call (006-voice VOX-D8, VOX-D9; the pipeline is T031). One lock
makes every input an atomic step of the aggregate, even though performing its effects awaits I/O.

The ordering rule of VOX-I1 lives in `_step`: a stream is stopped before the state that lets captured audio through is
installed, so that the tutor's own voice never reaches recognition.

A typed message and Stop (`on_typed`, `on_stop`) are contributions like a spoken answer (VOX-D24): redacted at the edge, one id from
`new_utterance_id`, delivered with the epoch until acknowledged, and, while the tutor speaks, barge-ins that stop the stream in the very
step that finalizes them.

The tutor never fills a pause (VOX-D23): from the moment an utterance starts (`on_vad_start`) to the decision (`on_end_of_speech`
returning), what `001` sends to be spoken is held, not started: the learner's audio would otherwise be dropped while the stream plays,
and a thoughtful pause would be answered. At the decision the held messages are spoken, in order, if nothing was finalized (silence,
a failed recognition); a contribution of the learner, spoken, typed or Stop, supersedes them as it supersedes a queue (VOX-I1), and
they are dropped and counted.

Every call to a speech vendor takes its permit from the learner's gate for the length of that call and no longer (VOX-D20, 004 FAM-P2):
one block of `PermitSource.permit()` around each recognition and around each synthesis stream. The permit is the gate's token, bound to
a transaction that holds the learner's gate row shared, so a revocation waits for the call and the call after it is refused; a gate that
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
    SendCaption,
    SendState,
    SendTranscript,
    StartSynthesis,
    Step,
    StopSynthesis,
    Transcript,
    VoiceConnection,
)
from ..domain.recognition import Recognition, keyterms_of
from ..domain.speech import SpeakMessage, VerifiedSpeech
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
MAX_HELD_MESSAGES = 16  # what the tutoring service may have sent during one utterance; a longer list is not kept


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
    ) -> None:
        self._conn = connection
        self._tablet, self._channel = tablet, channel
        self._recognizer, self._synthesizer, self._permits = recognizer, synthesizer, permits
        self._audio: AudioSink | None = audio
        self._new_utterance_id, self._redact, self._clock = new_utterance_id, redact, clock
        self._keyterms: tuple[str, ...] = ()
        self._lock = asyncio.Lock()
        self._stream: asyncio.Task[None] | None = None
        self._pcm = bytearray()
        self._segments = 0
        self._utterance_open = False  # the learner is speaking or pausing: the tutor waits for the decision (VOX-D23)
        self._held: list[SpeakMessage] = []
        # counts only: no text, no audio (constitution VIII)
        self.refused = 0
        self.held_dropped = 0  # held for the tutor and superseded by the learner's contribution, or more than the hold keeps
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

    @property
    def held(self) -> tuple[str, ...]:
        """The event ids of what `001` sent during the utterance under way, waiting for its decision (VOX-D23)."""
        return tuple(message.event_id for message in self._held)

    # --- inputs ----------------------------------------------------------------------------------------------------

    async def on_opened(self, epoch: int) -> None:
        async with self._lock:
            await self._step(self._conn.opened(epoch))

    async def on_audio_frame(self, frame: bytes) -> None:
        """Captured audio goes to recognition only while the aggregate says so; otherwise it is dropped."""
        if self._conn.forwarding and len(self._pcm) < _MAX_PCM_BYTES:
            self._pcm.extend(frame)

    async def on_keyterms(self, terms: Sequence[str]) -> None:
        """The open question's concept names and rubric terms (VOX-D4); they stay until the next list replaces them."""
        self._keyterms = keyterms_of(terms)

    async def on_vad_start(self) -> None:
        """An utterance starts: a barge-in if the tutor is speaking; from here to the decision the tutor is silent (VOX-D23)."""
        async with self._lock:
            self._utterance_open = True
            await self._step(self._conn.vad_start())

    async def on_end_of_speech(self) -> None:
        """The decision: the utterance has ended (the silence window passed, the button was released, or the cap was reached)."""
        superseded = False
        try:
            superseded = await self._decide()
        finally:
            async with self._lock:
                self._utterance_open = False
                held, self._held = self._held, []
                if superseded:
                    self.held_dropped += len(held)
                else:
                    for message in held:  # nothing was said that the tutor has to answer: its words stand
                        await self._step(self._conn.speak(message))

    async def _decide(self) -> bool:
        """Recognize the utterance and finalize it; whether a contribution was finalized."""
        async with self._lock:
            pcm, self._pcm = bytes(self._pcm), bytearray()
            index = self._segments
            if pcm:
                self._segments += 1
        if not pcm:
            return False
        await self._keep_audio(index, pcm)
        try:
            async with self._permits.permit() as permit:  # one permit for this one call (VOX-D20)
                recognition = await self._recognizer.recognize(pcm, sample_rate=SAMPLE_RATE, permit=permit, keyterms=self._keyterms)
        except SpeechError:  # a refusal, a gate that could not be read and a vendor's failure alike: nothing is recognized
            self.recognition_failures += 1
            return False
        transcript = self._transcript_of(recognition)
        if transcript is None:
            return False
        utterance_id = self._new_utterance_id()
        async with self._lock:
            await self._step(self._conn.finalize(transcript, utterance_id))
            finalized = utterance_id in self._conn.finalized
        await self.retry_deliveries()
        return finalized

    async def on_typed(self, text: str, *, pasted: bool) -> None:
        """The learner submitted a typed message (VOX-D24): redacted like a transcript, then a contribution of its own."""
        redacted = self._redact(text)
        if not redacted.strip():  # nothing is left to say: counted, not delivered
            self.refused += 1
            return
        transcript = Transcript.typed(redacted, self._clock(), pasted=pasted)
        utterance_id = self._new_utterance_id()
        async with self._lock:
            await self._step(self._conn.typed(transcript, utterance_id))
            self._supersede_held(utterance_id)
        await self.retry_deliveries()

    async def on_stop(self) -> None:
        """The learner pressed Stop (VOX-D24, FR-VOX-16): a contribution of its own, with no text."""
        transcript = Transcript.stop(self._clock())
        utterance_id = self._new_utterance_id()
        async with self._lock:
            await self._step(self._conn.control(transcript, utterance_id))
            self._supersede_held(utterance_id)
        await self.retry_deliveries()

    def _supersede_held(self, utterance_id: str) -> None:
        """A contribution of the learner makes what the tutor had waiting stale, as it does the queue of a stream that it stops."""
        if utterance_id in self._conn.finalized:
            self.held_dropped += len(self._held)
            self._held.clear()

    async def on_speak(self, message: SpeakMessage) -> None:
        async with self._lock:
            if not self._utterance_open:
                await self._step(self._conn.speak(message))
            elif len(self._held) < MAX_HELD_MESSAGES:
                self._held.append(message)  # the tutor does not fill the learner's pause (VOX-D23)
            else:
                self.held_dropped += 1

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
        elif isinstance(effect, SendCaption):
            await self._tablet.send_caption(effect.speaker, effect.caption_id, effect.text, effect.modality)
        elif isinstance(effect, SendTranscript):
            try:
                await self._channel.send_transcript(
                    session_id=self._conn.session_id,
                    connection_id=self._conn.connection_id,
                    epoch=effect.epoch,
                    utterance_id=effect.utterance_id,
                    transcript=effect.transcript,
                )
            except Exception:  # noqa: BLE001  (the channel failed, however it fails: the transcript stays pending and the next retry sends it again)
                self.send_failures += 1
        elif isinstance(effect, CloseConnection):
            await self._cancel_stream()
            self._held.clear()  # nothing is spoken on a connection that has ended
            await self._tablet.close(effect.reason)
        elif isinstance(effect, Refused):
            self.refused += 1

    async def _play(self, speech: VerifiedSpeech) -> None:
        try:
            async with self._permits.permit() as permit:  # held for the length of the stream, and no longer (VOX-D20)
                async for chunk in self._synthesizer.stream(speech, permit=permit):
                    await self._tablet.send_audio(chunk)
        except Exception:  # noqa: BLE001  (a failing vendor, however it fails, must not leave the connection speaking for ever)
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
            at=self._clock(),
        )
