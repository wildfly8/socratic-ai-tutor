"""The engines' constructors and calls that the adapters make exist in the installed packages (006-voice VOX-D26, T033, T036, T111).

No model is loaded and no weight is read: these compare the names the adapters pass (`WhisperModel(..., local_files_only=True)`,
`transcribe(hotwords=...)`, `KModel(config=, model=)`, `KPipeline(model=)`) with the installed signatures, so that a release that renames
one fails here. Skipped, per package, when the optional group `voice-speech` is not installed.
"""

from __future__ import annotations

import dataclasses
import inspect

import pytest


def names(callable_: object) -> set[str]:
    return set(inspect.signature(callable_).parameters)  # type: ignore[call-overload]


def test_faster_whisper_takes_the_loaders_arguments_and_the_recognizers_options() -> None:
    faster_whisper = pytest.importorskip("faster_whisper")
    assert {"device", "compute_type", "cpu_threads", "num_workers", "local_files_only"} <= names(faster_whisper.WhisperModel.__init__)
    asked = {"language", "task", "beam_size", "temperature", "condition_on_previous_text", "vad_filter", "word_timestamps", "multilingual",
             "hotwords", "initial_prompt"}
    assert asked <= names(faster_whisper.WhisperModel.transcribe)


def test_the_segment_has_the_fields_the_adapter_reads() -> None:
    transcribe = pytest.importorskip("faster_whisper.transcribe")
    assert {"text", "start", "end", "avg_logprob", "no_speech_prob", "tokens"} <= {f.name for f in dataclasses.fields(transcribe.Segment)}


def test_kokoro_takes_local_paths_and_a_model_object() -> None:
    kokoro = pytest.importorskip("kokoro")
    assert {"repo_id", "config", "model"} <= names(kokoro.KModel.__init__)
    assert {"lang_code", "repo_id", "model", "device"} <= names(kokoro.KPipeline.__init__)
    assert {"voice", "speed", "split_pattern"} <= names(kokoro.KPipeline.__call__)


def test_onnxruntime_takes_the_session_options_the_loader_sets() -> None:
    onnxruntime = pytest.importorskip("onnxruntime")
    options = onnxruntime.SessionOptions()
    for name in ("inter_op_num_threads", "intra_op_num_threads", "enable_cpu_mem_arena", "log_severity_level"):
        assert hasattr(options, name)
    assert {"sess_options", "providers"} <= names(onnxruntime.InferenceSession.__init__)
