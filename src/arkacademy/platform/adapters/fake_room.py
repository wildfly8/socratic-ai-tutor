"""The reference room: a fake conference with scripted participants and a virtual clock (specs/009-platform FR-PLT-16, PLT-D28; T062).

`FakeRoomTransport` implements `application.room.RoomTransport` for every test of `006-voice`, `011-facilitation` and `007`'s reference
room harness.
Nothing is real: the participants, their tracks and their frames are a script, time is a `ManualClock`, and what Lumi says is recorded as
a hash and
a length, never as text.

What it can be made to do, each a method: a participant joins, leaves or publishes a track (`join_participant`, `leave_participant`,
`publish_track`); two speak at once (`overlap`); Lumi's own voice comes back as a track (`echo`, from the participant `ECHO_PARTICIPANT`,
whose
`ActiveSpeaker` hint is never a child); a track is lost (`lose_track`), the room is (`lose_room`) or the teacher's console is
(`lose_console`: the room goes
on and `console_connected` is False, which is what `011`'s heartbeat reads).

**Audio only.** A script may hold a video track, as a recorded session of a real conference does. The fake treats it as the edge does: it
is ignored and
counted (`ignored_tracks`, and the metric `room.track_ignored` when given telemetry), never announced by `audio_tracks`, and `read` of it
is a `TrackLost`.
`video_frames_offered` says how many frames the script held and `video_frames_delivered` is zero in every run, which is the test of
FR-PLT-16.

Speech is a timeline on the virtual clock: `speak` starts at `now`, the first audio is heard `first_audio_ms` later, the utterance lasts
`speak_ms`, and
a cut (or `yield_floor`) leaves the voice audible for `cut_ms` more while the outbound buffer drains: `silent_at_ms` is when it is silent.
"""

from __future__ import annotations

import asyncio
from collections.abc import AsyncIterator, Sequence
from dataclasses import dataclass, field

from arkacademy.shared.clock import ManualClock

from ..application.room import Speakable
from ..application.telemetry import Telemetry
from ..domain.room_transport import (
    FACILITATOR,
    ActiveSpeaker,
    AudioFrame,
    DeviceGroup,
    ParticipantJoined,
    ParticipantLeft,
    RoomLost,
    RoomRef,
    SpeakFailed,
    TrackEnded,
    TrackEvent,
    TrackKind,
    TrackLost,
    TrackPublished,
    admit,
)

__all__ = ["ECHO_PARTICIPANT", "FakeParticipant", "FakeRoomConnection", "FakeRoomTransport", "FakeSpeakHandle", "FakeTrack"]

ECHO_PARTICIPANT = "lumi-echo"
_END = object()


@dataclass(frozen=True)
class FakeTrack:
    track: str
    kind: TrackKind
    frames: tuple[bytes, ...] = ()


@dataclass(frozen=True)
class FakeParticipant:
    participant: str
    device_group: DeviceGroup
    tracks: tuple[FakeTrack, ...] = ()


@dataclass
class FakeSpeakHandle:
    """Lumi's voice on the virtual clock. Times are milliseconds on the clock's monotonic scale."""

    clock: ManualClock
    started_ms: float
    first_audio_ms: float
    ends_ms: float
    drain_ms: float = 250.0
    cut_at_ms: float | None = None
    silent_at_ms: float = field(init=False)

    def __post_init__(self) -> None:
        self.silent_at_ms = self.ends_ms

    @property
    def active(self) -> bool:
        return self.clock.monotonic() * 1000.0 < self.silent_at_ms

    def cut(self, drain_ms: float | None = None) -> None:
        """Stop speaking: audible for the outbound buffer's drain time more (`drain_ms`, the transport's `cut_ms`), unless it ends
        sooner."""
        now = self.clock.monotonic() * 1000.0
        if self.cut_at_ms is None and now < self.ends_ms:
            self.cut_at_ms = now
            self.silent_at_ms = min(self.ends_ms, now + (self.drain_ms if drain_ms is None else drain_ms))

    def stop(self) -> None:
        """The room is gone or Lumi has left: the voice is silent at once, whatever the buffer held."""
        self.silent_at_ms = min(self.silent_at_ms, self.clock.monotonic() * 1000.0)


class FakeRoomTransport:
    def __init__(
        self,
        clock: ManualClock,
        participants: Sequence[FakeParticipant] = (),
        *,
        telemetry: Telemetry | None = None,
        first_audio_ms: float = 120.0,
        speak_ms: float = 2000.0,
        cut_ms: float = 250.0,
    ) -> None:
        self.clock = clock
        self.first_audio_ms, self.speak_ms, self.cut_ms = first_audio_ms, speak_ms, cut_ms
        self._telemetry = telemetry
        self._script = list(participants)
        self.connection: FakeRoomConnection | None = None
        self.joins: list[tuple[RoomRef, str]] = []

    def join(self, room: RoomRef, role: str) -> FakeRoomConnection | RoomLost:
        if role != FACILITATOR:
            raise ValueError("Lumi joins a room as the facilitator and in no other role")
        self.joins.append((room, role))
        if self.connection is not None:
            return RoomLost("already_joined") if not self.connection.lost else RoomLost("room_lost")
        self.connection = FakeRoomConnection(self, room, self._script)
        return self.connection


class FakeRoomConnection:
    def __init__(self, transport: FakeRoomTransport, room: RoomRef, script: Sequence[FakeParticipant]) -> None:
        self._transport, self.room = transport, room
        self._telemetry = transport._telemetry
        self.lost = False
        self.left = False
        self.console_connected = True
        self.ignored_tracks = 0
        self.frames_delivered = 0
        self.video_frames_offered = 0
        self.video_frames_delivered = 0
        self.spoken: list[tuple[str, int]] = []  # (the utterance's hash, when it started in ms): never the text
        self.yields: list[float] = []  # when each floor yield was asked, in ms
        self._events: asyncio.Queue[object] = asyncio.Queue()
        self._tracks: dict[str, tuple[FakeTrack, DeviceGroup]] = {}
        self._lost_tracks: set[str] = set()
        self._ignored: set[str] = set()
        self._voice: FakeSpeakHandle | None = None
        for participant in script:
            self.join_participant(participant)

    # -- the port ------------------------------------------------------------------------------------------------------------

    async def audio_tracks(self) -> AsyncIterator[TrackEvent]:
        while True:
            event = await self._events.get()
            if event is _END:
                return
            assert not isinstance(event, str)
            yield event  # type: ignore[misc]

    async def read(self, track: str) -> AsyncIterator[AudioFrame | TrackLost]:
        if self.lost:
            yield TrackLost(track, "room_lost")
            return
        found = self._tracks.get(track)
        if track in self._lost_tracks:
            yield TrackLost(track, "track_lost")
            return
        if track in self._ignored:  # a track that is not audio was ignored at the edge: there is nothing to read
            yield TrackLost(track, "not_audio")
            return
        if found is None:
            yield TrackLost(track, "unknown_track")
            return
        for seq, pcm in enumerate(found[0].frames):
            self.frames_delivered += 1
            yield AudioFrame(track, seq, self._transport.clock.monotonic() * 1000.0, pcm)

    def speak(self, utterance: Speakable, room: str) -> FakeSpeakHandle | SpeakFailed:
        if self.lost:
            return SpeakFailed("room_lost")
        if self.left:
            return SpeakFailed("not_joined")
        if room != self.room.room_id:
            return SpeakFailed("unknown_room")
        if self._voice is not None and self._voice.active:
            return SpeakFailed("already_speaking")  # one outbound voice per room
        transport = self._transport
        now = transport.clock.monotonic() * 1000.0
        self._voice = FakeSpeakHandle(
            transport.clock, now, now + transport.first_audio_ms, now + transport.first_audio_ms + transport.speak_ms, transport.cut_ms)
        self.spoken.append((utterance.text_hash, int(now)))
        return self._voice

    def yield_floor(self, room: str) -> None:
        """Stops speaking at once: Lumi is silent once the outbound buffer has drained (`cut_ms`)."""
        self.yields.append(self._transport.clock.monotonic() * 1000.0)
        if self._voice is not None and room == self.room.room_id:
            self._voice.cut()

    def leave(self) -> None:
        self.left = True
        if self._voice is not None:
            self._voice.stop()
        self._events.put_nowait(_END)

    # -- the script: what the room does --------------------------------------------------------------------------------------

    def join_participant(self, participant: FakeParticipant) -> None:
        self._events.put_nowait(ParticipantJoined(participant.participant))
        for track in participant.tracks:
            self.publish_track(participant.participant, track, participant.device_group)

    def leave_participant(self, participant: str) -> None:
        self._events.put_nowait(ParticipantLeft(participant))

    def publish_track(self, participant: str, track: FakeTrack, device_group: DeviceGroup) -> None:
        """A participant publishes a track. Only audio is announced; anything else is ignored at the edge and counted."""
        if track.kind is TrackKind.VIDEO:
            self.video_frames_offered += len(track.frames)
        if not admit(track.kind):
            self.ignored_tracks += 1
            self._ignored.add(track.track)
            if self._telemetry is not None:
                self._telemetry.count("room.track_ignored", self._telemetry.attrs(class_id=self.room.class_id, room_id=self.room.room_id))
            return
        self._tracks[track.track] = (track, device_group)
        self._events.put_nowait(TrackPublished(participant, track.track, device_group))

    def overlap(self, first: str, second: str) -> None:
        """Two participants speak at once: two hints in the same instant, never an attribution."""
        self._events.put_nowait(ActiveSpeaker(first))
        self._events.put_nowait(ActiveSpeaker(second))

    def echo(self) -> None:
        """Lumi's own voice comes back through the room as a speaker (`ECHO_PARTICIPANT`); it is not a child."""
        self._events.put_nowait(ActiveSpeaker(ECHO_PARTICIPANT))

    def lose_track(self, track: str) -> None:
        self._lost_tracks.add(track)
        self._events.put_nowait(TrackEnded(track))

    def lose_room(self) -> None:
        """The connection to the room is gone: every call is a typed failure from now on and the event stream ends."""
        self.lost = True
        if self._voice is not None:
            self._voice.stop()
        self._events.put_nowait(_END)

    def lose_console(self) -> None:
        """The teacher's console is gone; the room is not. `011` hands back (FAC-P4)."""
        self.console_connected = False
