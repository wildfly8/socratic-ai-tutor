"""The gateway's room on the LiveKit server, over a fake of the SDK (006-voice VOX-D22, VOX-D26, VOX-I1, T107b).

The contract that every `ClientTransport` adapter passes is `tests/contract/voice/test_client_transport.py` (the LiveKit adapter is one of
its three). This file is what only the wrapper has: the re-chunking into whole 10 ms frames, the gateway's own participant never reported,
a token's claims read from the room's metadata, the data flushed before a removal, a track for each learner and the permissions that keep
them apart, a barge-in, the permit at the door, and the SDK missing.
"""

from __future__ import annotations

import asyncio
import json
import sys
import time
from typing import Any

import pytest
from hypothesis import given
from hypothesis import strategies as st

from socratic_ai_tutor.voice.adapters.speech_processors import LIVEKIT_ENTRY, guard_for
from socratic_ai_tutor.voice.adapters.transport_livekit import (
    DATA_TOPIC,
    FRAME_BYTES,
    MAX_CHUNK_FRAMES,
    FrameChunker,
    LiveKitRoom,
    LiveKitRoomOptions,
)
from socratic_ai_tutor.voice.application.ports import ProcessorNotPermitted, SpeechUnavailable
from tests.contract.voice.transport_harness import hello, open_learner, states
from tests.fakes_livekit import CAMERA, CONFIG, MICROPHONE, AudioFrame, Permissions, livekit_adapter, permit_source
from tests.fakes_speech import sync
from tests.integration.voice.gateway_rig import eventually

GUARD = guard_for(LIVEKIT_ENTRY, endpoints=LIVEKIT_ENTRY.endpoints, region=LIVEKIT_ENTRY.region)


def frames_of(size: int, count: int = 1) -> bytes:
    return bytes((i * 7) % 251 for i in range(size * count))


# --- FrameChunker ------------------------------------------------------------------------------------------------------------


def test_the_chunker_makes_whole_frames_and_keeps_the_rest() -> None:
    chunker = FrameChunker()
    assert chunker.push(b"\x01" * 100) == [] and chunker.pending == 100
    (chunk,) = chunker.push(b"\x02" * (FRAME_BYTES * 2))
    assert len(chunk) == 2 * FRAME_BYTES and chunker.pending == 100 and chunk[:100] == b"\x01" * 100


def test_a_chunk_is_at_most_a_hundred_frames() -> None:
    chunks = FrameChunker().push(b"\x00" * (FRAME_BYTES * (MAX_CHUNK_FRAMES * 2 + 3)))
    assert [len(c) // FRAME_BYTES for c in chunks] == [MAX_CHUNK_FRAMES, MAX_CHUNK_FRAMES, 3]


def test_the_tail_is_padded_with_silence_to_a_whole_frame_and_taken_once() -> None:
    chunker = FrameChunker()
    assert chunker.take_padded() is None
    chunker.push(b"\x07" * 10)
    frame = chunker.take_padded()
    assert frame == b"\x07" * 10 + b"\x00" * (FRAME_BYTES - 10) and chunker.pending == 0 and chunker.take_padded() is None


def test_reset_forgets_what_was_held_back() -> None:
    chunker = FrameChunker()
    chunker.push(b"\x01" * 50)
    chunker.reset()
    assert chunker.pending == 0 and chunker.take_padded() is None


@given(st.lists(st.integers(0, 4000), max_size=12))
def test_whatever_the_cuts_no_byte_is_lost_or_reordered_and_every_chunk_is_whole_frames(sizes: list[int]) -> None:
    data = bytes(i % 251 for i in range(sum(sizes)))
    chunker, out, at = FrameChunker(), b"", 0
    for size in sizes:
        for chunk in chunker.push(data[at:at + size]):
            assert chunk and len(chunk) % FRAME_BYTES == 0 and len(chunk) <= MAX_CHUNK_FRAMES * FRAME_BYTES
            out += chunk
        at += size
    tail = chunker.take_padded()
    assert out + (tail or b"") == data + b"\x00" * (len(out) + (len(tail or b"")) - len(data))
    assert (out + (tail or b""))[:len(data)] == data and chunker.pending == 0 and (len(out) + len(tail or b"")) % FRAME_BYTES == 0


# --- audio from the learner --------------------------------------------------------------------------------------------------


@sync
async def test_odd_sized_frames_from_the_sdk_reach_the_bridge_as_whole_10ms_frames_and_none_is_lost() -> None:
    adapter = livekit_adapter()
    learner = await open_learner(adapter, "tok-1", "conn-1")
    room = adapter.rooms["session-1"]
    seen: list[bytes] = []
    original = room.bridge.on_audio

    async def spy(identity: str, pcm: bytes) -> None:
        seen.append(pcm)
        await original(identity, pcm)

    room.bridge.on_audio = spy  # type: ignore[method-assign]
    data = frames_of(FRAME_BYTES, 10)
    mic = learner.server.people[learner.identity].mic
    assert mic is not None
    for part in (data[:250], data[250:252], data[252:1100], data[1100:]):  # 125, 1, 424 and 1050 samples: never a whole 10 ms
        mic.track.queue.put_nowait(AudioFrame(part, 16_000, 1, len(part) // 2))
    await eventually(lambda: sum(len(c) for c in seen) == len(data))
    assert all(len(c) % FRAME_BYTES == 0 for c in seen) and b"".join(seen) == data  # every byte, in order, in whole frames


@sync
async def test_a_frame_that_is_not_16khz_mono_is_dropped_and_counted() -> None:
    adapter = livekit_adapter()
    learner = await open_learner(adapter, "tok-1", "conn-1")
    room = adapter.rooms["session-1"]
    before = room.bridge.foreign_messages
    mic = learner.server.people[learner.identity].mic
    assert mic is not None
    mic.track.queue.put_nowait(AudioFrame(b"\x00" * 960, 48_000, 1, 480))
    await eventually(lambda: room.bridge.foreign_messages == before + 1)


# --- who is in the room ------------------------------------------------------------------------------------------------------


@sync
async def test_the_gateways_own_participant_is_never_reported_to_the_bridge() -> None:
    adapter = livekit_adapter()
    room = await adapter.room_of("session-1")
    server = adapter.sdk.server(room.name)
    server.join(room.identity)  # the room's events name the gateway's own identity
    await room.drain()
    assert room.bridge.refused == 0 and room.bridge.admitted(room.identity) is False and server.removals == []
    server.send_data(room.identity, b"{}")
    await room.drain()
    assert room.bridge.foreign_messages == 1


@pytest.mark.parametrize(
    ("label", "permissions", "metadata"),
    [
        ("camera", Permissions(can_publish_sources=[MICROPHONE, CAMERA]), None),
        ("every-source", Permissions(can_publish_sources=[]), None),
        ("hidden", Permissions(hidden=True), None),
        ("recorder", Permissions(recorder=True), None),
        ("agent", Permissions(agent=True), None),
        ("can-update-metadata", Permissions(can_update_metadata=True), None),
        ("no-metadata", Permissions(), ""),
        ("metadata-not-json", Permissions(), "{learner"),
        ("gateway-role", Permissions(), json.dumps({"v": 1, "role": "gateway", "room": "session-1", "session": "1", "ttl_s": 60.0})),
        ("another-session", Permissions(), json.dumps({"v": 1, "role": "learner", "room": "session-9", "session": "9", "ttl_s": 60.0})),
        ("too-long-lived", Permissions(), json.dumps({"v": 1, "role": "learner", "room": "session-1", "session": "1", "ttl_s": 86_400.0})),
    ],
)
@sync
async def test_a_participant_whose_claims_are_not_exactly_a_learners_is_refused_and_removed(label: str, permissions: Permissions, metadata: str | None) -> None:
    adapter = livekit_adapter()
    room = await adapter.room_of("session-1")
    server = adapter.sdk.server(room.name)
    server.join("someone", permissions=permissions, metadata=metadata)
    await room.drain()
    await eventually(lambda: server.removals == ["someone"])
    assert room.bridge.refused == 1 and not room.bridge.admitted("someone")


@sync
async def test_a_message_on_another_topic_or_from_nobody_is_dropped() -> None:
    adapter = livekit_adapter()
    learner = await open_learner(adapter, "tok-1", "conn-1")
    room = adapter.rooms["session-1"]
    before = room.bridge.foreign_messages
    learner.server.send_data(learner.identity, json.dumps({"type": "stop"}).encode(), topic="other")
    await room.drain()
    assert room.bridge.foreign_messages == before + 1
    packet = type("P", (), {"data": b"{}", "kind": 1, "participant": None, "topic": DATA_TOPIC})()
    room._room.emit("data_received", packet)
    await room.drain()
    assert room.bridge.foreign_messages == before + 2


# --- the tutor's voice: a track for each learner, and a barge-in -------------------------------------------------------------


@sync
async def test_each_learner_hears_its_own_track_and_the_room_denies_everything_else() -> None:
    adapter = livekit_adapter()
    room = await adapter.room_of("session-1")
    server = adapter.sdk.server(room.name)
    one, two = server.join("one"), server.join("two")
    await room.drain()
    assert server.subscription == (False, [])  # before any track exists: nobody may subscribe to anything
    await room.send_audio("one", b"\x01\x00" * 160)
    await room.send_audio("two", b"\x02\x00" * 160)
    assert server.subscription[0] is False and len(server.subscription[1]) == 2
    assert one.audio == [b"\x01\x00" * 160] and two.audio == [b"\x02\x00" * 160]  # not one frame of the other's


@sync
async def test_a_removed_learners_track_is_unpublished_and_the_permissions_are_rewritten_without_it() -> None:
    adapter = livekit_adapter()
    room = await adapter.room_of("session-1")
    server = adapter.sdk.server(room.name)
    server.join("one")
    await room.drain()
    await room.send_audio("one", b"\x01\x00" * 160)
    gateway = server.gateway_room.local_participant  # type: ignore[union-attr]
    assert len(gateway.published) == 1
    await room.remove("one")
    assert gateway.published == {} and server.subscription == (False, []) and server.removals == ["one"]


@sync
async def test_the_gateways_audio_is_re_chunked_into_whole_frames_and_the_tail_is_padded_after_a_wait() -> None:
    adapter = livekit_adapter()
    room = await adapter.room_of("session-1")
    server = adapter.sdk.server(room.name)
    server.join("one")
    await room.drain()
    await room.send_audio("one", b"\x05\x00" * 100)  # 200 bytes: less than a frame
    source = next(iter(server.gateway_room.local_participant.published.values())).source  # type: ignore[union-attr]
    assert source.frames == []
    await room.send_audio("one", b"\x06\x00" * 300)  # 600 more: 800 bytes, two whole frames and 160 over
    assert [len(f.data) for f in source.frames] == [FRAME_BYTES, FRAME_BYTES]
    assert all(f.sample_rate == 16_000 and f.num_channels == 1 and f.samples_per_channel == 160 for f in source.frames)
    await eventually(lambda: len(source.frames) == 3)
    assert source.frames[2].data == b"\x06\x00" * 80 + b"\x00" * 160  # the rest, padded with silence
    assert b"".join(f.data for f in source.frames).startswith(b"\x05\x00" * 100 + b"\x06\x00" * 300)


@sync
async def test_the_track_is_the_microphone_source_with_a_short_queue() -> None:
    adapter = livekit_adapter()
    room = await adapter.room_of("session-1")
    adapter.sdk.server(room.name).join("one")
    await room.drain()
    await room.send_audio("one", b"\x00\x00" * 160)
    track = next(iter(adapter.sdk.server(room.name).gateway_room.local_participant.published.values()))  # type: ignore[union-attr]
    assert track.source.queue_size_ms == 250 and track.name == "tutor-one"


@sync
async def test_a_barge_in_clears_the_queue_and_forgets_the_held_back_tail() -> None:
    adapter = livekit_adapter(options=LiveKitRoomOptions(remove_grace_s=0.0, tail_flush_s=0.2))
    room = await adapter.room_of("session-1")
    server = adapter.sdk.server(room.name)
    one = server.join("one")
    await room.drain()
    await room.send_audio("one", b"\x01\x00" * 100)  # a tail waits for its flush
    source = next(iter(server.gateway_room.local_participant.published.values())).source  # type: ignore[union-attr]
    await room.interrupt_audio("one")
    assert source.cleared == 1
    await asyncio.sleep(0.3)
    assert source.frames == [] and one.audio == []  # the tail never played
    await room.interrupt_audio("nobody")  # a learner with no track: nothing to cut


# --- data before removal -------------------------------------------------------------------------------------------------


@sync
async def test_what_was_sent_is_given_time_to_arrive_before_the_participant_is_removed() -> None:
    adapter = livekit_adapter(options=LiveKitRoomOptions(remove_grace_s=0.08, tail_flush_s=0.01))
    room = await adapter.room_of("session-1")
    server = adapter.sdk.server(room.name)
    one = server.join("one")
    await room.drain()
    await room.send_data("one", b'{"type":"state","state":"fenced"}')
    started = time.monotonic()
    await room.remove("one")
    assert time.monotonic() - started >= 0.08 and one.texts == [{"type": "state", "state": "fenced"}] and one.removed


@sync
async def test_a_participant_that_was_sent_nothing_is_removed_without_waiting() -> None:
    adapter = livekit_adapter(options=LiveKitRoomOptions(remove_grace_s=1.0, tail_flush_s=0.01))
    room = await adapter.room_of("session-1")
    server = adapter.sdk.server(room.name)
    server.join("one")
    await room.drain()
    started = time.monotonic()
    await room.remove("one")
    assert time.monotonic() - started < 0.5 and server.removals == ["one"]


@sync
async def test_a_send_in_flight_is_waited_for_before_the_removal() -> None:
    adapter = livekit_adapter(options=LiveKitRoomOptions(remove_grace_s=0.0, tail_flush_s=0.01))
    room = await adapter.room_of("session-1")
    server = adapter.sdk.server(room.name)
    one = server.join("one")
    await room.drain()
    order: list[str] = []
    gateway = server.gateway_room.local_participant  # type: ignore[union-attr]
    original = gateway.publish_data

    async def slow(*args: Any, **kwargs: Any) -> None:
        await asyncio.sleep(0.05)
        await original(*args, **kwargs)
        order.append("sent")

    gateway.publish_data = slow  # type: ignore[method-assign]
    sending = asyncio.ensure_future(room.send_data("one", b'{"type":"state","state":"fenced"}'))
    await asyncio.sleep(0.01)
    await room.remove("one")
    order.append("removed")
    await sending
    assert order == ["sent", "removed"] and one.texts


@sync
async def test_data_goes_to_the_one_learner_on_the_voice_topic_reliably() -> None:
    adapter = livekit_adapter()
    room = await adapter.room_of("session-1")
    server = adapter.sdk.server(room.name)
    server.join("one")
    server.join("two")
    await room.drain()
    await room.send_data("one", b'{"type":"state","state":"speaking"}')
    (call,) = server.gateway_room.local_participant.data_calls  # type: ignore[union-attr]
    assert call["to"] == ["one"] and call["topic"] == DATA_TOPIC and call["reliable"] is True


@sync
async def test_a_removal_the_server_cannot_make_is_an_os_error_for_the_bridge_to_count() -> None:
    adapter = livekit_adapter()
    room = await adapter.room_of("session-1")
    adapter.sdk.server(room.name).join("one")
    await room.drain()
    adapter.sdk.fail_remove = True
    with pytest.raises(OSError):
        await room.remove("one")


# --- opening and closing -------------------------------------------------------------------------------------------------


@sync
async def test_the_room_is_not_joined_without_a_permit_and_nothing_is_made() -> None:
    adapter = livekit_adapter()
    with pytest.raises(ProcessorNotPermitted):
        await LiveKitRoom.open(
            session_id="session-1", hub=adapter.rig.hub, config=CONFIG, permits=permit_source(consent=False), guard=GUARD,
            rtc=adapter.sdk.rtc, api=adapter.sdk.api,
        )
    assert adapter.sdk.servers == {}


@sync
async def test_the_gateway_joins_with_its_own_token_and_no_automatic_subscription() -> None:
    adapter = livekit_adapter()
    room = await adapter.room_of("session-1")
    server = adapter.sdk.server(room.name)
    claims = server.gateway_claims
    assert claims["sub"] == room.identity == "gateway-session-1" and claims["video"]["roomAdmin"] is False and claims["video"]["roomRecord"] is False
    url, options = server.gateway_room.connect_options  # type: ignore[union-attr]
    assert url == "wss://livekit.test" and options.auto_subscribe is False
    assert server.created.egress is None and server.created.agents is None


@sync
async def test_a_connection_that_fails_is_unavailable_and_leaves_nothing_open() -> None:
    adapter = livekit_adapter()
    sdk = adapter.sdk

    async def refuse(self: Any, url: str, token: str, options: Any = None) -> None:
        raise ConnectionError("no route")

    sdk.rtc.Room.connect = refuse  # type: ignore[method-assign,attr-defined]
    with pytest.raises(SpeechUnavailable) as raised:
        await adapter.room_of("session-1")
    assert raised.value.retryable is True


@sync
async def test_a_room_that_cannot_be_made_is_unavailable() -> None:
    adapter = livekit_adapter()
    adapter.sdk.fail_create = True
    with pytest.raises(SpeechUnavailable):
        await adapter.room_of("session-1")


@sync
async def test_close_leaves_and_deletes_the_room_and_is_idempotent() -> None:
    adapter = livekit_adapter()
    learner = await open_learner(adapter, "tok-1", "conn-1")
    room = adapter.rooms["session-1"]
    await room.close()
    await room.close()
    server = adapter.sdk.server(room.name)
    assert server.deleted and server.gateway_room.disconnected  # type: ignore[union-attr]
    assert learner.texts[0] == {"type": "state", "state": "listening"}


@sync
async def test_close_can_leave_the_room_standing() -> None:
    adapter = livekit_adapter()
    room = await adapter.room_of("session-1")
    await room.close(delete_room=False)
    assert adapter.sdk.server(room.name).deleted is False


@sync
async def test_a_message_after_the_join_is_not_counted_as_a_strangers() -> None:
    adapter = livekit_adapter()
    learner = await adapter.join("tok-1")
    await hello(learner, "tok-1", "conn-1")
    await eventually(lambda: states(learner) == ["listening"])
    assert adapter.rooms["session-1"].bridge.foreign_messages == 0


def test_the_sdk_missing_is_a_typed_refusal(monkeypatch: pytest.MonkeyPatch) -> None:
    from socratic_ai_tutor.voice.adapters.model_pin import EngineNotInstalled

    monkeypatch.setitem(sys.modules, "livekit", None)
    adapter = livekit_adapter()

    async def scenario() -> None:
        await LiveKitRoom.open(session_id="s1", hub=adapter.rig.hub, config=CONFIG, permits=permit_source(), guard=GUARD)

    with pytest.raises(EngineNotInstalled):
        asyncio.run(scenario())


@pytest.mark.parametrize("bad", [{"audio_queue_ms": 10}, {"remove_grace_s": -1.0}, {"tail_flush_s": 0.0}, {"connect_timeout_s": 0.0}, {"max_grant_ttl_s": 0.0}])
def test_the_options_out_of_range_are_refused(bad: dict[str, Any]) -> None:
    with pytest.raises(ValueError):
        LiveKitRoomOptions(**bad)
