"""`VoiceConnection`: the pure state machine of one tablet's voice channel (006-voice VOX-D9; invariants VOX-I1, VOX-I2).

Each input returns the next state and the effects the application layer must perform, in order. Nothing here does I/O,
reads a clock or draws a random id: the caller passes the utterance id it generated for a final transcript, so that the
model stays a function of its inputs (the property tests rely on it).

The guards test the facts the invariants are about (is a stream recorded, is the connection closed) and never infer one
fact from another, so a state that no run reaches cannot make a guard misfire.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, replace
from enum import Enum

from .speech import SpeakMessage, UnverifiedSpeech, VerifiedSpeech


class Mode(Enum):
    CONNECTING = "connecting"
    LISTENING = "listening"
    THINKING = "thinking"
    SPEAKING = "speaking"
    CLOSED = "closed"


@dataclass(frozen=True)
class Transcript:
    """A final transcript as `001-tutoring` receives it (contracts/voice-protocol.md), already redacted at the edge."""

    text: str
    hypotheses: tuple[tuple[str, float], ...]
    asr_confidence: float
    languages: tuple[str, ...]
    at: float

    def __post_init__(self) -> None:
        if not isinstance(self.text, str) or not self.text.strip():
            raise ValueError("a transcript has text")
        if not self.hypotheses:
            raise ValueError("a transcript has at least one hypothesis")
        for text, confidence in self.hypotheses:
            if not isinstance(text, str) or not text.strip() or not _is_unit_interval(confidence):
                raise ValueError("a hypothesis has text and a confidence in [0, 1]")
        if not _is_unit_interval(self.asr_confidence):
            raise ValueError("asr_confidence lies in [0, 1]")
        if not (isinstance(self.at, (int, float)) and math.isfinite(self.at) and self.at >= 0):
            raise ValueError("at is a non-negative time")

    def __repr__(self) -> str:  # a child's words stay out of logs
        return f"Transcript(chars={len(self.text)}, hypotheses={len(self.hypotheses)})"


def _is_unit_interval(value: object) -> bool:
    return (
        isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value) and 0.0 <= value <= 1.0
    )


@dataclass(frozen=True)
class PendingTranscript:
    utterance_id: str  # assigned at finalization and never changed (VOX-I2)
    transcript: Transcript


# --- effects ---------------------------------------------------------------------------------------------------------


@dataclass(frozen=True)
class StartSynthesis:
    speech: VerifiedSpeech


@dataclass(frozen=True)
class StopSynthesis:
    event_id: str


@dataclass(frozen=True)
class SendTranscript:
    utterance_id: str
    epoch: int
    transcript: Transcript


@dataclass(frozen=True)
class SendState:
    state: str  # what the tablet's character does: listening, thinking, speaking


@dataclass(frozen=True)
class CloseConnection:
    reason: str  # fenced, ended or error (voice-protocol.md)


@dataclass(frozen=True)
class Refused:
    command: str
    reason: str


Effect = StartSynthesis | StopSynthesis | SendTranscript | SendState | CloseConnection | Refused
Step = tuple["VoiceConnection", tuple[Effect, ...]]

_CLOSE_REASONS = frozenset({"ended", "error"})


@dataclass(frozen=True)
class VoiceConnection:
    connection_id: str
    session_id: str
    epoch: int | None = None  # the connection's lesson epoch, pinned by the first `opened`
    mode: Mode = Mode.CONNECTING
    tts: VerifiedSpeech | None = None  # the stream playing; at most one
    speech_queue: tuple[VerifiedSpeech, ...] = ()  # verified messages waiting their turn
    pending: tuple[PendingTranscript, ...] = ()  # final transcripts not yet acknowledged, oldest first
    finalized: frozenset[str] = frozenset()  # every utterance id ever assigned on this connection
    delivered: frozenset[tuple[str, int]] = frozenset()  # (utterance id, epoch) of the deliveries made
    fenced: bool = False
    forwarding: bool = False  # whether captured audio goes to recognition

    # --- lifecycle -----------------------------------------------------------------------------------------------

    def opened(self, epoch: int) -> Step:
        """`001` committed the resume and returned the epoch. It is pinned: a later `opened` never moves it."""
        _require_epoch(epoch)
        if self.mode is Mode.CLOSED or self.epoch is not None:
            return self, ()
        if self.mode is Mode.CONNECTING:
            return replace(self, epoch=epoch, mode=Mode.LISTENING, forwarding=True), (SendState("listening"),)
        return replace(self, epoch=epoch), ()

    def fence(self, epoch: int) -> Step:
        """A connection with a smaller epoch than the session's is closed for good; one with no epoch yet is too."""
        _require_epoch(epoch)
        if self.mode is Mode.CLOSED:
            return self, ()
        if self.epoch is not None and self.epoch >= epoch:
            return self, ()
        return self._close("fenced", fenced=True)

    def disconnect(self, reason: str = "ended") -> Step:
        if reason not in _CLOSE_REASONS:
            raise ValueError("reason is 'ended' or 'error'")
        if self.mode is Mode.CLOSED:
            return self, ()
        return self._close(reason, fenced=False)

    def _close(self, reason: str, *, fenced: bool) -> Step:
        effects: list[Effect] = []
        if self.tts is not None:
            effects.append(StopSynthesis(self.tts.event_id))
        effects.append(CloseConnection(reason))
        closed = replace(self, mode=Mode.CLOSED, tts=None, speech_queue=(), forwarding=False, fenced=self.fenced or fenced)
        return closed, tuple(effects)

    # --- the child speaks ----------------------------------------------------------------------------------------

    def vad_start(self) -> Step:
        """The child starts talking. If the tutor is speaking this is a barge-in: the stream stops, the queue is
        dropped, and only then does captured audio flow to recognition (VOX-I1)."""
        if self.mode is Mode.CLOSED or self.tts is None:
            return self, ()
        stopped = replace(self, mode=Mode.LISTENING, tts=None, speech_queue=(), forwarding=True)
        return stopped, (StopSynthesis(self.tts.event_id), SendState("listening"))

    def finalize(self, transcript: Transcript, utterance_id: str) -> Step:
        """A final transcript. The id is assigned here, once; it is the id of every delivery of this transcript."""
        _require_id(utterance_id)
        if self.mode in (Mode.CONNECTING, Mode.CLOSED):
            return self, ()
        if utterance_id in self.finalized:
            return self, (Refused("finalize", "utterance id already assigned"),)
        thinking = self.mode is Mode.LISTENING
        updated = replace(
            self,
            pending=self.pending + (PendingTranscript(utterance_id, transcript),),
            finalized=self.finalized | {utterance_id},
            mode=Mode.THINKING if thinking else self.mode,
        )
        return updated, (SendState("thinking"),) if thinking else ()

    # --- delivery to `001` ---------------------------------------------------------------------------------------

    def deliver(self) -> Step:
        """Send the oldest unacknowledged transcript with its own id and this connection's epoch; call again to retry."""
        if self.mode is Mode.CLOSED or self.fenced or self.epoch is None or not self.pending:
            return self, ()
        head = self.pending[0]
        sent = replace(self, delivered=self.delivered | {(head.utterance_id, self.epoch)})
        return sent, (SendTranscript(head.utterance_id, self.epoch, head.transcript),)

    def ack(self, utterance_id: str) -> Step:
        _require_id(utterance_id)
        return replace(self, pending=tuple(p for p in self.pending if p.utterance_id != utterance_id)), ()

    # --- the tutor speaks ----------------------------------------------------------------------------------------

    def speak(self, message: SpeakMessage) -> Step:
        """A committed utterance from `001`. Played only if its text matches its verdict hash, one stream at a time."""
        if self.mode is Mode.CLOSED:
            return self, (Refused("speak", "connection closed"),)
        try:
            speech = VerifiedSpeech.verify(message)
        except UnverifiedSpeech as refusal:
            return self, (Refused("speak", str(refusal)),)
        if self.tts is None:
            started = replace(self, mode=Mode.SPEAKING, tts=speech, forwarding=False)
            return started, (StartSynthesis(speech), SendState("speaking"))
        return replace(self, speech_queue=self.speech_queue + (speech,)), ()

    def tts_done(self, event_id: str) -> Step:
        """The stream with this event id ended. The end of a stream that was already stopped is ignored."""
        if self.mode is Mode.CLOSED or self.tts is None or self.tts.event_id != event_id:
            return self, ()
        if self.speech_queue:
            following, rest = self.speech_queue[0], self.speech_queue[1:]
            return replace(self, tts=following, speech_queue=rest), (StartSynthesis(following),)
        return replace(self, mode=Mode.LISTENING, tts=None, forwarding=True), (SendState("listening"),)


def _require_epoch(epoch: object) -> None:
    if isinstance(epoch, bool) or not isinstance(epoch, int) or epoch < 0:
        raise ValueError("an epoch is a non-negative integer")


def _require_id(value: object) -> None:
    if not isinstance(value, str) or not value.strip():
        raise ValueError("an id is a non-empty string")
