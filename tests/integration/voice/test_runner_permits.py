"""VOX-D20: a call to a speech vendor takes its permit from the gate, for the length of that call (specs/006-voice; FAM-P2 S3 and S4,
FAM-P1 S2). With fakes of the neighbours: the runner asks a `PermitSource` for one permit per recognition and one per synthesis stream,
makes the call inside the block, and gives the permit back when the call ends, fails or is cut; a gate that cannot be read is a failed
call that sends nothing. The same arrangement against `004`'s real gate is `test_family_gate_permits.py` and `tests/integration/cross`."""

from __future__ import annotations

import asyncio
from collections.abc import AsyncIterator, Sequence
from contextlib import asynccontextmanager

import pytest

from socratic_ai_tutor.voice.application.ports import GateUnavailable, ProcessorNotPermitted
from socratic_ai_tutor.voice.domain.connection import Mode
from socratic_ai_tutor.voice.domain.recognition import Recognition
from tests.fakes_voice import FakeRecognizer, FakeSynthesizer, frame
from tests.integration.voice.harness import eventually, make_rig
from tests.property.voice.strategies import message
from tests.support import run


class LoggedPermits:
    """A `PermitSource` that writes `permit-enter` and `permit-exit` around every block into a log shared with the vendors, hands out a
    new permit each time, and can be told that the gate cannot be read."""

    def __init__(self, log: list[str]) -> None:
        self.log = log
        self.given: list[object] = []
        self.unavailable = False

    @asynccontextmanager
    async def permit(self) -> AsyncIterator[object]:
        if self.unavailable:
            raise GateUnavailable("the child gate could not be read")
        permit = object()
        self.given.append(permit)
        self.log.append("permit-enter")
        try:
            yield permit
        finally:
            self.log.append("permit-exit")


class LoggingRecognizer(FakeRecognizer):
    def __init__(self, log: list[str], *words: str) -> None:
        super().__init__(*words)
        self.log = log
        self.refuse = False

    async def recognize(self, pcm16: bytes, *, sample_rate: int, language: str, permit: object, keyterms: Sequence[str] = ()) -> Recognition:
        self.log.append("recognize")
        if self.refuse:
            raise ProcessorNotPermitted("simulated refusal")
        return await super().recognize(pcm16, sample_rate=sample_rate, language=language, permit=permit, keyterms=keyterms)  # type: ignore[arg-type]


class LoggingSynthesizer(FakeSynthesizer):
    def __init__(self, log: list[str], **options: object) -> None:
        super().__init__(**options)  # type: ignore[arg-type]
        self.log = log

    async def stream(self, speech, *, permit):
        self.log.append("stream-start")
        try:
            async for chunk in super().stream(speech, permit=permit):
                yield chunk
        finally:
            self.log.append("stream-end")


async def child_says(rig, number: int = 1) -> None:
    await rig.runner.on_audio_frame(frame(number))
    await rig.runner.on_end_of_speech()


def logged_rig(**options):
    log: list[str] = []
    permits = LoggedPermits(log)
    return log, permits, make_rig(permits=permits, recognizer=LoggingRecognizer(log, "brave", "brain"), synthesizer=LoggingSynthesizer(log), **options)


@pytest.mark.invariant("FAM-P2", "integration")
def test_every_utterance_is_recognized_inside_a_permit_of_its_own() -> None:
    async def scenario() -> None:
        log, permits, made = logged_rig()
        rig = await made
        await child_says(rig, 1)
        await child_says(rig, 2)
        assert log == ["permit-enter", "recognize", "permit-exit"] * 2, "a recognition was made outside its permit"
        assert len(permits.given) == 2 and permits.given[0] is not permits.given[1]
        assert [call["permit"] for call in rig.recognizer.calls] == permits.given  # the vendor got exactly the permit of its own call

    run(scenario())


@pytest.mark.invariant("FAM-P2", "integration")
def test_a_recognition_and_a_sentence_take_one_permit_each_and_none_is_held_between_calls() -> None:
    async def scenario() -> None:
        rig = await make_rig()  # the rig's own permit source counts what it gives and what is open
        assert (rig.permits.taken, rig.permits.open) == (0, 0)  # a connection holds no permit: nothing is asked until a call is made
        await child_says(rig)
        assert (rig.permits.taken, rig.permits.open) == (1, 0)
        await rig.runner.on_speak(message(1, "Brave!", "Allow"))
        await eventually(lambda: not rig.runner.speaking)
        assert (rig.permits.taken, rig.permits.open) == (2, 0)

    run(scenario())


@pytest.mark.invariant("FAM-P2", "integration")
def test_a_stream_is_played_inside_one_permit_that_ends_with_the_stream() -> None:
    async def scenario() -> None:
        log, permits, made = logged_rig()
        rig = await made
        await rig.runner.on_speak(message(1, "Brave!", "Allow"))
        await eventually(lambda: not rig.runner.speaking)
        assert log == ["permit-enter", "stream-start", "stream-end", "permit-exit"]
        assert len(permits.given) == 1 and rig.synth.permits == permits.given
        await rig.runner.on_speak(message(2, "Great!", "Allow"))
        await eventually(lambda: not rig.runner.speaking)
        assert len(permits.given) == 2 and permits.given[0] is not permits.given[1]  # the next sentence has its own permit

    run(scenario())


@pytest.mark.invariant("FAM-P2", "integration")
def test_a_stream_that_the_child_interrupts_has_given_its_permit_back_before_the_audio_is_forwarded() -> None:
    async def scenario() -> None:
        log, permits, made = logged_rig()
        rig = await made
        rig.synth.chunks, rig.synth.chunk_delay_s = 200, 0.004  # a long story
        await rig.runner.on_speak(message(1, "A long story about a brave knight.", "Allow"))
        await eventually(lambda: rig.synth.playing)
        assert permits.given and log[-1] != "permit-exit"
        await rig.runner.on_vad_start()  # barge-in: the stream is stopped before the state that lets the child's audio through
        assert rig.runner.connection.mode is Mode.LISTENING and not rig.runner.speaking
        assert log[-2:] == ["stream-end", "permit-exit"], "the stream's permit was still held after the stream was stopped"

    run(scenario())


@pytest.mark.invariant("FAM-P2", "integration")
def test_a_gate_that_cannot_be_read_is_a_failed_recognition_and_nothing_is_sent_and_the_next_utterance_goes_through() -> None:
    async def scenario() -> None:
        log, permits, made = logged_rig()
        rig = await made
        permits.unavailable = True
        await child_says(rig, 1)
        assert log == [] and rig.recognizer.received == [], "the vendor was called without a permit"
        assert rig.runner.recognition_failures == 1 and rig.tutoring.calls == [] and rig.runner.connection.pending == ()
        permits.unavailable = False
        await child_says(rig, 2)
        assert log == ["permit-enter", "recognize", "permit-exit"] and len(rig.tutoring.calls) == 1
        assert rig.runner.recognition_failures == 1

    run(scenario())


@pytest.mark.invariant("FAM-P2", "integration")
def test_a_gate_that_cannot_be_read_is_a_failed_synthesis_and_the_connection_goes_back_to_listening() -> None:
    async def scenario() -> None:
        log, permits, made = logged_rig()
        rig = await made
        permits.unavailable = True
        await rig.runner.on_speak(message(1, "Brave!", "Allow"))
        await eventually(lambda: not rig.runner.speaking)
        assert log == [] and rig.synth.started == [] and rig.tablet.audio == [], "the vendor was called without a permit"
        assert rig.runner.speech_failures == 1 and rig.runner.connection.mode is Mode.LISTENING

    run(scenario())


@pytest.mark.invariant("FAM-P2", "integration")
def test_a_vendor_that_refuses_the_permit_is_a_failed_recognition_and_the_permit_is_given_back() -> None:
    async def scenario() -> None:
        log, _permits, made = logged_rig()
        rig = await made
        rig.recognizer.refuse = True  # type: ignore[attr-defined]
        await child_says(rig, 1)
        assert log == ["permit-enter", "recognize", "permit-exit"] and rig.runner.recognition_failures == 1
        assert rig.tutoring.calls == []

    run(scenario())


@pytest.mark.invariant("FAM-P2", "integration")
def test_a_permit_is_given_back_when_the_vendor_fails_in_the_middle_of_a_stream() -> None:
    async def scenario() -> None:
        log, _permits, made = logged_rig()
        rig = await made
        rig.synth.fail_after = 3
        await rig.runner.on_speak(message(1, "Brave!", "Allow"))
        await eventually(lambda: not rig.runner.speaking)
        assert log == ["permit-enter", "stream-start", "stream-end", "permit-exit"] and rig.runner.speech_failures == 1

    run(scenario())


@pytest.mark.invariant("FAM-P2", "integration")
def test_a_connection_that_is_closed_while_a_permit_is_held_gives_it_back() -> None:
    async def scenario() -> None:
        log, _permits, made = logged_rig()
        rig = await made
        rig.synth.chunks, rig.synth.chunk_delay_s = 400, 0.004
        await rig.runner.on_speak(message(1, "A very long story.", "Allow"))
        await eventually(lambda: rig.synth.playing)
        await rig.runner.on_disconnect("ended")
        await asyncio.sleep(0)
        assert log[-1] == "permit-exit" and rig.synth.playing == []

    run(scenario())
