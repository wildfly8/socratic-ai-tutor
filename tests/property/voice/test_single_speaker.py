"""VOX-I1: one speaker at a time (006-voice invariants.md). Property and unit evidence for `VoiceConnection`.

pt-init: the initial state satisfies J. pt-step: from every state satisfying J, every input leads to a state satisfying J
(inductiveness). pt-trace: random runs from Init keep J and the trace-level reading of P (never two streams, never audio
forwarded while a stream plays, never unverified speech).
"""

from __future__ import annotations

import pytest
from hypothesis import given
from hypothesis import strategies as st
from hypothesis.stateful import RuleBasedStateMachine, invariant, precondition, rule

from arkacademy.voice.domain.connection import (
    CloseConnection,
    Mode,
    Refused,
    SendState,
    StartSynthesis,
    StopSynthesis,
    VoiceConnection,
)
from arkacademy.voice.domain.speech import VerifiedSpeech
from tests.property.voice.oracles import check_i1_step, i1_p, i1_s1, i1_s2, i1_s3, j1
from tests.property.voice.strategies import (
    EPOCHS,
    EVENT_NUMBERS,
    apply,
    commands,
    forged_messages,
    j1_states,
    message,
    transcripts,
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
    def child_answers(self, transcript) -> None:
        self.counter += 1
        self._run(("finalize", transcript, f"utt-{self.counter}"))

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
    assert [type(e) for e in first] == [StartSynthesis, SendState]
    assert connection.mode is Mode.SPEAKING and connection.forwarding is False

    connection, second = connection.speak(message(2, "Can you say brave?", "Allow"))
    assert second == ()
    assert connection.tts.event_id == "event-1"
    assert [m.event_id for m in connection.speech_queue] == ["event-2"]


@pytest.mark.invariant("VOX-I1", "unit")
def test_a_forged_hash_is_refused_and_changes_nothing() -> None:
    before = opened()
    after, effects = before.speak(message(1, "Brave!", "Allow", forged=True))
    assert after == before
    assert [type(e) for e in effects] == [Refused]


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
def test_speech_by_the_child_while_the_tutor_is_silent_changes_nothing() -> None:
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
def test_a_korean_line_is_spoken_only_when_preapproved() -> None:
    connection = opened()
    refused, effects = connection.speak(message(1, "잘했어요!", "Allow"))
    assert refused == connection and [type(e) for e in effects] == [Refused]
    played, effects = connection.speak(message(2, "잘했어요!", "Preapproved"))
    assert isinstance(effects[0], StartSynthesis) and effects[0].speech.language == "ko-KR"
    assert played.mode is Mode.SPEAKING


@pytest.mark.invariant("VOX-I1", "unit")
def test_speaking_before_the_connection_is_opened_still_plays_one_stream() -> None:
    connection, effects = VoiceConnection("conn-1", "session-1").speak(message(1, "Hello!", "Allow"))
    assert isinstance(effects[0], StartSynthesis) and connection.mode is Mode.SPEAKING
    opened_now, _ = connection.opened(2)
    assert opened_now.mode is Mode.SPEAKING and opened_now.forwarding is False and opened_now.epoch == 2
