"""VOX-I1: one speaker at a time (006-voice invariants.md). Property and unit evidence for `VoiceConnection`.

pt-init: the initial state satisfies J. pt-step: from every state satisfying J, every input leads to a state satisfying J
(inductiveness); the inputs include a typed message and a control (Stop), which are barge-ins like speech (VOX-D24). pt-trace: random
runs from Init keep J and the trace-level reading of P (never two streams, never audio forwarded while a stream plays, never
unverified speech).
"""

from __future__ import annotations

import pytest
from hypothesis import given
from hypothesis import strategies as st
from hypothesis.stateful import RuleBasedStateMachine, invariant, precondition, rule

from socratic_ai_tutor.voice.domain.connection import (
    CloseConnection,
    Mode,
    Refused,
    SendCaption,
    SendState,
    StartSynthesis,
    StopSynthesis,
    Transcript,
    VoiceConnection,
)
from socratic_ai_tutor.voice.domain.speech import VerifiedSpeech
from tests.property.voice.oracles import check_i1_step, j1
from tests.property.voice.strategies import (
    EPOCHS,
    EVENT_NUMBERS,
    apply,
    commands,
    control_transcripts,
    forged_messages,
    j1_states,
    message,
    transcripts,
    typed_transcripts,
    valid_messages,
)

# --- pt-init ---------------------------------------------------------------------------------------------------------


@pytest.mark.invariant("VOX-I1", "pt-init")
@given(st.text(min_size=1, max_size=12), st.text(min_size=1, max_size=12))
def test_the_initial_state_satisfies_j1(connection_id: str, session_id: str) -> None:
    connection = VoiceConnection(connection_id, session_id)
    assert j1(connection)
    assert connection.mode is Mode.CONNECTING and connection.tts is None
    assert connection.speech_queue == () and connection.forwarding is False


# --- pt-step ---------------------------------------------------------------------------------------------------------


@pytest.mark.invariant("VOX-I1", "pt-step")
@given(j1_states(), commands)
def test_every_input_preserves_j1(state: VoiceConnection, command: tuple) -> None:
    assert j1(state)  # the generator draws only J states
    new, effects = apply(state, command)
    assert j1(new), (state, command, new)
    check_i1_step(state, new, effects, command)


@pytest.mark.invariant("VOX-I1", "pt-step")
@given(j1_states(), st.lists(commands, min_size=1, max_size=6))
def test_a_burst_of_inputs_preserves_j1(state: VoiceConnection, burst: list[tuple]) -> None:
    for command in burst:
        old = state
        state, effects = apply(state, command)
        assert j1(state)
        check_i1_step(old, state, effects, command)


# --- pt-trace --------------------------------------------------------------------------------------------------------


class SingleSpeakerTrace(RuleBasedStateMachine):
    """Random runs from Init. `playing` is the ghost record of streams that are really playing, kept from effects."""

    def __init__(self) -> None:
        super().__init__()
        self.connection = VoiceConnection("conn-synthetic", "session-synthetic")
        self.playing: list[str] = []
        self.counter = 0

    def _run(self, command: tuple) -> None:
        old = self.connection
        ended = (
            command[0] in ("tts_done", "tts_done_current") and old.tts is not None
            and (command[0] == "tts_done_current" or command[1] == old.tts.event_id)
        )
        self.connection, effects = apply(old, command)
        if ended:
            self.playing.remove(old.tts.event_id)
        for effect in effects:
            if isinstance(effect, StopSynthesis):
                self.playing.remove(effect.event_id)
            if isinstance(effect, StartSynthesis):
                assert not effect.speech.event_id.startswith("forged-"), "unverified speech played"
                self.playing.append(effect.speech.event_id)
        check_i1_step(old, self.connection, effects, command)

    @rule(epoch=EPOCHS)
    def open(self, epoch: int) -> None:
        self._run(("opened", epoch))

    @rule()
    def vad_start(self) -> None:
        self._run(("vad_start",))

    @rule(transcript=transcripts)
    def learner_answers(self, transcript) -> None:
        self.counter += 1
        self._run(("finalize", transcript, f"utt-{self.counter}"))

    @rule(transcript=typed_transcripts)
    def learner_types(self, transcript) -> None:
        self.counter += 1
        self._run(("typed", transcript, f"utt-{self.counter}"))

    @rule(transcript=control_transcripts)
    def learner_presses_stop(self, transcript) -> None:
        self.counter += 1
        self._run(("control", transcript, f"utt-{self.counter}"))

    @rule(msg=valid_messages)
    def tutor_speaks(self, msg) -> None:
        self._run(("speak", msg))

    @rule(msg=forged_messages)
    def forged_speak(self, msg) -> None:
        self._run(("speak", msg))

    @precondition(lambda self: self.playing)
    @rule()
    def stream_ends(self) -> None:
        self._run(("tts_done_current",))

    @rule(number=EVENT_NUMBERS)
    def stale_stream_end(self, number: int) -> None:
        self._run(("tts_done", f"event-{number}"))

    @rule(epoch=st.integers(0, 8))
    def fence(self, epoch: int) -> None:
        self._run(("fence", epoch))

    @rule()
    def disconnect(self) -> None:
        self._run(("disconnect", "ended"))

    @invariant()
    def j1_holds(self) -> None:
        assert j1(self.connection)

    @invariant()
    def at_most_one_stream_and_none_while_forwarding(self) -> None:
        assert len(self.playing) <= 1
        assert self.playing == ([self.connection.tts.event_id] if self.connection.tts else [])
        assert not (self.connection.forwarding and self.playing)


TestSingleSpeakerTrace = SingleSpeakerTrace.TestCase
TestSingleSpeakerTrace.pytestmark = [pytest.mark.invariant("VOX-I1", "pt-trace")]


# --- unit ------------------------------------------------------------------------------------------------------------


def opened(epoch: int = 1) -> VoiceConnection:
    connection, _ = VoiceConnection("conn-1", "session-1").opened(epoch)
    return connection


@pytest.mark.invariant("VOX-I1", "unit")
def test_a_speak_message_during_a_stream_is_queued_not_played() -> None:
    connection, first = opened().speak(message(1, "Brave!", "Allow"))
    assert [type(e) for e in first] == [SendCaption, StartSynthesis, SendState]
    assert connection.mode is Mode.SPEAKING and connection.forwarding is False

    connection, second = connection.speak(message(2, "Can you say brave?", "Allow"))
    assert second == (SendCaption("tutor", "event-2", "Can you say brave?", None),)  # shown now, spoken after the first
    assert connection.tts.event_id == "event-1"
    assert [m.event_id for m in connection.speech_queue] == ["event-2"]


@pytest.mark.invariant("VOX-I1", "unit")
def test_a_forged_hash_is_refused_and_changes_nothing() -> None:
    before = opened()
    after, effects = before.speak(message(1, "Brave!", "Allow", forged=True))
    assert after == before
    assert [type(e) for e in effects] == [Refused]


@pytest.mark.invariant("VOX-I1", "unit")
def test_a_speak_message_shows_its_text_when_it_is_accepted_and_only_then() -> None:
    connection, effects = opened().speak(message(1, "Why does that follow?", "Allow"))
    assert effects == (SendCaption("tutor", "event-1", "Why does that follow?", None), effects[1], SendState("speaking"))
    assert isinstance(effects[1], StartSynthesis)
    queued, effects = connection.speak(message(2, "And the second premise?", "Allow"))
    assert effects == (SendCaption("tutor", "event-2", "And the second premise?", None),)  # shown now, spoken after the first
    assert [m.event_id for m in queued.speech_queue] == ["event-2"]
    refused, effects = queued.speak(message(3, "Never shown.", "Allow", forged=True))
    assert refused == queued and [type(e) for e in effects] == [Refused]


@pytest.mark.invariant("VOX-I1", "unit")
def test_a_forged_message_during_a_stream_is_not_queued_either() -> None:
    connection, _ = opened().speak(message(1, "Brave!", "Allow"))
    after, effects = connection.speak(message(2, "Great job!", "Allow", forged=True))
    assert after == connection and after.speech_queue == ()
    assert [type(e) for e in effects] == [Refused]


@pytest.mark.invariant("VOX-I1", "unit")
def test_the_guard_looks_at_the_stream_not_at_the_mode() -> None:
    # a state no run reaches (the strengthening S1 excludes it): Listening, yet a stream is still recorded
    stream = VerifiedSpeech.verify(message(1, "Brave!", "Allow"))
    corrupted = VoiceConnection("conn-1", "session-1", epoch=1, mode=Mode.LISTENING, tts=stream, forwarding=False)
    after, effects = corrupted.speak(message(2, "Great job!", "Allow"))
    assert not any(isinstance(e, StartSynthesis) for e in effects), "a second stream was started"
    assert [m.event_id for m in after.speech_queue] == ["event-2"]


@pytest.mark.invariant("VOX-I1", "unit")
def test_barge_in_stops_the_stream_and_clears_the_queue_before_audio_is_forwarded() -> None:
    connection, _ = opened().speak(message(1, "Brave!", "Allow"))
    connection, _ = connection.speak(message(2, "Great job!", "Allow"))
    after, effects = connection.vad_start()
    assert effects == (StopSynthesis("event-1"), SendState("listening"))
    assert (after.mode, after.tts, after.speech_queue, after.forwarding) == (Mode.LISTENING, None, (), True)


@pytest.mark.invariant("VOX-I1", "unit")
def test_speech_by_the_learner_while_the_tutor_is_silent_changes_nothing() -> None:
    before = opened()
    assert before.vad_start() == (before, ())


@pytest.mark.invariant("VOX-I1", "unit")
def test_the_end_of_a_stream_starts_the_next_message_and_then_returns_to_listening() -> None:
    connection, _ = opened().speak(message(1, "Brave!", "Allow"))
    connection, _ = connection.speak(message(2, "Great job!", "Allow"))
    connection, effects = connection.tts_done("event-1")
    assert [type(e) for e in effects] == [StartSynthesis] and effects[0].speech.event_id == "event-2"
    assert connection.mode is Mode.SPEAKING and connection.forwarding is False
    connection, effects = connection.tts_done("event-2")
    assert effects == (SendState("listening"),)
    assert (connection.mode, connection.tts, connection.forwarding) == (Mode.LISTENING, None, True)


@pytest.mark.invariant("VOX-I1", "unit")
def test_the_end_of_a_stream_that_was_stopped_is_ignored() -> None:
    connection, _ = opened().speak(message(1, "Brave!", "Allow"))
    connection, _ = connection.vad_start()
    connection, _ = connection.speak(message(2, "Great job!", "Allow"))
    after, effects = connection.tts_done("event-1")  # the old stream reports its end late
    assert (after, effects) == (connection, ())
    assert after.tts.event_id == "event-2"


@pytest.mark.invariant("VOX-I1", "unit")
def test_a_closed_connection_plays_nothing() -> None:
    closed, _ = opened().disconnect("ended")
    after, effects = closed.speak(message(1, "Brave!", "Allow"))
    assert after == closed and [type(e) for e in effects] == [Refused]


@pytest.mark.invariant("VOX-I1", "unit")
def test_closing_stops_the_stream_and_the_audio_path() -> None:
    connection, _ = opened().speak(message(1, "Brave!", "Allow"))
    closed, effects = connection.disconnect("error")
    assert effects == (StopSynthesis("event-1"), CloseConnection("error"))
    assert (closed.mode, closed.tts, closed.speech_queue, closed.forwarding) == (Mode.CLOSED, None, (), False)


@pytest.mark.invariant("VOX-I1", "unit")
def test_a_blocked_or_unknown_verdict_is_never_spoken() -> None:
    connection = opened()
    for kind in ("Block", "Escalate", "allow", ""):
        refused, effects = connection.speak(message(1, "Why does that follow?", kind))
        assert refused == connection and [type(e) for e in effects] == [Refused]
    played, effects = connection.speak(message(2, "Why does that follow?", "Preapproved"))
    assert isinstance(effects[1], StartSynthesis) and played.mode is Mode.SPEAKING


TYPED = Transcript.typed("I think the second premise is false.", 5.0)
STOP = Transcript.stop(6.0)


@pytest.mark.invariant("VOX-I1", "unit")
@pytest.mark.parametrize(
    ("method", "transcript", "then"),
    [("typed", TYPED, [SendCaption, SendState]), ("control", STOP, [SendState])],  # a control has no words to show back
    ids=["typed", "stop"],
)
def test_a_typed_message_or_stop_while_the_tutor_speaks_stops_the_stream_and_drops_the_queue_before_it_is_finalized(
    method: str, transcript: Transcript, then: list[type]
) -> None:
    connection, _ = opened().speak(message(1, "Let me set out the argument.", "Allow"))
    connection, _ = connection.speak(message(2, "Then ask what it supports.", "Allow"))
    after, effects = getattr(connection, method)(transcript, "utt-1")
    assert effects[0] == StopSynthesis("event-1"), "the stream is the first thing to stop"
    assert [type(e) for e in effects[1:]] == then and effects[-1] == SendState("thinking")  # no flash of listening between the two
    assert (after.mode, after.tts, after.speech_queue, after.forwarding) == (Mode.THINKING, None, (), True)
    assert [p.utterance_id for p in after.pending] == ["utt-1"] and after.pending[0].transcript is transcript


@pytest.mark.invariant("VOX-I1", "unit")
@pytest.mark.parametrize(("method", "transcript"), [("typed", TYPED), ("control", STOP)], ids=["typed", "stop"])
def test_a_typed_message_or_stop_while_the_tutor_is_silent_stops_nothing(method: str, transcript: Transcript) -> None:
    after, effects = getattr(opened(), method)(transcript, "utt-1")
    assert not any(isinstance(e, StopSynthesis) for e in effects)
    assert (after.mode, after.tts, after.forwarding) == (Mode.THINKING, None, True)


@pytest.mark.invariant("VOX-I1", "unit")
@pytest.mark.parametrize(("method", "transcript"), [("typed", TYPED), ("control", STOP)], ids=["typed", "stop"])
def test_a_typed_message_or_stop_that_is_refused_leaves_the_stream_playing(method: str, transcript: Transcript) -> None:
    connection, _ = opened().speak(message(1, "Let me set out the argument.", "Allow"))
    connection, _ = getattr(connection, method)(transcript, "utt-1")  # accepted: stops the stream
    playing, _ = connection.speak(message(2, "Now, the second step.", "Allow"))
    refused, effects = getattr(playing, method)(transcript, "utt-1")  # the id is spent: refused, and the stream is not touched
    assert refused == playing and [type(e) for e in effects] == [Refused] and refused.tts is not None
    closed, _ = opened().disconnect("ended")
    command = {"typed": "type", "control": "control"}[method]
    assert getattr(closed, method)(transcript, "utt-2")[1] == (Refused(command, "the connection is not open"),)


@pytest.mark.invariant("VOX-I1", "unit")
def test_speaking_before_the_connection_is_opened_still_plays_one_stream() -> None:
    connection, effects = VoiceConnection("conn-1", "session-1").speak(message(1, "Hello!", "Allow"))
    assert isinstance(effects[1], StartSynthesis) and connection.mode is Mode.SPEAKING
    opened_now, _ = connection.opened(2)
    assert opened_now.mode is Mode.SPEAKING and opened_now.forwarding is False and opened_now.epoch == 2
