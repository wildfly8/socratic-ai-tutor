"""Ports of the voice context to speech vendors, and their typed failures (006-voice VOX-D3, VOX-D13; 009 PLT-D15).

`ProcessorEntry` and `ProcessorPermit` stand in for `009-platform`'s processor registry and `004-family`'s gate token
until those exist (`006` T037). Every adapter declares its entry and checks the permit before any byte leaves the
service (004 FAM-P2); the gate token will satisfy `ProcessorPermit` as it is.
"""

from __future__ import annotations

from collections.abc import AsyncIterator, Sequence
from contextlib import AbstractContextManager
from dataclasses import dataclass
from typing import Protocol

from ..domain.audio import AudioSegment
from ..domain.connection import Transcript
from ..domain.recognition import Recognition
from ..domain.speech import VerifiedSpeech


@dataclass(frozen=True)
class ProcessorEntry:
    """Where a child's data goes when an adapter calls its vendor (004 FAM-D11, 009 PLT-D13)."""

    processor: str
    legal_entity: str
    region: str
    endpoints: tuple[str, ...]
    purpose: str
    data_categories: tuple[str, ...]


class ProcessorPermit(Protocol):
    def permits(self, entry: ProcessorEntry) -> bool: ...


class SpeechError(Exception):
    """Base of the speech adapters' typed failures; the caller falls back (tap-to-talk, pre-approved lines)."""


class ProcessorNotPermitted(SpeechError):
    """The consent in force does not permit this processor. Nothing was sent."""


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
    async def recognize(
        self, pcm16: bytes, *, sample_rate: int, language: str, permit: ProcessorPermit, keyterms: Sequence[str] = ()
    ) -> Recognition:
        """`keyterms` bias the vendor where it can; `Recognition.biased` says whether it did."""


class Synthesizer(Protocol):
    """Accepts only `VerifiedSpeech` (TUT-P1; constitution, Testing Requirements, Architecture)."""

    def stream(self, speech: VerifiedSpeech, *, permit: ProcessorPermit) -> AsyncIterator[bytes]: ...

    async def synthesize(self, speech: VerifiedSpeech, *, permit: ProcessorPermit) -> bytes: ...


class TabletPort(Protocol):
    """The child's tablet over the WebSocket (voice-protocol.md): what the gateway sends it."""

    async def send_state(self, state: str) -> None: ...

    async def send_audio(self, chunk: bytes) -> None: ...

    async def close(self, reason: str) -> None: ...


class TutoringChannel(Protocol):
    """The authenticated internal channel to `001-tutoring` (voice-protocol.md): deliveries are at least once."""

    async def send_transcript(
        self, *, session_id: str, connection_id: str, epoch: int, utterance_id: str, transcript: Transcript
    ) -> None: ...


@dataclass(frozen=True)
class GateToken:
    """The part of `004-family`'s gate token that the voice context reads (FAM-D9)."""

    consent_granted: bool
    scopes: frozenset[str]
    consent_epoch: int


class AudioGate(Protocol):
    def transaction(self) -> AbstractContextManager[GateToken]:
        """A transaction holding the child gate's share lock: a revocation, which takes the exclusive lock, either
        commits before it or waits for it (FAM-P1). The token is valid only inside the block."""


class ObjectStore(Protocol):
    def put(self, key: str, data: bytes, *, expires_in_days: int) -> None: ...


class AudioNotPermitted(Exception):
    """The child's `audio` scope is not granted at this moment: nothing was written (VOX-I3)."""


class AudioSink(Protocol):
    def write(self, segment: AudioSegment) -> None: ...


class AuthFailed(Exception):
    """The tablet's session token is not valid (expired, forged or for another service)."""


class SessionVerifier(Protocol):
    def verify(self, token: str) -> str:
        """The session id the API minted `token` for; raises `AuthFailed` otherwise."""


class Vad(Protocol):
    """A voice activity detector, one per connection (it may keep state between chunks)."""

    def is_speech(self, pcm16: bytes) -> bool:
        """Whether this chunk (a whole number of 10 ms of 16 kHz 16-bit mono audio) holds speech."""


class TabletTransport(Protocol):
    """The tablet's WebSocket as the gateway sees it."""

    async def send_text(self, text: str) -> None: ...

    async def send_bytes(self, data: bytes) -> None: ...

    async def close(self) -> None: ...


class TutoringLink(Protocol):
    """The authenticated internal channel to `001-tutoring`, one text frame at a time (voice-protocol.md)."""

    async def send(self, text: str) -> None: ...
