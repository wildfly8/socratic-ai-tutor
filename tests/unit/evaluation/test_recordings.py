"""The recordings store of the deterministic tiers (specs/007-evaluation T031, EVL-D9; EVL-P2 S1 "recorded outputs by request hash")."""

from __future__ import annotations

import asyncio
import json
from dataclasses import replace
from pathlib import Path

import pytest

from arkacademy.evaluation.adapters.memory import InMemoryRecordings
from arkacademy.evaluation.adapters.recordings_files import FileRecordings
from arkacademy.evaluation.application.ports import ModelFailure, ModelReply, ModelRequest
from arkacademy.evaluation.application.recordings import Recording, RecordingModelPort, request_hash
from arkacademy.evaluation.domain.canonical import canonical_json

REQUEST = ModelRequest("classifier", "m-1", "classify the answer", "brave", "classification", None)


class Live:
    """A live model that counts its calls and answers from a script."""

    def __init__(self, *answers: ModelReply | ModelFailure) -> None:
        self.answers, self.calls = list(answers), []

    async def complete(self, request: ModelRequest) -> ModelReply | ModelFailure:
        self.calls.append(request)
        return self.answers.pop(0)


def ask(port: RecordingModelPort, request: ModelRequest = REQUEST) -> ModelReply | ModelFailure:
    return asyncio.run(port.complete(request))


@pytest.mark.parametrize("change", [{"route": "judge"}, {"model": "m-2"}, {"system": "other"}, {"user": "brave!"}, {"schema": "grade"}, {"effort": "low"}])
def test_every_field_of_a_request_is_part_of_its_key_and_equal_requests_share_one(change: dict[str, str]) -> None:
    assert request_hash(replace(REQUEST, **change)) != request_hash(REQUEST)
    assert request_hash(replace(REQUEST)) == request_hash(ModelRequest("classifier", "m-1", "classify the answer", "brave", "classification"))
    assert len(request_hash(REQUEST)) == 64


def test_a_field_cannot_borrow_from_its_neighbour() -> None:
    """`system="a", user="b"` and `system="ab", user=""` are different requests: the key is over structured data, not concatenated text."""
    a = ModelRequest("r", "m", "a", "b", "s")
    b = ModelRequest("r", "m", "ab", "", "s")
    assert request_hash(a) != request_hash(b)


@pytest.mark.invariant("EVL-P2", "unit")
def test_the_store_returns_the_same_output_for_the_same_request_hash_and_never_calls_the_model_again() -> None:
    live = Live(ModelReply({"classification": "Correct", "grade": "Confident"}, "m-1"), ModelReply({"classification": "Incorrect"}, "m-1"))
    port = RecordingModelPort(InMemoryRecordings(), live)
    first = ask(port)
    assert first == ModelReply({"classification": "Correct", "grade": "Confident"}, "m-1")
    assert [ask(port) for _ in range(3)] == [first, first, first] and len(live.calls) == 1
    assert ask(port, replace(REQUEST, user="dog")) == ModelReply({"classification": "Incorrect"}, "m-1") and len(live.calls) == 2


@pytest.mark.invariant("EVL-P2", "unit")
def test_replay_mode_has_no_model_and_a_miss_is_a_typed_failure_not_a_silent_live_call() -> None:
    store = InMemoryRecordings()
    store.put(Recording(request_hash(REQUEST), ModelReply({"classification": "Correct"}, "m-1")))
    port = RecordingModelPort(store)
    assert ask(port) == ModelReply({"classification": "Correct"}, "m-1")
    assert ask(port, replace(REQUEST, user="unseen")) == ModelFailure("recording_missing")


def test_a_failure_of_the_live_model_is_passed_on_and_never_recorded() -> None:
    store = InMemoryRecordings()
    live = Live(ModelFailure("timeout"), ModelReply({"classification": "Correct"}, "m-1"))
    port = RecordingModelPort(store, live)
    assert ask(port) == ModelFailure("timeout") and store.recordings == {}
    assert ask(port) == ModelReply({"classification": "Correct"}, "m-1") and len(store.recordings) == 1  # the next call asks again


def test_the_reply_is_recorded_under_the_hash_of_the_request_with_the_model_that_answered() -> None:
    store = InMemoryRecordings()
    live = Live(ModelReply({"classification": "Correct"}, "m-1-actual"))
    ask(RecordingModelPort(store, live))
    assert store.recordings == {request_hash(REQUEST): Recording(request_hash(REQUEST), ModelReply({"classification": "Correct"}, "m-1-actual"))}


def test_files_hold_one_reply_each_named_by_the_hash_and_a_known_one_is_never_rewritten(tmp_path: Path) -> None:
    store = FileRecordings(tmp_path / "recordings")
    key = request_hash(REQUEST)
    assert store.get(key) is None
    store.put(Recording(key, ModelReply({"classification": "Correct", "grade": None}, "m-1")))
    assert sorted(p.name for p in (tmp_path / "recordings").iterdir()) == [f"{key}.json"]
    assert (tmp_path / "recordings" / f"{key}.json").read_text(encoding="utf-8") == canonical_json(
        {"structured": {"classification": "Correct", "grade": None}, "model": "m-1"})
    assert store.get(key) == Recording(key, ModelReply({"classification": "Correct", "grade": None}, "m-1"))
    store.put(Recording(key, ModelReply({"classification": "Incorrect"}, "m-2")))  # a recording that exists is the answer
    assert store.get(key) == Recording(key, ModelReply({"classification": "Correct", "grade": None}, "m-1"))
    assert json.loads((tmp_path / "recordings" / f"{key}.json").read_text(encoding="utf-8"))["model"] == "m-1"


def test_a_recording_made_through_files_replays_in_a_fresh_store_object(tmp_path: Path) -> None:
    live = Live(ModelReply({"classification": "Partial"}, "m-1"))
    recorded = ask(RecordingModelPort(FileRecordings(tmp_path), live))
    replayed = ask(RecordingModelPort(FileRecordings(tmp_path)))  # another process would do exactly this
    assert replayed == recorded == ModelReply({"classification": "Partial"}, "m-1") and len(live.calls) == 1
