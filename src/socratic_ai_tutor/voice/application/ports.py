"""Ports of the voice context to speech vendors and to the client, and their typed failures (006-voice VOX-D3, VOX-D20, VOX-D22;
009 PLT-D15).

The processor and gate types are `004-family`'s (`family.contracts`; INTEGRATION 1, 2026-11-29): `ProcessorEntry` is what a guardian is
shown and accepts, `GateToken` is the learner gate's token (`LearnerGate` in code until the rename), bound to the transaction that read it,
`ProcessorPermit` is what an outbound adapter asks before it sends (the token satisfies it as it is) and `AudioGate` is the gate of one
learner that opens a transaction of its own. The stand-ins that this module carried until then are gone; the names stay importable from
here. Every adapter is built for one entry and asks its permit through a `ProcessorGuard` before any byte leaves the service (004
FAM-P2); voice keeps its own typed failures, which the gateway handles as one family: a refusal is `ProcessorNotPermitted`, a gate that
cannot be read is `GateUnavailable`, and in both nothing was sent.
"""

from __future__ import annotations

from collections.abc import AsyncIterator, Sequence
from contextlib import AbstractAsyncContextManager
from typing import Protocol

from socratic_ai_tutor.family.contracts import AudioGate as AudioGate  # re-exported: the audio store's gate
from socratic_ai_tutor.family.contracts import GateToken as GateToken  # re-exported: what a permit hands out
from socratic_ai_tutor.family.contracts import ProcessorEntry as ProcessorEntry  # re-exported: what an adapter declares
from socratic_ai_tutor.family.contracts import ProcessorPermit

from ..domain.audio import AudioSegment
from ..domain.connection import Transcript
from ..domain.recognition import Recognition
from ..domain.speech import VerifiedSpeech


class SpeechError(Exception):
    """Base of the speech adapters' typed failures; the caller falls back (tap-to-talk, pre-approved lines)."""


class ProcessorNotPermitted(SpeechError):
    """The consent in force does not permit this processor. Nothing was sent."""


class GateUnavailable(SpeechError):
    """The learner gate could not be read, so no permit could be given. Nothing was sent: no token, no call (VOX-D20)."""


class SpeechRequestRejected(SpeechError):
    """The vendor rejected the request as malformed: a defect on our side, not retryable."""


class SpeechAuthFailed(SpeechError):
    """The vendor refused the credentials: a configuration fault, not retryable."""


class SpeechContractViolation(SpeechError):
    """The vendor's answer does not match its documented contract."""


class SpeechUnavailable(SpeechError):
    """The vendor could not answer in time or at all."""

    def __init__(self, message: str, *, retryable: bool = True, retry_after_s: int | None = None) -> None:
        super().__init__(message)
        self.retryable = retryable
        self.retry_after_s = retry_after_s


class Recognizer(Protocol):
    """Recognition of English speech (FR-VOX-3): an adapter is built for English, and the call names no language."""

    async def recognize(
        self, pcm16: bytes, *, sample_rate: int, permit: ProcessorPermit, keyterms: Sequence[str] = ()
    ) -> Recognition:
        """`keyterms` (the open question's concept names and rubric terms) bias the vendor where it can; `Recognition.biased` says
        whether it did."""


class Synthesizer(Protocol):
    """Accepts only `VerifiedSpeech` (TUT-P1; constitution, Testing Requirements, Architecture)."""

    def stream(self, speech: VerifiedSpeech, *, permit: ProcessorPermit) -> AsyncIterator[bytes]: ...

    async def synthesize(self, speech: VerifiedSpeech, *, permit: ProcessorPermit) -> bytes: ...


class TabletPort(Protocol):
    """The learner's screen as the runner sees it (voice-protocol.md): what the gateway sends it."""

    async def send_state(self, state: str) -> None: ...

    async def send_caption(self, speaker: str, caption_id: str, text: str, modality: str | None) -> None:
        """The text of a tutor utterance (`speaker` tutor, `modality` None) or of a learner's contribution (`speaker` learner, `modality`
        voice or typed): for this learner's own screen and no other (VOX-D24)."""

    async def send_audio(self, chunk: bytes) -> None: ...

    async def close(self, reason: str) -> None: ...


class TutoringChannel(Protocol):
    """The authenticated internal channel to `001-tutoring` (voice-protocol.md): deliveries are at least once."""

    async def send_transcript(
        self, *, session_id: str, connection_id: str, epoch: int, utterance_id: str, transcript: Transcript
    ) -> None: ...


class PermitSource(Protocol):
    """Where a call to a speech vendor gets its permit: the learner's gate token, for the length of that call (VOX-D20).

    A `GateToken` is bound to the transaction that read it and permits nothing once that has ended (004 FAM-P1 S2), so a permit is
    given for a block: the transaction stays open, and holds the learner's gate row shared, until the block ends, and a revocation,
    which takes the row exclusively, waits for the call (the hold is bounded). One block is one call, never a connection."""

    def permit(self) -> AbstractAsyncContextManager[ProcessorPermit]:
        """Raises `GateUnavailable` when the gate cannot be read: then nothing is sent."""


class ObjectStore(Protocol):
    def put(self, key: str, data: bytes, *, expires_in_days: int) -> None: ...


class ObjectDeleter(Protocol):
    def delete_prefix(self, prefix: str) -> int:
        """Removes every object whose key starts with `prefix` and says how many it removed: zero when there are none, so that
        calling it again is harmless (the deletion manifest is idempotent, FAM-D10)."""


class AudioNotPermitted(Exception):
    """The learner's `audio` scope is not granted at this moment: nothing was written (VOX-I3)."""


class AudioSink(Protocol):
    def write(self, segment: AudioSegment) -> None: ...


class AuthFailed(Exception):
    """The client's session token is not valid (expired, forged or for another service)."""


class SessionVerifier(Protocol):
    def verify(self, token: str) -> str:
        """The session id the API minted `token` for; raises `AuthFailed` otherwise."""


class Vad(Protocol):
    """A voice activity detector, one per connection (it may keep state between chunks)."""

    def is_speech(self, pcm16: bytes) -> bool:
        """Whether this chunk (a whole number of 10 ms of 16 kHz 16-bit mono audio) holds speech."""


class ClientTransport(Protocol):
    """The learner's connection to the gateway as the gateway sees it (VOX-D22): the outbound half of a transport. The WebSocket of
    `adapters/fastapi_gateway.py` is the first adapter and the platform's room (`adapters/transport_platform.py`) the second; the inbound
    half is the adapter calling `TabletConnection.on_text`, `on_binary` and `on_close` with what the learner's participant sent.

    Every adapter keeps what the invariants stand on (assumption A4 of invariants.md, checked of each one by
    `tests/contract/voice/test_client_transport.py`): one learner per connection, bound to the session of the product's token and
    to nothing else; the `hello` first; the epoch from `001`'s `opened`; `text`, `stop`, `talk_button` and audio only from the learner's
    own participant; and a fence that closes the connection and lets nothing more through."""

    async def send_text(self, text: str) -> None: ...

    async def send_bytes(self, data: bytes) -> None: ...

    async def close(self) -> None: ...


class TutoringLink(Protocol):
    """The authenticated internal channel to `001-tutoring`, one text frame at a time (voice-protocol.md)."""

    async def send(self, text: str) -> None: ...
