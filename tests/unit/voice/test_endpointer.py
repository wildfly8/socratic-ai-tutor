"""The endpointer: when a learner has started and finished talking (006-voice FR-VOX-2, VOX-D2, VOX-D7, VOX-D14, VOX-D23).

Unit tests pin the boundaries to the millisecond (a `>=` that became `>` would cut a learner off, or keep listening, one
chunk late) and the silence window: its default, its bounds and the rule that a change applies from the next utterance; the property
tests of `tests/property/voice/test_endpointing.py` and the ghost-record test below replay random runs against a record kept outside the
implementation.
"""

from __future__ import annotations

import re

import pytest
from hypothesis import given
from hypothesis import strategies as st

from socratic_ai_tutor.voice import contracts
from socratic_ai_tutor.voice.domain import endpointer as endpointer_module
from socratic_ai_tutor.voice.domain.endpointer import (
    DEFAULT_END_SILENCE_MS,
    MAX_END_SILENCE_MS,
    MIN_END_SILENCE_MS,
    Endpointer,
    EndpointerConfig,
    SpeechEnded,
    SpeechStarted,
)

CONFIG = EndpointerConfig()  # start 120, barge-in start 300, end silence 2000, longest utterance 60 s


def exactly(text: str) -> str:
    return "^" + re.escape(text) + "$"


def feed_all(endpointer: Endpointer, chunks: list[tuple[int, bool]], *, tutor_speaking: bool = False):
    events = []
    for ms, speech in chunks:
        endpointer, emitted = endpointer.feed(ms, speech, tutor_speaking=tutor_speaking)
        events.extend(emitted)
    return endpointer, events


def test_the_defaults_are_the_documented_values_for_a_learner_who_thinks_aloud() -> None:
    assert (CONFIG.start_ms, CONFIG.barge_in_start_ms, CONFIG.end_silence_ms, CONFIG.max_utterance_ms) == (
        120, 300, 2000, 60_000,
    )
    assert Endpointer().end_silence_ms == 2000


def test_the_silence_window_has_three_numbers_which_other_contexts_may_read() -> None:
    assert (MIN_END_SILENCE_MS, DEFAULT_END_SILENCE_MS, MAX_END_SILENCE_MS) == (800, 2000, 6000)
    assert (contracts.MIN_END_SILENCE_MS, contracts.DEFAULT_END_SILENCE_MS, contracts.MAX_END_SILENCE_MS) == (800, 2000, 6000)
    assert sorted(contracts.__all__) == ["DEFAULT_END_SILENCE_MS", "MAX_END_SILENCE_MS", "MIN_END_SILENCE_MS"]
    assert all(type(value) is int for value in (contracts.MIN_END_SILENCE_MS, contracts.DEFAULT_END_SILENCE_MS, contracts.MAX_END_SILENCE_MS))
    assert EndpointerConfig().end_silence_ms == DEFAULT_END_SILENCE_MS
    assert endpointer_module.MAX_END_SILENCE_MS == contracts.MAX_END_SILENCE_MS


# --- start -----------------------------------------------------------------------------------------------------------


def test_speech_starts_after_exactly_the_start_threshold() -> None:
    endpointer, events = feed_all(Endpointer(), [(10, True)] * 11)
    assert events == [] and endpointer.in_speech is False
    endpointer, events = endpointer.feed(10, True)  # the twelfth chunk makes 120 ms
    assert events == (SpeechStarted(by_button=False),) and endpointer.in_speech is True


def test_a_gap_resets_the_candidate() -> None:
    endpointer, events = feed_all(Endpointer(), [(100, True), (10, False), (100, True)])
    assert events == [] and endpointer.in_speech is False
    endpointer, events = feed_all(endpointer, [(20, True)])
    assert [type(e) for e in events] == [SpeechStarted]


def test_while_the_tutor_speaks_a_longer_stretch_of_speech_is_needed() -> None:
    endpointer, events = feed_all(Endpointer(), [(10, True)] * 29, tutor_speaking=True)
    assert events == [] and endpointer.in_speech is False  # 290 ms: an echo of the tutor, not the learner
    endpointer, events = endpointer.feed(10, True, tutor_speaking=True)
    assert events == (SpeechStarted(by_button=False),)


def test_a_single_long_chunk_of_speech_starts_at_once() -> None:
    assert Endpointer().feed(500, True)[1] == (SpeechStarted(by_button=False),)
    assert Endpointer().feed(119, True)[1] == ()


def test_silence_alone_never_starts_anything() -> None:
    endpointer, events = feed_all(Endpointer(), [(1000, False)] * 5)
    assert events == [] and endpointer.in_speech is False


# --- end -------------------------------------------------------------------------------------------------------------


def speaking() -> Endpointer:
    return Endpointer().feed(200, True)[0]


def test_an_utterance_ends_after_exactly_the_end_silence() -> None:
    endpointer, events = feed_all(speaking(), [(10, False)] * 199)
    assert events == [] and endpointer.in_speech is True  # 1990 ms of silence: the learner is still thinking
    endpointer, events = endpointer.feed(10, False)
    assert events == (SpeechEnded("silence", 200 + 2000),) and endpointer.in_speech is False


def test_a_thinking_pause_shorter_than_the_window_does_not_end_the_utterance_and_a_longer_one_does() -> None:
    thinking, events = feed_all(speaking(), [(1000, False), (999, False)])  # 1999 ms: a long pause, not the end
    assert events == [] and thinking.in_speech is True
    again, events = feed_all(thinking, [(500, True), (1500, False)])  # the learner goes on; a new pause begins
    assert events == [] and again.in_speech is True
    _, events = feed_all(again, [(500, False)])
    assert events == [SpeechEnded("silence", 200 + 1999 + 500 + 1500 + 500)]


def test_speech_in_the_middle_resets_the_silence() -> None:
    endpointer, events = feed_all(speaking(), [(1500, False), (10, True), (1990, False)])
    assert events == [] and endpointer.in_speech is True
    endpointer, events = endpointer.feed(10, False)
    assert events == (SpeechEnded("silence", 200 + 1500 + 10 + 1990 + 10),)


def test_an_utterance_is_cut_at_the_longest_length() -> None:
    endpointer, events = feed_all(Endpointer(), [(1000, True)] * 59)
    assert events == [SpeechStarted(by_button=False)]
    endpointer, events = endpointer.feed(1000, True)
    assert events == (SpeechEnded("max_length", 60_000),) and endpointer.in_speech is False
    # the learner is still talking: the next stretch is a new utterance
    endpointer, events = endpointer.feed(120, True)
    assert events == (SpeechStarted(by_button=False),)


def test_the_end_state_is_clean_for_the_next_utterance() -> None:
    endpointer, _ = feed_all(speaking(), [(2000, False)])
    endpointer, events = feed_all(endpointer, [(110, True)])
    assert events == []  # no leftover speech counts toward the next start
    endpointer, events = feed_all(endpointer, [(10, True)])
    assert [type(e) for e in events] == [SpeechStarted]
    endpointer, events = feed_all(endpointer, [(1990, False)])
    assert events == []  # and no leftover silence counts toward the next end


# --- hold-to-talk -----------------------------------------------------------------------------------------------------


def test_the_button_starts_an_utterance_whatever_the_detector_says() -> None:
    endpointer, events = Endpointer().button_down()
    assert events == (SpeechStarted(by_button=True),) and endpointer.in_speech is True
    endpointer, events = feed_all(endpointer, [(1000, False)] * 5)
    assert events == [] and endpointer.in_speech is True  # five seconds of quiet: still held
    endpointer, events = endpointer.button_up()
    assert events == (SpeechEnded("button", 5000),) and endpointer.in_speech is False


def test_pressing_the_button_during_speech_stops_silence_from_ending_it() -> None:
    endpointer = speaking()
    endpointer, events = endpointer.button_down()
    assert events == ()
    endpointer, events = feed_all(endpointer, [(2500, False)])  # longer than the window: held, so not the end
    assert events == []
    endpointer, events = endpointer.button_up()
    assert events == (SpeechEnded("button", 2700),)


def test_releasing_a_button_that_is_not_held_does_nothing() -> None:
    assert Endpointer().button_up() == (Endpointer(), ())
    assert Endpointer().button_down()[0].button_down() == (Endpointer().button_down()[0], ())


def test_a_held_button_still_ends_at_the_longest_length_and_needs_a_new_press() -> None:
    endpointer, events = feed_all(Endpointer().button_down()[0], [(30_000, True)] * 2)
    assert events == [SpeechEnded("max_length", 60_000)] and endpointer.in_speech is False
    assert endpointer.button_up() == (endpointer, ())  # the press was spent: releasing it ends nothing


# --- validation ------------------------------------------------------------------------------------------------------


@pytest.mark.parametrize("field", ["start_ms", "barge_in_start_ms", "end_silence_ms", "max_utterance_ms"])
@pytest.mark.parametrize("bad", [0, -5, 1.5, True, "100", None])
def test_a_duration_is_a_positive_whole_number_of_milliseconds(field: str, bad: object) -> None:
    with pytest.raises(ValueError, match=exactly(f"{field} is a positive whole number of milliseconds")):
        EndpointerConfig(**{field: bad})


def test_the_thresholds_are_ordered() -> None:
    with pytest.raises(ValueError, match=exactly("barge_in_start_ms is at least start_ms")):
        EndpointerConfig(start_ms=200, barge_in_start_ms=199)
    EndpointerConfig(start_ms=200, barge_in_start_ms=200)
    with pytest.raises(ValueError, match=exactly("end_silence_ms is shorter than max_utterance_ms")):
        EndpointerConfig(end_silence_ms=5000, max_utterance_ms=5000)
    EndpointerConfig(end_silence_ms=4999, max_utterance_ms=5000)


@pytest.mark.parametrize(("ms", "valid"), [(799, False), (800, True), (801, True), (2000, True), (5999, True), (6000, True), (6001, False)])
def test_the_gateway_accepts_a_silence_window_of_800_to_6000_milliseconds(ms: int, valid: bool) -> None:
    if valid:
        assert EndpointerConfig(end_silence_ms=ms).end_silence_ms == ms
    else:
        with pytest.raises(ValueError, match=exactly("end_silence_ms is from 800 to 6000 milliseconds")):
            EndpointerConfig(end_silence_ms=ms)


def test_the_bounds_are_checked_before_the_order_with_the_longest_utterance() -> None:
    with pytest.raises(ValueError, match=exactly("end_silence_ms is from 800 to 6000 milliseconds")):
        EndpointerConfig(end_silence_ms=7000, max_utterance_ms=7000)
    with pytest.raises(ValueError, match=exactly("end_silence_ms is shorter than max_utterance_ms")):
        EndpointerConfig(end_silence_ms=6000, max_utterance_ms=6000)
    assert EndpointerConfig(end_silence_ms=6000, max_utterance_ms=6001).max_utterance_ms == 6001


# --- the window of one learner: a change applies from the next utterance ------------------------------------------------


def test_a_window_chosen_while_idle_applies_at_once() -> None:
    chosen = Endpointer().set_window(3500)
    assert chosen.end_silence_ms == 3500 and chosen.config == EndpointerConfig(end_silence_ms=3500) and chosen.next_window_ms is None
    endpointer, events = feed_all(chosen.feed(200, True)[0], [(10, False)] * 349)
    assert events == [] and endpointer.in_speech is True
    _, events = endpointer.feed(10, False)
    assert events == (SpeechEnded("silence", 200 + 3500),)


def test_a_window_chosen_during_an_utterance_applies_from_the_next_one() -> None:
    shorter = speaking().set_window(800)  # the utterance under way began with the window of 2000 ms
    assert shorter.end_silence_ms == 2000 and shorter.next_window_ms == 800 and shorter.in_speech is True
    endpointer, events = feed_all(shorter, [(10, False)] * 199)
    assert events == [] and endpointer.in_speech is True  # 1990 ms of silence: more than the new window, and still no end
    endpointer, events = endpointer.feed(10, False)
    assert events == (SpeechEnded("silence", 200 + 2000),)
    assert endpointer.end_silence_ms == 800 and endpointer.next_window_ms is None  # the choice is in force now
    endpointer, events = feed_all(endpointer, [(200, True), (790, False)])
    assert [type(e) for e in events] == [SpeechStarted] and endpointer.in_speech is True
    _, events = endpointer.feed(10, False)
    assert events == (SpeechEnded("silence", 200 + 800),)


def test_a_longer_window_chosen_during_an_utterance_does_not_keep_it_open() -> None:
    longer = speaking().set_window(3500)
    _, events = feed_all(longer, [(2000, False)])
    assert events == [SpeechEnded("silence", 200 + 2000)]


def test_the_last_choice_during_an_utterance_is_the_one_that_applies() -> None:
    chosen = speaking().set_window(800).set_window(1200)
    assert chosen.next_window_ms == 1200
    ended, _ = feed_all(chosen, [(2000, False)])
    assert ended.end_silence_ms == 1200 and ended.next_window_ms is None


def test_a_window_chosen_during_a_held_button_applies_after_the_release() -> None:
    held, _ = Endpointer().button_down()
    held = held.set_window(1200)
    assert held.end_silence_ms == 2000
    released, events = held.button_up()
    assert events == (SpeechEnded("button", 0),) and released.end_silence_ms == 1200 and released.next_window_ms is None


def test_a_window_chosen_during_an_utterance_applies_after_the_longest_length_too() -> None:
    chosen = Endpointer().feed(200, True)[0].set_window(1200)
    ended, events = chosen.feed(60_000, True)
    assert events == (SpeechEnded("max_length", 60_200),) and ended.end_silence_ms == 1200 and ended.next_window_ms is None


def test_a_window_chosen_while_speech_is_being_heard_but_has_not_started_yet_applies_at_once() -> None:
    hearing, _ = Endpointer().feed(100, True)  # 100 ms of speech: not yet an utterance
    chosen = hearing.set_window(1200)
    assert chosen.end_silence_ms == 1200 and chosen.candidate_ms == 100 and chosen.next_window_ms is None
    assert chosen.feed(20, True)[1] == (SpeechStarted(by_button=False),)


@pytest.mark.parametrize("bad", [799, 6001, 0, -2000, 1.5, True, "2000", None])
def test_a_window_that_the_gateway_does_not_accept_is_refused_and_changes_nothing(bad: object) -> None:
    for endpointer in (Endpointer(), speaking()):
        before = endpointer
        with pytest.raises(ValueError):
            endpointer.set_window(bad)  # type: ignore[arg-type]
        assert endpointer == before


def test_a_window_is_refused_with_the_configurations_own_words() -> None:
    with pytest.raises(ValueError, match=exactly("end_silence_ms is from 800 to 6000 milliseconds")):
        Endpointer().set_window(700)
    with pytest.raises(ValueError, match=exactly("end_silence_ms is a positive whole number of milliseconds")):
        Endpointer().set_window(1.5)  # type: ignore[arg-type]
    with pytest.raises(ValueError, match=exactly("end_silence_ms is shorter than max_utterance_ms")):
        Endpointer(EndpointerConfig(max_utterance_ms=3000)).set_window(3000)
    assert Endpointer(EndpointerConfig(max_utterance_ms=3000)).set_window(2999).end_silence_ms == 2999


@pytest.mark.parametrize("bad", [0, -1, 1.5, True, None])
def test_a_chunk_is_a_positive_whole_number_of_milliseconds(bad: object) -> None:
    with pytest.raises(ValueError, match=exactly("a chunk is a positive whole number of milliseconds")):
        Endpointer().feed(bad, True)  # type: ignore[arg-type]


@pytest.mark.parametrize("bad", [1, 0, None, "yes"])
def test_speech_is_a_boolean(bad: object) -> None:
    with pytest.raises(ValueError, match=exactly("speech is a boolean")):
        Endpointer().feed(10, bad)  # type: ignore[arg-type]


# --- property: a ghost record kept outside the implementation ----------------------------------------------------------

operations = st.one_of(
    st.tuples(st.just("feed"), st.sampled_from([10, 10, 10, 20, 100, 700, 1500]), st.booleans(), st.booleans()),
    st.tuples(st.just("down")),
    st.tuples(st.just("up")),
)


@given(st.lists(operations, max_size=120))
def test_property_events_alternate_and_obey_the_thresholds(run_of_operations: list[tuple]) -> None:
    endpointer = Endpointer()
    started = ended = 0
    speech_run = 0  # ghost: speech ms heard since the last silent chunk, while idle
    quiet_run = 0  # ghost: silent ms heard since the last speech chunk, while in speech
    held = False  # ghost: the button is held
    for operation in run_of_operations:
        was_in_speech = endpointer.in_speech
        if operation[0] == "feed":
            _, ms, speech, tutor_speaking = operation
            endpointer, events = endpointer.feed(ms, speech, tutor_speaking=tutor_speaking)
            if was_in_speech:
                quiet_run = 0 if speech else quiet_run + ms
            else:
                speech_run = speech_run + ms if speech else 0
            for event in events:
                if isinstance(event, SpeechStarted):
                    assert not was_in_speech and not event.by_button
                    assert speech_run >= (CONFIG.barge_in_start_ms if tutor_speaking else CONFIG.start_ms)
                elif event.reason == "silence":
                    assert was_in_speech and not held and quiet_run >= CONFIG.end_silence_ms
                else:
                    assert event.reason == "max_length" and event.duration_ms >= CONFIG.max_utterance_ms
                    held = False  # the press was spent
        elif operation[0] == "down":
            endpointer, events = endpointer.button_down()
            assert events == (() if was_in_speech else (SpeechStarted(by_button=True),))
            held = True
        else:
            endpointer, events = endpointer.button_up()
            assert [type(e) for e in events] == ([SpeechEnded] if held and was_in_speech else [])
            held = False
        for event in events:
            started += isinstance(event, SpeechStarted)
            ended += isinstance(event, SpeechEnded)
        if events:
            speech_run = quiet_run = 0
        assert 0 <= started - ended <= 1
        assert endpointer.in_speech == (started - ended == 1)


# --- the state after each step, field by field -------------------------------------------------------------------------


def test_the_counters_after_each_kind_of_chunk() -> None:
    idle = Endpointer()
    heard, _ = idle.feed(10, True)
    assert heard == Endpointer(CONFIG, in_speech=False, candidate_ms=10)
    assert heard.feed(10, False)[0] == Endpointer(CONFIG)  # a gap forgets what was heard
    started, _ = Endpointer().feed(130, True)
    assert started == Endpointer(CONFIG, in_speech=True, candidate_ms=0, utterance_ms=130, silence_ms=0, button=False)
    quiet_a_while, _ = started.feed(300, False)
    assert quiet_a_while == Endpointer(CONFIG, in_speech=True, utterance_ms=430, silence_ms=300)
    spoke_again, _ = quiet_a_while.feed(10, True)
    assert spoke_again == Endpointer(CONFIG, in_speech=True, utterance_ms=440, silence_ms=0)  # the silence starts over


def test_the_state_after_the_button_goes_down_and_up() -> None:
    held, events = Endpointer().button_down()
    assert held == Endpointer(CONFIG, in_speech=True, candidate_ms=0, utterance_ms=0, silence_ms=0, button=True)
    assert events == (SpeechStarted(by_button=True),)
    mid_candidate, _ = Endpointer().feed(100, True)  # 100 ms of speech heard, not yet a start
    pressed, _ = mid_candidate.button_down()
    assert pressed == Endpointer(CONFIG, in_speech=True, candidate_ms=0, utterance_ms=0, silence_ms=0, button=True)
    released, events = pressed.feed(50, True)[0].button_up()
    assert released == Endpointer(CONFIG) and events == (SpeechEnded("button", 50),)


def test_one_millisecond_is_a_duration_and_a_chunk() -> None:
    assert EndpointerConfig(start_ms=1, barge_in_start_ms=1, end_silence_ms=800, max_utterance_ms=801).start_ms == 1
    assert Endpointer(EndpointerConfig(start_ms=1)).feed(1, True)[1] == (SpeechStarted(by_button=False),)
