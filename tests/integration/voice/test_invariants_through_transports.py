"""VOX-I1 and VOX-I2 repeated through every transport (006-voice T106, T107; the 'Integration' evidence of invariants.md).

The invariants are proved on the aggregate and tested on the runner and the hub; what a transport adds is the chance to lose them on the
way in or out (assumption A4). So the scenarios of the invariants' integration evidence are played here by a learner who is a client of the
transport, once through the WebSocket endpoint and once through the platform's room, over the same gateway of fakes: one speaker at a time
whatever interrupts the tutor (the learner's voice, a typed message, Stop), and a contribution with one id and the epoch however many times
its acknowledgement is lost, closed for good by a fence.
"""

from __future__ import annotations

import asyncio

import pytest

from tests.contract.voice.transport_harness import (
    ADAPTERS,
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
from tests.fakes_voice import FakeSynthesizer, frames_in
from tests.integration.voice.gateway_rig import WINDOW_MS, LoopbackTutoring, eventually, frames, quiet, tone
from tests.support import run

LONG_ANSWER = "Let me set out the whole argument, step by step, from the beginning."


@pytest.fixture(params=sorted(ADAPTERS))
def make(request: pytest.FixtureRequest) -> AdapterFactory:
    return ADAPTERS[request.param]


# --- VOX-I1: one speaker at a time -----------------------------------------------------------------------------------------------------


@pytest.mark.invariant("VOX-I1", "integration")
def test_the_learner_speaking_over_the_tutor_stops_the_stream_and_the_first_syllable_is_kept(make: AdapterFactory) -> None:
    async def scenario() -> None:
        adapter = make(synthesizer=FakeSynthesizer(chunks=200, chunk_delay_s=0.004, stop_delay_s=0.02))
        synthesizer = adapter.rig.synthesizer
        learner = await open_learner(adapter)
        await adapter.rig.tutoring.speak("session-1", LONG_ANSWER)
        await eventually(lambda: bool(synthesizer.playing))  # the stream itself, not only the client's `speaking`
        for chunk in frames(quiet(200) + tone(280)):
            await learner.send_audio(chunk)  # 280 ms of speech is an echo of the tutor, not the learner
        await settle()
        assert synthesizer.playing and states(learner)[-1] == "speaking" and adapter.rig.recognizer.received == []
        for chunk in frames(tone(40)):
            await learner.send_audio(chunk)  # 320 ms: the barge-in threshold is crossed
        await eventually(lambda: synthesizer.playing == [] and states(learner)[-1] == "listening")
        assert len(learner.audio) < 200, "the argument was not cut short"
        for chunk in frames(quiet(WINDOW_MS)):
            await learner.send_audio(chunk)
        await eventually(lambda: bool(adapter.rig.recognizer.received))
        assert len(frames_in(adapter.rig.recognizer.received[0])) > 0 and adapter.errors == []

    run(scenario())


@pytest.mark.invariant("VOX-I1", "integration")
@pytest.mark.parametrize("how", ["typed", "stop"])
def test_a_typed_message_or_stop_stops_the_stream_before_the_contribution_is_delivered_and_no_echo_is_recognized(make: AdapterFactory, how: str) -> None:
    """SC-VOX-8: the stream is stopped before the contribution is finalized and delivered, and the frames that were captured while the stream
    played (the learner's microphone hearing the tutor) are never recognized."""

    async def scenario() -> None:
        tutoring = LoopbackTutoring()
        adapter = make(tutoring=tutoring, synthesizer=FakeSynthesizer(chunks=200, chunk_delay_s=0.004, stop_delay_s=0.03), words=("brave",))
        synthesizer = adapter.rig.synthesizer
        playing_at_delivery: list[list[str]] = []
        send = tutoring.send

        async def probe(text: str) -> None:
            if '"transcript_final"' in text:
                playing_at_delivery.append(list(synthesizer.playing))  # what was still playing when the contribution went out
            await send(text)

        tutoring.send = probe  # type: ignore[method-assign]
        learner = await open_learner(adapter)
        await tutoring.speak("session-1", LONG_ANSWER)
        await eventually(lambda: bool(synthesizer.playing))
        for chunk in frames(tone(100)):
            await learner.send_audio(chunk)  # the microphone hears the tutor: less than a barge-in
        await learner.send_text(typed("I think it follows from both premises.") if how == "typed" else STOP)
        await eventually(lambda: bool(playing_at_delivery))
        assert playing_at_delivery[0] == [], "the contribution was delivered before the stream had stopped"
        assert synthesizer.playing == [] and states(learner)[-2:] == ["speaking", "thinking"], "a flash of listening between the stream and the thinking"
        for chunk in frames(quiet(WINDOW_MS)):
            await learner.send_audio(chunk)
        await settle()
        assert adapter.rig.recognizer.received == [] and adapter.rig.recognizer.calls == [], "audio captured while the tutor spoke was recognized"
        assert finals(adapter)[0]["modality"] == ("typed" if how == "typed" else "control") and adapter.errors == []

    run(scenario())


# --- VOX-I2: one id and the epoch for a contribution, and nothing after a fence -----------------------------------------------------------


@pytest.mark.invariant("VOX-I2", "integration")
def test_a_contribution_whose_acknowledgement_is_lost_is_delivered_again_with_the_same_id_and_the_epoch(make: AdapterFactory) -> None:
    async def scenario() -> None:
        adapter = make()
        tutoring = adapter.rig.tutoring
        learner = await open_learner(adapter)
        await learner.send_text(typed("It follows from both."))
        await eventually(lambda: len(finals(adapter)) >= 3)  # no acknowledgement: the gateway sends it again
        deliveries = finals(adapter)
        assert {d["utterance_id"] for d in deliveries} == {deliveries[0]["utterance_id"]} and {d["epoch"] for d in deliveries} == {1}
        await tutoring.ack_all()
        await learner.send_text(STOP)  # a contribution of its own: another id
        await eventually(lambda: {d["modality"] for d in finals(adapter)} == {"typed", "control"})
        ids = {d["modality"]: d["utterance_id"] for d in finals(adapter)}
        assert ids["typed"] != ids["control"]
        await tutoring.ack_all()
        count = len(finals(adapter))
        await asyncio.sleep(0.08)
        assert len(finals(adapter)) == count, "an acknowledged contribution was sent again"
        assert [c[2] for c in captions(learner)] == ["It follows from both."]  # the words, shown once, whatever the retries

    run(scenario())


@pytest.mark.invariant("VOX-I2", "integration")
def test_a_newer_connection_fences_the_older_one_which_closes_and_delivers_nothing_more(make: AdapterFactory) -> None:
    async def scenario() -> None:
        adapter = make()
        tutoring = adapter.rig.tutoring
        first = await open_learner(adapter, "tok-1", "conn-1")
        second = await open_learner(adapter, "tok-2", "conn-2")  # the lesson resumes in another window
        await tutoring.say(type="fence", session_id="session-1", epoch=tutoring.epochs["session-1"])
        await eventually(lambda: first.closed)
        assert first.texts[-1] == {"type": "closed", "reason": "fenced"} and not second.closed
        sent = len(tutoring.sent)
        await first.send_text(typed("From the window that was fenced."))
        await first.send_text(STOP)
        await second.send_text(typed("From the window that stays."))
        await eventually(lambda: len(tutoring.sent) > sent)
        await settle()
        assert [d["text"] for d in finals(adapter) if d["connection_id"] == "conn-1"] == []
        assert {d["connection_id"] for d in finals(adapter)} == {"conn-2"} and {d["epoch"] for d in finals(adapter)} == {2}
        assert tutoring.of_type("connection_closed") == [], "the fenced connection was reported as gone: the newer connection owns the session"
        opened = len(tutoring.of_type("connection_opened"))
        await hello(first, "tok-1", "conn-3")  # a fenced client that says hello again on the same transport is not served either
        await settle()
        assert len(tutoring.of_type("connection_opened")) == opened and list(adapter.rig.hub._connections) == ["conn-2"]

    run(scenario())
