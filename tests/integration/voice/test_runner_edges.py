"""What `ConnectionRunner` hands to its neighbours, field by field, and how it counts its failures.

Written from the surviving mutants of `mutmut run` on `voice/application` (constitution III: kill score >= 80 % on
application code): a runner that passes `None` where a permit or a session id belongs would still look healthy
to a test that only checks the flow, so these tests check what each neighbour receives.
"""

from __future__ import annotations

import pytest

from socratic_ai_tutor.voice.application.ports import SpeechUnavailable
from socratic_ai_tutor.voice.domain.audio import MAX_UTTERANCE_SECONDS, SAMPLE_RATE
from socratic_ai_tutor.voice.domain.connection import Mode, Transcript
from tests.fakes_voice import FakeGate, frame
from tests.integration.voice.harness import Microphone, eventually, make_rig
from tests.property.voice.strategies import message
from tests.support import SyntheticDataOnly, run


async def child_says(rig, number: int = 1) -> None:
    await rig.runner.on_audio_frame(frame(number))
    await rig.runner.on_end_of_speech()


def test_the_tutoring_service_receives_every_field_of_the_delivery() -> None:
    async def scenario() -> None:
        rig = await make_rig(clock=lambda: 12.5)
        await child_says(rig)
        (call,) = rig.tutoring.calls
        assert call == dict(
            session_id="session-synthetic",
            connection_id="conn-1",
            epoch=rig.epoch,
            utterance_id="conn-1-utt-1",
            transcript=Transcript("Brave.", (("Brave.", 0.9), ("Braves.", 0.4)), 0.9, ("en",), 12.5),
        )

    run(scenario())


def test_the_recognizer_receives_the_sample_rate_the_language_and_the_permit() -> None:
    async def scenario() -> None:
        rig = await make_rig()
        await child_says(rig)
        (call,) = rig.recognizer.calls
        assert call["sample_rate"] == SAMPLE_RATE == 16_000
        assert call["language"] == "en-US"
        assert isinstance(call["permit"], SyntheticDataOnly)

    run(scenario())


def test_the_synthesizer_receives_the_permit_and_the_tablet_every_chunk() -> None:
    async def scenario() -> None:
        rig = await make_rig()
        await rig.runner.on_speak(message(1, "Brave!", "Allow"))
        await eventually(lambda: not rig.runner.speaking)
        assert len(rig.synth.permits) == 1 and isinstance(rig.synth.permits[0], SyntheticDataOnly)
        assert rig.tablet.audio == [b"\x01\x00" * 160] * 8

    run(scenario())


def test_a_redaction_is_applied_to_every_hypothesis_and_the_best_sets_the_text() -> None:
    async def scenario() -> None:
        rig = await make_rig(words=("brave",), redact=lambda text: text.replace("Brave", "[name]"))
        await child_says(rig)
        transcript = rig.tutoring.calls[0]["transcript"]
        assert transcript.text == "[name]." and transcript.hypotheses[0] == ("[name].", 0.9)
        assert transcript.hypotheses[1] == ("[name]s.", 0.4)  # the redaction saw this hypothesis too

    run(scenario())


def test_a_redaction_that_empties_the_best_hypothesis_delivers_nothing() -> None:
    async def scenario() -> None:
        rig = await make_rig(redact=lambda text: "" if text == "Brave." else text)
        await child_says(rig)
        assert rig.tutoring.calls == [] and rig.runner.connection.pending == ()

    run(scenario())


def test_a_redaction_that_empties_a_lesser_hypothesis_drops_only_that_one() -> None:
    async def scenario() -> None:
        rig = await make_rig(redact=lambda text: "" if text == "Braves." else text)
        await child_says(rig)
        transcript = rig.tutoring.calls[0]["transcript"]
        assert transcript.hypotheses == (("Brave.", 0.9),) and transcript.asr_confidence == 0.9

    run(scenario())


def test_a_korean_locale_is_reported_as_korean() -> None:
    async def scenario() -> None:
        rig = await make_rig()
        rig.runner._language = "ko-KR"  # the locale the pipeline chose for this utterance
        await child_says(rig)
        assert rig.tutoring.calls[0]["transcript"].languages == ("ko",)

    run(scenario())


def test_vendor_failures_are_counted_and_lose_nothing_else() -> None:
    async def scenario() -> None:
        rig = await make_rig(fail_recognitions=2, words=("brave",))
        await child_says(rig, 1)
        await child_says(rig, 2)
        assert rig.runner.recognition_failures == 2 and rig.tutoring.calls == []
        await child_says(rig, 3)  # the vendor is back
        assert rig.runner.recognition_failures == 2 and len(rig.tutoring.calls) == 1

    run(scenario())


def test_a_failed_delivery_stays_pending_is_counted_and_goes_out_on_the_next_retry() -> None:
    async def scenario() -> None:
        rig = await make_rig()
        rig.tutoring.fail_sends = 2
        await child_says(rig)
        await rig.runner.retry_deliveries()
        assert rig.runner.send_failures == 2 and rig.tutoring.calls == []
        assert [p.utterance_id for p in rig.runner.connection.pending] == ["conn-1-utt-1"]
        await rig.runner.retry_deliveries()
        assert rig.runner.send_failures == 2 and rig.tutoring.calls[0]["utterance_id"] == "conn-1-utt-1"

    run(scenario())


def test_refused_speak_messages_and_failed_streams_are_counted_one_by_one() -> None:
    async def scenario() -> None:
        rig = await make_rig(fail_after=1)
        await rig.runner.on_speak(message(1, "Brave!", "Allow", forged=True))
        await rig.runner.on_speak(message(2, "Great job!", "Allow", forged=True))
        assert rig.runner.refused == 2
        for number in (3, 4):
            await rig.runner.on_speak(message(number, "Hello!", "Allow"))
            await eventually(lambda: not rig.runner.speaking)
        assert rig.runner.speech_failures == 2 and rig.runner.connection.mode is Mode.LISTENING

    run(scenario())


def test_audio_segments_are_numbered_from_zero_in_order() -> None:
    async def scenario() -> None:
        gate = FakeGate({"core", "audio"})
        rig = await make_rig(gate=gate, words=("a", "b", "c"))
        assert rig.runner.audio_stopped is False
        for number in (1, 2, 3):
            await child_says(rig, number)
        assert rig.runner.audio_stopped is False
        assert [put.key.rsplit("/", 1)[-1] for put in rig.objects.puts] == ["0", "1", "2"]

    run(scenario())


def test_the_audio_of_one_utterance_is_cut_at_the_limit_and_not_a_frame_over() -> None:
    async def scenario() -> None:
        rig = await make_rig()
        cap = MAX_UTTERANCE_SECONDS * SAMPLE_RATE * 2
        for number in range(cap // 320 + 50):  # fifty frames more than a whole minute
            await rig.runner.on_audio_frame(frame(number % 1000))
        await rig.runner.on_end_of_speech()
        assert len(rig.recognizer.received[0]) == cap == 1_920_000

    run(scenario())


def test_the_runner_ends_a_connection_with_the_reason_it_was_given() -> None:
    async def scenario() -> None:
        ended = await make_rig("conn-1")
        await ended.runner.on_disconnect()
        assert ended.tablet.closed == ["ended"] and ended.runner.connection.mode is Mode.CLOSED
        errored = await make_rig("conn-2")
        await errored.runner.on_disconnect("error")
        assert errored.tablet.closed == ["error"]
        with pytest.raises(ValueError):
            await (await make_rig("conn-3")).runner.on_disconnect("fenced")

    run(scenario())


def test_a_runner_is_not_speaking_before_and_after_the_tutor_does() -> None:
    async def scenario() -> None:
        rig = await make_rig(stop_delay_s=0.01)
        assert rig.runner.speaking is False
        await rig.runner.on_speak(message(1, "Brave!", "Allow"))
        assert rig.runner.speaking is True
        await rig.runner.on_vad_start()
        assert rig.runner.speaking is False
        await Microphone(rig).push(1)

    run(scenario())


def test_a_speech_vendor_failure_keeps_its_message() -> None:
    assert str(SpeechUnavailable("the service did not answer in time")) == "the service did not answer in time"
    assert SpeechUnavailable("x").retryable is True and SpeechUnavailable("x").retry_after_s is None
    error = SpeechUnavailable("x", retryable=False, retry_after_s=3)
    assert (error.retryable, error.retry_after_s) == (False, 3)


def test_keyterms_reach_the_recognizer_until_a_new_list_replaces_them() -> None:
    async def scenario() -> None:
        rig = await make_rig(words=("a", "b", "c"))
        await child_says(rig, 1)
        await rig.runner.on_keyterms(["brave", " brain ", "brave"])
        await child_says(rig, 2)
        await child_says(rig, 3)
        await rig.runner.on_keyterms([])
        rig.recognizer.words.append("d")
        await child_says(rig, 4)
        assert [call["keyterms"] for call in rig.recognizer.calls] == [(), ("brave", "brain"), ("brave", "brain"), ()]
        with pytest.raises(ValueError):
            await rig.runner.on_keyterms("brave")  # type: ignore[arg-type]

    run(scenario())
