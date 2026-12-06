"""The gateway hub's counters, factories, resets and failures, one by one (written from the surviving mutants of mutmut)."""

from __future__ import annotations

import asyncio
import json

import pytest

from socratic_ai_tutor.voice.application.gateway import GatewayConfig, Phase
from socratic_ai_tutor.voice.domain.connection import Mode
from socratic_ai_tutor.voice.domain.endpointer import EndpointerConfig
from tests.fakes_voice import FakeSynthesizer
from tests.integration.voice.gateway_rig import (
    WINDOW_MS,
    FakeTabletSocket,
    LoopbackTutoring,
    eventually,
    make_rig,
    push,
    quiet,
    tone,
)
from tests.support import run

HELLO = {"type": "hello", "session_token": "tok-1", "connection_id": "conn-1"}


def test_a_new_connection_knows_nothing_yet() -> None:
    rig = make_rig()
    connection = rig.hub.connect(FakeTabletSocket())
    assert (connection.phase, connection.connection_id, connection.session_id) == (Phase.AWAITING_HELLO, "", "")
    assert connection.runner is None and connection.epoch == -1 and rig.hub._connections == {}


def test_the_hub_asks_for_the_permit_and_the_audio_sink_of_the_right_session_and_connection() -> None:
    async def scenario() -> None:
        rig = make_rig()
        await rig.open_tablet("conn-1", "tok-1")
        await rig.open_tablet("conn-7", "tok-3")
        assert rig.permit_calls == ["session-1", "session-3"]
        assert rig.audio_calls == [("session-1", "conn-1"), ("session-3", "conn-7")]

    run(scenario())


def test_recognition_is_asked_for_no_language() -> None:
    """English only (FR-VOX-3): the gateway has no language to configure, and the call to the vendor names none."""

    async def scenario() -> None:
        rig = make_rig()
        connection, _ = await rig.open_tablet()
        await push(connection, tone(400) + quiet(WINDOW_MS))
        assert sorted(rig.recognizer.calls[0]) == ["keyterms", "permit", "sample_rate"]
        with pytest.raises(TypeError):
            GatewayConfig(language="en-US")  # type: ignore[call-arg]

    run(scenario())


def test_the_silence_window_of_the_configuration_is_readable_for_001s_check_and_is_the_endpointers() -> None:
    assert GatewayConfig().end_silence_ms == WINDOW_MS == 2000
    assert GatewayConfig(endpointer=EndpointerConfig(end_silence_ms=3500)).end_silence_ms == 3500


def test_a_window_chosen_for_one_connection_applies_from_its_next_utterance_and_to_no_other_connection() -> None:
    async def scenario() -> None:
        rig = make_rig(words=("one", "two", "three"))
        first, _ = await rig.open_tablet("conn-1", "tok-1")
        second, _ = await rig.open_tablet("conn-2", "tok-2")
        first.set_end_silence_ms(800)
        await push(first, tone(400) + quiet(800))  # 800 ms of silence now ends the first learner's utterance
        await push(second, tone(400) + quiet(800))  # but not the second's: that learner has the gateway's window
        await eventually(lambda: len(rig.recognizer.received) == 1)
        assert rig.hub.config.end_silence_ms == 2000 and second.runner.connection.mode is Mode.LISTENING
        await push(second, quiet(WINDOW_MS - 800))
        await eventually(lambda: len(rig.recognizer.received) == 2)
        with pytest.raises(ValueError, match="^end_silence_ms is from 800 to 6000 milliseconds$"):
            first.set_end_silence_ms(799)
        with pytest.raises(ValueError, match="^end_silence_ms is from 800 to 6000 milliseconds$"):
            first.set_end_silence_ms(6001)

    run(scenario())


def test_every_kind_of_failure_is_counted_each_time() -> None:
    async def scenario() -> None:
        rig = make_rig(tutoring=LoopbackTutoring(auto_open=False), config=GatewayConfig(open_timeout_s=0.02, retry_interval_s=0.02))
        for _ in range(2):
            await rig.hub.connect(FakeTabletSocket()).on_text("garbage")  # a bad text frame
        assert rig.hub.protocol_errors == 2
        for _ in range(2):
            await rig.open_tablet("conn-x", "tok-wrong")
        assert rig.hub.auth_failures == 2
        for number in (1, 2):
            await rig.open_tablet(f"conn-{number}", "tok-1")  # `opened` never comes
        assert rig.hub.open_timeouts == 2
        for _ in range(2):
            await rig.hub.on_tutoring_text(json.dumps({"type": "opened", "connection_id": "ghost", "epoch": 1}))
        assert rig.hub.unroutable == 2

    run(scenario())


def test_bad_audio_is_counted_each_time() -> None:
    async def scenario() -> None:
        rig = make_rig()
        for number in (1, 2):
            connection, _ = await rig.open_tablet(f"conn-{number}", "tok-1")
            await connection.on_binary(b"\x00" * 100)
        assert rig.hub.protocol_errors == 2

    run(scenario())


def test_a_second_opened_for_the_same_connection_is_not_routable_and_changes_nothing() -> None:
    async def scenario() -> None:
        rig = make_rig()
        connection, _ = await rig.open_tablet()
        await rig.tutoring.say(type="opened", connection_id="conn-1", epoch=9)
        assert rig.hub.unroutable == 1 and connection.epoch == 1

    run(scenario())


def test_a_fence_that_came_before_the_epoch_is_judged_even_when_the_epoch_is_zero() -> None:
    async def scenario() -> None:
        tutoring = LoopbackTutoring(auto_open=False)
        rig = make_rig(tutoring=tutoring)
        socket = FakeTabletSocket()
        connection = rig.hub.connect(socket)
        opening = asyncio.create_task(connection.on_text(json.dumps(HELLO)))
        await eventually(lambda: tutoring.sent)
        await tutoring.say(type="fence", session_id="session-1", epoch=0)
        await tutoring.say(type="opened", connection_id="conn-1", epoch=0)
        await opening
        assert connection.phase is Phase.OPEN and connection.epoch == 0 and not socket.closed

    run(scenario())


def test_each_utterance_gets_the_same_preroll_and_nothing_leaks_between_them() -> None:
    async def scenario() -> None:
        rig = make_rig()
        connection, _ = await rig.open_tablet()
        for _ in range(2):
            await push(connection, quiet(700))
            await push(connection, tone(400))
            await push(connection, quiet(WINDOW_MS))
            await rig.tutoring.ack_all()
        first, second = (len(pcm) for pcm in rig.recognizer.received)
        assert first == second == (300 - 100 + 400 + WINDOW_MS) * 32

    run(scenario())


def test_the_pre_roll_never_holds_more_than_the_configured_time() -> None:
    async def scenario() -> None:
        rig = make_rig(config=GatewayConfig(preroll_ms=100, retry_interval_s=0.02, open_timeout_s=0.3))
        connection, _ = await rig.open_tablet()
        await push(connection, quiet(2000))
        await push(connection, tone(400) + quiet(WINDOW_MS))
        # 100 ms of pre-roll, less the 100 ms of speech that passed before the detector fired
        assert len(rig.recognizer.received[0]) == (0 + 400 + WINDOW_MS) * 32

    run(scenario())


class BrokenSocket(FakeTabletSocket):
    async def send_text(self, text: str) -> None:
        raise ConnectionResetError("gone")

    async def send_bytes(self, data: bytes) -> None:
        raise ConnectionResetError("gone")

    async def close(self) -> None:
        raise ConnectionResetError("gone")


def test_a_socket_that_has_gone_does_not_break_the_gateway() -> None:
    async def scenario() -> None:
        rig = make_rig()
        socket = BrokenSocket()
        connection = rig.hub.connect(socket)
        await connection.on_text(json.dumps(HELLO))  # the first state message cannot be sent
        assert connection.phase is Phase.OPEN
        await rig.tutoring.speak("session-1", "Hello there!")
        await eventually(lambda: rig.synthesizer.started and not rig.synthesizer.playing)  # the stream ran to its end
        assert connection.runner.connection.mode is Mode.LISTENING
        await connection.on_close()
        assert connection.phase is Phase.CLOSED and rig.tutoring.of_type("connection_closed")[0]["reason"] == "ended"

    run(scenario())


def test_a_protocol_error_while_the_tutor_speaks_stops_the_tutor() -> None:
    async def scenario() -> None:
        rig = make_rig(synthesizer=FakeSynthesizer(chunks=300, chunk_delay_s=0.004))
        connection, tablet = await rig.open_tablet()
        await rig.tutoring.speak("session-1", "A long speech.")
        await eventually(lambda: rig.synthesizer.playing)
        await connection.on_text("not json")
        assert rig.synthesizer.playing == [] and connection.runner.connection.mode is Mode.CLOSED
        assert tablet.closed

    run(scenario())


def test_a_tablet_that_closes_before_saying_hello_is_closed_politely_and_never_announced() -> None:
    async def scenario() -> None:
        rig = make_rig()
        socket = FakeTabletSocket()
        connection = rig.hub.connect(socket)
        await connection.on_close()
        assert connection.phase is Phase.CLOSED and socket.closed
        assert socket.of_type("closed") == [{"type": "closed", "reason": "ended"}]
        assert rig.tutoring.sent == []

    run(scenario())


def test_a_closed_connections_unacknowledged_deliveries_are_forgotten_and_others_are_kept() -> None:
    async def scenario() -> None:
        rig = make_rig(words=("a", "b"))
        first, _ = await rig.open_tablet("conn-1", "tok-1")
        second, _ = await rig.open_tablet("conn-2", "tok-3")  # another session
        await push(first, tone(400) + quiet(WINDOW_MS))
        await push(second, tone(400) + quiet(WINDOW_MS))
        owners = dict(rig.hub._owners)
        assert set(owners.values()) == {"conn-1", "conn-2"}
        await first.on_close()
        assert set(rig.hub._owners.values()) == {"conn-2"}
        await rig.tutoring.say(type="ack", utterance_id=next(u for u, c in owners.items() if c == "conn-1"))
        assert rig.hub.unroutable == 1  # the first connection's delivery is no longer anyone's
        await rig.tutoring.say(type="ack", utterance_id=next(u for u, c in owners.items() if c == "conn-2"))
        assert rig.hub.unroutable == 1 and second.runner.connection.pending == ()

    run(scenario())


def test_second_hellos_are_counted_each_time() -> None:
    async def scenario() -> None:
        rig = make_rig()
        for number in (1, 2):
            connection, _ = await rig.open_tablet(f"conn-{number}", "tok-1")
            await connection.on_text(json.dumps({**HELLO, "connection_id": f"conn-{number}"}))
        assert rig.hub.protocol_errors == 2

    run(scenario())
