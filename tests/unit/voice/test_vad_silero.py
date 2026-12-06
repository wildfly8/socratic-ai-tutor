"""The Silero detector: windows, hysteresis, state per connection, and the model file's loader (006-voice VOX-D26, VOX-D2, T031, T111)."""

from __future__ import annotations

import struct
import sys
from collections.abc import Sequence
from pathlib import Path
from typing import Any

import pytest

from socratic_ai_tutor.voice.adapters import vad_silero
from socratic_ai_tutor.voice.adapters.model_pin import EngineNotInstalled, ModelPinError
from socratic_ai_tutor.voice.adapters.vad_silero import (
    MODEL_FILE,
    WINDOW_SAMPLES,
    SileroVad,
    SileroVadFactory,
    load_onnx_session,
    silero_vad,
)
from tests.fakes_speech import pinned


class Scripted:
    """A model that answers with the next of its probabilities and remembers the windows it was given."""

    def __init__(self, *probabilities: float) -> None:
        self.script = list(probabilities)
        self.windows: list[Sequence[float]] = []

    def probability(self, window: Sequence[float]) -> float:
        self.windows.append(list(window))
        return self.script.pop(0) if self.script else 0.0


def pcm(samples: int, level: int = 1000) -> bytes:
    return struct.pack("<h", level) * samples


def test_the_model_is_run_on_each_complete_window_and_not_before() -> None:
    model = Scripted(0.9)
    vad = SileroVad(model)
    assert vad.is_speech(pcm(WINDOW_SAMPLES - 1)) is False and model.windows == []
    assert vad.is_speech(pcm(1)) is True and len(model.windows) == 1 and len(model.windows[0]) == WINDOW_SAMPLES


def test_a_chunk_that_completes_no_window_repeats_the_last_answer() -> None:
    vad = SileroVad(Scripted(0.9, 0.9))
    assert vad.is_speech(pcm(WINDOW_SAMPLES)) is True
    assert vad.is_speech(pcm(160)) is True


def test_several_windows_in_one_chunk_are_all_run_in_order() -> None:
    model = Scripted(0.1, 0.9, 0.1)
    vad = SileroVad(model)
    assert vad.is_speech(pcm(3 * WINDOW_SAMPLES)) is False and len(model.windows) == 3


def test_the_samples_are_scaled_to_floats_in_the_range_of_the_model() -> None:
    model = Scripted(0.0)
    SileroVad(model).is_speech(struct.pack("<h", -32768) * WINDOW_SAMPLES)
    assert model.windows[0][0] == -1.0
    model = Scripted(0.0)
    SileroVad(model).is_speech(struct.pack("<h", 16384) * WINDOW_SAMPLES)
    assert model.windows[0][0] == 0.5


def test_speech_starts_at_the_threshold_and_ends_below_the_lower_one() -> None:
    vad = SileroVad(Scripted(0.49, 0.5, 0.36, 0.34), threshold=0.5)  # ends below 0.35
    answers = [vad.is_speech(pcm(WINDOW_SAMPLES)) for _ in range(4)]
    assert answers == [False, True, True, False]


def test_a_chunk_that_is_not_whole_samples_is_a_value_error() -> None:
    for bad in (b"", b"\x00", b"\x00\x00\x00"):
        with pytest.raises(ValueError, match="^16-bit PCM has a positive, even number of bytes$"):
            SileroVad(Scripted()).is_speech(bad)


@pytest.mark.parametrize("bad", [0, 1, -0.1, 1.5, True, None, "0.5", float("nan")])
def test_the_threshold_is_a_probability_between_zero_and_one_exclusive(bad: object) -> None:
    with pytest.raises(ValueError, match="^threshold is a probability between 0 and 1, exclusive$"):
        SileroVad(Scripted(), threshold=bad)  # type: ignore[arg-type]
    with pytest.raises(ValueError):
        SileroVadFactory(object(), threshold=bad)  # type: ignore[arg-type]  # at startup, not at the first connection


def test_each_connection_has_its_own_stream_and_its_own_buffer() -> None:
    streams: list[Scripted] = []

    class Session:
        def new_stream(self) -> Scripted:
            streams.append(Scripted(0.9))
            return streams[-1]

    factory = SileroVadFactory(Session())
    a, b = factory.new_vad(), factory.new_vad()
    a.is_speech(pcm(WINDOW_SAMPLES - 10))
    assert b.is_speech(pcm(10)) is False and streams[1].windows == []  # b's ten samples did not complete a's window
    assert a.is_speech(pcm(10)) is True and len(streams[0].windows) == 1 and len(streams) == 2


# --- the model file ----------------------------------------------------------------------------------------------------------


def test_the_loader_refuses_a_pin_without_the_model_file_and_a_missing_directory(tmp_path: Path) -> None:
    with pytest.raises(ModelPinError, match=MODEL_FILE):
        silero_vad(pinned(tmp_path, {"other.onnx": b"x"}), session_loader=vad_silero.load_onnx_session)
    pin = pinned(tmp_path / "ok", {MODEL_FILE: b"x"})
    with pytest.raises(ModelPinError, match="does not exist"):
        silero_vad(type(pin)(tmp_path / "none", pin.sha256))


def test_the_loader_gives_the_runtime_a_local_path_one_thread_and_the_cpu(tmp_path: Path) -> None:
    seen: dict[str, Any] = {}

    class Options:
        pass

    class Runtime:
        SessionOptions = Options

        @staticmethod
        def InferenceSession(path: str, sess_options: Any, providers: list[str]) -> object:
            seen.update(path=path, options=sess_options, providers=providers)
            return object()

    load_onnx_session(pinned(tmp_path, {MODEL_FILE: b"model"}).verify(), runtime=Runtime)
    assert seen["path"] == str((tmp_path / MODEL_FILE).resolve()) and seen["providers"] == ["CPUExecutionProvider"]
    assert seen["options"].intra_op_num_threads == 1 and seen["options"].inter_op_num_threads == 1


def test_the_runtime_missing_is_a_typed_refusal(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setitem(sys.modules, "onnxruntime", None)
    with pytest.raises(EngineNotInstalled, match="voice-speech"):
        load_onnx_session(pinned(tmp_path, {MODEL_FILE: b"model"}).verify())


def test_silero_vad_builds_a_factory_from_a_verified_pin(tmp_path: Path) -> None:
    seen: list[Path] = []

    class Session:
        def new_stream(self) -> Scripted:
            return Scripted(0.9)

    def loader(verified: Any) -> Session:
        seen.append(verified.path(MODEL_FILE))
        return Session()

    factory = silero_vad(pinned(tmp_path, {MODEL_FILE: b"model"}), session_loader=loader)
    assert seen == [(tmp_path / MODEL_FILE).resolve()] and factory.new_vad().is_speech(pcm(WINDOW_SAMPLES)) is True


# --- the numpy wrapper, with a fake onnxruntime session (needs numpy: the group voice-speech) ---------------------------------


def test_the_onnx_stream_gives_the_model_the_context_and_the_state_of_its_own_connection() -> None:
    numpy = pytest.importorskip("numpy")
    calls: list[dict[str, Any]] = []

    class Session:
        def run(self, outputs: object, feed: dict[str, Any]) -> list[Any]:
            calls.append({k: (v.copy() if hasattr(v, "copy") else v) for k, v in feed.items()})
            return [numpy.array([[0.75]], dtype=numpy.float32), feed["state"] + 1]

    stream = vad_silero.OnnxSileroSession(Session()).new_stream()
    first = stream.probability([0.5] * WINDOW_SAMPLES)
    stream.probability([0.25] * WINDOW_SAMPLES)
    assert first == 0.75
    assert calls[0]["input"].shape == (1, 64 + WINDOW_SAMPLES) and calls[0]["state"].shape == (2, 1, 128)
    assert calls[0]["input"][0, :64].sum() == 0 and calls[1]["input"][0, :64].tolist() == [0.5] * 64  # the previous window's last samples
    assert calls[1]["state"].max() == 1.0  # the state went back in
    assert int(calls[0]["sr"]) == 16_000
    with pytest.raises(ValueError, match="512 samples"):
        stream.probability([0.0] * 100)


def test_the_onnx_stream_keeps_the_probability_in_range() -> None:
    numpy = pytest.importorskip("numpy")

    class Session:
        def run(self, outputs: object, feed: dict[str, Any]) -> list[Any]:
            return [numpy.array([[1.7]], dtype=numpy.float32), feed["state"]]

    assert vad_silero.OnnxSileroSession(Session()).new_stream().probability([0.0] * WINDOW_SAMPLES) == 1.0
