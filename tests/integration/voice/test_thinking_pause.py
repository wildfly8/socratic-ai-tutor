"""Thinking pauses through the gateway: scripted audio with a three-second pause (006-voice T102; FR-VOX-2, VOX-D14, VOX-D23, SC-VOX-7).

The learner's audio is a tone (speech) and zeros (a quiet room); the endpointer decides on silence alone. A pause shorter than the
silence window never splits an answer into two contributions, one as long as the window does, a longer window (the learner's choice, VOX-Q18)
keeps a three-second pause inside one answer, and the tutor is silent from the first word to the decision.
"""

from __future__ import annotations

import json

import pytest

from socratic_ai_tutor.voice.application.gateway import GatewayConfig
from socratic_ai_tutor.voice.domain.endpointer import EndpointerConfig
from tests.fakes_voice import FakeSynthesizer
from tests.integration.voice.gateway_rig import WINDOW_MS, eventually, make_rig, push, quiet, tone
from tests.support import run

PATIENT_MS = 3500  # the "patient" setting of VOX-D23
PRE_ROLL_MS = 200  # audio kept from before the detector decided that speech had begun
BYTES_PER_MS = 32  # PCM16 at 16 kHz


def config(window_ms: int) -> GatewayConfig:
    return GatewayConfig(endpointer=EndpointerConfig(end_silence_ms=window_ms), retry_interval_s=0.02, open_timeout_s=0.3)


def test_a_three_second_pause_inside_an_answer_is_one_contribution_with_the_patient_window() -> None:
    async def scenario() -> None:
        rig = make_rig(words=("first", "second"), config=config(PATIENT_MS))
        connection, _ = await rig.open_tablet()
        await push(connection, quiet(500) + tone(600) + quiet(3000) + tone(600))  # a thought, three seconds of thinking, the rest of it
        assert rig.recognizer.received == [] and rig.tutoring.of_type("transcript_final") == []  # still one utterance, still open
        await push(connection, quiet(PATIENT_MS))
        await eventually(lambda: rig.tutoring.of_type("transcript_final"))
        (heard,) = rig.recognizer.received  # one recognition for the whole answer
        assert len(heard) == (PRE_ROLL_MS + 600 + 3000 + 600 + PATIENT_MS) * BYTES_PER_MS
        assert {d["utterance_id"] for d in rig.tutoring.of_type("transcript_final")} == {"utt-1"}

    run(scenario())


def test_the_same_pause_splits_the_answer_in_two_with_the_default_window_which_is_shorter_than_three_seconds() -> None:
    async def scenario() -> None:
        rig = make_rig(words=("first", "second"))
        connection, _ = await rig.open_tablet()
        assert rig.hub.config.end_silence_ms == WINDOW_MS == 2000
        await push(connection, quiet(500) + tone(600) + quiet(3000) + tone(600) + quiet(WINDOW_MS))
        await eventually(lambda: len(rig.recognizer.received) == 2)
        first, second = rig.recognizer.received
        assert len(first) == len(second) == (PRE_ROLL_MS + 600 + WINDOW_MS) * BYTES_PER_MS  # each half: its words and the window that ended it
        await rig.tutoring.ack_all()  # the second contribution is delivered once the first is acknowledged (VOX-I2)
        await eventually(lambda: {d["utterance_id"] for d in rig.tutoring.of_type("transcript_final")} == {"utt-1", "utt-2"})
        texts = {d["utterance_id"]: d["text"] for d in rig.tutoring.of_type("transcript_final")}
        assert texts == {"utt-1": "First.", "utt-2": "Second."}

    run(scenario())


@pytest.mark.parametrize("pause_ms", [WINDOW_MS - 20, WINDOW_MS - 400, 1000])
def test_a_pause_shorter_than_the_window_never_splits_an_answer(pause_ms: int) -> None:
    async def scenario() -> None:
        rig = make_rig(words=("one", "two"))
        connection, _ = await rig.open_tablet()
        await push(connection, quiet(300) + tone(400) + quiet(pause_ms) + tone(400))
        assert rig.recognizer.received == []  # the utterance is still open: the pause was not the end
        await push(connection, quiet(WINDOW_MS))
        await eventually(lambda: rig.recognizer.received)
        assert len(rig.recognizer.received) == 1 and {d["utterance_id"] for d in rig.tutoring.of_type("transcript_final")} == {"utt-1"}

    run(scenario())


def test_a_pause_as_long_as_the_window_ends_the_answer_in_the_frame_that_completes_it() -> None:
    async def scenario() -> None:
        rig = make_rig(words=("one", "two"))
        connection, _ = await rig.open_tablet()
        await push(connection, quiet(300) + tone(400) + quiet(WINDOW_MS - 20))
        assert rig.recognizer.received == []  # 1980 ms: still the learner's thinking time
        await push(connection, quiet(20))  # 2000 ms
        await eventually(lambda: rig.recognizer.received)
        assert len(rig.recognizer.received) == 1

    run(scenario())


def test_a_silence_in_which_nothing_was_said_ends_no_utterance_and_the_tutor_does_not_speak_into_it() -> None:
    async def scenario() -> None:
        rig = make_rig()
        connection, tablet = await rig.open_tablet()
        await push(connection, quiet(10_000))  # ten seconds of a quiet room: nothing begun, nothing to end
        assert rig.recognizer.received == [] and rig.tutoring.of_type("transcript_final") == []
        assert tablet.states() == ["listening"]  # and the gateway said nothing of its own: the silence is the tutoring service's to read

    run(scenario())


def test_the_tutor_does_not_fill_a_pause_what_it_sends_meanwhile_waits_for_the_decision_and_is_dropped_by_the_answer() -> None:
    async def scenario() -> None:
        rig = make_rig(words=("one",), synthesizer=FakeSynthesizer(chunks=4, chunk_delay_s=0.001))
        connection, tablet = await rig.open_tablet()
        await push(connection, quiet(300) + tone(400) + quiet(1000))  # the learner has spoken and is thinking
        await rig.tutoring.speak("session-1", "Why does that follow?", event="e-late")  # the tutoring service is late with an earlier reply
        assert rig.synthesizer.started == [] and tablet.states() == ["listening"] and tablet.audio == []
        assert tablet.captions() == []  # its words are not shown either: nothing fills the pause
        assert connection.runner.held == ("e-late",)
        await push(connection, quiet(WINDOW_MS))  # the window passes: the decision
        await eventually(lambda: rig.tutoring.of_type("transcript_final"))
        assert rig.synthesizer.started == [] and connection.runner.held == () and connection.runner.held_dropped == 1
        assert tablet.states() == ["listening", "thinking"]  # the new answer supersedes the old reply, as a barge-in drops a queue

    run(scenario())


def test_what_the_tutor_sent_during_an_utterance_is_spoken_at_the_decision_when_nothing_was_understood() -> None:
    async def scenario() -> None:
        rig = make_rig(words=(), synthesizer=FakeSynthesizer(chunks=4, chunk_delay_s=0.001))  # the recognizer finds no words in it
        connection, tablet = await rig.open_tablet()
        await push(connection, quiet(300) + tone(400) + quiet(500))
        await rig.tutoring.speak("session-1", "Take your time.", event="e-1")
        assert rig.synthesizer.started == [] and connection.runner.held == ("e-1",)
        await push(connection, quiet(WINDOW_MS))  # the decision: nothing to answer, so the tutor's words stand
        await eventually(lambda: tablet.states()[-1] == "listening" and len(tablet.audio) == 4)
        assert rig.synthesizer.started == ["e-1"] and connection.runner.held == ()
        assert tablet.captions() == [("tutor", "e-1", "Take your time.", None)]
        assert rig.tutoring.of_type("transcript_final") == []

    run(scenario())


def test_a_held_button_keeps_the_tutor_silent_for_as_long_as_it_is_held() -> None:
    async def scenario() -> None:
        rig = make_rig(words=("one",), synthesizer=FakeSynthesizer(chunks=4, chunk_delay_s=0.001))
        connection, tablet = await rig.open_tablet()
        await connection.on_text(json.dumps({"type": "talk_button", "state": "down"}))
        await push(connection, quiet(5000))  # five seconds with nothing heard: the button is what says the learner is there
        await rig.tutoring.speak("session-1", "Are you there?", event="e-1")
        assert rig.synthesizer.started == [] and connection.runner.held == ("e-1",) and tablet.captions() == []
        await connection.on_text(json.dumps({"type": "talk_button", "state": "up"}))
        await eventually(lambda: rig.tutoring.of_type("transcript_final"))  # the button's utterance was recognized as an answer ...
        assert rig.synthesizer.started == [] and connection.runner.held == () and connection.runner.held_dropped == 1  # ... which supersedes the line that waited

    run(scenario())


def test_the_tutors_second_line_during_an_utterance_is_held_too_and_nothing_is_lost_at_a_silent_decision() -> None:
    async def scenario() -> None:
        rig = make_rig(words=(), synthesizer=FakeSynthesizer(chunks=2, chunk_delay_s=0.001))
        connection, tablet = await rig.open_tablet()
        await push(connection, quiet(300) + tone(400))
        await rig.tutoring.speak("session-1", "First.", event="e-1")
        await rig.tutoring.speak("session-1", "Second.", event="e-2")
        assert connection.runner.held == ("e-1", "e-2")
        await push(connection, quiet(WINDOW_MS))
        await eventually(lambda: rig.synthesizer.started == ["e-1", "e-2"])
        assert [c[1] for c in tablet.captions()] == ["e-1", "e-2"]

    run(scenario())
