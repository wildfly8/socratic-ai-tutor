"""The contract of a `ClientTransport` adapter (006-voice T106, VOX-D22, FR-VOX-1; assumption A4 of invariants.md).

VOX-I1 to VOX-I3 hold for the learner's connection if the transport keeps a few things, and an adapter is where they could be lost: one
learner per connection, bound to the session of the product's token and to nothing else; `hello` first; the epoch from `001`'s `opened`
before anything is accepted; `text`, `stop`, `talk_button` and audio only from the learner's own participant; the gateway's words and audio
reaching that learner and no other, each channel in order; a fence that closes the connection and lets nothing more through in either
direction; a learner who goes away reported once; and a transport that fails never raising into the gateway. Every adapter passes the same
tests through `tests/contract/voice/transport_harness.py`'s `Adapter`: the WebSocket endpoint (the baseline) and the platform's room
(`tests/fakes_platform.py`, T107).

The tests say what the transport must do, not how the hub does it: the hub's own behaviour is tested in `tests/integration/voice/`.
"""

from __future__ import annotations

import asyncio
import json

import pytest

from socratic_ai_tutor.voice.application.gateway import GatewayConfig
from tests.contract.voice.transport_harness import (
    ADAPTERS,
    ERROR,
    STOP,
    AdapterFactory,
    captions,
    finals,
    hello,
    open_learner,
    settle,
    states,
    typed,
)
from tests.integration.voice.gateway_rig import WINDOW_MS, LoopbackTutoring, eventually, frames, quiet, tone
from tests.support import run


@pytest.fixture(params=sorted(ADAPTERS))
def make(request: pytest.FixtureRequest) -> AdapterFactory:
    return ADAPTERS[request.param]



# --- one learner, bound to the session of the token ----------------------------------------------------------------------------------


def test_hello_binds_the_connection_to_the_session_of_the_token_and_to_no_other(make: AdapterFactory) -> None:
    async def scenario() -> None:
        adapter = make()
        learner = await open_learner(adapter, "tok-3", "conn-3")
        assert adapter.rig.tutoring.of_type("connection_opened") == [{"type": "connection_opened", "session_id": "session-3", "connection_id": "conn-3"}]
        assert learner.texts == [{"type": "state", "state": "listening"}] and not learner.closed
        assert list(adapter.rig.hub._connections) == ["conn-3"] and adapter.rig.hub._connections["conn-3"].session_id == "session-3"

    run(scenario())


def test_what_the_gateway_says_reaches_the_learner_it_is_for_and_no_other_learner(make: AdapterFactory) -> None:
    async def scenario() -> None:
        adapter = make()
        mine = await open_learner(adapter, "tok-1", "conn-a")
        other = await open_learner(adapter, "tok-3", "conn-b")
        await adapter.rig.tutoring.speak("session-1", "Why does that follow?", event="e-a")
        await eventually(lambda: len(mine.audio) == 8 and states(mine)[-1] == "listening")
        await settle()
        assert captions(mine) == [("tutor", "e-a", "Why does that follow?", None)]
        assert other.audio == [] and other.texts == [{"type": "state", "state": "listening"}], "another session's learner was told something"

    run(scenario())


def test_a_second_participant_cannot_take_over_a_connection_by_saying_its_id(make: AdapterFactory) -> None:
    async def scenario() -> None:
        adapter = make()
        mine = await open_learner(adapter, "tok-1", "conn-a")
        intruder = await adapter.join("tok-1")
        await hello(intruder, "tok-1", "conn-a")  # the same connection id, with a valid token
        await eventually(lambda: intruder.closed)
        assert intruder.texts[-1] == ERROR
        assert not mine.closed and mine.texts == [{"type": "state", "state": "listening"}]
        assert [m["type"] for m in adapter.rig.tutoring.sent] == ["connection_opened"], "the intruder opened or closed something of the learner's"
        await mine.send_text(typed("Still here."))
        await eventually(lambda: finals(adapter))
        assert finals(adapter)[0]["text"] == "Still here."

    run(scenario())


def test_only_the_learners_participant_speaks_for_the_connection(make: AdapterFactory) -> None:
    async def scenario() -> None:
        adapter = make()
        if not adapter.has_strangers:
            pytest.skip("a WebSocket has one participant: the socket, bound to the session by the token, is the learner's alone")
        learner = await open_learner(adapter)
        before = list(adapter.rig.tutoring.sent)
        for message in (typed("I am not the learner."), STOP, json.dumps({"type": "talk_button", "state": "down"})):
            await adapter.stranger_sends(learner, message)
        await settle()
        assert adapter.rig.tutoring.sent == before, "a participant who is not the learner reached the tutoring service"
        assert learner.texts == [{"type": "state", "state": "listening"}] and not learner.closed
        await learner.send_text(typed("But I am."))
        await eventually(lambda: finals(adapter))
        assert [d["text"] for d in finals(adapter)] == ["But I am."]

    run(scenario())


# --- hello first, and the epoch before anything is accepted ------------------------------------------------------------------------------


def test_nothing_the_learner_sends_before_hello_is_accepted(make: AdapterFactory) -> None:
    async def scenario() -> None:
        adapter = make()
        learner = await adapter.join("tok-1")
        for message in (typed("Before hello."), STOP, json.dumps({"type": "talk_button", "state": "down"})):
            await learner.send_text(message)
        await learner.send_audio(tone(100))
        await settle()
        assert adapter.rig.tutoring.sent == [] and learner.texts == [] and not learner.closed
        assert adapter.rig.hub.protocol_errors == 0 and adapter.rig.hub._connections == {}
        await hello(learner, "tok-1", "conn-1")
        await eventually(lambda: states(learner) == ["listening"])

    run(scenario())


def test_a_second_hello_on_a_connection_is_a_protocol_error(make: AdapterFactory) -> None:
    async def scenario() -> None:
        adapter = make()
        learner = await open_learner(adapter)
        await hello(learner, "tok-1", "conn-2")
        await eventually(lambda: learner.closed)
        assert learner.texts[-1] == ERROR and adapter.rig.hub.protocol_errors == 1
        assert [m["type"] for m in adapter.rig.tutoring.sent] == ["connection_opened", "connection_closed"] and adapter.rig.tutoring.sent[-1]["reason"] == "error"

    run(scenario())


def test_an_unknown_token_closes_the_connection_and_the_tutoring_service_hears_nothing(make: AdapterFactory) -> None:
    async def scenario() -> None:
        adapter = make()
        learner = await adapter.join("tok-1")
        await hello(learner, "not-a-token", "conn-1")
        await eventually(lambda: learner.closed)
        assert learner.texts == [ERROR] and learner.audio == []
        assert adapter.rig.tutoring.sent == [] and adapter.rig.hub.auth_failures == 1 and adapter.rig.hub._connections == {}

    run(scenario())


def test_nothing_is_accepted_until_the_tutoring_service_has_given_the_epoch_and_the_epoch_is_on_everything_after(make: AdapterFactory) -> None:
    async def scenario() -> None:
        tutoring = LoopbackTutoring(auto_open=False)
        adapter = make(tutoring=tutoring)
        learner = await adapter.join("tok-1")
        await hello(learner, "tok-1", "conn-1")
        await eventually(lambda: tutoring.of_type("connection_opened"))
        for message in (typed("Too early."), STOP):
            await learner.send_text(message)
        await learner.send_audio(tone(100))
        await settle()
        assert tutoring.of_type("transcript_final") == [] and learner.texts == [], "the connection was used before it was open"
        await tutoring.say(type="opened", connection_id="conn-1", epoch=7)
        await eventually(lambda: states(learner)[:1] == ["listening"])
        await learner.send_text(typed("On time."))
        for _ in range(100):  # contributions are delivered in order, each when the one before is acknowledged
            await tutoring.ack_all()
            if any(d["text"] == "On time." for d in tutoring.of_type("transcript_final")):
                break
            await asyncio.sleep(0.01)
        else:
            raise AssertionError("the message sent when the connection was open was never delivered")
        # what was sent before the epoch was known is dropped or waits for it, as the transport's way of reading is; either way it carries the epoch
        assert {d["epoch"] for d in tutoring.of_type("transcript_final")} == {7}

    run(scenario())


def test_a_tutoring_service_that_does_not_answer_ends_the_connection_with_error(make: AdapterFactory) -> None:
    async def scenario() -> None:
        tutoring = LoopbackTutoring(auto_open=False)
        adapter = make(tutoring=tutoring, config=GatewayConfig(retry_interval_s=0.02, open_timeout_s=0.1))
        learner = await adapter.join("tok-1")
        await hello(learner, "tok-1", "conn-1")
        await eventually(lambda: learner.closed, timeout_s=2.0)
        assert learner.texts == [ERROR] and adapter.rig.hub.open_timeouts == 1
        assert [m["type"] for m in tutoring.sent] == ["connection_opened", "connection_closed"]

    run(scenario())


# --- what the learner says, and what the gateway says, carried whole and in order ---------------------------------------------------------


def test_a_typed_message_and_stop_and_the_button_reach_the_gateway_as_what_they_are(make: AdapterFactory) -> None:
    async def scenario() -> None:
        adapter = make()
        learner = await open_learner(adapter)
        await learner.send_text(typed("It follows from both.", pasted=True))
        await eventually(lambda: len(finals(adapter)) == 1)
        await adapter.rig.tutoring.ack_all()  # contributions are delivered in order: the next goes out when this one is acknowledged
        await learner.send_text(STOP)
        await eventually(lambda: len(finals(adapter)) == 2)
        first, second = finals(adapter)
        assert (first["modality"], first["text"], first["pasted"]) == ("typed", "It follows from both.", True)
        assert (second["modality"], second["text"], second["control"]) == ("control", "", "stop")
        assert captions(learner) == [("learner", first["utterance_id"], "It follows from both.", "typed")]  # a Stop has no words to show
        await adapter.rig.tutoring.ack_all()
        await learner.send_text(json.dumps({"type": "talk_button", "state": "down"}))
        await learner.send_audio(tone(600))
        await learner.send_text(json.dumps({"type": "talk_button", "state": "up"}))
        await eventually(lambda: len(finals(adapter)) == 3)
        third = finals(adapter)[2]
        assert (third["modality"], third["text"]) == ("voice", "Brave.")  # the button's utterance, recognized

    run(scenario())


def test_the_learners_audio_reaches_the_recognizer_whole_and_in_order(make: AdapterFactory) -> None:
    async def scenario() -> None:
        adapter = make()
        learner = await open_learner(adapter)
        for chunk in frames(quiet(400) + tone(400) + quiet(WINDOW_MS)):
            await learner.send_audio(chunk)
        await eventually(lambda: finals(adapter))
        (heard,) = adapter.rig.recognizer.received
        assert len(heard) == (200 + 400 + WINDOW_MS) * 32 and tone(400) in heard  # the tone's bytes, none lost, none reordered, between the quiet around them
        assert captions(learner) == [("learner", "utt-1", "Brave.", "voice")]

    run(scenario())


def test_the_tutors_words_and_audio_reach_the_learner_whole_each_channel_in_order(make: AdapterFactory) -> None:
    async def scenario() -> None:
        adapter = make()
        learner = await open_learner(adapter)
        await adapter.rig.tutoring.speak("session-1", "What would count as a counterexample?", event="e-1")
        await eventually(lambda: len(learner.audio) == 8 and states(learner)[-1] == "listening")
        assert [(m["type"], m.get("state") or m.get("speaker")) for m in learner.texts] == [
            ("state", "listening"), ("caption", "tutor"), ("state", "speaking"), ("state", "listening"),
        ]
        assert learner.audio == [b"\x01\x00" * 160] * 8

    run(scenario())


@pytest.mark.parametrize(
    "invalid",
    [
        pytest.param("garbage", id="not-json"),
        pytest.param(json.dumps({"type": "mystery"}), id="unknown-type"),
        pytest.param(typed("   "), id="blank-text"),
        pytest.param(json.dumps({"type": "talk_button", "state": "sideways"}), id="bad-button"),
        pytest.param(b"\x00\x01\x02", id="audio-not-whole-10ms"),
    ],
)
def test_a_message_that_is_not_in_the_contract_ends_the_connection_with_error(make: AdapterFactory, invalid: str | bytes) -> None:
    async def scenario() -> None:
        adapter = make()
        if isinstance(invalid, bytes) and getattr(adapter, "rechunks_audio", False):
            pytest.skip("this transport makes whole 10 ms frames of whatever its platform delivers (tests/unit/voice/test_transport_livekit.py)")
        learner = await open_learner(adapter)
        if isinstance(invalid, bytes):
            await learner.send_audio(invalid)
        else:
            await learner.send_text(invalid)
        await eventually(lambda: learner.closed)
        assert learner.texts[-1] == ERROR and adapter.rig.hub.protocol_errors == 1
        assert adapter.rig.tutoring.of_type("connection_closed")[0]["reason"] == "error" and adapter.rig.hub._connections == {}

    run(scenario())


# --- the end of a connection ---------------------------------------------------------------------------------------------------------------


def test_a_fence_closes_the_connection_and_lets_nothing_more_through_in_either_direction(make: AdapterFactory) -> None:
    async def scenario() -> None:
        adapter = make()
        tutoring = adapter.rig.tutoring
        old = await open_learner(adapter, "tok-1", "conn-a")
        new = await open_learner(adapter, "tok-2", "conn-b")
        await tutoring.say(type="fence", session_id="session-1", epoch=tutoring.epochs["session-1"])
        await eventually(lambda: old.closed)
        assert old.texts[-1] == {"type": "closed", "reason": "fenced"} and not new.closed
        sent_before = len(tutoring.sent)
        for message in (typed("From the fenced window."), STOP):
            await old.send_text(message)
        await old.send_audio(tone(200))
        await tutoring.speak("session-1", "Go on.", event="e-b")
        await eventually(lambda: len(new.audio) == 8)
        await settle()
        assert len(tutoring.sent) == sent_before, "a fenced connection reached the tutoring service, or was reported to it as gone"
        assert old.audio == [] and old.texts[-1] == {"type": "closed", "reason": "fenced"}, "a fenced connection was told something more"
        assert [m["type"] for m in tutoring.sent].count("connection_closed") == 0 and list(adapter.rig.hub._connections) == ["conn-b"]

    run(scenario())


def test_a_learner_who_goes_away_is_reported_to_the_tutoring_service_once_as_ended(make: AdapterFactory) -> None:
    async def scenario() -> None:
        adapter = make()
        learner = await open_learner(adapter)
        await learner.leave()
        await eventually(lambda: adapter.rig.tutoring.of_type("connection_closed"))
        await settle()
        assert [m["reason"] for m in adapter.rig.tutoring.of_type("connection_closed")] == ["ended"] and adapter.rig.hub._connections == {}

    run(scenario())


def test_a_link_that_has_broken_never_raises_into_the_gateway_and_the_learner_is_still_reported_once(make: AdapterFactory) -> None:
    async def scenario() -> None:
        adapter = make()
        learner = await open_learner(adapter)
        learner.break_link()  # whatever the gateway sends to this learner now fails, as to a phone that has lost its network
        await adapter.rig.tutoring.speak("session-1", "Are you there?", event="e-1")
        await eventually(lambda: adapter.rig.synthesizer.started == ["e-1"])
        await settle()
        await learner.leave()
        await eventually(lambda: adapter.rig.tutoring.of_type("connection_closed"))
        await settle()
        assert [m["reason"] for m in adapter.rig.tutoring.of_type("connection_closed")] == ["ended"] and adapter.rig.hub._connections == {}
        assert adapter.errors == [], "the gateway raised into the transport"

    run(scenario())
