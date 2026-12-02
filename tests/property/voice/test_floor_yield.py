"""VOX-I5: floor and yield (006-voice invariants.md, T052).

The teacher always wins within a bounded time: nothing plays while a teacher speaks, a yield stops the stream, drops its queue and its
remaining chunks in the same step and is never resumed, and the outbound audio is paced so that what was sent and has not played never
exceeds the lead. pt-trace keeps its own clock and its own count of the audio that has played, and records every chunk sent after a stop.
"""

from __future__ import annotations

from dataclasses import replace

import pytest
from hypothesis import given
from hypothesis import strategies as st
from hypothesis.stateful import RuleBasedStateMachine, invariant, precondition, rule

from arkacademy.voice.domain.room import (
    BYTES_PER_MS,
    FloorEvent,
    Refused,
    RoomConnection,
    RosterEntry,
    SendChunk,
    SpeechEnded,
    StartOutput,
    StopOutput,
    TrackKind,
)
from tests.property.voice.room_oracles import check_room_step, i5_s1, i5_s2, i5_s3, i5_s5, j_room, teacher_speaking
from tests.property.voice.room_strategies import apply, build_segment, floor_commands, new_room, room_states
from tests.property.voice.strategies import message, valid_messages


def segment_of(command: tuple, room: RoomConnection):
    return build_segment(room, command[1]) if command[0] == "finalize" else None


def j5(room: RoomConnection) -> bool:
    return all(f(room) for f in (i5_s1, i5_s2, i5_s3, i5_s5))


def pcm(ms: int) -> bytes:
    return b"\x01\x00" * (ms * BYTES_PER_MS // 2)


# --- pt-init ----------------------------------------------------------------------------------------------------------------


@pytest.mark.invariant("VOX-I5", "pt-init")
def test_the_initial_room_has_no_stream_no_speaking_teacher_and_nothing_sent() -> None:
    room = new_room()
    assert j5(room) and j_room(room)
    assert (room.out, room.speech_queue, room.last_yield, teacher_speaking(room)) == (None, (), None, False)


# --- pt-step ----------------------------------------------------------------------------------------------------------------


@pytest.mark.invariant("VOX-I5", "pt-step")
@given(room_states(), floor_commands)
def test_every_input_preserves_j5(state: RoomConnection, command: tuple) -> None:
    assert j_room(state) and j5(state)
    new, effects = apply(state, command)
    assert j_room(new) and j5(new), (state, command, new)
    check_room_step(state, new, effects, command, segment_of(command, state))


@pytest.mark.invariant("VOX-I5", "pt-step")
@given(room_states(), st.lists(floor_commands, min_size=1, max_size=8))
def test_a_burst_of_floor_inputs_preserves_j5(state: RoomConnection, burst: list[tuple]) -> None:
    for command in burst:
        old = state
        state, effects = apply(state, command)
        assert j_room(state) and j5(state)
        check_room_step(old, state, effects, command, segment_of(command, old))


# --- pt-trace ---------------------------------------------------------------------------------------------------------------


class FloorTrace(RuleBasedStateMachine):
    """Random speech, teacher onsets and offsets, yields and chunks on one clock. The ghost counts, from the effects alone, the audio
    that went out for each stream and when each stream was stopped, and checks the bound on what is still audible."""

    def __init__(self) -> None:
        super().__init__()
        roster = (RosterEntry("teacher-1", "teacher", True), RosterEntry("ann", "child", True))
        room, _ = new_room().opened(1, 0.8, roster, yield_to_children=True)
        room, _ = room.track_started("trk-teacher", TrackKind.TEACHER)
        room, _ = room.track_started("trk-ann", TrackKind.OWN, "ann")
        self.room = room
        self.now = 0
        self.started: dict[int, int] = {}
        self.sent: dict[int, int] = {}
        self.stopped: dict[int, int] = {}  # stream id to the time it was stopped
        self.after_stop: list[int] = []  # chunks sent after a stop: must stay empty
        self.while_teacher: list[int] = []  # chunks sent while a teacher speaks: must stay empty
        self.counter = 0

    def _run(self, command: tuple, dt: int) -> None:
        self.now += dt
        old = self.room
        teacher_before = teacher_speaking(old)
        command = (*command[:-1], self.now) if command[0] in ("speak", "vad_on", "vad_off", "yield_", "tick", "tts_done_current") else command
        self.room, effects = apply(old, command)
        for effect in effects:
            if isinstance(effect, StartOutput):
                assert not teacher_speaking(self.room), "a stream started while a teacher speaks"
                self.started[effect.stream_id] = self.now
                self.sent[effect.stream_id] = 0
            if isinstance(effect, StopOutput):
                self.stopped[effect.stream_id] = self.now
            if isinstance(effect, SendChunk):
                self.sent[effect.stream_id] += len(effect.pcm) // BYTES_PER_MS
                if effect.stream_id in self.stopped:
                    self.after_stop.append(effect.stream_id)
                if teacher_before or teacher_speaking(self.room):
                    self.while_teacher.append(effect.stream_id)
        check_room_step(old, self.room, effects, command, None)

    @rule(dt=st.integers(0, 120), msg=valid_messages)
    def lumi_speaks(self, dt: int, msg) -> None:
        self._run(("speak", msg, 0), dt)

    @precondition(lambda self: self.room.out is not None)
    @rule(dt=st.integers(0, 120), ms=st.sampled_from([10, 20, 40, 100, 250]))
    def pacer_sends(self, dt: int, ms: int) -> None:
        self._run(("tick", 0), dt)
        self._run(("chunk_current", pcm(ms), self.now), 0)

    @precondition(lambda self: self.room.out is not None)
    @rule(dt=st.integers(0, 400))
    def stream_ends(self, dt: int) -> None:
        self._run(("tts_done_current", 0), dt)
        self.now = max(self.now, 0)

    @rule(dt=st.integers(0, 120), track=st.sampled_from(["trk-teacher", "trk-ann"]))
    def onset(self, dt: int, track: str) -> None:
        self._run(("vad_on", track, 0), dt)

    @rule(dt=st.integers(0, 120), track=st.sampled_from(["trk-teacher", "trk-ann"]))
    def offset(self, dt: int, track: str) -> None:
        self._run(("vad_off", track, 0), dt)

    @rule(dt=st.integers(0, 600), track=st.just("trk-ann"))
    def child_keeps_talking(self, dt: int, track: str) -> None:
        self._run(("sustain", track, self.now + dt, 0.0), 0)

    @rule(dt=st.integers(0, 120), cause=st.sampled_from(["teacher", "child_spoke", "eligibility", "safety", "crash"]))
    def runner_yields(self, dt: int, cause: str) -> None:
        self._run(("yield_", cause, 0), dt)

    @rule(stream=st.integers(1, 6), ms=st.sampled_from([10, 20]))
    def late_chunk(self, stream: int, ms: int) -> None:
        self._run(("chunk", stream, pcm(ms), self.now), 0)

    @invariant()
    def j_holds(self) -> None:
        assert j_room(self.room) and j5(self.room)

    @invariant()
    def nothing_is_sent_after_a_stop_or_while_a_teacher_speaks(self) -> None:
        assert self.after_stop == [] and self.while_teacher == []

    @invariant()
    def what_is_audible_never_exceeds_the_lead(self) -> None:
        """The ghost's own clock: audio sent minus audio that has played by now (at most the time since the stream began)."""
        out = self.room.out
        if out is not None:
            assert out.sent_ms - max(0, self.now - self.started[out.stream_id]) <= self.room.config.lead_ms
        for stream, stopped_at in self.stopped.items():
            assert self.sent[stream] - max(0, stopped_at - self.started[stream]) <= self.room.config.lead_ms, "the overrun after a stop"


TestFloorTrace = FloorTrace.TestCase
TestFloorTrace.pytestmark = [pytest.mark.invariant("VOX-I5", "pt-trace")]


# --- unit -------------------------------------------------------------------------------------------------------------------

ROSTER = (RosterEntry("teacher-1", "teacher", True), RosterEntry("ann", "child", True), RosterEntry("ben", "child", True))


def classroom(*, yield_to_children: bool = False) -> RoomConnection:
    room, _ = new_room().opened(1, 0.8, ROSTER, yield_to_children=yield_to_children)
    room, _ = room.track_started("trk-teacher", TrackKind.TEACHER)
    room, _ = room.track_started("trk-ann", TrackKind.OWN, "ann")
    return room


@pytest.mark.invariant("VOX-I5", "unit")
def test_a_teachers_onset_in_the_middle_of_a_sentence_stops_lumi_in_the_same_step() -> None:
    room, _ = classroom().speak(message(1, "Brave!", "Allow"), 0)
    room, _ = room.speak(message(2, "Great job!", "Allow"), 0)
    room, _ = room.chunk(1, pcm(20), 0)
    room, effects = room.vad_on("trk-teacher", 120)
    assert effects == (
        FloorEvent("trk-teacher", None, "teacher", "started", 120), StopOutput(1, "event-1", "teacher"), SpeechEnded("event-1", "yielded"),
    )
    assert room.out is None and room.speech_queue == () and room.last_yield == ("teacher", 120)
    assert room.out_windows == ((0, 120 + 400),)  # the audio that was sent plays out (20 ms, already past), then the room's tail


@pytest.mark.invariant("VOX-I5", "unit")
def test_a_speak_during_a_teachers_speech_is_refused_and_nothing_starts_when_she_stops() -> None:
    room, _ = classroom().vad_on("trk-teacher", 10)
    after, effects = room.speak(message(1, "Brave!", "Allow"), 20)
    assert after == room and effects == (SpeechEnded("event-1", "refused: teacher_speaking"), Refused("speak", "a teacher is speaking"))
    room, effects = room.vad_off("trk-teacher", 500)
    assert [type(e) for e in effects] == [FloorEvent] and room.out is None  # her silence starts nothing by itself
    room, effects = room.speak(message(2, "Brave!", "Allow"), 600)  # only the runner's new decision starts a stream
    assert [type(e) for e in effects] == [StartOutput]


@pytest.mark.invariant("VOX-I5", "unit")
def test_the_runners_yield_stops_drops_the_queue_and_is_never_resumed_two_in_a_row_are_harmless() -> None:
    room, _ = classroom().speak(message(1, "Brave!", "Allow"), 0)
    room, _ = room.speak(message(2, "Great job!", "Allow"), 0)
    room, effects = room.yield_("safety", 50)
    assert effects == (StopOutput(1, "event-1", "safety"), SpeechEnded("event-1", "yielded")) and room.out is None and room.speech_queue == ()
    again, effects = room.yield_("crash", 60)
    assert effects == () and again.out is None and again.last_yield == ("crash", 60) and again.out_windows == room.out_windows
    late, effects = room.tts_done(1, 70)
    assert (late, effects) == (room, ())  # the stopped stream's end does not start the dropped message
    assert room.chunk(1, pcm(20), 80)[1] == (Refused("chunk", "stale stream"),)
    with pytest.raises(ValueError, match="^a yield has a known cause$"):
        room.yield_("whim", 90)


@pytest.mark.invariant("VOX-I5", "unit")
def test_the_lead_is_never_exceeded_and_the_chunk_that_just_fits_is_sent() -> None:
    room, _ = classroom().speak(message(1, "Brave!", "Allow"), 1000)
    room, effects = room.chunk(1, pcm(250), 1000)  # exactly the lead
    assert [type(e) for e in effects] == [SendChunk] and room.out.sent_ms == 250
    held, effects = room.chunk(1, pcm(10), 1000)
    assert held == room and effects == (Refused("chunk", "beyond the lead"),)
    room, _ = room.tick(1100)  # 100 ms have played
    assert room.out.played_ms == 100
    room, effects = room.chunk(1, pcm(100), 1100)
    assert [type(e) for e in effects] == [SendChunk] and room.out.sent_ms - room.out.played_ms == 250
    room, effects = room.chunk(1, pcm(10), 1100)
    assert effects == (Refused("chunk", "beyond the lead"),)
    assert room.tick(5000)[0].out.played_ms == 350  # what has played never exceeds what was sent


@pytest.mark.invariant("VOX-I5", "unit")
def test_a_chunk_must_be_whole_milliseconds_of_pcm() -> None:
    room, _ = classroom().speak(message(1, "Brave!", "Allow"), 0)
    for bad in (b"", b"\x00" * 31, "text"):
        with pytest.raises(ValueError, match="^a chunk is whole milliseconds of 16 kHz 16-bit PCM$"):
            room.chunk(1, bad, 0)  # type: ignore[arg-type]


@pytest.mark.invariant("VOX-I5", "unit")
def test_an_eligible_childs_sustained_speech_yields_lumi_only_when_the_plan_says_so() -> None:
    for yields in (True, False):
        room, _ = classroom(yield_to_children=yields).speak(message(1, "Brave!", "Allow"), 0)
        room, _ = room.vad_on("trk-ann", 1000)
        short, effects = room.sustain("trk-ann", 1299, 0.0)  # 299 ms: not yet sustained
        assert short.out is not None and not any(isinstance(e, StopOutput) for e in effects)
        room, effects = room.sustain("trk-ann", 1300, 0.0)
        assert (room.out is None) == yields
        assert (StopOutput(1, "event-1", "child_spoke") in effects) == yields


@pytest.mark.invariant("VOX-I5", "unit")
def test_a_teachers_onset_overlapping_a_child_is_reported_as_an_overlap() -> None:
    room, effects = classroom().vad_on("trk-ann", 100)
    assert effects == (FloorEvent("trk-ann", "ann", "child", "started", 100),)
    room, effects = room.vad_on("trk-teacher", 200)
    assert effects[:2] == (FloorEvent("trk-teacher", None, "teacher", "started", 200), FloorEvent("trk-teacher", None, "teacher", "overlap", 200))
    room, effects = room.vad_on("trk-ann", 100)  # already speaking: nothing changes
    assert effects == ()


@pytest.mark.invariant("VOX-I5", "unit")
def test_a_stream_that_ends_naturally_reports_completed_and_closes_its_window_with_the_tail() -> None:
    room, _ = classroom().speak(message(1, "Brave!", "Allow"), 100)
    room, _ = room.chunk(1, pcm(100), 100)
    room, effects = room.tts_done(1, 150)  # the sink says it has finished at 150, but 100 ms were sent at 100: plays to 200
    assert effects == (SpeechEnded("event-1", "completed"),)
    assert room.out_windows == ((100, 600),) and room.out is None
    room, _ = room.speak(message(2, "Hello!", "Allow"), 700)
    assert room.last_yield is None and room.out_windows == ((100, 600), (700, None)) and room.next_stream_id == 3
    assert replace(room, out=None).out is None
