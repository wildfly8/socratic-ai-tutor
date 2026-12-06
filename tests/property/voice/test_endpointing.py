"""The endpointer's silence window as properties (006-voice T102; FR-VOX-2, VOX-D14, VOX-D23, SC-VOX-7).

A silence shorter than the window never ends an utterance; one as long as the window ends it exactly once, in the chunk that makes up the
window; a window chosen during an utterance applies from the next one. Each is checked against what the script says, kept outside the
implementation, over every window the gateway accepts and over chunks of mixed sizes.
"""

from __future__ import annotations

from hypothesis import given
from hypothesis import strategies as st

from socratic_ai_tutor.voice.domain.endpointer import (
    MAX_END_SILENCE_MS,
    MIN_END_SILENCE_MS,
    Endpointer,
    EndpointerConfig,
    SpeechEnded,
    SpeechStarted,
)

WINDOWS = st.integers(MIN_END_SILENCE_MS, MAX_END_SILENCE_MS)
SIZES = st.sampled_from([10, 10, 20, 30, 50, 100, 250, 400, 1000])


@st.composite
def split(draw, total: int) -> list[int]:
    """`total` milliseconds (a multiple of 10) cut into chunks of mixed sizes."""
    parts: list[int] = []
    left = total
    while left > 0:
        size = min(draw(SIZES), left)
        parts.append(size)
        left -= size
    return parts


def feed(endpointer: Endpointer, chunks: list[int], speech: bool) -> tuple[Endpointer, list]:
    events: list = []
    for ms in chunks:
        endpointer, emitted = endpointer.feed(ms, speech)
        events.extend(emitted)
    return endpointer, events


def utterance(window: int) -> Endpointer:
    """An endpointer whose utterance has just started, with `window` as its silence window."""
    started, events = Endpointer(EndpointerConfig(end_silence_ms=window)).feed(200, True)
    assert events == (SpeechStarted(by_button=False),)
    return started


@st.composite
def thinking_aloud(draw, window: int) -> list[tuple[bool, int]]:
    """Alternating speech and pauses, every pause shorter than the window, the last one too: (speech, ms) runs."""
    runs: list[tuple[bool, int]] = []
    for _ in range(draw(st.integers(0, 4))):
        runs.append((False, draw(st.integers(1, (window - 1) // 10)) * 10))  # at most window - 1, in whole tens: shorter than the window
        runs.append((True, draw(st.integers(1, 80)) * 10))
    runs.append((False, draw(st.integers(0, (window - 1) // 10)) * 10))  # the pause that follows the last word
    return [(speech, ms) for speech, ms in runs if ms > 0]


@given(WINDOWS.flatmap(lambda window: st.tuples(st.just(window), thinking_aloud(window))), st.data())
def test_a_silence_shorter_than_the_window_never_ends_an_utterance(case: tuple[int, list[tuple[bool, int]]], data: st.DataObject) -> None:
    window, runs = case
    endpointer = utterance(window)
    for speech, ms in runs:
        endpointer, events = feed(endpointer, data.draw(split(ms)), speech)
        assert events == [], f"an utterance ended during {ms} ms of {'speech' if speech else 'silence'} with a window of {window} ms"
        assert endpointer.in_speech is True


@given(WINDOWS, st.integers(0, 60), st.data())
def test_a_silence_as_long_as_the_window_ends_the_utterance_exactly_once_in_the_chunk_that_completes_it(
    window: int, extra_tens: int, data: st.DataObject
) -> None:
    endpointer = utterance(window)
    spoken = 200  # the utterance's length so far
    silence = 0
    ended_at = None
    chunks = data.draw(split(window + extra_tens * 10))
    events_seen: list = []
    for index, ms in enumerate(chunks):
        endpointer, events = endpointer.feed(ms, False)
        silence += ms
        events_seen.extend(events)
        if events:
            ended_at = (index, silence)
        if ended_at is None:
            assert silence < window, "the window passed and the utterance did not end"
    assert len(events_seen) == 1 and isinstance(events_seen[0], SpeechEnded) and events_seen[0].reason == "silence"
    index, silence_at_end = ended_at
    assert silence_at_end >= window and silence_at_end - chunks[index] < window, "it ended in a chunk other than the one that completed the window"
    assert events_seen[0].duration_ms == spoken + silence_at_end
    assert endpointer.in_speech is False  # and the silence after it ends nothing more: one event in all


@given(WINDOWS, st.integers(1, 100), st.data())
def test_silence_after_the_decision_starts_nothing_and_ends_nothing(window: int, tens: int, data: st.DataObject) -> None:
    ended, _ = feed(utterance(window), data.draw(split(window)), False)
    assert ended.in_speech is False
    after, events = feed(ended, data.draw(split(tens * 10)), False)
    assert events == [] and after.in_speech is False


@given(WINDOWS, WINDOWS, st.integers(0, 3), st.data())
def test_a_window_chosen_during_an_utterance_applies_from_the_next_one(first: int, second: int, pauses: int, data: st.DataObject) -> None:
    endpointer = utterance(first)
    for _ in range(pauses):  # the learner pauses and goes on
        endpointer, events = feed(endpointer, data.draw(split(((first - 1) // 10) * 10 or 10)), False)
        assert events == []
        endpointer, events = feed(endpointer, [100], True)
        assert events == []
    endpointer = endpointer.set_window(second)  # chosen in the middle of the utterance
    assert endpointer.end_silence_ms == first, "the utterance under way took the new window"
    # the utterance under way ends by the window it began with
    chunks = split_deterministic(first)
    before_last, events = feed(endpointer, chunks[:-1], False)
    assert events == [] and before_last.in_speech is True
    ended, events = before_last.feed(chunks[-1], False)
    assert [type(e) for e in events] == [SpeechEnded] and ended.in_speech is False
    # and the next one by the window chosen
    assert ended.end_silence_ms == second
    next_started, events = ended.feed(200, True)
    assert events == (SpeechStarted(by_button=False),)
    chunks = split_deterministic(second)
    before_last, events = feed(next_started, chunks[:-1], False)
    assert events == [] and before_last.in_speech is True
    _, events = before_last.feed(chunks[-1], False)
    assert [type(e) for e in events] == [SpeechEnded]


def split_deterministic(total: int) -> list[int]:
    """`total` ms as whole tens of milliseconds and a last chunk that completes it (no chunk is the last until the window is made up)."""
    full, rest = divmod(total, 10)
    return [10] * full + ([rest] if rest else [])


@given(WINDOWS, WINDOWS, st.data())
def test_a_window_chosen_while_idle_applies_to_the_next_utterance(first: int, second: int, data: st.DataObject) -> None:
    endpointer = Endpointer(EndpointerConfig(end_silence_ms=first))
    endpointer, _ = feed(endpointer, data.draw(split(500)), False)  # silence in which nothing was said ends no utterance
    endpointer = endpointer.set_window(second)
    started, events = endpointer.feed(200, True)
    assert events == (SpeechStarted(by_button=False),) and started.end_silence_ms == second
    chunks = split_deterministic(second)
    mid, events = feed(started, chunks[:-1], False)
    assert events == []
    assert [type(e) for e in mid.feed(chunks[-1], False)[1]] == [SpeechEnded]


@given(WINDOWS)
def test_every_window_the_gateway_accepts_is_one_the_tutoring_service_can_wait_beyond(window: int) -> None:
    """001's silence timer is longer than the largest window (T162): the window is never above the published maximum."""
    assert MIN_END_SILENCE_MS <= EndpointerConfig(end_silence_ms=window).end_silence_ms <= MAX_END_SILENCE_MS == 6000
