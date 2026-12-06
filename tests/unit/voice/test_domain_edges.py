"""Edges of the voice domain's value objects and refusals: what each one says when it says no.

The messages are pinned on purpose: they are what the gateway counts and logs (counts and reasons, never a learner's
words), so a change to one is a change to an operator-facing contract. The tests were written from the surviving
mutants of `mutmut run` (constitution III: kill score >= 90 % on `*/domain`).
"""

from __future__ import annotations

import hashlib
import math
import re

import pytest

from socratic_ai_tutor.voice.domain.audio import AudioSegment
from socratic_ai_tutor.voice.domain.connection import (
    CloseConnection,
    Modality,
    Mode,
    PendingTranscript,
    Refused,
    SendCaption,
    SendState,
    SendTranscript,
    StartSynthesis,
    StopSynthesis,
    Transcript,
    VoiceConnection,
)
from socratic_ai_tutor.voice.domain.recognition import Hypothesis, Recognition, RecognitionStatus
from socratic_ai_tutor.voice.domain.speech import SpeakMessage, UnverifiedSpeech, VerifiedSpeech
from tests.property.voice.strategies import message
from tests.support import speak_message


def exactly(text: str) -> str:
    return "^" + re.escape(text) + "$"


def opened(epoch: int = 1) -> VoiceConnection:
    return VoiceConnection("conn-1", "session-1").opened(epoch)[0]


ANSWER = Transcript("the conclusion does not follow", (("the conclusion does not follow", 0.9),), 0.9, 1.0)
TYPED = Transcript.typed("I think the premise is false", 2.0, pasted=False)
STOP = Transcript.stop(3.0)

# --- AudioSegment ----------------------------------------------------------------------------------------------------

SEGMENT = dict(session_id="s", connection_id="c", index=0, pcm16=b"\x00\x00", captured_at=0)


@pytest.mark.parametrize(
    ("change", "reason"),
    [
        ({"session_id": ""}, "a segment belongs to a session and a connection"),
        ({"connection_id": ""}, "a segment belongs to a session and a connection"),
        ({"session_id": "", "connection_id": ""}, "a segment belongs to a session and a connection"),
        ({"index": True}, "index is a non-negative integer"),
        ({"index": "1"}, "index is a non-negative integer"),
        ({"index": 1.0}, "index is a non-negative integer"),
        ({"index": -1}, "index is a non-negative integer"),
        ({"pcm16": b""}, "16-bit PCM has a positive, even number of bytes"),
        ({"pcm16": b"\x00"}, "16-bit PCM has a positive, even number of bytes"),
        ({"captured_at": math.nan}, "captured_at is a finite time"),
        ({"captured_at": math.inf}, "captured_at is a finite time"),
        ({"captured_at": "1"}, "captured_at is a finite time"),
    ],
)
def test_an_invalid_audio_segment_says_why(change: dict, reason: str) -> None:
    with pytest.raises(ValueError, match=exactly(reason)):
        AudioSegment(**{**SEGMENT, **change})


def test_valid_audio_segments_and_their_repr_which_never_shows_the_audio() -> None:
    AudioSegment(**SEGMENT)
    segment = AudioSegment("s", "c", 7, b"\x01\x02\x03\x04", 12.5)
    assert repr(segment) == "AudioSegment(session='s', connection='c', index=7, bytes=4)"


# --- Transcript ------------------------------------------------------------------------------------------------------

TRANSCRIPT = dict(text="brave", hypotheses=(("brave", 0.9),), asr_confidence=0.9, at=0.0)
HYPOTHESIS_REASON = "a hypothesis has text and a confidence in [0, 1]"


@pytest.mark.parametrize(
    ("change", "reason"),
    [
        ({"text": ""}, "a transcript has text"),
        ({"text": "   "}, "a transcript has text"),
        ({"text": 5}, "a transcript has text"),
        ({"hypotheses": ()}, "a transcript has at least one hypothesis"),
        ({"hypotheses": (("", 0.5),)}, HYPOTHESIS_REASON),
        ({"hypotheses": (("  ", 0.5),)}, HYPOTHESIS_REASON),
        ({"hypotheses": ((5, 0.5),)}, HYPOTHESIS_REASON),
        ({"hypotheses": (("a", True),)}, HYPOTHESIS_REASON),
        ({"hypotheses": (("a", math.nan),)}, HYPOTHESIS_REASON),
        ({"hypotheses": (("a", 1.5),)}, HYPOTHESIS_REASON),
        ({"hypotheses": (("a", -0.1),)}, HYPOTHESIS_REASON),
        ({"hypotheses": (("a", "0.5"),)}, HYPOTHESIS_REASON),
        ({"asr_confidence": 1.5}, "asr_confidence lies in [0, 1]"),
        ({"asr_confidence": math.nan}, "asr_confidence lies in [0, 1]"),
        ({"asr_confidence": True}, "asr_confidence lies in [0, 1]"),
        ({"asr_confidence": "0.9"}, "asr_confidence lies in [0, 1]"),
        ({"asr_confidence": None}, "asr_confidence lies in [0, 1]"),
        ({"at": -1.0}, "at is a non-negative time"),
        ({"at": math.nan}, "at is a non-negative time"),
        ({"at": math.inf}, "at is a non-negative time"),
        ({"at": "1"}, "at is a non-negative time"),
        ({"pasted": True}, "only a typed message can be pasted"),
        ({"control": "stop"}, "only a control has a control"),
        ({"modality": "voice"}, "modality is voice, typed or control"),
    ],
)
def test_an_invalid_spoken_transcript_says_why(change: dict, reason: str) -> None:
    with pytest.raises(ValueError, match=exactly(reason)):
        Transcript(**{**TRANSCRIPT, **change})


@pytest.mark.parametrize(
    ("change", "reason"),
    [
        ({"text": ""}, "a typed message has text"),
        ({"text": "  \n "}, "a typed message has text"),
        ({"text": 7}, "a typed message has text"),
        ({"hypotheses": (("a", 0.5),)}, "a typed message has no recognition: no hypotheses and no confidence"),
        ({"asr_confidence": 0.5}, "a typed message has no recognition: no hypotheses and no confidence"),
        ({"pasted": "yes"}, "pasted is true or false"),
        ({"pasted": 1}, "pasted is true or false"),
        ({"control": "stop"}, "only a control has a control"),
        ({"at": -0.5}, "at is a non-negative time"),
    ],
)
def test_an_invalid_typed_message_says_why(change: dict, reason: str) -> None:
    fields = dict(text="I disagree", hypotheses=(), asr_confidence=None, at=1.0, modality=Modality.TYPED, pasted=False, control=None)
    with pytest.raises(ValueError, match=exactly(reason)):
        Transcript(**{**fields, **change})


@pytest.mark.parametrize(
    ("change", "reason"),
    [
        ({"text": "stop"}, "a control has no text"),
        ({"hypotheses": (("a", 0.5),)}, "a control has no recognition: no hypotheses and no confidence"),
        ({"asr_confidence": 0.5}, "a control has no recognition: no hypotheses and no confidence"),
        ({"pasted": True}, "only a typed message can be pasted"),
        ({"control": None}, "a control is 'stop'"),
        ({"control": "pause"}, "a control is 'stop'"),
        ({"at": math.nan}, "at is a non-negative time"),
    ],
)
def test_an_invalid_control_says_why(change: dict, reason: str) -> None:
    fields = dict(text="", hypotheses=(), asr_confidence=None, at=1.0, modality=Modality.CONTROL, pasted=False, control="stop")
    with pytest.raises(ValueError, match=exactly(reason)):
        Transcript(**{**fields, **change})


def test_the_three_kinds_of_contribution_and_their_constructors() -> None:
    spoken = Transcript(**TRANSCRIPT)
    assert spoken.modality is Modality.VOICE and spoken.pasted is False and spoken.control is None
    typed = Transcript.typed("I disagree", 4.5, pasted=True)
    assert (typed.text, typed.hypotheses, typed.asr_confidence, typed.at) == ("I disagree", (), None, 4.5)
    assert typed.modality is Modality.TYPED and typed.pasted is True and typed.control is None
    assert Transcript.typed("I disagree", 4.5).pasted is False
    stop = Transcript.stop(6.0)
    assert (stop.text, stop.hypotheses, stop.asr_confidence, stop.at) == ("", (), None, 6.0)
    assert stop.modality is Modality.CONTROL and stop.control == "stop" and stop.pasted is False


def test_the_edges_of_a_valid_transcript_and_its_repr_which_never_shows_the_words() -> None:
    Transcript("a", (("a", 0), ("b", 1)), 1, 0)  # whole-number confidences and time are fine
    assert repr(ANSWER) == "Transcript(voice, chars=30, hypotheses=1)"
    assert repr(TYPED) == "Transcript(typed, chars=28, hypotheses=0)"
    assert repr(STOP) == "Transcript(control, chars=0, hypotheses=0)"


def test_a_transcript_has_no_languages() -> None:
    assert not hasattr(ANSWER, "languages")
    with pytest.raises(TypeError):
        Transcript(**TRANSCRIPT, languages=("en",))  # type: ignore[call-arg]


def test_the_modalities_are_the_wire_names() -> None:
    assert [m.value for m in Modality] == ["voice", "typed", "control"]


# --- Hypothesis and Recognition --------------------------------------------------------------------------------------


@pytest.mark.parametrize("lexical", ["", "   "])
def test_a_hypothesis_needs_words(lexical: str) -> None:
    with pytest.raises(ValueError, match=exactly("a hypothesis has words")):
        Hypothesis(lexical, "x", 0.5)


@pytest.mark.parametrize("confidence", [-0.1, 1.0000001, 1.5, 2.5, math.nan, math.inf])
def test_a_hypothesis_confidence_lies_in_the_unit_interval(confidence: float) -> None:
    with pytest.raises(ValueError, match=exactly("vendor_confidence lies in [0, 1]")):
        Hypothesis("brave", "Brave.", confidence)


def test_the_ends_of_the_unit_interval_are_confidences() -> None:
    assert Hypothesis("brave", "Brave.", 0.0).vendor_confidence == 0.0
    assert Hypothesis("brave", "Brave.", 1.0).vendor_confidence == 1.0


BRAVE, BRAIN = Hypothesis("brave", "Brave.", 0.9), Hypothesis("brain", "Brain.", 0.4)


@pytest.mark.parametrize(
    ("status", "hypotheses", "dropped", "reason"),
    [
        (RecognitionStatus.RECOGNIZED, (), 0, "hypotheses exist exactly when the status is RECOGNIZED"),
        (RecognitionStatus.NO_MATCH, (BRAVE,), 0, "hypotheses exist exactly when the status is RECOGNIZED"),
        (RecognitionStatus.RECOGNIZED, (BRAIN, BRAVE), 0, "hypotheses are ordered best first"),
        (RecognitionStatus.RECOGNIZED, (BRAVE, Hypothesis("brave", "Brave!", 0.5)), 0, "each recognized wording appears once"),
        (RecognitionStatus.NO_MATCH, (), -1, "dropped counts alternatives"),
    ],
)
def test_an_inconsistent_recognition_says_why(status, hypotheses, dropped, reason) -> None:
    with pytest.raises(ValueError, match=exactly(reason)):
        Recognition(status, hypotheses, dropped=dropped)


def test_a_consistent_recognition() -> None:
    assert Recognition(RecognitionStatus.RECOGNIZED, (BRAVE, BRAIN)).best == BRAVE
    assert Recognition(RecognitionStatus.RECOGNIZED, (BRAVE, Hypothesis("grave", "Grave.", 0.4), BRAIN))
    assert Recognition(RecognitionStatus.SILENCE, (), dropped=0).best is None


# --- VerifiedSpeech --------------------------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("build", "reason"),
    [
        (lambda: speak_message("Brave!", kind="Block"), "a verdict of kind 'Block' is not speakable"),
        (lambda: speak_message("   "), "nothing to say"),
        (lambda: speak_message("brave\ud800", text_hash="0" * 64), "the text is not valid Unicode"),
        (lambda: speak_message("Brave!", text_hash="xyz"), "the verdict carries no valid text hash"),
        (lambda: speak_message("Brave!", text_hash="0" * 63), "the verdict carries no valid text hash"),
        (lambda: SpeakMessage("s", "e", "Brave!", None, "p", "Allow"), "the verdict carries no valid text hash"),  # type: ignore[arg-type]
        (lambda: speak_message("Brave!", text_hash="0" * 64), "the text does not match its verdict hash"),
    ],
)
def test_unverified_speech_says_why(build, reason: str) -> None:
    with pytest.raises(UnverifiedSpeech, match=exactly(reason)):
        VerifiedSpeech.verify(build())


def test_a_hash_in_capitals_is_the_same_hash_and_the_repr_hides_the_text() -> None:
    digest = hashlib.sha256(b"Brave!").hexdigest().upper()
    speech = VerifiedSpeech.verify(speak_message("Brave!", text_hash=digest))
    assert repr(speech) == "VerifiedSpeech(event_id='event-synthetic-1', chars=6)"


def test_speech_cannot_be_constructed_directly() -> None:
    with pytest.raises(TypeError, match=exactly("VerifiedSpeech is built only by VerifiedSpeech.verify(message)")):
        VerifiedSpeech()


# --- VoiceConnection: effects, refusals and edges --------------------------------------------------------------------


def test_opening_tells_the_client_to_listen() -> None:
    connection, effects = VoiceConnection("conn-1", "session-1").opened(4)
    assert effects == (SendState("listening"),)
    assert (connection.epoch, connection.mode, connection.forwarding) == (4, Mode.LISTENING, True)


def test_the_first_message_shows_its_caption_starts_a_stream_and_tells_the_client_to_speak() -> None:
    connection, effects = opened().speak(message(1, "Brave!", "Allow"))
    assert effects == (SendCaption("tutor", "event-1", "Brave!", None), StartSynthesis(connection.tts), SendState("speaking"))


def test_a_queued_message_shows_its_caption_when_it_is_accepted_and_a_refused_one_shows_none() -> None:
    speaking, _ = opened().speak(message(1, "Brave!", "Allow"))
    queued, effects = speaking.speak(message(2, "Great job!", "Allow"))
    assert effects == (SendCaption("tutor", "event-2", "Great job!", None),) and len(queued.speech_queue) == 1
    assert speaking.speak(message(3, "Hello!", "Allow", forged=True))[1] == (Refused("speak", "the text does not match its verdict hash"),)
    played, effects = queued.tts_done("event-1")
    assert effects == (StartSynthesis(played.tts),)  # the caption was shown when it was queued, not again when it plays


def test_refusals_carry_the_command_and_the_reason() -> None:
    closed, _ = opened().disconnect()
    assert closed.speak(message(1, "Brave!", "Allow"))[1] == (Refused("speak", "connection closed"),)
    assert opened().speak(message(1, "Brave!", "Allow", forged=True))[1] == (
        Refused("speak", "the text does not match its verdict hash"),
    )
    connection, _ = opened().finalize(ANSWER, "utt-1")
    assert connection.finalize(ANSWER, "utt-1")[1] == (Refused("finalize", "utterance id already assigned"),)


def test_the_first_answer_shows_its_caption_makes_the_connection_think_and_later_ones_do_not_change_that() -> None:
    connection, effects = opened().finalize(ANSWER, "utt-1")
    assert connection.mode is Mode.THINKING
    assert effects == (SendCaption("learner", "utt-1", ANSWER.text, "voice"), SendState("thinking"))
    connection, effects = connection.finalize(ANSWER, "utt-2")
    assert connection.mode is Mode.THINKING and effects == (SendCaption("learner", "utt-2", ANSWER.text, "voice"),)
    assert connection.pending == (PendingTranscript("utt-1", ANSWER), PendingTranscript("utt-2", ANSWER))


def test_a_connection_that_is_not_open_yet_or_already_closed_takes_no_answers() -> None:
    fresh = VoiceConnection("conn-1", "session-1")
    assert fresh.finalize(ANSWER, "utt-1") == (fresh, ())
    closed, _ = opened().disconnect()
    assert closed.finalize(ANSWER, "utt-1") == (closed, ())


# --- VoiceConnection: a typed message and a control (T104, VOX-D24) ------------------------------------------------------


@pytest.mark.parametrize(("name", "contribution"), [("type", TYPED), ("control", STOP)])
def test_a_typed_message_or_a_control_is_refused_before_the_connection_opens_and_after_it_closes(name, contribution) -> None:
    fresh = VoiceConnection("conn-1", "session-1")
    closed, _ = opened().disconnect()
    for connection in (fresh, closed):
        step = connection.typed(contribution, "utt-1") if name == "type" else connection.control(contribution, "utt-1")
        assert step == (connection, (Refused(name, "the connection is not open"),))


def test_a_typed_message_is_finalized_like_a_spoken_answer_with_its_own_id_and_no_confidence() -> None:
    connection, effects = opened(3).typed(TYPED, "utt-1")
    assert connection.mode is Mode.THINKING and connection.forwarding is True and connection.tts is None
    assert connection.pending == (PendingTranscript("utt-1", TYPED),) and connection.finalized == {"utt-1"}
    assert effects == (SendCaption("learner", "utt-1", TYPED.text, "typed"), SendState("thinking"))
    connection, effects = connection.deliver()
    assert effects == (SendTranscript("utt-1", 3, TYPED),) and connection.delivered == {("utt-1", 3)}


def test_a_control_is_finalized_with_its_own_id_and_shows_no_caption() -> None:
    connection, effects = opened(3).control(STOP, "utt-1")
    assert connection.mode is Mode.THINKING and connection.pending == (PendingTranscript("utt-1", STOP),)
    assert effects == (SendState("thinking"),)
    assert connection.deliver()[1] == (SendTranscript("utt-1", 3, STOP),)


def test_a_second_contribution_while_thinking_is_appended_and_the_mode_stays() -> None:
    first, _ = opened().finalize(ANSWER, "utt-1")
    typed, effects = first.typed(TYPED, "utt-2")
    assert typed.mode is Mode.THINKING and [p.utterance_id for p in typed.pending] == ["utt-1", "utt-2"]
    assert effects == (SendCaption("learner", "utt-2", TYPED.text, "typed"),)
    stopped, effects = typed.control(STOP, "utt-3")
    assert stopped.mode is Mode.THINKING and [p.utterance_id for p in stopped.pending] == ["utt-1", "utt-2", "utt-3"]
    assert effects == ()


@pytest.mark.parametrize("which", ["type", "control"])
def test_a_typed_message_or_a_control_while_the_tutor_speaks_stops_the_stream_first(which) -> None:
    """VOX-I1: speech, a typed message and Stop are all barge-ins: the stream stops, the queue is dropped, forwarding resumes, and only
    then is the contribution finalized (VOX-D24)."""
    speaking, _ = opened().speak(message(1, "Brave!", "Allow"))
    speaking, _ = speaking.speak(message(2, "Great job!", "Allow"))
    assert speaking.tts is not None and len(speaking.speech_queue) == 1
    contribution = TYPED if which == "type" else STOP
    connection, effects = speaking.typed(contribution, "utt-1") if which == "type" else speaking.control(contribution, "utt-1")
    assert effects[0] == StopSynthesis("event-1")  # the very first effect
    assert connection.tts is None and connection.speech_queue == () and connection.forwarding is True
    assert connection.mode is Mode.THINKING and connection.pending == (PendingTranscript("utt-1", contribution),)
    shown = [e for e in effects if isinstance(e, SendState)]
    assert shown == [SendState("thinking")]  # no flash of "listening" between the stop and the thought
    assert [type(e) for e in effects].index(StopSynthesis) < [type(e) for e in effects].index(SendState)


def test_a_repeated_id_is_refused_for_a_typed_message_and_a_control_and_changes_nothing() -> None:
    connection, _ = opened().typed(TYPED, "utt-1")
    assert connection.typed(TYPED, "utt-1") == (connection, (Refused("type", "utterance id already assigned"),))
    assert connection.control(STOP, "utt-1") == (connection, (Refused("control", "utterance id already assigned"),))
    spoken, _ = opened().finalize(ANSWER, "utt-1")
    assert spoken.typed(TYPED, "utt-1")[1] == (Refused("type", "utterance id already assigned"),)


def test_each_input_takes_only_its_own_kind_of_contribution() -> None:
    connection = opened()
    with pytest.raises(ValueError, match=exactly("finalize takes a spoken transcript")):
        connection.finalize(TYPED, "utt-1")
    with pytest.raises(ValueError, match=exactly("type takes a typed message")):
        connection.typed(ANSWER, "utt-1")
    with pytest.raises(ValueError, match=exactly("control takes a control")):
        connection.control(TYPED, "utt-1")


def test_a_typed_message_or_a_control_after_a_fence_is_refused() -> None:
    fenced, _ = opened(1).fence(2)
    assert fenced.typed(TYPED, "utt-1")[1] == (Refused("type", "the connection is not open"),)
    assert fenced.control(STOP, "utt-1")[1] == (Refused("control", "the connection is not open"),)


def test_disconnecting_says_ended_unless_told_otherwise_and_is_not_a_fence() -> None:
    closed, effects = opened().disconnect()
    assert effects == (CloseConnection("ended"),) and closed.fenced is False and closed.mode is Mode.CLOSED
    assert opened().disconnect("error")[1] == (CloseConnection("error"),)
    assert opened().fence(5)[0].fenced is True


@pytest.mark.parametrize("reason", ["fenced", "", "ENDED", None])
def test_only_two_reasons_end_a_connection_from_outside(reason) -> None:
    with pytest.raises(ValueError, match=exactly("reason is 'ended' or 'error'")):
        opened().disconnect(reason)


@pytest.mark.parametrize("close", [lambda c: c.disconnect(), lambda c: c.fence(9)])
def test_closing_drops_everything_that_was_waiting_to_be_said(close) -> None:
    connection, _ = opened().speak(message(1, "Brave!", "Allow"))
    connection, _ = connection.speak(message(2, "Great job!", "Allow"))
    connection, _ = connection.speak(message(3, "Hello!", "Allow"))
    assert len(connection.speech_queue) == 2
    closed, effects = close(connection)
    assert closed.speech_queue == () and closed.tts is None and closed.forwarding is False
    assert effects[0] == StopSynthesis("event-1")


def test_queued_messages_play_in_order_each_after_the_one_before() -> None:
    connection, _ = opened().speak(message(1, "Brave!", "Allow"))
    for number, text in ((2, "Great job!"), (3, "Hello!"), (4, "Let's try again.")):
        connection, _ = connection.speak(message(number, text, "Allow"))
    played = []
    for finished in ("event-1", "event-2", "event-3"):
        connection, effects = connection.tts_done(finished)
        played.append(effects[0].speech.event_id)
        assert connection.tts.event_id == played[-1] and connection.mode is Mode.SPEAKING
    assert played == ["event-2", "event-3", "event-4"] and connection.speech_queue == ()


def test_an_ack_of_an_unknown_id_changes_nothing_and_an_ack_removes_only_its_entry() -> None:
    connection, _ = opened().finalize(ANSWER, "utt-1")
    connection, _ = connection.finalize(ANSWER, "utt-2")
    assert connection.ack("utt-9") == (connection, ())
    assert [p.utterance_id for p in connection.ack("utt-2")[0].pending] == ["utt-1"]


@pytest.mark.parametrize("bad", [-1, True, 1.5, "3", None])
def test_a_bad_epoch_says_so_in_every_input_that_takes_one(bad) -> None:
    for call in (lambda: opened().opened(bad), lambda: opened().fence(bad)):
        with pytest.raises(ValueError, match=exactly("an epoch is a non-negative integer")):
            call()


@pytest.mark.parametrize("bad", ["", "   ", None, 7])
def test_a_bad_id_says_so_in_every_input_that_takes_one(bad) -> None:
    for call in (
        lambda: opened().finalize(ANSWER, bad),
        lambda: opened().typed(TYPED, bad),
        lambda: opened().control(STOP, bad),
        lambda: opened().ack(bad),
    ):
        with pytest.raises(ValueError, match=exactly("an id is a non-empty string")):
            call()


# --- what a log line can show ------------------------------------------------------------------------------------------


def test_no_value_object_shows_a_learners_words_or_the_tutors_text_in_its_repr() -> None:
    words = "xylophone"
    hypothesis = Hypothesis(words, words.capitalize() + ".", 0.9)
    recognition = Recognition(RecognitionStatus.RECOGNIZED, (hypothesis,))
    transcript = Transcript(words, ((words, 0.9),), 0.9, 1.0)
    typed = Transcript.typed(f"typed {words}", 2.0, pasted=True)
    pending = PendingTranscript("utt-1", transcript)
    spoken = SpeakMessage("s", "e", f"Hello {words}!", "0" * 64, "p", "Allow")
    connection, _ = opened().finalize(transcript, "utt-1")
    connection, _ = connection.typed(typed, "utt-2")
    connection, speaking_effects = connection.speak(message(1, f"Hello {words}!", "Allow"))
    caption = SendCaption("learner", "utt-2", f"typed {words}", "typed")
    for shown in (hypothesis, recognition, transcript, typed, pending, spoken, connection, connection.deliver()[1], caption, *speaking_effects):
        assert words not in repr(shown) and words.capitalize() not in repr(shown), repr(shown)
    assert "0.9" in repr(hypothesis)  # the numbers stay: they are what an operator needs
