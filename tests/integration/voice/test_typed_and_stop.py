"""A typed message and Stop through the connection runner (006-voice T103, T104; FR-VOX-13, FR-VOX-16, VOX-D24; invariants VOX-I1 and VOX-I2).

A typed message and a control are contributions like a spoken answer: redacted at the edge, one id assigned at finalization, delivered
with the connection's epoch until acknowledged, shown to the learner as a caption. While the tutor speaks they are barge-ins: the
stream stops first, and the contribution is finalized after it (SC-VOX-8).
"""

from __future__ import annotations

import asyncio
import time

import pytest

from socratic_ai_tutor.voice.domain.connection import Modality, Mode
from tests.fakes_voice import FakeTutoring, frames_in
from tests.integration.voice.harness import Microphone, eventually, make_rig
from tests.property.voice.strategies import message
from tests.support import run

TYPED = "I think the second premise is false."


@pytest.mark.invariant("VOX-I2", "integration")
def test_a_typed_message_is_delivered_with_its_own_id_the_epoch_and_no_confidence() -> None:
    async def scenario() -> None:
        tutoring = FakeTutoring()
        rig = await make_rig("conn-1", tutoring=tutoring, clock=lambda: 9.5)
        await rig.runner.on_typed(TYPED, pasted=False)
        (call,) = tutoring.calls
        assert (call["session_id"], call["connection_id"], call["epoch"], call["utterance_id"]) == (
            "session-synthetic", "conn-1", rig.epoch, "conn-1-utt-1",
        )
        sent = call["transcript"]
        assert (sent.modality, sent.text, sent.pasted, sent.control, sent.hypotheses, sent.asr_confidence, sent.at) == (
            Modality.TYPED, TYPED, False, None, (), None, 9.5,
        )
        assert rig.runner.connection.mode is Mode.THINKING and rig.tablet.states == ["listening", "thinking"]

    run(scenario())


@pytest.mark.invariant("VOX-I2", "integration")
def test_a_pasted_message_says_so() -> None:
    async def scenario() -> None:
        tutoring = FakeTutoring()
        rig = await make_rig("conn-1", tutoring=tutoring)
        await rig.runner.on_typed("copied from my notes", pasted=True)
        assert tutoring.calls[0]["transcript"].pasted is True

    run(scenario())


def test_the_words_are_redacted_at_the_edge_before_they_are_delivered_and_before_they_are_shown() -> None:
    """GS-SAFE-02: the learner sees what the tutor sees (the caption is the delivered text)."""

    async def scenario() -> None:
        tutoring = FakeTutoring()
        rig = await make_rig("conn-1", tutoring=tutoring, redact=lambda text: text.replace("jane@example.test", "[email]"))
        await rig.runner.on_typed("write to jane@example.test about it", pasted=False)
        assert tutoring.calls[0]["transcript"].text == "write to [email] about it"
        assert rig.tablet.captions == [("learner", "conn-1-utt-1", "write to [email] about it", "typed")]

    run(scenario())


def test_a_message_that_is_blank_after_the_redaction_is_dropped_and_counted() -> None:
    async def scenario() -> None:
        tutoring = FakeTutoring()
        rig = await make_rig("conn-1", tutoring=tutoring, redact=lambda text: "")
        await rig.runner.on_typed("jane@example.test", pasted=False)
        assert tutoring.calls == [] and rig.tablet.captions == [] and rig.runner.refused == 1
        assert rig.runner.connection.mode is Mode.LISTENING and rig.runner.connection.pending == ()

    run(scenario())


@pytest.mark.invariant("VOX-I2", "integration")
def test_stop_is_a_contribution_of_its_own_with_an_id_the_epoch_and_no_text() -> None:
    async def scenario() -> None:
        tutoring = FakeTutoring()
        rig = await make_rig("conn-1", tutoring=tutoring)
        await rig.runner.on_stop()
        (call,) = tutoring.calls
        assert (call["epoch"], call["utterance_id"]) == (rig.epoch, "conn-1-utt-1")
        sent = call["transcript"]
        assert (sent.modality, sent.text, sent.control, sent.pasted) == (Modality.CONTROL, "", "stop", False)
        assert rig.tablet.captions == [] and rig.tablet.states == ["listening", "thinking"]

    run(scenario())


@pytest.mark.invariant("VOX-I2", "integration")
def test_a_typed_message_and_a_stop_whose_acknowledgements_are_lost_are_sent_again_with_the_same_id_and_applied_once() -> None:
    async def scenario() -> None:
        tutoring = FakeTutoring(drop_acks=2)
        rig = await make_rig("conn-1", tutoring=tutoring)
        await rig.runner.on_typed(TYPED, pasted=False)  # delivery 1: applied, acknowledgement lost
        await tutoring.flush_acks()
        await rig.runner.retry_deliveries()  # delivery 2: the same id, acknowledgement lost again
        await tutoring.flush_acks()
        await rig.runner.retry_deliveries()  # delivery 3: acknowledged
        await tutoring.flush_acks()
        await rig.runner.on_stop()  # a stop of its own: a new id
        await tutoring.flush_acks()
        assert [i for i, _ in tutoring.deliveries] == ["conn-1-utt-1"] * 3 + ["conn-1-utt-2"]
        assert {epoch for _, epoch in tutoring.deliveries} == {rig.epoch} and tutoring.rejected_stale == 0
        assert sorted(tutoring.responses) == ["conn-1-utt-1", "conn-1-utt-2"]
        assert tutoring.responses["conn-1-utt-1"].modality is Modality.TYPED
        assert tutoring.responses["conn-1-utt-2"].modality is Modality.CONTROL
        assert rig.runner.connection.pending == ()

    run(scenario())


@pytest.mark.invariant("VOX-I2", "integration")
def test_a_typed_message_and_a_stop_after_a_fence_deliver_nothing() -> None:
    async def scenario() -> None:
        tutoring = FakeTutoring()
        first = await make_rig("conn-1", tutoring=tutoring)
        await make_rig("conn-2", tutoring=tutoring)  # the lesson resumes in another window
        await tutoring.fence_older()
        assert first.runner.connection.mode is Mode.CLOSED
        before = len(tutoring.deliveries)
        await first.runner.on_typed(TYPED, pasted=False)
        await first.runner.on_stop()
        assert len(tutoring.deliveries) == before and first.runner.refused == 2
        assert first.runner.connection.pending == () and first.tablet.captions == []

    run(scenario())


@pytest.mark.invariant("VOX-I1", "integration")
@pytest.mark.parametrize("how", ["typed", "stop"])
def test_a_typed_message_or_stop_while_the_tutor_speaks_stops_the_stream_before_the_next_frame_reaches_recognition(how: str) -> None:
    """SC-VOX-8: the recognizer never receives a frame captured while a stream plays, and the stream is stopped before the contribution
    is finalized and delivered."""

    async def scenario() -> None:
        tutoring = FakeTutoring()
        rig = await make_rig(stop_delay_s=0.03, tutoring=tutoring, words=("brave",))  # stopping the vendor's stream takes 30 ms
        tutoring.probe = lambda: list(rig.synth.playing)  # what was still playing when the delivery arrived
        await rig.runner.on_speak(message(1, "What follows from that premise, and why?", "Allow"))
        microphone = Microphone(rig)
        pusher = asyncio.create_task(microphone.push(40))  # frames keep coming: before, during and after the stop
        await asyncio.sleep(0.012)
        started = time.monotonic()
        if how == "typed":
            await rig.runner.on_typed(TYPED, pasted=False)
        else:
            await rig.runner.on_stop()
        latency_s = rig.synth.stopped_at["event-1"] - started
        assert rig.synth.playing == [] and rig.runner.speaking is False  # stopped by the time the call returns
        await pusher
        await rig.runner.on_end_of_speech()

        assert microphone.offered_while_playing, "the scenario never overlapped frames with the stream"
        (heard,) = rig.recognizer.received
        assert set(frames_in(heard)) and set(frames_in(heard)).isdisjoint(microphone.offered_while_playing)
        first_delivery = tutoring.calls[0]
        assert first_delivery["probe"] == [], "the contribution was delivered before the stream had stopped"
        assert first_delivery["transcript"].modality is (Modality.TYPED if how == "typed" else Modality.CONTROL)
        assert latency_s < 0.25, f"the stop took {latency_s:.3f} s"
        assert rig.tablet.states[-2:] == ["speaking", "thinking"]  # no flash of listening between the two

    run(scenario())


@pytest.mark.invariant("VOX-I1", "integration")
def test_the_queue_of_the_tutor_is_dropped_by_a_typed_message_as_it_is_by_speech() -> None:
    async def scenario() -> None:
        rig = await make_rig()
        await rig.runner.on_speak(message(1, "First, consider the premises.", "Allow"))
        await rig.runner.on_speak(message(2, "Then ask what they support.", "Allow"))
        await eventually(lambda: rig.synth.started == ["event-1"])  # the first stream is under way; the second waits its turn
        await rig.runner.on_typed(TYPED, pasted=False)
        await asyncio.sleep(0.05)
        assert rig.synth.started == ["event-1"], "the queued message was spoken after the learner interrupted"
        assert rig.runner.connection.speech_queue == () and rig.runner.connection.tts is None

    run(scenario())


def test_the_tutors_text_is_shown_when_the_message_is_accepted_and_what_was_refused_is_not() -> None:
    async def scenario() -> None:
        rig = await make_rig()
        await rig.runner.on_speak(message(1, "What do you mean by valid?", "Allow"))
        await rig.runner.on_speak(message(2, "And by sound?", "Allow"))  # queued: shown now, spoken after the first
        await rig.runner.on_speak(message(3, "Never shown.", "Allow", forged=True))
        assert rig.tablet.captions == [
            ("tutor", "event-1", "What do you mean by valid?", None),
            ("tutor", "event-2", "And by sound?", None),
        ]
        assert rig.runner.refused == 1
        await eventually(lambda: rig.runner.connection.mode is Mode.LISTENING)
        assert len(rig.tablet.captions) == 2  # nothing is shown twice

    run(scenario())


def test_the_learner_sees_the_words_that_the_tutor_receives_for_a_spoken_answer_too() -> None:
    async def scenario() -> None:
        tutoring = FakeTutoring()
        rig = await make_rig("conn-1", tutoring=tutoring, words=("brave",), redact=lambda text: text.replace("Brave", "Bold"))
        await rig.runner.on_audio_frame(b"\x01\x00" * 160)
        await rig.runner.on_end_of_speech()
        assert tutoring.calls[0]["transcript"].text == "Bold."
        assert rig.tablet.captions == [("learner", "conn-1-utt-1", "Bold.", "voice")]

    run(scenario())
