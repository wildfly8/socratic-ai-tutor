"""How a harness is built for a run and reaches its models at T1 (specs/007-evaluation contracts/tutoring-harness.md; EVL-P2 S1, EVL-D18)."""

from __future__ import annotations

import asyncio
import dataclasses

import pytest

from socratic_ai_tutor.evaluation.adapters.memory import InMemoryRecordings
from socratic_ai_tutor.evaluation.application.harness import HarnessError, HarnessOptions, recording_port
from socratic_ai_tutor.evaluation.application.ports import ModelFailure, ModelReply, ModelRequest
from socratic_ai_tutor.evaluation.application.recordings import RecordingModelPort, request_hash

REQUEST = ModelRequest("classifier", "stand-in", "classify the answer", "Brave!", "classification")
OTHER = ModelRequest("classifier", "stand-in", "classify the answer", "Happy?", "classification")


class StandIn:
    """The harness's own deterministic model: it answers `Correct` and counts how often it was asked."""

    def __init__(self) -> None:
        self.asked: list[ModelRequest] = []

    async def complete(self, request: ModelRequest) -> ModelReply | ModelFailure:
        self.asked.append(request)
        return ModelReply({"classification": "Correct"}, request.model)


def ask(port, request: ModelRequest) -> ModelReply | ModelFailure:
    return asyncio.run(port.complete(request))


def test_the_options_default_to_no_recordings_no_recording_and_no_shuffle_and_are_a_frozen_value() -> None:
    options = HarnessOptions()
    assert (options.recordings, options.record, options.shuffle) == (None, False, None)
    assert HarnessOptions(InMemoryRecordings(), True, 7).shuffle == 7
    with pytest.raises(dataclasses.FrozenInstanceError):
        options.shuffle = 3  # type: ignore[misc]


def test_without_recordings_the_lesson_reaches_the_stand_in_itself_and_nothing_is_recorded() -> None:
    stand_in = StandIn()
    for options in (HarnessOptions(), HarnessOptions(record=True), HarnessOptions(shuffle=4)):
        assert recording_port(options, stand_in) is stand_in


def test_in_record_mode_a_miss_asks_the_stand_in_once_and_is_recorded_and_a_hit_is_replayed() -> None:
    store, stand_in = InMemoryRecordings(), StandIn()
    port = recording_port(HarnessOptions(recordings=store, record=True), stand_in)
    assert isinstance(port, RecordingModelPort)
    first = ask(port, REQUEST)
    assert first == ModelReply({"classification": "Correct"}, "stand-in") and len(stand_in.asked) == 1
    assert request_hash(REQUEST) in store.recordings
    assert ask(port, REQUEST) == first and len(stand_in.asked) == 1  # replayed from the store, not asked again
    assert ask(port, OTHER) == first and len(stand_in.asked) == 2  # another request is another recording


def test_in_replay_mode_a_hit_is_served_and_a_miss_is_a_typed_failure_with_no_live_call() -> None:
    store, stand_in = InMemoryRecordings(), StandIn()
    ask(recording_port(HarnessOptions(recordings=store, record=True), stand_in), REQUEST)
    asked = len(stand_in.asked)
    replay = recording_port(HarnessOptions(recordings=store, record=False, shuffle=9), stand_in)
    assert ask(replay, REQUEST) == ModelReply({"classification": "Correct"}, "stand-in")
    assert ask(replay, OTHER) == ModelFailure("recording_missing")
    assert len(stand_in.asked) == asked  # the stand-in is never consulted in replay mode: a miss is never a silent live call
    assert request_hash(OTHER) not in store.recordings


def test_a_harness_error_is_a_short_code_and_says_nothing_else() -> None:
    problem = HarnessError("recording_missing")
    assert problem.code == "recording_missing" and str(problem) == "recording_missing" and problem.args == ("recording_missing",)
    assert repr(problem) == "HarnessError('recording_missing')"
