"""Ports of the room connection (006-voice contracts/room-protocol.md, VOX-D22, VOX-D27, VOX-D29, FAC-P3).

The conference platform, the diarizer, the echo reference, the second-voice check, the recognizer and the outbound voice are ports with
fakes (`voice.adapters.room_fake`); no vendor is called here. The transport is audio only: it has no frame handler and no type for any
other kind of track, and a `TrackSubscription` can be made only for a track whose kind, as the platform itself reports it, is audio.
"""

from __future__ import annotations

from collections.abc import Iterator, Mapping, Sequence
from contextlib import AbstractContextManager
from dataclasses import dataclass
from typing import Protocol

from arkacademy.family.contracts import GateToken

from ..domain.attribution import Diarization
from ..domain.connection import Transcript
from ..domain.echo import Interval
from ..domain.room import RosterEntry
from ..domain.speech import SpeakMessage, VerifiedSpeech

AUDIO = "audio"  # the one kind of track a room connection subscribes to


class NotAnAudioTrack(Exception):
    """A subscription was asked for a track that the platform does not describe as audio. Nothing was subscribed."""


@dataclass(frozen=True)
class RoomRef:
    class_id: str
    room_id: str


@dataclass(frozen=True)
class RoomCredential:
    """What the platform accepts for this room: audio-subscribe-only grants minted per room by `009`. Never logged."""

    token: str

    def __repr__(self) -> str:
        return "RoomCredential(...)"


@dataclass(frozen=True)
class TrackDescription:
    """A published track as the platform describes it: its kind is the platform's own word, never ours."""

    track_id: str
    kind: str
    identity: str


@dataclass(frozen=True)
class TrackSubscription:
    """A request to receive one track. It exists only for an audio track (FAC-P3): `of` refuses every other kind."""

    track_id: str

    @classmethod
    def of(cls, description: TrackDescription) -> TrackSubscription:
        if description.kind != AUDIO:
            raise NotAnAudioTrack("only audio tracks are subscribed")
        return cls(description.track_id)


@dataclass(frozen=True)
class ParticipantJoined:
    identity: str


@dataclass(frozen=True)
class ParticipantLeft:
    identity: str


@dataclass(frozen=True)
class TrackPublished:
    description: TrackDescription


@dataclass(frozen=True)
class TrackEnded:
    track_id: str


@dataclass(frozen=True)
class AudioFrame:
    track_id: str
    pcm16: bytes  # a whole number of 10 ms of 16 kHz 16-bit mono audio
    at: int  # milliseconds on the connection's monotonic clock

    def __repr__(self) -> str:
        return f"AudioFrame(track={self.track_id!r}, bytes={len(self.pcm16)}, at={self.at})"


TransportEvent = ParticipantJoined | ParticipantLeft | TrackPublished | TrackEnded | AudioFrame


class RoomSession(Protocol):
    def close(self) -> None: ...


class RoomTransport(Protocol):
    """The anti-corruption layer to the conference platform: audio only."""

    def join(self, room: RoomRef, credential: RoomCredential) -> RoomSession: ...

    def subscribe(self, track: TrackSubscription) -> None: ...

    def unsubscribe(self, track_id: str) -> None: ...

    def publish_audio(self, stream_id: str, pcm: bytes) -> None:
        """Lumi's one outbound track, paced by the room connection; a chunk of a stale stream is refused at the sink."""

    def events(self) -> Iterator[TransportEvent]: ...


@dataclass(frozen=True)
class DiarizationFailure:
    """The diarizer could not answer: the segment is unattributed, never guessed (VOX-D27)."""

    reason: str


class Diarizer(Protocol):
    config_hash: str

    def segment(self, track_id: str, pcm: bytes) -> Diarization | DiarizationFailure: ...


class EchoReference(Protocol):
    """Scores a segment against the exact PCM that was sent to the room (VOX-I6 A5): 1 is Lumi's voice returning, 0 is not."""

    def score(self, segment: bytes, outbound: bytes, overlap: Interval) -> float: ...


class SecondVoiceCheck(Protocol):
    def probability(self, track_id: str, pcm: bytes) -> float:
        """The probability that another voice is on an own-device track (VOX-D24)."""


class RoomRecognizer(Protocol):
    """Recognition of a room track. The real one asks for the tokens of every child the track may carry before it sends a byte
    (`004` FAM-D32, `permits_all`); a track that may carry a guest or a non-permitting child is not sent (FR-VOX-11): `None`."""

    def recognize(self, track_id: str, pcm16: bytes, holders: tuple[str, ...]) -> Transcript | None: ...


class RoomVoice(Protocol):
    """The synthesized audio of verified speech, 16 kHz 16-bit mono (the real one takes the class-speech permit)."""

    def render(self, speech: VerifiedSpeech) -> bytes: ...


class RoomClock(Protocol):
    def now_ms(self) -> int: ...


class RoomLink(Protocol):
    """Gateway to runner (`011`): what the room connection reports (contracts/room-protocol.md). At least once for `speech_observed`."""

    def room_opened(self, room_connection_id: str, epoch: int) -> None: ...

    def speech_observed(self, message: Mapping[str, object]) -> None: ...

    def floor_event(self, message: Mapping[str, object]) -> None: ...

    def speech_ended(self, room_id: str, event_id: str, outcome: str) -> None: ...

    def room_closed(self, room_connection_id: str, reason: str) -> None: ...


class ClassAudioGate(Protocol):
    """`004`'s class audio gate for room audio (FAM-D29, FAM-D32): one transaction that holds the share lock of every named child's gate
    row, taken in ascending id order, and yields one token per child. The multi-child variant of `AudioGate`, which `004` builds; until
    it exists the tests use a fake with the same lock semantics."""

    def transaction(self, child_ids: Sequence[str]) -> AbstractContextManager[tuple[GateToken, ...]]: ...


__all__ = [
    "AUDIO",
    "AudioFrame",
    "ClassAudioGate",
    "DiarizationFailure",
    "Diarizer",
    "EchoReference",
    "NotAnAudioTrack",
    "ParticipantJoined",
    "ParticipantLeft",
    "RoomClock",
    "RoomCredential",
    "RoomLink",
    "RoomRecognizer",
    "RoomRef",
    "RoomSession",
    "RoomTransport",
    "RoomVoice",
    "RosterEntry",
    "SecondVoiceCheck",
    "SpeakMessage",
    "TrackDescription",
    "TrackEnded",
    "TrackPublished",
    "TrackSubscription",
    "TransportEvent",
]
