"""VOX-I1 integration: the connection runner with a fake synthesizer and a scripted microphone and VAD (the Pipecat
pipeline of T031 repeats this test once it exists)."""

from __future__ import annotations

import asyncio
import time

import pytest

from socratic_ai_tutor.voice.domain.connection import Mode
from tests.fakes_voice import frames_in
from tests.integration.voice.harness import Microphone, eventually, make_rig
from tests.property.voice.strategies import message
from tests.support import run


@pytest.mark.invariant("VOX-I1", "integration")
def test_the_recognizer_never_receives_frames_captured_while_a_stream_plays() -> None:
    async def scenario() -> None:
        rig = await make_rig(stop_delay_s=0.03)  # stopping the vendor's stream takes 30 ms
        await rig.runner.on_speak(message(1, "What follows from that premise, and why?", "Allow"))
        microphone = Microphone(rig)
        pusher = asyncio.create_task(microphone.push(40))  # frames keep coming: before, during and after the barge-in
        await asyncio.sleep(0.012)
        started = time.monotonic()
        await rig.runner.on_vad_start()  # the learner interrupts
        latency_s = rig.synth.stopped_at["event-1"] - started
        await pusher
        await rig.runner.on_end_of_speech()

        assert rig.synth.playing == [] and rig.runner.connection.mode in (Mode.LISTENING, Mode.THINKING)
        assert microphone.offered_while_playing, "the scenario never overlapped frames with the stream"
        (heard,) = rig.recognizer.received
        received = set(frames_in(heard))
        assert received, "frames after the barge-in were never forwarded"
        assert received.isdisjoint(microphone.offered_while_playing), "audio captured during a stream was recognized"
        assert latency_s < 0.25, f"barge-in took {latency_s:.3f} s"

    run(scenario())


@pytest.mark.invariant("VOX-I1", "integration")
def test_streams_play_one_at_a_time_in_order_and_listening_resumes_after_the_last() -> None:
    async def scenario() -> None:
        rig = await make_rig()
        await rig.runner.on_speak(message(1, "First, consider the premises.", "Allow"))
        await rig.runner.on_speak(message(2, "What do they support?", "Allow"))  # queued behind the first
        await rig.runner.on_speak(message(3, "Take your time.", "Preapproved"))
        microphone = Microphone(rig)
        await microphone.push(30)  # all of it during playback
        await eventually(lambda: rig.runner.connection.mode is Mode.LISTENING)
        assert rig.synth.started == ["event-1", "event-2", "event-3"]
        assert rig.synth.max_concurrent == 1
        assert rig.runner.connection.mode is Mode.LISTENING and rig.tablet.states[-1] == "listening"
        await microphone.push(5)
        await rig.runner.on_end_of_speech()
        (heard,) = rig.recognizer.received
        assert set(frames_in(heard)).isdisjoint(microphone.offered_while_playing)
        assert set(frames_in(heard)) <= set(microphone.offered)

    run(scenario())


@pytest.mark.invariant("VOX-I1", "integration")
def test_a_forged_speak_message_plays_nothing() -> None:
    async def scenario() -> None:
        rig = await make_rig()
        await rig.runner.on_speak(message(1, "What do they support?", "Allow", forged=True))
        assert rig.synth.started == [] and rig.runner.refused == 1
        assert rig.runner.connection.mode is Mode.LISTENING

    run(scenario())


@pytest.mark.invariant("VOX-I1", "integration")
def test_a_vendor_failure_mid_stream_returns_the_connection_to_listening() -> None:
    async def scenario() -> None:
        rig = await make_rig(fail_after=2)
        await rig.runner.on_speak(message(1, "What do they support?", "Allow"))
        await eventually(lambda: rig.runner.connection.mode is Mode.LISTENING)
        assert rig.runner.speech_failures == 1 and rig.synth.playing == []

    run(scenario())
