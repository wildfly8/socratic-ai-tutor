"""The gateway hub end to end, without a framework or a socket: the client, the vendors and the tutoring service are all fakes.

These tests are the evidence for T039 (VOX-D15) and, through the runner, for VOX-I1 and VOX-I2 at the system's edge. The silence that ends
an utterance is the window of VOX-D23 (`WINDOW_MS`, 2000 ms by default).
"""

from __future__ import annotations

import asyncio
import json

import pytest

from socratic_ai_tutor.voice.application.gateway import FRAME_BYTES, MAX_AUDIO_FRAME_BYTES, GatewayConfig, Phase
from socratic_ai_tutor.voice.domain.connection import Mode
from tests.fakes_voice import FakeSynthesizer, frames_in
from tests.integration.voice.gateway_rig import (
    WINDOW_MS,
    LoopbackTutoring,
    eventually,
    make_rig,
    push,
    quiet,
    tone,
)
from tests.support import run

HELLO = {"type": "hello", "session_token": "tok-1", "connection_id": "conn-1"}


def test_opening_waits_for_the_epoch_then_the_learner_is_told_to_listen() -> None:
    async def scenario() -> None:
        tutoring = LoopbackTutoring(auto_open=False)
        rig = make_rig(tutoring=tutoring)
        from tests.integration.voice.gateway_rig import FakeTabletSocket

        socket = FakeTabletSocket()
        connection = rig.hub.connect(socket)
        opening = asyncio.create_task(connection.on_text(json.dumps(HELLO)))
        await eventually(lambda: tutoring.sent)
        assert tutoring.sent == [{"type": "connection_opened", "session_id": "session-1", "connection_id": "conn-1"}]
        assert connection.phase is Phase.OPENING and socket.texts == []
        await tutoring.say(type="opened", connection_id="conn-1", epoch=7)
        await opening
        assert connection.phase is Phase.OPEN and connection.epoch == 7
        assert socket.states() == ["listening"] and connection.runner.connection.mode is Mode.LISTENING

    run(scenario())


def test_a_lesson_turn_from_the_learners_voice_to_the_tutors_next_words() -> None:
    async def scenario() -> None:
        rig = make_rig(clock=lambda: 12.5)
        connection, tablet = await rig.open_tablet()
        await rig.tutoring.say(type="keyterms", session_id="session-1", terms=["brave", "brain"])
        await rig.tutoring.speak("session-1", "What would count as a counterexample?", event="e-1")
        await eventually(lambda: tablet.states()[-1] == "listening" and len(tablet.audio) == 8)
        assert tablet.states() == ["listening", "speaking", "listening"]
        assert tablet.audio == [b"\x01\x00" * 160] * 8  # the synthesized bytes reach the client untouched

        await push(connection, quiet(500))  # a quiet room first
        await push(connection, tone(400))  # the learner answers
        await push(connection, quiet(WINDOW_MS))  # and waits: the silence window ends the utterance
        await eventually(lambda: rig.tutoring.of_type("transcript_final"))

        (heard,) = rig.recognizer.received
        assert len(heard) == (300 - 100 + 400 + WINDOW_MS) * 32  # pre-roll less the detection delay, the tone, the silence
        assert rig.recognizer.calls[0]["keyterms"] == ("brave", "brain")
        (delivery,) = rig.tutoring.of_type("transcript_final")
        assert delivery == {
            "type": "transcript_final", "session_id": "session-1", "connection_id": "conn-1", "epoch": 1,
            "utterance_id": "utt-1", "modality": "voice", "text": "Brave.",
            "hypotheses": [{"text": "Brave.", "confidence": 0.9}, {"text": "Braves.", "confidence": 0.4}],
            "asr_confidence": 0.9, "at": 12.5,
        }
        assert tablet.states()[-1] == "thinking"
        assert tablet.captions() == [("tutor", "e-1", "What would count as a counterexample?", None), ("learner", "utt-1", "Brave.", "voice")]

        await rig.tutoring.say(type="ack", utterance_id="utt-1")
        assert connection.runner.connection.pending == ()
        await rig.tutoring.speak("session-1", "Why does that follow?", event="e-2")
        await eventually(lambda: tablet.states()[-1] == "listening" and len(tablet.audio) == 16)
        assert tablet.states()[-3:] == ["thinking", "speaking", "listening"]

    run(scenario())


def test_the_learner_interrupting_stops_the_tutor_and_the_first_syllable_is_kept() -> None:
    async def scenario() -> None:
        rig = make_rig(synthesizer=FakeSynthesizer(chunks=200, chunk_delay_s=0.004, stop_delay_s=0.02))
        connection, tablet = await rig.open_tablet()
        await rig.tutoring.speak("session-1", "Let me set out the whole argument, step by step, from the beginning.")
        await eventually(lambda: rig.synthesizer.playing)  # the stream itself, not only the client's `speaking`
        await push(connection, quiet(200))
        await push(connection, tone(280))  # 280 ms of speech is an echo of the tutor, not the learner: still speaking
        assert rig.synthesizer.playing and tablet.states()[-1] == "speaking"
        await push(connection, tone(40))  # 320 ms: the barge-in threshold is crossed
        assert rig.synthesizer.playing == [] and tablet.states()[-1] == "listening"
        assert len(tablet.audio) < 200  # the argument was cut short
        await push(connection, quiet(WINDOW_MS))
        await eventually(lambda: rig.recognizer.received)
        spoken = frames_in(rig.recognizer.received[0])
        assert len(spoken) > 0

    run(scenario())


def test_hold_to_talk_works_in_a_room_the_detector_cannot_hear() -> None:
    async def scenario() -> None:
        rig = make_rig()
        connection, _tablet = await rig.open_tablet()
        await push(connection, quiet(200))
        await connection.on_text(json.dumps({"type": "talk_button", "state": "down"}))
        await push(connection, quiet(5000))  # five seconds of a whisper the detector calls silence: the button is held
        assert rig.recognizer.received == []
        await connection.on_text(json.dumps({"type": "talk_button", "state": "up"}))
        await eventually(lambda: rig.tutoring.of_type("transcript_final"))
        assert len(rig.recognizer.received[0]) == (200 + 5000) * 32

    run(scenario())


def test_a_button_pressed_before_the_connection_is_open_is_ignored() -> None:
    async def scenario() -> None:
        from tests.integration.voice.gateway_rig import FakeTabletSocket

        rig = make_rig()
        connection = rig.hub.connect(FakeTabletSocket())
        await connection.on_text(json.dumps({"type": "talk_button", "state": "down"}))
        await connection.on_binary(tone(20))
        assert connection.phase is Phase.AWAITING_HELLO and rig.recognizer.received == []

    run(scenario())


def test_unacknowledged_transcripts_are_delivered_again_with_the_same_id_until_acknowledged() -> None:
    async def scenario() -> None:
        rig = make_rig()
        connection, _tablet = await rig.open_tablet()
        await push(connection, tone(400) + quiet(WINDOW_MS))
        await eventually(lambda: len(rig.tutoring.of_type("transcript_final")) >= 3)
        deliveries = rig.tutoring.of_type("transcript_final")
        assert {d["utterance_id"] for d in deliveries} == {"utt-1"} and {d["epoch"] for d in deliveries} == {1}
        await rig.tutoring.ack_all()
        count = len(rig.tutoring.of_type("transcript_final"))
        await asyncio.sleep(0.08)
        assert len(rig.tutoring.of_type("transcript_final")) == count

    run(scenario())


def test_a_newer_connection_fences_the_older_one_which_closes_without_a_word_to_the_tutoring_service() -> None:
    async def scenario() -> None:
        rig = make_rig()
        first, first_tablet = await rig.open_tablet("conn-1", "tok-1")
        second, second_tablet = await rig.open_tablet("conn-2", "tok-2")
        assert (first.epoch, second.epoch) == (1, 2)
        await rig.tutoring.say(type="fence", session_id="session-1", epoch=2)
        assert first_tablet.of_type("closed") == [{"type": "closed", "reason": "fenced"}] and first_tablet.closed
        assert first.phase is Phase.CLOSED and second.phase is Phase.OPEN and not second_tablet.closed
        assert rig.tutoring.of_type("connection_closed") == []  # the newer connection owns the session
        await rig.tutoring.speak("session-1", "Welcome back!")
        await eventually(lambda: second_tablet.states()[-1] == "listening" and second_tablet.audio)
        assert first_tablet.audio == [] and rig.synthesizer.started == ["e-1"]

    run(scenario())


def test_a_fence_that_arrives_before_the_new_connections_epoch_is_judged_by_that_epoch() -> None:
    async def scenario() -> None:
        from tests.integration.voice.gateway_rig import FakeTabletSocket

        for fence_epoch, survives in ((2, True), (3, False)):
            tutoring = LoopbackTutoring(auto_open=False)
            rig = make_rig(tutoring=tutoring)
            socket = FakeTabletSocket()
            connection = rig.hub.connect(socket)
            opening = asyncio.create_task(connection.on_text(json.dumps(HELLO)))
            await eventually(lambda sent=tutoring.sent: bool(sent))
            await tutoring.say(type="fence", session_id="session-1", epoch=fence_epoch)  # before `opened`
            assert connection.phase is Phase.OPENING
            await tutoring.say(type="opened", connection_id="conn-1", epoch=2)
            await opening
            assert (connection.phase is Phase.OPEN) is survives and socket.closed is not survives

    run(scenario())


def test_speak_and_keyterms_go_to_the_connection_with_the_highest_epoch_and_a_display_message_is_not_part_of_the_protocol() -> None:
    async def scenario() -> None:
        rig = make_rig()
        _old, old_tablet = await rig.open_tablet("conn-1", "tok-1")
        new, new_tablet = await rig.open_tablet("conn-2", "tok-2")
        await rig.tutoring.say(type="keyterms", session_id="session-1", terms=["concept"])
        await rig.tutoring.speak("session-1", "Hello.")
        await eventually(lambda: new_tablet.audio)
        assert old_tablet.of_type("caption") == [] and old_tablet.audio == []
        assert [m["type"] for m in new_tablet.texts][:3] == ["state", "caption", "state"]
        await push(new, tone(400) + quiet(WINDOW_MS))
        await eventually(lambda: rig.recognizer.calls)
        assert rig.recognizer.calls[0]["keyterms"] == ("concept",)
        # the picture of the earlier design is gone: a `display` message is not understood, counted, and shown to no one
        errors = rig.hub.protocol_errors
        await rig.tutoring.say(type="display", session_id="session-1", picture_asset_id="pic-1")
        assert rig.hub.protocol_errors == errors + 1 and old_tablet.of_type("display") == [] and new_tablet.of_type("display") == []

    run(scenario())


def test_a_client_that_disconnects_is_reported_and_forgotten() -> None:
    async def scenario() -> None:
        rig = make_rig()
        connection, tablet = await rig.open_tablet()
        await connection.on_close()
        assert rig.tutoring.of_type("connection_closed") == [
            {"type": "connection_closed", "session_id": "session-1", "connection_id": "conn-1", "reason": "ended"}
        ]
        assert connection.phase is Phase.CLOSED and tablet.closed and rig.hub._connections == {}
        await connection.on_close()  # a second close changes nothing
        assert len(rig.tutoring.of_type("connection_closed")) == 1
        await rig.tutoring.speak("session-1", "Anyone there?")
        assert rig.hub.unroutable == 1 and rig.synthesizer.started == []

    run(scenario())


def test_a_disconnect_stops_the_tutor_mid_sentence() -> None:
    async def scenario() -> None:
        rig = make_rig(synthesizer=FakeSynthesizer(chunks=200, chunk_delay_s=0.004))
        connection, tablet = await rig.open_tablet()
        await rig.tutoring.speak("session-1", "A very long sentence indeed.")
        await eventually(lambda: rig.synthesizer.playing)
        await connection.on_close()
        assert rig.synthesizer.playing == [] and len(tablet.audio) < 200

    run(scenario())


@pytest.mark.parametrize(
    "bad_frame",
    ["not json", "[]", json.dumps({"type": "talk_button", "state": "pressed"}), json.dumps({"type": "teleport"})],
)
def test_a_bad_text_frame_closes_the_connection_with_reason_error(bad_frame: str) -> None:
    async def scenario() -> None:
        rig = make_rig()
        connection, tablet = await rig.open_tablet()
        await connection.on_text(bad_frame)
        assert tablet.of_type("closed") == [{"type": "closed", "reason": "error"}] and tablet.closed
        assert rig.hub.protocol_errors == 1
        assert rig.tutoring.of_type("connection_closed")[0]["reason"] == "error"

    run(scenario())


@pytest.mark.parametrize("size", [0, 100, FRAME_BYTES + 2, MAX_AUDIO_FRAME_BYTES + FRAME_BYTES])
def test_audio_that_is_not_whole_ten_millisecond_frames_closes_the_connection(size: int) -> None:
    async def scenario() -> None:
        rig = make_rig()
        connection, tablet = await rig.open_tablet()
        await connection.on_binary(b"\x00" * size)
        assert tablet.of_type("closed") == [{"type": "closed", "reason": "error"}]
        assert rig.hub.protocol_errors == 1

    run(scenario())


def test_the_largest_and_smallest_audio_frames_are_accepted() -> None:
    async def scenario() -> None:
        rig = make_rig()
        connection, tablet = await rig.open_tablet()
        await connection.on_binary(quiet(10))
        await connection.on_binary(quiet(1000))
        assert tablet.of_type("closed") == [] and rig.hub.protocol_errors == 0

    run(scenario())


def test_a_hello_with_a_bad_token_a_second_hello_or_a_reused_connection_id_is_refused() -> None:
    async def scenario() -> None:
        rig = make_rig()
        _bad, bad_tablet = await rig.open_tablet("conn-9", "tok-wrong")
        assert bad_tablet.of_type("closed") == [{"type": "closed", "reason": "error"}] and rig.hub.auth_failures == 1
        assert rig.tutoring.sent == []  # the tutoring service never heard of it

        good, good_tablet = await rig.open_tablet("conn-1", "tok-1")
        await good.on_text(json.dumps(HELLO))  # hello twice
        assert good_tablet.of_type("closed") == [{"type": "closed", "reason": "error"}] and rig.hub.protocol_errors == 1

        await rig.open_tablet("conn-2", "tok-2")
        _again, again_tablet = await rig.open_tablet("conn-2", "tok-2")  # the same connection id on another socket
        assert again_tablet.of_type("closed") == [{"type": "closed", "reason": "error"}]
        assert rig.hub.protocol_errors == 2 and rig.hub._connections.keys() == {"conn-2"}

    run(scenario())


def test_if_the_tutoring_service_never_answers_the_connection_closes_and_says_so() -> None:
    async def scenario() -> None:
        tutoring = LoopbackTutoring(auto_open=False)
        rig = make_rig(tutoring=tutoring, config=GatewayConfig(open_timeout_s=0.03, retry_interval_s=0.02))
        connection, tablet = await rig.open_tablet()
        assert tablet.of_type("closed") == [{"type": "closed", "reason": "error"}] and rig.hub.open_timeouts == 1
        assert tutoring.of_type("connection_closed")[0]["reason"] == "error" and connection.phase is Phase.CLOSED

    run(scenario())


def test_if_the_internal_channel_is_down_the_connection_closes() -> None:
    async def scenario() -> None:
        class Down:
            async def send(self, text: str) -> None:
                raise ConnectionError("down")

        rig = make_rig()
        rig.hub._tutoring_for = lambda session: Down()
        connection, tablet = await rig.open_tablet()
        assert tablet.of_type("closed") == [{"type": "closed", "reason": "error"}] and connection.phase is Phase.CLOSED

    run(scenario())


def test_frames_the_gateway_cannot_place_are_counted_not_echoed() -> None:
    async def scenario() -> None:
        rig = make_rig()
        await rig.open_tablet()
        for raw in ("garbage", json.dumps({"type": "ack"}), json.dumps({"type": "hello", "session_token": "t", "connection_id": "c"})):
            await rig.hub.on_tutoring_text(raw)
        assert rig.hub.protocol_errors == 3 and rig.hub.unroutable == 0
        await rig.tutoring.say(type="opened", connection_id="ghost", epoch=1)
        await rig.tutoring.say(type="ack", utterance_id="never-delivered")
        await rig.tutoring.say(type="keyterms", session_id="nobody", terms=["x"])
        assert rig.hub.unroutable == 3

    run(scenario())


def test_the_config_is_validated() -> None:
    GatewayConfig(preroll_ms=0)
    for bad in (-1, 1.5, True, None):
        with pytest.raises(ValueError, match="^preroll_ms is a non-negative whole number of milliseconds$"):
            GatewayConfig(preroll_ms=bad)  # type: ignore[arg-type]
    for field in ("open_timeout_s", "retry_interval_s"):
        with pytest.raises(ValueError, match="^timeouts are positive$"):
            GatewayConfig(**{field: 0})
