"""VOX-I6: echo exclusion (006-voice invariants.md, T053).

Lumi's own voice is never an utterance: its own track is never subscribed, a segment that overlaps an echo window (first chunk to the
end of the stream plus the tail) is delivered only if the reference score of exactly that overlap is below the threshold and its words
do not match Lumi's recent lines, and a dropped echo makes no utterance, no floor event and no yield. pt-trace feeds Lumi's output back
into shared tracks and knows which segments are echo.
"""

from __future__ import annotations

from dataclasses import replace

import pytest
from hypothesis import given
from hypothesis import strategies as st
from hypothesis.stateful import RuleBasedStateMachine, invariant, precondition, rule

from arkacademy.voice.domain.attribution import Cluster, Diarization, Known
from arkacademy.voice.domain.connection import Transcript
from arkacademy.voice.domain.echo import EchoScore
from arkacademy.voice.domain.room import (
    BYTES_PER_MS,
    EchoDropped,
    FloorEvent,
    Refused,
    RoomConnection,
    RosterEntry,
    Segment,
    StopOutput,
    TrackKind,
)
from tests.property.voice.room_oracles import check_room_step, i6_s1, i6_s2, j_room
from tests.property.voice.room_strategies import apply, build_segment, echo_commands, new_room, room_states
from tests.property.voice.strategies import message


def segment_of(command: tuple, room: RoomConnection):
    return build_segment(room, command[1]) if command[0] == "finalize" else None


def j6(room: RoomConnection) -> bool:
    return i6_s1(room) and i6_s2(room)


def pcm(ms: int) -> bytes:
    return b"\x01\x00" * (ms * BYTES_PER_MS // 2)


# --- pt-init ----------------------------------------------------------------------------------------------------------------


@pytest.mark.invariant("VOX-I6", "pt-init")
def test_the_initial_room_has_no_stream_no_window_and_nothing_delivered() -> None:
    room = new_room()
    assert j6(room) and j_room(room)
    assert (room.out, room.out_windows, room.pending, room.echo_dropped, room.recent_lines) == (None, (), (), 0, ())


# --- pt-step ----------------------------------------------------------------------------------------------------------------


@pytest.mark.invariant("VOX-I6", "pt-step")
@given(room_states(), echo_commands)
def test_every_input_preserves_j6_and_an_echo_is_never_an_utterance(state: RoomConnection, command: tuple) -> None:
    assert j_room(state) and j6(state)
    new, effects = apply(state, command)
    assert j_room(new) and j6(new), (state, command, new)
    check_room_step(state, new, effects, command, segment_of(command, state))
    if command[0] == "finalize" and new.echo_dropped > state.echo_dropped:
        assert [type(e) for e in effects] == [EchoDropped] and new.pending == state.pending, "a dropped echo made something"


@pytest.mark.invariant("VOX-I6", "pt-step")
@given(room_states(), st.lists(echo_commands, min_size=1, max_size=8))
def test_a_burst_keeps_every_window_and_every_closed_window_closed(state: RoomConnection, burst: list[tuple]) -> None:
    for command in burst:
        old = state
        state, effects = apply(state, command)
        assert j_room(state) and j6(state)
        check_room_step(old, state, effects, command, segment_of(command, old))
        for before, after in zip(old.out_windows, state.out_windows, strict=False):
            assert (before[1] is not None and before == after) or before[1] is None, "a closed window changed"


# --- pt-trace ---------------------------------------------------------------------------------------------------------------

LINES = ("can you say brave", "great job", "who tries even when scared")


class EchoTrace(RuleBasedStateMachine):
    """Lumi speaks; a shared microphone hears it again. The ghost knows which segments are echo (made from Lumi's own output) and which
    are children speaking over it, and whether the run has a reference signal at all."""

    def __init__(self) -> None:
        super().__init__()
        roster = (RosterEntry("ann", "child", True, "dev-1"), RosterEntry("ben", "child", True, "dev-1"))
        room, _ = new_room().opened(1, 0.8, roster, yield_to_children=True)
        room, _ = room.track_started("dev-1", TrackKind.SHARED)
        room, _ = room.invite("dev-1", "ann", 0, 10**9)
        self.room = room
        self.now = 0
        self.counter = 0
        self.delivered_echo: list[str] = []
        self.spoke_at: list[tuple[int, int | None]] = []

    @rule(line=st.sampled_from(LINES), dt=st.integers(0, 300))
    def lumi_speaks(self, line: str, dt: int) -> None:
        self.now += dt
        old = self.room
        self.room, effects = apply(old, ("speak", message(self.counter, line, "Allow"), self.now))
        self.counter += 1
        check_room_step(old, self.room, effects, ("speak", None, self.now), None)

    @precondition(lambda self: self.room.out is not None)
    @rule(dt=st.integers(0, 2000))
    def lumi_stops(self, dt: int) -> None:
        self.now += dt
        old = self.room
        self.room, effects = apply(old, ("tts_done_current", self.now))
        check_room_step(old, self.room, effects, ("tts_done_current", self.now), None)

    @rule(
        reference=st.booleans(), gain_high=st.booleans(), words=st.sampled_from([*LINES, "brave", "great"]), back=st.integers(0, 3000),
        length=st.integers(100, 1500), confidence=st.sampled_from([0.9, 1.0]),
    )
    def microphone_returns_lumi(self, reference: bool, gain_high: bool, words: str, back: int, length: int, confidence: float) -> None:
        """A segment that overlaps an echo window and is Lumi's voice returned (score high when the reference exists, or no score at
        all when it does not, or a score the reference got wrong while the words give it away)."""
        windows = self.room.out_windows
        if not windows:
            return
        start = max(0, windows[-1][0] - back % 200 + back % 50)
        end = start + length
        overlap = self.room.echo_overlap(start, end)
        if not overlap:
            return
        scores = tuple(EchoScore(lo, hi, 0.9 if gain_high else 0.1) for lo, hi in overlap) if reference else ()
        spoken = self.room.recent_lines
        is_echo = (not reference) or gain_high or any(set(words.split()) <= set(line.split()) for line in spoken)  # the world's truth
        self.counter += 1
        uid = f"utt-{self.counter}"
        segment = Segment("dev-1", start, end, Transcript(words, ((words, 0.9),), 0.9, ("en",), 0.0), 0.0, Diarization((Cluster("c1", confidence),)), scores)
        old = self.room
        self.room, effects = old.finalize(segment, uid, end)
        check_room_step(old, self.room, effects, ("finalize", None, uid), segment)
        if is_echo and uid in dict(self.room.heard):
            self.delivered_echo.append(uid)
        if is_echo:
            assert not any(isinstance(e, (FloorEvent, StopOutput)) for e in effects)

    @rule(score=st.sampled_from([None, 0.1, 0.29, 0.3, 0.9]), dt=st.integers(0, 800), since=st.integers(0, 3000))
    def child_speech_starts_inside_an_echo_window(self, score: float | None, dt: int, since: int) -> None:
        windows = self.room.out_windows
        if not windows:
            return
        old = self.room
        self.now = max(self.now, windows[-1][0] + since % 100)
        self.room, effects = old.vad_on("dev-1", self.now)
        if self.room.track("dev-1").speaking_since is None:
            return
        check_room_step(old, self.room, effects, ("vad_on", "dev-1", self.now), None)
        mid, effects = self.room.sustain("dev-1", self.now + 300 + dt, score)
        check_room_step(self.room, mid, effects, ("sustain", "dev-1", self.now + 300 + dt, score), None)
        # an echo is no barge-in: with a score at or above the threshold (or none) over an overlap, Lumi is not stopped
        if (score is None or score >= self.room.config.echo_eps) and self.room.echo_overlap(self.now, self.now + 300 + dt):
            assert not any(isinstance(e, StopOutput) for e in effects)
        self.room, _ = mid.vad_off("dev-1", self.now + 300 + dt)

    @invariant()
    def j_holds(self) -> None:
        assert j_room(self.room) and j6(self.room)

    @invariant()
    def no_echo_was_ever_delivered_as_an_utterance(self) -> None:
        assert self.delivered_echo == []


TestEchoTrace = EchoTrace.TestCase
TestEchoTrace.pytestmark = [pytest.mark.invariant("VOX-I6", "pt-trace")]


# --- unit -------------------------------------------------------------------------------------------------------------------

ROSTER = (RosterEntry("ann", "child", True, "dev-1"), RosterEntry("ben", "child", True, "dev-1"), RosterEntry("cho", "child", True))


def hall() -> RoomConnection:
    room, _ = new_room().opened(1, 0.8, ROSTER)
    room, _ = room.track_started("dev-1", TrackKind.SHARED)
    room, _ = room.track_started("trk-cho", TrackKind.OWN, "cho")
    room, _ = room.track_started("trk-lumi", TrackKind.LUMI)
    return room


def heard(words: str, start: int, end: int, *, scores: tuple[EchoScore, ...] = (), track: str = "trk-cho") -> Segment:
    return Segment(track, start, end, Transcript(words, ((words, 0.9),), 0.9, ("en",), 0.0), 0.0, None, scores)


@pytest.mark.invariant("VOX-I6", "unit")
def test_lumis_own_track_is_never_subscribed_and_has_no_owner() -> None:
    room = hall()
    lumi = room.track("trk-lumi")
    assert lumi.subscribed is False and lumi.owner is None
    again, effects = room.subscribe(ROSTER)
    assert again.track("trk-lumi").subscribed is False and effects == ()
    after, effects = room.vad_on("trk-lumi", 5)
    assert after == room and effects == (Refused("vad_on", "no subscribed track"),)
    assert room.finalize(heard("great job", 0, 100, track="trk-lumi"), "u", 100)[1] == (Refused("finalize", "no subscribed track"),)


@pytest.mark.invariant("VOX-I6", "unit")
def test_lumis_words_returning_through_a_microphone_are_dropped_counted_and_credit_nobody() -> None:
    room, _ = hall().speak(message(1, "Great job!", "Allow"), 1000)
    reference_says_echo = (EchoScore(1200, 1700, 0.9),)
    after, effects = room.finalize(heard("hmm", 1200, 1700, scores=reference_says_echo), "u1", 1700)
    assert effects == (EchoDropped("trk-cho"),) and after.heard == () and after.pending == () and after.finalized == frozenset()
    assert after.echo_dropped == 1 and after.deliver() == (after, ())


@pytest.mark.invariant("VOX-I6", "unit")
def test_a_child_speaking_over_the_tail_of_a_sentence_is_heard_when_the_reference_says_it_is_not_lumi() -> None:
    room, _ = hall().speak(message(1, "Great job!", "Allow"), 1000)
    room, _ = room.tts_done(1, 1500)  # the window runs to 1900
    inside = heard("brave", 1600, 2400, scores=(EchoScore(1600, 1900, 0.1),))
    kept, _ = room.finalize(inside, "u1", 2400)
    assert kept.heard[0][1].overlap_ms == 300 and isinstance(kept.heard[0][1].attribution, Known)
    unscored, _ = room.finalize(heard("brave", 1600, 2400), "u2", 2400)  # no reference: not known to be clean
    assert unscored.heard == () and unscored.echo_dropped == 1
    wrong_interval, _ = room.finalize(heard("brave", 1600, 2400, scores=(EchoScore(1600, 2400, 0.0),)), "u3", 2400)
    assert wrong_interval.heard == (), "a score over a different interval is not a score over the overlap"
    after, _ = room.finalize(heard("brave", 1900, 2400), "u4", 2400)  # the window ended at 1900: no overlap, no test
    assert after.heard[0][1].overlap_ms == 0


@pytest.mark.invariant("VOX-I6", "unit")
def test_the_score_is_read_over_the_whole_overlap_not_at_its_start() -> None:
    room, _ = hall().speak(message(1, "Great job!", "Allow"), 1000)
    room, _ = room.tts_done(1, 1200)
    room, _ = room.speak(message(2, "Hello!", "Allow"), 3000)  # a second window: 3000 on
    segment = heard("brave", 1100, 3500, scores=(EchoScore(1100, 1600, 0.05), EchoScore(3000, 3500, 0.8)))
    assert room.echo_overlap(1100, 3500) == ((1100, 1600), (3000, 3500))
    after, effects = room.finalize(segment, "u1", 3500)
    assert effects == (EchoDropped("trk-cho"),) and after.heard == ()


@pytest.mark.invariant("VOX-I6", "unit")
def test_a_short_echo_below_the_energy_gate_is_judged_by_its_words() -> None:
    room, _ = hall().speak(message(1, "Can you say brave?", "Allow"), 1000)
    low_score = (EchoScore(1050, 1090, 0.0),)
    echo, _ = room.finalize(heard("say brave", 1050, 1090, scores=low_score), "u1", 1090)
    assert echo.heard == () and echo.echo_dropped == 1  # all of its words are Lumi's: above the match threshold
    child, _ = room.finalize(heard("brave tiger", 1050, 1090, scores=low_score), "u2", 1090)  # half of its words: below θ
    assert child.heard[0][0] == "u2"
    room, _ = room.tts_done(1, 2000)  # the window runs to 2400
    after, _ = room.finalize(heard("say brave", 5000, 5100), "u3", 5100)  # Lumi's words, but not overlapping a window: a child may repeat
    assert after.heard[0][0] == "u3"


@pytest.mark.invariant("VOX-I6", "unit")
def test_the_text_match_looks_at_lumis_recent_lines_only() -> None:
    room, _ = hall().speak(message(1, "Great job!", "Allow"), 0)
    for number in range(2, 8):
        room, _ = room.tts_done(number - 1, 100 * number)
        room, _ = room.speak(message(number, f"Line {number}", "Allow"), 100 * number)
    assert room.recent_lines == tuple(f"Line {n}" for n in range(3, 8))  # five lines kept
    old, _ = room.finalize(heard("great job", 710, 790, scores=(EchoScore(710, 790, 0.0),)), "u", 790)
    assert old.heard[0][0] == "u"  # the first line has been forgotten


@pytest.mark.invariant("VOX-I6", "unit")
def test_a_barge_in_candidate_inside_a_window_is_held_until_its_score_is_below_epsilon() -> None:
    room, _ = hall().speak(message(1, "Great job!", "Allow"), 1000)
    room = replace(room, yield_to_children=True)
    held, effects = room.vad_on("dev-1", 1100)
    assert effects == () and held.track("dev-1").held and not held.track("dev-1").announced
    for score in (None, 0.3, 0.9):
        same, effects = held.sustain("dev-1", 1500, score)
        assert (same, effects) == (held, ())  # an echo: no floor event, no yield
    released, effects = held.sustain("dev-1", 1500, 0.29)
    assert effects == (FloorEvent("dev-1", None, "child", "started", 1500), StopOutput(1, "event-1", "child_spoke"), effects[2])
    assert not released.track("dev-1").held and released.out is None
    silent, effects = held.vad_off("dev-1", 1600)
    assert effects == () and silent.track("dev-1").speaking_since is None  # a dropped echo leaves no floor event, not even an end


@pytest.mark.invariant("VOX-I6", "unit")
def test_windows_open_with_the_stream_and_close_at_its_end_plus_the_tail() -> None:
    room, _ = hall().speak(message(1, "Hello!", "Allow"), 100)
    assert room.out_windows == ((100, None),)
    room, _ = room.chunk(1, pcm(200), 100)
    room, _ = room.tts_done(1, 150)  # what was sent (200 ms from 100) plays until 300
    assert room.out_windows == ((100, 700),)
    room, _ = room.speak(message(2, "Hello!", "Allow"), 400)
    room, _ = room.yield_("teacher", 450)  # yielded with nothing sent: the tail runs from the yield
    assert room.out_windows == ((100, 700), (400, 850))
    assert room.echo_overlap(0, 100) == () and room.echo_overlap(0, 101) == ((100, 101),) and room.echo_overlap(850, 900) == ()
