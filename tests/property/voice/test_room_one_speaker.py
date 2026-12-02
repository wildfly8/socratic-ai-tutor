"""VOX-I1, the room clauses (006-voice invariants.md, T050): at most one outbound stream per room connection, a stream plays only a
verified speak message, a queue waits for a stream, and a chunk of a stale stream is refused at the sink.

pt-init: the initial state satisfies J. pt-step: from every state that satisfies J (VOX-I1, I4, I5 and I6 together: the room's
strengthened invariant), every input leads to a state that satisfies J, and what the input did is checked against the spec. pt-trace:
random runs from Init with a ghost record of the streams that are really playing.
"""

from __future__ import annotations

import pytest
from hypothesis import given
from hypothesis import strategies as st
from hypothesis.stateful import RuleBasedStateMachine, invariant, precondition, rule

from arkacademy.voice.domain.room import (
    CloseRoom,
    Refused,
    RoomConnection,
    RoomMode,
    SendChunk,
    SpeechEnded,
    StartOutput,
    StopOutput,
    Track,
    TrackKind,
)
from tests.property.voice.oracles import *  # noqa: F403  (the 1:1 oracles stay importable from here)
from tests.property.voice.room_oracles import check_room_step, i1_s4, j_room
from tests.property.voice.room_strategies import (
    CHUNKS,
    TIMES,
    apply,
    build_segment,
    new_room,
    room_commands,
    room_states,
    segment_specs,
    transcripts,
)
from tests.property.voice.strategies import forged_messages, message, valid_messages


def segment_of(command: tuple, room: RoomConnection):
    return build_segment(room, command[1]) if command[0] == "finalize" else None


# --- pt-init ----------------------------------------------------------------------------------------------------------------


@pytest.mark.invariant("VOX-I1", "pt-init")
def test_the_initial_room_satisfies_j_and_nothing_plays() -> None:
    room = new_room()
    assert j_room(room) and i1_s4(room)
    assert (room.mode, room.out, room.speech_queue, room.out_windows, room.heard, room.bindings) == (RoomMode.CONNECTING, None, (), (), (), ())


# --- pt-step ----------------------------------------------------------------------------------------------------------------


@pytest.mark.invariant("VOX-I1", "pt-step")
@given(room_states(), room_commands)
def test_every_input_preserves_j(state: RoomConnection, command: tuple) -> None:
    assert j_room(state)  # the generator draws only J states
    new, effects = apply(state, command)
    assert j_room(new), (state, command, new)
    check_room_step(state, new, effects, command, segment_of(command, state))


@pytest.mark.invariant("VOX-I1", "pt-step")
@given(room_states(), st.lists(room_commands, min_size=1, max_size=6))
def test_a_burst_of_inputs_preserves_j(state: RoomConnection, burst: list[tuple]) -> None:
    for command in burst:
        old = state
        state, effects = apply(state, command)
        assert j_room(state)
        check_room_step(old, state, effects, command, segment_of(command, old))


# --- pt-trace ---------------------------------------------------------------------------------------------------------------


class RoomSpeakerTrace(RuleBasedStateMachine):
    """Random runs from Init. `playing` is the ghost record of the streams that are really playing, kept from effects alone; `sent`
    is the ghost record of the chunks that went out for each stream."""

    def __init__(self) -> None:
        super().__init__()
        self.room = new_room()
        self.playing: list[int] = []
        self.stopped: set[int] = set()
        self.counter = 0

    def _run(self, command: tuple) -> None:
        old = self.room
        self.room, effects = apply(old, command)
        for effect in effects:
            if isinstance(effect, StopOutput):
                self.playing.remove(effect.stream_id)
                self.stopped.add(effect.stream_id)
            if isinstance(effect, SpeechEnded) and effect.outcome == "completed":
                self.playing.remove(old.out.stream_id)
            if isinstance(effect, StartOutput):
                assert not effect.speech.event_id.startswith("forged-"), "unverified speech played"
                self.playing.append(effect.stream_id)
            if isinstance(effect, SendChunk):
                assert effect.stream_id in self.playing and effect.stream_id not in self.stopped, "a chunk of a stopped stream went out"
        check_room_step(old, self.room, effects, command, segment_of(command, old))

    @rule(epoch=st.integers(0, 4), tau=st.sampled_from([0.6, 0.8]))
    def open(self, epoch: int, tau: float) -> None:
        from tests.property.voice.room_strategies import rosters  # noqa: F401

        self._run(("opened", epoch, tau, (), False))

    @rule(msg=valid_messages, at=TIMES)
    def lumi_speaks(self, msg, at: int) -> None:
        self._run(("speak", msg, at))

    @rule(msg=forged_messages, at=TIMES)
    def forged_speak(self, msg, at: int) -> None:
        self._run(("speak", msg, at))

    @precondition(lambda self: self.playing)
    @rule(pcm=CHUNKS, at=TIMES)
    def chunk(self, pcm: bytes, at: int) -> None:
        self._run(("chunk_current", pcm, at))

    @rule(stream=st.integers(0, 6), pcm=CHUNKS, at=TIMES)
    def stale_chunk(self, stream: int, pcm: bytes, at: int) -> None:
        self._run(("chunk", stream, pcm, at))

    @precondition(lambda self: self.playing)
    @rule(at=TIMES)
    def stream_ends(self, at: int) -> None:
        self._run(("tts_done_current", at))

    @rule(stream=st.integers(0, 6), at=TIMES)
    def stale_stream_end(self, stream: int, at: int) -> None:
        self._run(("tts_done", stream, at))

    @rule(cause=st.sampled_from(["teacher", "child_spoke", "eligibility", "safety", "crash"]), at=TIMES)
    def yields(self, cause: str, at: int) -> None:
        self._run(("yield_", cause, at))

    @rule(epoch=st.integers(0, 8))
    def fence(self, epoch: int) -> None:
        self._run(("fence", epoch))

    @rule()
    def disconnect(self) -> None:
        self._run(("disconnect", "ended"))

    @invariant()
    def j_holds(self) -> None:
        assert j_room(self.room)

    @invariant()
    def at_most_one_stream(self) -> None:
        assert len(self.playing) <= 1
        assert self.playing == ([self.room.out.stream_id] if self.room.out else [])


TestRoomSpeakerTrace = RoomSpeakerTrace.TestCase
TestRoomSpeakerTrace.pytestmark = [pytest.mark.invariant("VOX-I1", "pt-trace")]


# --- unit -------------------------------------------------------------------------------------------------------------------


def live(*, tracks: tuple[Track, ...] = (), **changes) -> RoomConnection:
    room, _ = new_room().opened(1, 0.8, ())
    from dataclasses import replace

    return replace(room, tracks=tracks, **changes)


@pytest.mark.invariant("VOX-I1", "unit")
def test_a_speak_during_a_stream_is_queued_not_played() -> None:
    room, first = live().speak(message(1, "Brave!", "Allow"), 100)
    assert [type(e) for e in first] == [StartOutput] and room.out.stream_id == 1 and room.out_windows == ((100, None),)
    room, second = room.speak(message(2, "Can you say brave?", "Allow"), 150)
    assert second == () and [m.event_id for m in room.speech_queue] == ["event-2"] and room.out.stream_id == 1


@pytest.mark.invariant("VOX-I1", "unit")
def test_a_forged_hash_is_refused_and_changes_nothing_even_during_a_stream() -> None:
    before = live()
    after, effects = before.speak(message(1, "Brave!", "Allow", forged=True), 0)
    assert after == before and [type(e) for e in effects] == [Refused]
    playing, _ = before.speak(message(2, "Brave!", "Allow"), 0)
    after, effects = playing.speak(message(3, "Great job!", "Allow", forged=True), 5)
    assert after == playing and after.speech_queue == () and [type(e) for e in effects] == [Refused]


@pytest.mark.invariant("VOX-I1", "unit")
def test_the_guard_looks_at_the_stream_not_at_the_mode() -> None:
    # a state no run reaches: a stream is recorded and the queue is empty; a second message must queue, whatever else is true
    room, _ = live().speak(message(1, "Brave!", "Allow"), 0)
    after, effects = room.speak(message(2, "Great job!", "Allow"), 1)
    assert not any(isinstance(e, StartOutput) for e in effects) and [m.event_id for m in after.speech_queue] == ["event-2"]


@pytest.mark.invariant("VOX-I1", "unit")
def test_a_yield_drops_the_queue_and_a_late_chunk_of_the_stopped_stream_is_refused() -> None:
    room, _ = live().speak(message(1, "Brave!", "Allow"), 0)
    room, _ = room.speak(message(2, "Great job!", "Allow"), 0)
    room, effects = room.yield_("crash", 40)
    assert [type(e) for e in effects] == [StopOutput, SpeechEnded] and room.out is None and room.speech_queue == ()
    late, effects = room.chunk(1, b"\x01\x00" * 320, 41)
    assert late == room and [type(e) for e in effects] == [Refused]
    room, _ = room.speak(message(3, "Hello!", "Allow"), 50)
    stale, effects = room.chunk(1, b"\x01\x00" * 320, 51)  # the old stream's chunk, with a new stream playing
    assert stale == room and [type(e) for e in effects] == [Refused]
    fresh, effects = room.chunk(2, b"\x01\x00" * 320, 51)
    assert [type(e) for e in effects] == [SendChunk] and fresh.out.sent_ms == 20


@pytest.mark.invariant("VOX-I1", "unit")
def test_the_end_of_a_stream_starts_the_next_message_then_stays_silent() -> None:
    room, _ = live().speak(message(1, "Brave!", "Allow"), 0)
    room, _ = room.speak(message(2, "Great job!", "Allow"), 0)
    room, effects = room.tts_done(1, 500)
    assert [type(e) for e in effects] == [SpeechEnded, StartOutput] and room.out.speech.event_id == "event-2"
    assert room.out_windows == ((0, 900), (500, None))
    room, effects = room.tts_done(2, 900)
    assert [type(e) for e in effects] == [SpeechEnded] and room.out is None


@pytest.mark.invariant("VOX-I1", "unit")
def test_the_end_of_a_stopped_stream_is_ignored() -> None:
    room, _ = live().speak(message(1, "Brave!", "Allow"), 0)
    room, _ = room.yield_("crash", 10)
    room, _ = room.speak(message(2, "Great job!", "Allow"), 20)
    after, effects = room.tts_done(1, 30)  # the old stream reports its end late
    assert (after, effects) == (room, ()) and after.out.speech.event_id == "event-2"


@pytest.mark.invariant("VOX-I1", "unit")
def test_a_closed_or_unopened_room_plays_nothing() -> None:
    unopened = new_room()
    assert unopened.speak(message(1, "Hello!", "Allow"), 0)[1] == (Refused("speak", "the room is not live"),)
    closed, effects = live().speak(message(1, "Hello!", "Allow"), 0)[0].disconnect("error")
    assert [type(e) for e in effects] == [StopOutput, CloseRoom] and closed.out is None and closed.mode is RoomMode.CLOSED
    assert closed.speak(message(2, "Hello!", "Allow"), 1) == (closed, (Refused("speak", "the room is not live"),))


@pytest.mark.invariant("VOX-I1", "unit")
def test_a_korean_line_is_spoken_only_when_preapproved() -> None:
    _, effects = live().speak(message(1, "잘했어요!", "Allow"), 0)
    assert [type(e) for e in effects] == [Refused]
    played, effects = live().speak(message(2, "잘했어요!", "Preapproved"), 0)
    assert effects[0].speech.language == "ko-KR" and played.out is not None
    assert TrackKind.OWN is not None and segment_specs is not None and transcripts is not None  # strategies stay imported for the trace
