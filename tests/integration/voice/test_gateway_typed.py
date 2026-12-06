"""Typed messages, Stop and captions through the gateway hub (006-voice T103; FR-VOX-13 to FR-VOX-16, VOX-D24, contracts/voice-protocol.md).

The frames are the client's own (`text`, `stop`) and the gateway's (`caption`), through a fake socket and a loopback tutoring service
that speaks the JSON contract.
"""

from __future__ import annotations

import json

import pytest

from socratic_ai_tutor.voice.application.gateway import Phase
from tests.fakes_voice import FakeSynthesizer
from tests.integration.voice.gateway_rig import (
    WINDOW_MS,
    FakeTabletSocket,
    eventually,
    make_rig,
    press_stop,
    push,
    quiet,
    tone,
    type_text,
)
from tests.support import run

TYPED = "I think the conclusion does not follow."


@pytest.mark.invariant("VOX-I2", "integration")
def test_a_typed_message_reaches_the_tutoring_service_as_a_contribution_with_its_flags_and_is_shown_back() -> None:
    async def scenario() -> None:
        rig = make_rig(clock=lambda: 3.5)
        connection, socket = await rig.open_tablet()
        await type_text(connection, TYPED, pasted=True)
        (delivery,) = rig.tutoring.of_type("transcript_final")
        assert delivery == {
            "type": "transcript_final", "session_id": "session-1", "connection_id": "conn-1", "epoch": 1, "utterance_id": "utt-1",
            "modality": "typed", "text": TYPED, "pasted": True, "at": 3.5,
        }
        assert socket.captions() == [("learner", "utt-1", TYPED, "typed")]
        assert socket.states() == ["listening", "thinking"]
        await rig.tutoring.ack_all()
        assert connection.runner.connection.pending == ()

    run(scenario())


@pytest.mark.invariant("VOX-I2", "integration")
def test_stop_reaches_the_tutoring_service_as_a_contribution_of_its_own() -> None:
    async def scenario() -> None:
        rig = make_rig(clock=lambda: 4.0)
        connection, socket = await rig.open_tablet()
        await press_stop(connection)
        (delivery,) = rig.tutoring.of_type("transcript_final")
        assert delivery == {
            "type": "transcript_final", "session_id": "session-1", "connection_id": "conn-1", "epoch": 1, "utterance_id": "utt-1",
            "modality": "control", "text": "", "control": "stop", "at": 4.0,
        }
        assert socket.captions() == []

    run(scenario())


@pytest.mark.invariant("VOX-I2", "integration")
def test_a_typed_message_and_a_stop_are_sent_again_with_their_ids_until_they_are_acknowledged() -> None:
    async def scenario() -> None:
        rig = make_rig()
        connection, _ = await rig.open_tablet()
        await type_text(connection, TYPED)
        await eventually(lambda: len(rig.tutoring.of_type("transcript_final")) >= 3)
        assert {d["utterance_id"] for d in rig.tutoring.of_type("transcript_final")} == {"utt-1"}
        await rig.tutoring.ack_all()
        await press_stop(connection)
        await eventually(lambda: {d["utterance_id"] for d in rig.tutoring.of_type("transcript_final")} == {"utt-1", "utt-2"})
        assert {d["modality"] for d in rig.tutoring.of_type("transcript_final")} == {"typed", "control"}

    run(scenario())


def test_the_gateway_shows_the_tutors_text_before_its_voice_and_the_learners_words_as_the_tutor_receives_them() -> None:
    async def scenario() -> None:
        rig = make_rig(words=("brave",))
        connection, socket = await rig.open_tablet()
        await rig.tutoring.speak("session-1", "What would count as a counterexample?", event="e-1")
        await eventually(lambda: socket.states()[-1] == "listening" and socket.audio)
        order = [m["type"] for m in socket.texts]
        assert order == ["state", "caption", "state", "state"]  # listening, the tutor's words, speaking, listening
        assert socket.captions() == [("tutor", "e-1", "What would count as a counterexample?", None)]
        await push(connection, tone(400) + quiet(WINDOW_MS))
        await eventually(lambda: rig.tutoring.of_type("transcript_final"))
        assert socket.captions()[-1] == ("learner", "utt-1", "Brave.", "voice")  # the top hypothesis, as delivered
        assert rig.tutoring.of_type("transcript_final")[0]["text"] == "Brave."

    run(scenario())


def test_a_caption_goes_to_the_window_that_the_tutor_speaks_to_and_to_no_other() -> None:
    async def scenario() -> None:
        rig = make_rig()
        _old, old_socket = await rig.open_tablet("conn-1", "tok-1")
        _new, new_socket = await rig.open_tablet("conn-2", "tok-2")
        await rig.tutoring.speak("session-1", "Welcome back.", event="e-1")
        await eventually(lambda: new_socket.audio)
        assert new_socket.captions() == [("tutor", "e-1", "Welcome back.", None)] and old_socket.captions() == []

    run(scenario())


@pytest.mark.invariant("VOX-I1", "integration")
def test_a_typed_message_while_the_tutor_speaks_stops_the_stream_and_is_then_delivered() -> None:
    async def scenario() -> None:
        rig = make_rig(synthesizer=FakeSynthesizer(chunks=200, chunk_delay_s=0.004, stop_delay_s=0.02))
        connection, socket = await rig.open_tablet()
        await rig.tutoring.speak("session-1", "Let me set out the whole argument, step by step, from the beginning.")
        await eventually(lambda: rig.synthesizer.playing)
        await type_text(connection, TYPED)
        assert rig.synthesizer.playing == [] and len(socket.audio) < 200  # the stream is gone by the time the call returns
        assert socket.states()[-2:] == ["speaking", "thinking"]
        assert {d["modality"] for d in rig.tutoring.of_type("transcript_final")} == {"typed"}  # the retry timer may send it again

    run(scenario())


@pytest.mark.invariant("VOX-I1", "integration")
def test_stop_while_the_tutor_speaks_stops_the_stream_and_is_then_delivered() -> None:
    async def scenario() -> None:
        rig = make_rig(synthesizer=FakeSynthesizer(chunks=200, chunk_delay_s=0.004, stop_delay_s=0.02))
        connection, socket = await rig.open_tablet()
        await rig.tutoring.speak("session-1", "Let me set out the whole argument, step by step, from the beginning.")
        await eventually(lambda: rig.synthesizer.playing)
        await press_stop(connection)
        assert rig.synthesizer.playing == [] and len(socket.audio) < 200
        assert {d["modality"] for d in rig.tutoring.of_type("transcript_final")} == {"control"}

    run(scenario())


def test_a_typed_message_or_stop_before_the_hello_is_dropped_and_changes_nothing() -> None:
    async def scenario() -> None:
        rig = make_rig()
        socket = FakeTabletSocket()
        connection = rig.hub.connect(socket)
        await type_text(connection, TYPED)
        await press_stop(connection)
        assert connection.phase is Phase.AWAITING_HELLO and rig.hub.protocol_errors == 0
        assert rig.tutoring.sent == [] and socket.texts == []

    run(scenario())


@pytest.mark.parametrize(
    "frame",
    [
        {"type": "text", "text": "", "pasted": False},
        {"type": "text", "text": "   ", "pasted": False},
        {"type": "text", "text": "x" * 2001, "pasted": False},
        {"type": "text", "text": "hello"},
        {"type": "text", "text": "hello", "pasted": "yes"},
        {"type": "text", "pasted": True},
    ],
)
def test_a_typed_message_that_does_not_decode_closes_the_connection_with_reason_error(frame: dict) -> None:
    async def scenario() -> None:
        rig = make_rig()
        connection, socket = await rig.open_tablet()
        await connection.on_text(json.dumps(frame))
        assert socket.of_type("closed") == [{"type": "closed", "reason": "error"}] and rig.hub.protocol_errors == 1
        assert rig.tutoring.of_type("transcript_final") == []

    run(scenario())


def test_the_largest_typed_message_is_accepted() -> None:
    async def scenario() -> None:
        rig = make_rig()
        connection, socket = await rig.open_tablet()
        await type_text(connection, "x" * 2000)
        assert socket.of_type("closed") == [] and len(rig.tutoring.of_type("transcript_final")) == 1
        assert len(socket.captions()[0][2]) == 2000

    run(scenario())


def test_a_typed_message_after_the_fence_is_not_delivered() -> None:
    async def scenario() -> None:
        rig = make_rig()
        first, first_socket = await rig.open_tablet("conn-1", "tok-1")
        await rig.open_tablet("conn-2", "tok-2")
        await rig.tutoring.say(type="fence", session_id="session-1", epoch=2)
        assert first.phase is Phase.CLOSED
        await type_text(first, TYPED)
        await press_stop(first)
        assert rig.tutoring.of_type("transcript_final") == [] and first_socket.captions() == []

    run(scenario())


def test_a_caption_longer_than_the_bound_is_cut_at_the_screens_edge_and_the_contribution_is_delivered_whole() -> None:
    """A caption is bounded like every string of the protocol (2000 characters); an edge redaction can lengthen a long answer, and what the
    learner reads is cut at the bound while the contribution itself goes to the tutoring service as it is."""

    async def scenario() -> None:
        rig = make_rig(words=("modus",))
        rig.hub._redact = lambda text: "x" * 2500  # a redaction that lengthens the answer
        connection, socket = await rig.open_tablet()
        await push(connection, tone(400) + quiet(WINDOW_MS))
        await eventually(lambda: rig.tutoring.of_type("transcript_final"))
        assert len(rig.tutoring.of_type("transcript_final")[0]["text"]) == 2500  # delivered whole
        assert [len(c[2]) for c in socket.captions()] == [2000]  # shown cut at the bound

    run(scenario())
