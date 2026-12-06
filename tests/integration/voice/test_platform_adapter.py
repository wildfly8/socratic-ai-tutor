"""The platform adapter's own rules (006-voice T107, VOX-D22, assumption A4 of invariants.md), against the fake room of `tests/fakes_platform.py`.

What every transport must do is the contract test's (`tests/contract/voice/test_client_transport.py`, which this adapter passes). These
tests are about what is the room's alone: who is let in, what a participant's claims must be, two windows of one session in one room, a
participant that joins again, a message that is not a text frame, the room's session against the token's, and the order of events that a
platform dispatches as separate tasks. No platform and no SDK is involved (VOX-Q17).
"""

from __future__ import annotations

import asyncio
import json

import pytest

from socratic_ai_tutor.voice.adapters.transport_platform import LEARNER_SOURCES, MAX_DATA_BYTES, MAX_GRANT_TTL_S
from socratic_ai_tutor.voice.application.gateway import GatewayConfig
from tests.contract.voice.transport_harness import ERROR, STOP, captions, finals, hello, open_learner, settle, states, typed
from tests.fakes_platform import PlatformAdapter, PlatformLearner, learner_grant, platform_adapter
from tests.fakes_voice import FakeSynthesizer
from tests.integration.voice.gateway_rig import LoopbackTutoring, eventually, tone
from tests.support import run

HELLO = json.dumps({"type": "hello", "session_token": "tok-1", "connection_id": "conn-x"}).encode()


def distinct_finals(adapter: PlatformAdapter) -> list[dict]:
    """The contributions delivered, each once, in the order they were first delivered (a retry sends the same one again)."""
    seen: dict[str, dict] = {}
    for message in finals(adapter):
        seen.setdefault(message["utterance_id"], message)
    return list(seen.values())


# --- who comes in ------------------------------------------------------------------------------------------------------------


NOT_A_LEARNERS_TOKEN = [
    pytest.param({"publish_sources": LEARNER_SOURCES | {"camera"}}, id="microphone-and-camera"),
    pytest.param({"publish_sources": frozenset({"camera"})}, id="camera"),
    pytest.param({"publish_sources": frozenset({"screen_share"})}, id="screen"),
    pytest.param({"publish_sources": frozenset({"microphone", "screen_share_audio"})}, id="more-than-the-voice"),
    pytest.param({"privileged": True}, id="power-over-the-room"),
    pytest.param({"room": "another-room"}, id="a-token-for-another-room"),
    pytest.param({"ttl_s": 0.0}, id="no-life-at-all"),
    pytest.param({"ttl_s": -5.0}, id="a-negative-life"),
    pytest.param({"ttl_s": MAX_GRANT_TTL_S + 1}, id="long-lived"),
    pytest.param({"ttl_s": float("inf")}, id="never-expires"),
]


@pytest.mark.parametrize("claims", NOT_A_LEARNERS_TOKEN)
def test_a_participant_whose_token_is_not_a_learners_is_removed_and_nothing_it_sends_is_heard(claims: dict) -> None:
    async def scenario() -> None:
        adapter = platform_adapter()
        room = adapter.room_of("session-1")
        visitor = await room.join("visitor", learner_grant("visitor", room.name, **claims))
        assert visitor.removed and room.removals == ["visitor"] and room.bridge.refused == 1
        await room.bridge.on_data("visitor", HELLO)  # the removal races what the participant sends
        await room.bridge.on_audio("visitor", tone(100))
        assert room.bridge.foreign_messages == 2, "what a refused participant sent was not counted as foreign"
        assert adapter.rig.tutoring.sent == [] and adapter.rig.hub._connections == {}, "a refused participant opened a connection"
        assert adapter.rig.hub.protocol_errors == 0 and adapter.rig.hub.auth_failures == 0 and adapter.errors == []

    run(scenario())


@pytest.mark.parametrize(
    "claims",
    [
        pytest.param({}, id="a-learners-token"),
        pytest.param({"publish_sources": frozenset()}, id="typing-only"),
        pytest.param({"ttl_s": MAX_GRANT_TTL_S}, id="the-longest-life-admitted"),
        pytest.param({"ttl_s": 0.001}, id="a-moment"),
    ],
)
def test_a_learners_token_is_admitted_and_opens_a_connection(claims: dict) -> None:
    async def scenario() -> None:
        adapter = platform_adapter()
        room = adapter.room_of("session-1")
        learner = PlatformLearner(room, await room.join("window-1", learner_grant("window-1", room.name, **claims)))
        await hello(learner, "tok-1", "conn-1")
        await eventually(lambda: states(learner) == ["listening"])
        assert room.bridge.refused == 0 and room.removals == [] and not learner.closed

    run(scenario())


def test_the_longest_life_of_a_token_is_a_setting_of_the_adapter() -> None:
    async def scenario() -> None:
        adapter = platform_adapter(bridge_options={"max_grant_ttl_s": 30.0})
        room = adapter.room_of("session-1")
        assert (await room.join("slow", learner_grant("slow", room.name, ttl_s=31.0))).removed
        assert not (await room.join("quick", learner_grant("quick", room.name, ttl_s=30.0))).removed
        assert room.bridge.refused == 1

    run(scenario())


def test_a_room_that_cannot_remove_a_participant_does_not_raise_into_the_platforms_event_handler() -> None:
    async def scenario() -> None:
        adapter = platform_adapter()
        room = adapter.room_of("session-1")

        async def unreachable(identity: str) -> None:
            raise OSError("the platform's API is away")

        room.remove = unreachable  # type: ignore[method-assign]
        await room.join("visitor", learner_grant("visitor", room.name, privileged=True))
        assert room.bridge.refused == 1 and adapter.errors == []

    run(scenario())


# --- windows --------------------------------------------------------------------------------------------------------------------


def test_two_windows_of_one_session_meet_in_one_room_and_each_one_drives_its_own_connection_only() -> None:
    async def scenario() -> None:
        adapter = platform_adapter()
        tutoring = adapter.rig.tutoring
        first = await open_learner(adapter, "tok-1", "conn-a")
        second = await open_learner(adapter, "tok-2", "conn-b")
        assert first.room is second.room and set(adapter.rig.hub._connections) == {"conn-a", "conn-b"}
        await first.send_text(typed("From the first window."))
        await eventually(lambda: finals(adapter))
        await tutoring.ack_all()
        await second.send_text(typed("From the second window."))
        await eventually(lambda: len(distinct_finals(adapter)) == 2)
        assert [(m["connection_id"], m["text"]) for m in distinct_finals(adapter)] == [
            ("conn-a", "From the first window."), ("conn-b", "From the second window."),
        ]
        await tutoring.ack_all()
        await tutoring.speak("session-1", "Welcome back.", event="e-1")  # to the newest window: the highest epoch
        await eventually(lambda: len(second.audio) == 8)
        await settle()
        assert first.audio == [] and [c[0] for c in captions(first)] == ["learner"], "the tutor spoke to a window that is not the newest"
        assert ("tutor", "e-1", "Welcome back.", None) in captions(second) and states(second)[-2:] == ["speaking", "listening"]

    run(scenario())


def test_a_participant_that_joins_again_under_its_identity_replaces_the_old_connection_and_is_not_removed_with_it() -> None:
    async def scenario() -> None:
        adapter = platform_adapter()
        tutoring = adapter.rig.tutoring
        old = await open_learner(adapter, "tok-1", "conn-1")
        room, identity = old.room, old.participant.identity
        new = PlatformLearner(room, await room.join(identity))  # the platform replaced the participant: the same identity, a new connection
        await room.drain()
        assert room.removals == [], "the newer participant was removed along with the old one"
        assert new.texts == [] and new.audio == [], "the end of the old connection was said to the participant that replaced it"
        assert [m["reason"] for m in tutoring.of_type("connection_closed")] == ["ended"] and adapter.rig.hub._connections == {}
        await hello(new, "tok-1", "conn-2")
        await eventually(lambda: states(new) == ["listening"])
        assert list(adapter.rig.hub._connections) == ["conn-2"] and not new.closed and adapter.errors == []

    run(scenario())


def test_a_tutor_speaking_to_the_old_connection_says_nothing_to_the_participant_that_replaced_it() -> None:
    async def scenario() -> None:
        adapter = platform_adapter(synthesizer=FakeSynthesizer(chunks=100_000, chunk_delay_s=0.0, stop_delay_s=0.02))  # a chunk at every turn of the loop
        old = await open_learner(adapter, "tok-1", "conn-1")
        room, identity = old.room, old.participant.identity
        await adapter.rig.tutoring.speak("session-1", "Let me set out the whole argument, step by step, from the beginning.")
        await eventually(lambda: len(old.audio) > 3)
        gone = adapter.rig.hub._connections["conn-1"]._transport  # what the old connection still holds
        new = PlatformLearner(room, await room.join(identity))
        await room.drain()
        await settle()
        assert new.texts == [] and new.audio == [], "the tutor's voice for the old connection reached the participant that replaced it"
        await gone.send_bytes(b"\x01\x00" * 160)  # whatever the old connection still says or closes is not said to the newer participant
        await gone.send_text(json.dumps({"type": "state", "state": "speaking"}))
        await gone.close()
        assert new.texts == [] and new.audio == [] and room.removals == [] and adapter.rig.synthesizer.playing == [] and adapter.errors == []

    run(scenario())


def test_a_participant_the_gateway_closed_is_a_stranger_from_then_on_even_if_the_platform_is_slow_to_say_it_left() -> None:
    async def scenario() -> None:
        adapter = platform_adapter()
        tutoring = adapter.rig.tutoring
        window = await open_learner(adapter, "tok-1", "conn-1")
        window.room.reports_removals = False
        await tutoring.say(type="fence", session_id="session-1", epoch=tutoring.epochs["session-1"] + 1)
        await eventually(lambda: window.closed)
        before = window.room.bridge.foreign_messages
        await window.send_text(typed("After the fence."))
        await window.send_audio(tone(100))
        await window.room.drain()
        assert window.room.bridge.foreign_messages == before + 2 and len(tutoring.sent) == 1, "what the closed participant sent was handled"

    run(scenario())


def test_when_the_gateway_closes_a_connection_the_participant_is_removed_once_and_its_place_is_free() -> None:
    async def scenario() -> None:
        adapter = platform_adapter()
        tutoring = adapter.rig.tutoring
        window = await open_learner(adapter, "tok-1", "conn-1")
        room, identity = window.room, window.participant.identity
        await tutoring.say(type="fence", session_id="session-1", epoch=tutoring.epochs["session-1"] + 1)
        await eventually(lambda: window.closed)
        await room.drain()
        assert room.removals == [identity], "the participant was removed more than once, or not at all"
        assert window.texts[-1] == {"type": "closed", "reason": "fenced"} and tutoring.of_type("connection_closed") == []
        again = PlatformLearner(room, await room.join(identity))  # the same participant, back
        await hello(again, "tok-1", "conn-2")
        await eventually(lambda: states(again) == ["listening"])
        assert room.bridge.refused == 0 and adapter.errors == []

    run(scenario())


def test_a_room_that_fails_to_remove_a_participant_the_gateway_closed_does_not_raise_into_the_gateway() -> None:
    async def scenario() -> None:
        adapter = platform_adapter()
        tutoring = adapter.rig.tutoring
        window = await open_learner(adapter, "tok-1", "conn-1")

        async def unreachable(identity: str) -> None:
            raise OSError("the platform's API is away")

        window.room.remove = unreachable  # type: ignore[method-assign]
        await tutoring.say(type="fence", session_id="session-1", epoch=tutoring.epochs["session-1"] + 1)
        await eventually(lambda: window.texts[-1:] == [{"type": "closed", "reason": "fenced"}])
        await settle()
        assert adapter.rig.hub._connections == {} and adapter.errors == []

    run(scenario())


def test_when_the_room_closes_every_window_in_it_is_reported_as_ended() -> None:
    async def scenario() -> None:
        adapter = platform_adapter()
        first = await open_learner(adapter, "tok-1", "conn-a")
        await open_learner(adapter, "tok-2", "conn-b")
        await first.room.bridge.on_room_closed()
        closed = adapter.rig.tutoring.of_type("connection_closed")
        assert sorted((m["connection_id"], m["reason"]) for m in closed) == [("conn-a", "ended"), ("conn-b", "ended")]
        assert adapter.rig.hub._connections == {}

    run(scenario())


# --- the room's session, and the token's -----------------------------------------------------------------------------------------


def test_a_hello_whose_token_is_for_another_session_than_the_rooms_is_refused_before_anything_is_registered() -> None:
    async def scenario() -> None:
        adapter = platform_adapter()
        learner = await adapter.join("tok-1")  # a room made for session-1
        await hello(learner, "tok-3", "conn-x")  # a token that is valid, for session-3
        await eventually(lambda: learner.closed)
        assert learner.texts == [ERROR] and adapter.rig.hub.auth_failures == 1
        assert adapter.rig.hub._connections == {} and adapter.rig.tutoring.sent == [], "a connection for the other session was registered or announced"
        other = await open_learner(adapter, "tok-3", "conn-3")  # session-3's own room is not touched by it
        assert not other.closed and adapter.rig.tutoring.of_type("connection_opened")[0]["session_id"] == "session-3"

    run(scenario())


# --- what a data message is ------------------------------------------------------------------------------------------------------


@pytest.mark.parametrize(
    "data",
    [
        pytest.param(b"\xff\xfe" + b'{"type":"stop"}', id="not-utf8"),
        pytest.param(b'{"type":"stop"}\x80', id="a-stray-byte"),
        pytest.param(b"a" * (MAX_DATA_BYTES + 1), id="longer-than-any-frame"),
    ],
)
def test_a_data_message_that_is_not_a_text_frame_ends_the_connection_with_error(data: bytes) -> None:
    async def scenario() -> None:
        adapter = platform_adapter()
        learner = await open_learner(adapter)
        await learner.send_data(data)
        await eventually(lambda: learner.closed)
        assert learner.texts[-1] == ERROR and adapter.rig.hub.protocol_errors == 1
        assert adapter.rig.tutoring.of_type("connection_closed")[0]["reason"] == "error" and adapter.errors == []

    run(scenario())


def test_the_longest_typed_message_in_multibyte_characters_arrives_whole() -> None:
    async def scenario() -> None:
        adapter = platform_adapter()
        learner = await open_learner(adapter)
        words = chr(0xE9) * 2000  # 2000 characters, 4000 bytes
        await learner.send_data(json.dumps({"type": "text", "text": words, "pasted": False}, ensure_ascii=False).encode("utf-8"))
        await eventually(lambda: finals(adapter))
        assert finals(adapter)[0]["text"] == words and not learner.closed

    run(scenario())


# --- order ----------------------------------------------------------------------------------------------------------------------------


def test_messages_the_platform_dispatches_together_are_handled_in_order_and_none_is_lost_to_the_opening() -> None:
    async def scenario() -> None:
        tutoring = LoopbackTutoring(auto_open=False)
        adapter = platform_adapter(tutoring=tutoring)
        learner = await adapter.join("tok-1")
        for message in (json.dumps({"type": "hello", "session_token": "tok-1", "connection_id": "conn-1"}), typed("First."), STOP):
            await learner.send_text(message)  # three events at once, each its own task, while the tutoring service has not yet given the epoch
        await eventually(lambda: tutoring.of_type("connection_opened"))
        await settle()
        assert tutoring.of_type("transcript_final") == [] and learner.texts == []
        await tutoring.say(type="opened", connection_id="conn-1", epoch=3)
        for _ in range(200):  # the second contribution goes out when the first is acknowledged
            await tutoring.ack_all()
            if len(distinct_finals(adapter)) == 2:
                break
            await asyncio.sleep(0.01)
        first, second = distinct_finals(adapter)
        assert (first["modality"], first["text"], first["epoch"]) == ("typed", "First.", 3)
        assert (second["modality"], second["control"], second["epoch"]) == ("control", "stop", 3)
        assert states(learner)[0] == "listening" and adapter.errors == []

    run(scenario())


def test_a_learner_who_leaves_while_the_connection_is_opening_leaves_nothing_behind() -> None:
    async def scenario() -> None:
        tutoring = LoopbackTutoring(auto_open=False)
        adapter = platform_adapter(tutoring=tutoring, config=GatewayConfig(retry_interval_s=0.02, open_timeout_s=0.2))
        learner = await adapter.join("tok-1")
        await hello(learner, "tok-1", "conn-1")
        await eventually(lambda: tutoring.of_type("connection_opened"))
        await learner.leave()
        assert adapter.rig.hub._connections == {} and [m["reason"] for m in tutoring.of_type("connection_closed")] == ["ended"]
        await asyncio.sleep(0.3)  # past the time the opening would have waited
        assert adapter.rig.hub._connections == {} and adapter.errors == [] and len(tutoring.of_type("connection_closed")) == 1

    run(scenario())
