"""The contract of the room transport port (specs/009-platform contracts/room-transport.md, FR-PLT-16, PLT-D28): what every adapter does, run on the
reference implementation (`FakeRoomTransport`). A real adapter (PLT-Q13: the owner names the conference platform) joins `ADAPTERS` and must pass the
same tests; until then there is none. Synthetic data only: the participants, the frames (a few bytes) and the utterances (a hash) are invented."""

from __future__ import annotations

import asyncio
import inspect
from collections.abc import Callable
from typing import Any

import pytest

from arkacademy.platform.adapters.exporters import InMemoryExporter
from arkacademy.platform.adapters.fake_room import ECHO_PARTICIPANT, FakeParticipant, FakeRoomConnection, FakeRoomTransport, FakeTrack
from arkacademy.platform.adapters.room_harness import FakeUtterance
from arkacademy.platform.application import room as room_port
from arkacademy.platform.application.telemetry import Telemetry
from arkacademy.platform.domain.room_transport import (
    ActiveSpeaker,
    AudioFrame,
    DeviceGroup,
    ParticipantJoined,
    ParticipantLeft,
    RoomLost,
    RoomRef,
    SpeakFailed,
    TrackEnded,
    TrackKind,
    TrackLost,
    TrackPublished,
)
from arkacademy.shared.clock import ManualClock

ROOM = RoomRef("class-1", "room-1")
OWN_A1, OWN_A2 = DeviceGroup("dev-a1", ("child-a1",)), DeviceGroup("dev-a2", ("child-a2",))
SHARED = DeviceGroup("mic-1", ("child-b1", "child-c1"))
CAMERA_FRAMES = tuple(bytes([n]) * 8 for n in range(5))


def cast() -> list[FakeParticipant]:
    """Two children on their own devices (audio and a camera each, as a recorded conference session holds), two on one shared microphone, a teacher."""
    return [
        FakeParticipant("child-a1", OWN_A1, (FakeTrack("audio-a1", TrackKind.AUDIO, (b"\x01\x01", b"\x01\x02")), FakeTrack("video-a1", TrackKind.VIDEO, CAMERA_FRAMES))),
        FakeParticipant("child-a2", OWN_A2, (FakeTrack("audio-a2", TrackKind.AUDIO, (b"\x02\x01",)), FakeTrack("video-a2", TrackKind.VIDEO, CAMERA_FRAMES))),
        FakeParticipant("mic-room", SHARED, (FakeTrack("audio-mic", TrackKind.AUDIO, (b"\x03\x01",)), FakeTrack("data-1", TrackKind.DATA, (b"x",)))),
        FakeParticipant("teacher-1", DeviceGroup("dev-t1", ("teacher-1",)), (FakeTrack("audio-t1", TrackKind.AUDIO, (b"\x04\x01",)),)),
    ]


def fake(clock: ManualClock, telemetry: Telemetry | None = None) -> FakeRoomTransport:
    return FakeRoomTransport(clock, cast(), telemetry=telemetry)


ADAPTERS: list[Callable[[ManualClock], Any]] = [fake]


@pytest.fixture(params=ADAPTERS, ids=lambda f: f.__name__)
def make(request: pytest.FixtureRequest) -> Callable[[ManualClock], Any]:
    return request.param  # type: ignore[no-any-return]


def joined(make: Callable[[ManualClock], Any]) -> tuple[FakeRoomConnection, ManualClock]:
    clock = ManualClock()
    connection = make(clock).join(ROOM, "facilitator")
    assert not isinstance(connection, RoomLost)
    return connection, clock


async def events(connection: FakeRoomConnection, n: int) -> list[Any]:
    got = []
    async for event in connection.audio_tracks():
        got.append(event)
        if len(got) == n:
            break
    return got


async def frames(connection: FakeRoomConnection, track: str) -> list[Any]:
    return [item async for item in connection.read(track)]


# --- audio only, structurally ---------------------------------------------------------------------------------------------------------


def test_the_port_has_no_method_that_subscribes_to_or_reads_a_video_track() -> None:
    for protocol in (room_port.RoomTransport, room_port.RoomConnection):
        names = {name for name, _ in inspect.getmembers(protocol, callable) if not name.startswith("_")}
        assert not [name for name in names if "video" in name or "camera" in name or "frame_of" in name]
    assert {name for name, _ in inspect.getmembers(room_port.RoomConnection, callable) if not name.startswith("_")} == {
        "audio_tracks", "read", "speak", "yield_floor", "leave"}
    assert {name for name, _ in inspect.getmembers(room_port.RoomTransport, callable) if not name.startswith("_")} == {"join"}
    for name in ("read", "audio_tracks"):  # no option of a kind, a codec or a stream selects anything but audio
        assert "kind" not in inspect.signature(getattr(room_port.RoomConnection, name)).parameters
    assert list(inspect.signature(room_port.RoomConnection.read).parameters) == ["self", "track"]


def test_a_video_bearing_session_delivers_no_frame_and_the_tracks_are_counted_at_the_edge(make: Callable[[ManualClock], Any]) -> None:
    exporter = InMemoryExporter()
    clock = ManualClock()
    transport = make(clock) if make is not fake else fake(clock, Telemetry(exporter, clock, strict=True))
    connection = transport.join(ROOM, "facilitator")
    assert not isinstance(connection, RoomLost)

    async def listen() -> tuple[list[Any], list[Any]]:
        announced = await events(connection, 8)  # four participants and the four audio tracks
        read = [item for track in ("audio-a1", "audio-a2", "audio-mic", "audio-t1", "video-a1", "video-a2", "data-1") for item in await frames(connection, track)]
        return announced, read

    announced, read = asyncio.run(listen())
    published = [e for e in announced if isinstance(e, TrackPublished)]
    assert {e.track for e in published} == {"audio-a1", "audio-a2", "audio-mic", "audio-t1"}
    assert not [item for item in read if isinstance(item, AudioFrame) and item.track.startswith(("video", "data"))]
    assert {item.track for item in read if isinstance(item, TrackLost)} == {"video-a1", "video-a2", "data-1"}
    assert all(item.code == "not_audio" for item in read if isinstance(item, TrackLost))
    assert connection.video_frames_delivered == 0 and connection.video_frames_offered == 10
    assert connection.ignored_tracks == 3 and connection.frames_delivered == 5
    counted = [r for r in exporter.records if getattr(r, "name", "") == "room.track_ignored"]
    assert len(counted) == 3


def test_a_track_published_later_is_admitted_or_ignored_the_same_way(make: Callable[[ManualClock], Any]) -> None:
    connection, _ = joined(make)
    connection.publish_track("child-a1", FakeTrack("screen-1", TrackKind.VIDEO, (b"1", b"2")), OWN_A1)
    connection.publish_track("child-a1", FakeTrack("audio-a1b", TrackKind.AUDIO, (b"9",)), OWN_A1)
    assert connection.ignored_tracks == 4 and connection.video_frames_offered == 12  # the script's three and this video track
    assert asyncio.run(frames(connection, "audio-a1b"))[0].pcm == b"9"
    assert asyncio.run(frames(connection, "screen-1")) == [TrackLost("screen-1", "not_audio")]


# --- joining and the participants ----------------------------------------------------------------------------------------------------------


def test_lumi_joins_as_the_facilitator_and_in_no_other_role(make: Callable[[ManualClock], Any]) -> None:
    transport = make(ManualClock())
    for role in ("teacher", "participant", "observer", "", "Facilitator"):
        with pytest.raises(ValueError, match="^Lumi joins a room as the facilitator and in no other role$"):
            transport.join(ROOM, role)
    assert transport.join(ROOM, "facilitator") is not None


def test_a_second_join_of_the_same_room_is_refused_as_a_typed_result(make: Callable[[ManualClock], Any]) -> None:
    clock = ManualClock()
    transport = make(clock)
    first = transport.join(ROOM, "facilitator")
    assert transport.join(ROOM, "facilitator") == RoomLost("already_joined")
    first.lose_room()
    assert transport.join(ROOM, "facilitator") == RoomLost("room_lost")


def test_the_participants_and_the_audio_tracks_with_their_device_groups_are_announced(make: Callable[[ManualClock], Any]) -> None:
    connection, _ = joined(make)
    got = asyncio.run(events(connection, 8))
    assert [e.participant for e in got if isinstance(e, ParticipantJoined)] == ["child-a1", "child-a2", "mic-room", "teacher-1"]
    published = {e.track: (e.participant, e.device_group) for e in got if isinstance(e, TrackPublished)}
    assert published == {"audio-a1": ("child-a1", OWN_A1), "audio-a2": ("child-a2", OWN_A2), "audio-mic": ("mic-room", SHARED),
                         "audio-t1": ("teacher-1", DeviceGroup("dev-t1", ("teacher-1",)))}
    assert published["audio-mic"][1].shared and not published["audio-a1"][1].shared
    assert len(got) == 8


def test_participants_come_and_go_and_a_lost_track_ends(make: Callable[[ManualClock], Any]) -> None:
    connection, _ = joined(make)
    asyncio.run(events(connection, 8))
    connection.join_participant(FakeParticipant("child-d1", DeviceGroup("dev-d1", ("child-d1",)), (FakeTrack("audio-d1", TrackKind.AUDIO, (b"4",)),)))
    connection.leave_participant("child-a2")
    connection.lose_track("audio-a1")
    got = asyncio.run(events(connection, 4))
    assert got == [ParticipantJoined("child-d1"), TrackPublished("child-d1", "audio-d1", DeviceGroup("dev-d1", ("child-d1",))),
                   ParticipantLeft("child-a2"), TrackEnded("audio-a1")]
    assert asyncio.run(frames(connection, "audio-a1")) == [TrackLost("audio-a1", "track_lost")]
    assert asyncio.run(frames(connection, "audio-a2"))[0].pcm == b"\x02\x01"


def test_overlap_and_echo_are_hints_and_never_attribution(make: Callable[[ManualClock], Any]) -> None:
    connection, _ = joined(make)
    asyncio.run(events(connection, 8))
    connection.overlap("child-a1", "child-a2")
    connection.echo()
    got = asyncio.run(events(connection, 3))
    assert got == [ActiveSpeaker("child-a1"), ActiveSpeaker("child-a2"), ActiveSpeaker(ECHO_PARTICIPANT)]
    assert ECHO_PARTICIPANT not in {"child-a1", "child-a2", "mic-room", "teacher-1"}


def test_reading_a_track_gives_its_frames_in_order_on_the_virtual_clock(make: Callable[[ManualClock], Any]) -> None:
    connection, clock = joined(make)
    clock.advance(2.0)
    items = asyncio.run(frames(connection, "audio-a1"))
    assert [(f.track, f.seq, f.pcm, f.at_ms) for f in items] == [("audio-a1", 0, b"\x01\x01", 2000.0), ("audio-a1", 1, b"\x01\x02", 2000.0)]
    assert asyncio.run(frames(connection, "nope-1")) == [TrackLost("nope-1", "unknown_track")]


# --- the one outbound voice ------------------------------------------------------------------------------------------------------------------


def test_one_outbound_voice_per_room_and_a_second_utterance_waits_for_the_first(make: Callable[[ManualClock], Any]) -> None:
    connection, clock = joined(make)
    first = connection.speak(FakeUtterance("a" * 64), "room-1")
    assert not isinstance(first, SpeakFailed) and first.active
    assert connection.speak(FakeUtterance("b" * 64), "room-1") == SpeakFailed("already_speaking")
    clock.advance(10.0)
    assert not first.active
    assert not isinstance(connection.speak(FakeUtterance("c" * 64), "room-1"), SpeakFailed)
    assert [h for h, _ in connection.spoken] == ["a" * 64, "c" * 64]  # hashes only: the text is never held


def test_speaking_to_another_room_or_after_leaving_or_in_a_lost_room_is_a_typed_failure(make: Callable[[ManualClock], Any]) -> None:
    connection, _ = joined(make)
    assert connection.speak(FakeUtterance("a" * 64), "room-9") == SpeakFailed("unknown_room")
    other, _ = joined(make)
    other.lose_room()
    assert other.speak(FakeUtterance("a" * 64), "room-1") == SpeakFailed("room_lost")
    assert asyncio.run(frames(other, "audio-a1")) == [TrackLost("audio-a1", "room_lost")]
    gone, _ = joined(make)
    gone.leave()
    assert gone.speak(FakeUtterance("a" * 64), "room-1") == SpeakFailed("not_joined")


def test_yielding_the_floor_silences_lumi_within_the_bound_and_a_cut_handle_does_too(make: Callable[[ManualClock], Any]) -> None:
    connection, clock = joined(make)
    handle = connection.speak(FakeUtterance("a" * 64), "room-1")
    assert not isinstance(handle, SpeakFailed)
    clock.advance(0.6)
    asked = clock.monotonic() * 1000.0
    connection.yield_floor("room-1")
    assert handle.silent_at_ms - asked <= 800 and handle.active
    clock.advance(0.3)
    assert not handle.active and connection.yields == [asked]
    again = connection.speak(FakeUtterance("b" * 64), "room-1")
    assert not isinstance(again, SpeakFailed)
    clock.advance(0.2)
    again.cut()
    assert again.silent_at_ms - clock.monotonic() * 1000.0 <= 800
    connection.yield_floor("room-9")  # another room: nothing to stop
    connection.leave()
    assert not again.active


# --- failures ---------------------------------------------------------------------------------------------------------------------------------


def test_a_lost_room_ends_the_event_stream_and_every_call_is_a_typed_result(make: Callable[[ManualClock], Any]) -> None:
    connection, _ = joined(make)
    connection.lose_room()

    async def drain() -> list[Any]:
        return [e async for e in connection.audio_tracks()]

    assert len(asyncio.run(drain())) == 8 and connection.lost


def test_a_lost_console_leaves_the_room_and_says_so(make: Callable[[ManualClock], Any]) -> None:
    connection, _ = joined(make)
    assert connection.console_connected
    connection.lose_console()
    assert not connection.console_connected and not connection.lost
    assert not isinstance(connection.speak(FakeUtterance("a" * 64), "room-1"), SpeakFailed)


def test_leaving_ends_the_event_stream(make: Callable[[ManualClock], Any]) -> None:
    connection, _ = joined(make)
    connection.leave()

    async def drain() -> int:
        return len([e async for e in connection.audio_tracks()])

    assert asyncio.run(drain()) == 8 and connection.left
