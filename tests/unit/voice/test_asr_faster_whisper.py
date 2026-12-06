"""The faster-whisper recognizer, over a fake model (006-voice VOX-D26, VOX-D20, FR-VOX-3, FR-VOX-11, T033, T111)."""

from __future__ import annotations

import asyncio
import socket
import threading
import time
from pathlib import Path
from typing import Any

import pytest
from hypothesis import given
from hypothesis import strategies as st

from socratic_ai_tutor.voice.adapters import asr_faster_whisper as asr
from socratic_ai_tutor.voice.adapters.asr_faster_whisper import (
    FasterWhisperRecognizer,
    WhisperConfig,
    faster_whisper_recognizer,
    interpret,
    load_faster_whisper,
)
from socratic_ai_tutor.voice.adapters.model_pin import ModelPinError
from socratic_ai_tutor.voice.adapters.speech_processors import FASTER_WHISPER_ENTRY, IN_PROCESS, SELF_HOSTED_REGION, guard_for
from socratic_ai_tutor.voice.application.ports import ProcessorNotPermitted, SpeechRequestRejected, SpeechUnavailable
from socratic_ai_tutor.voice.domain.recognition import RecognitionStatus
from tests.fakes_speech import WHISPER_FILES, FakeWhisper, FakeWhisperClass, Segment, permit_for, pinned, silence, sync, tone


def recognizer(model: FakeWhisper, **config: Any) -> FasterWhisperRecognizer:
    guard = guard_for(FASTER_WHISPER_ENTRY, endpoints=(IN_PROCESS,), region=SELF_HOSTED_REGION)
    return FasterWhisperRecognizer(model, guard=guard, config=WhisperConfig(**config), to_audio=lambda pcm: pcm)


async def hear(r: FasterWhisperRecognizer, pcm: bytes = tone(), **kw: Any) -> Any:
    return await r.recognize(pcm, sample_rate=16_000, permit=kw.pop("permit", permit_for()), **kw)


# --- the permit: nothing is touched without it -----------------------------------------------------------------------------------


@pytest.mark.parametrize("permit", [None, permit_for(consent=False), permit_for(permitted=False)], ids=["none", "no-consent", "not-disclosed"])
@sync
async def test_a_call_without_a_permit_is_refused_and_the_model_is_not_touched(permit: Any) -> None:
    model = FakeWhisper([Segment("hello")])
    with pytest.raises(ProcessorNotPermitted):
        await hear(recognizer(model), permit=permit)
    assert model.calls == []


@sync
async def test_the_permit_is_asked_before_the_audio_is_read() -> None:
    model = FakeWhisper()
    with pytest.raises(ProcessorNotPermitted):
        await recognizer(model).recognize(b"", sample_rate=44_100, permit=None)  # type: ignore[arg-type]
    assert model.calls == []


# --- the request ----------------------------------------------------------------------------------------------------------------


@pytest.mark.parametrize(("pcm", "rate"), [(tone(), 8000), (b"", 16000), (b"\x01", 16000), (b"\x00\x01" * (60 * 16000 + 1), 16000)])
@sync
async def test_a_request_the_engine_cannot_take_is_rejected(pcm: bytes, rate: int) -> None:
    model = FakeWhisper()
    with pytest.raises(SpeechRequestRejected):
        await recognizer(model).recognize(pcm, sample_rate=rate, permit=permit_for())
    assert model.calls == []


@sync
async def test_invalid_keyterms_are_rejected() -> None:
    with pytest.raises(SpeechRequestRejected):
        await hear(recognizer(FakeWhisper()), keyterms="modus ponens")


@sync
async def test_digital_silence_is_silence_with_no_call_to_the_model() -> None:
    model = FakeWhisper([Segment("thank you")])
    result = await hear(recognizer(model), silence(), keyterms=["modus"])
    assert result.status is RecognitionStatus.SILENCE and result.hypotheses == () and result.biased is True and model.calls == []


@sync
async def test_keyterms_go_in_as_hotwords_and_the_options_are_the_ones_of_the_decision() -> None:
    model = FakeWhisper([Segment("modus ponens")])
    result = await hear(recognizer(model), keyterms=["modus ponens", "  premise ", "modus ponens"])
    options = model.calls[0][1]
    assert options["hotwords"] == "modus ponens, premise" and result.biased is True
    assert options["language"] == "en" and options["temperature"] == 0.0 and options["vad_filter"] is False
    assert options["condition_on_previous_text"] is False and options["beam_size"] == 5 and options["multilingual"] is False


@sync
async def test_without_keyterms_no_hotwords_and_biased_is_false() -> None:
    model = FakeWhisper([Segment("hello there")])
    result = await hear(recognizer(model))
    assert model.calls[0][1]["hotwords"] is None and result.biased is False


@sync
async def test_the_hotwords_are_capped() -> None:
    model = FakeWhisper([Segment("x y")])
    await hear(recognizer(model), keyterms=[f"term{i:03d}" + "a" * 60 for i in range(40)])
    assert len(model.calls[0][1]["hotwords"]) <= asr.MAX_HOTWORDS_CHARS


@sync
async def test_the_model_is_called_off_the_event_loop() -> None:
    seen: list[int] = []

    class Spy(FakeWhisper):
        def transcribe(self, audio: Any, **options: Any) -> Any:
            seen.append(threading.get_ident())
            return super().transcribe(audio, **options)

    await hear(recognizer(Spy([Segment("hello")])))
    assert seen and seen[0] != threading.get_ident()


# --- failures -------------------------------------------------------------------------------------------------------------------


@sync
async def test_an_engine_failure_is_unavailable_and_not_retryable() -> None:
    with pytest.raises(SpeechUnavailable) as raised:
        await hear(recognizer(FakeWhisper(fail=RuntimeError("boom"))))
    assert raised.value.retryable is False and "boom" not in str(raised.value)


@sync
async def test_a_call_that_outlives_its_timeout_is_retryable_and_keeps_its_slot_until_the_thread_returns() -> None:
    release = threading.Event()

    class Slow(FakeWhisper):
        def transcribe(self, audio: Any, **options: Any) -> Any:
            release.wait(5)
            return super().transcribe(audio, **options)

    r = recognizer(Slow([Segment("late")]), timeout_s=0.05, max_concurrent=1)
    with pytest.raises(SpeechUnavailable) as first:
        await hear(r)
    assert first.value.retryable is True
    with pytest.raises(SpeechUnavailable) as busy:  # the slot is still held by the thread that has not returned
        await hear(r)
    assert busy.value.retryable is True
    release.set()
    await asyncio.sleep(0.2)
    assert (await hear(recognizer(FakeWhisper([Segment("fine")])))).status is RecognitionStatus.RECOGNIZED
    assert (await hear(r)).status is RecognitionStatus.RECOGNIZED  # the slot came back


@sync
async def test_concurrent_calls_are_bounded() -> None:
    running = 0
    peak = 0
    lock = threading.Lock()

    class Counting(FakeWhisper):
        def transcribe(self, audio: Any, **options: Any) -> Any:
            nonlocal running, peak
            with lock:
                running += 1
                peak = max(peak, running)
            time.sleep(0.03)
            with lock:
                running -= 1
            return super().transcribe(audio, **options)

    r = recognizer(Counting([Segment("a b")]), max_concurrent=2, timeout_s=5)
    model = r._model
    results = await asyncio.gather(*(hear(r) for _ in range(6)))
    assert peak <= 2 and len(results) == 6 and model.calls


# --- the segments as a Recognition --------------------------------------------------------------------------------------------


def test_a_segment_becomes_one_hypothesis_with_the_probability_of_its_log_probability() -> None:
    result = interpret([Segment(" Modus ponens, valid. ", 0.5, 2.25, avg_logprob=-0.5)], biased=True)
    assert result.status is RecognitionStatus.RECOGNIZED and len(result.hypotheses) == 1
    best = result.hypotheses[0]
    assert best.lexical == "modus ponens valid" and best.display == "Modus ponens, valid."
    assert best.vendor_confidence == pytest.approx(0.6065306597, rel=1e-6)
    assert (result.offset_ms, result.duration_ms, result.biased) == (500, 1750, True)


def test_segments_join_and_the_confidence_is_weighted_by_tokens() -> None:
    a = Segment("one", 0.0, 1.0, avg_logprob=-0.1, tokens=(1,))
    b = Segment("two", 1.0, 2.0, avg_logprob=-0.9, tokens=(1, 2, 3))
    best = interpret([a, b], biased=False).hypotheses[0]
    assert best.lexical == "one two" and best.vendor_confidence == pytest.approx(pytest.approx(2.718281828 ** (-(0.1 + 2.7) / 4), rel=1e-6))


def test_a_segment_the_engine_marks_as_no_speech_is_dropped_and_counted() -> None:
    noise = Segment("music", no_speech_prob=0.9, avg_logprob=-1.5)
    assert interpret([noise], biased=False).status is RecognitionStatus.NOISE
    mixed = interpret([noise, Segment("hello")], biased=False)
    assert mixed.status is RecognitionStatus.RECOGNIZED and mixed.dropped == 1 and mixed.hypotheses[0].lexical == "hello"


@pytest.mark.parametrize(
    "segment",
    [Segment("   "), Segment("..."), Segment("ok", avg_logprob=float("nan")), Segment("ok", no_speech_prob=float("inf")), Segment("ok", start=float("nan"))],
    ids=["blank", "punctuation", "nan-logprob", "inf-no-speech", "nan-start"],
)
def test_an_unusable_segment_is_no_match(segment: Segment) -> None:
    result = interpret([segment], biased=False)
    assert result.status is RecognitionStatus.NO_MATCH and result.hypotheses == () and result.dropped == 1


def test_no_segments_is_no_match() -> None:
    assert interpret([], biased=False).status is RecognitionStatus.NO_MATCH


@given(
    st.lists(
        st.builds(
            Segment,
            text=st.text(min_size=0, max_size=30),
            start=st.floats(0, 100),
            end=st.floats(0, 100),
            avg_logprob=st.one_of(st.floats(-20, 5), st.just(float("nan"))),
            no_speech_prob=st.one_of(st.floats(0, 1), st.just(float("nan"))),
            tokens=st.lists(st.integers(0, 50), max_size=6),
        ),
        max_size=5,
    ),
    st.booleans(),
)
def test_whatever_the_engine_says_the_confidence_is_a_probability_and_the_result_is_a_valid_recognition(segments: list[Segment], biased: bool) -> None:
    result = interpret(segments, biased=biased)
    assert result.biased is biased and result.dropped <= len(segments)
    for hypothesis in result.hypotheses:
        assert 0.0 <= hypothesis.vendor_confidence <= 1.0 and hypothesis.lexical.strip()
    assert (result.status is RecognitionStatus.RECOGNIZED) == bool(result.hypotheses)


# --- the model: from the pinned directory, never from the network -----------------------------------------------------------


def test_the_loader_verifies_the_pin_and_passes_local_files_only(tmp_path: Path) -> None:
    pin = pinned(tmp_path, WHISPER_FILES)
    fake = FakeWhisperClass()
    load_faster_whisper(pin, WhisperConfig(cpu_threads=3), model_class=fake)
    (args, kwargs), = fake.built
    assert args == (str(tmp_path.resolve()),) and kwargs["local_files_only"] is True
    assert kwargs["device"] == "cpu" and kwargs["compute_type"] == "int8" and kwargs["cpu_threads"] == 3


def test_a_directory_that_is_missing_or_changed_or_incomplete_fails_closed_before_any_load(tmp_path: Path) -> None:
    fake = FakeWhisperClass()
    pin = pinned(tmp_path, WHISPER_FILES)
    (tmp_path / "model.bin").write_bytes(b"swapped")
    with pytest.raises(ModelPinError, match="SHA-256 differs"):
        load_faster_whisper(pin, WhisperConfig(), model_class=fake)
    with pytest.raises(ModelPinError, match="does not exist"):
        load_faster_whisper(type(pin)(tmp_path / "none", pin.sha256), WhisperConfig(), model_class=fake)
    without_tokenizer = {k: v for k, v in WHISPER_FILES.items() if k != "tokenizer.json"}
    with pytest.raises(ModelPinError, match="tokenizer.json"):
        load_faster_whisper(pinned(tmp_path / "b", without_tokenizer), WhisperConfig(), model_class=fake)
    without_vocabulary = {k: v for k, v in WHISPER_FILES.items() if k != "vocabulary.json"}
    with pytest.raises(ModelPinError, match="vocabulary"):
        load_faster_whisper(pinned(tmp_path / "c", without_vocabulary), WhisperConfig(), model_class=fake)
    assert fake.built == []


def test_the_whole_path_to_a_recognizer_makes_no_network_connection(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """The network is made to fail: building the recognizer from the pin must not need it."""

    def refuse(*args: object, **kwargs: object) -> None:
        raise AssertionError("a speech adapter opened a network connection")

    monkeypatch.setattr(socket, "socket", refuse)
    monkeypatch.setattr(socket, "create_connection", refuse)
    monkeypatch.setattr(socket, "getaddrinfo", refuse)
    pin = pinned(tmp_path, WHISPER_FILES)
    built = faster_whisper_recognizer(pin, model_factory=lambda p, c: load_faster_whisper(p, c, model_class=FakeWhisperClass()))
    assert isinstance(built, FasterWhisperRecognizer)


@sync
async def test_a_recognizer_from_the_pin_recognizes_with_the_network_down(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    def refuse(*args: object, **kwargs: object) -> None:
        raise AssertionError("a speech adapter opened a network connection")

    monkeypatch.setattr(socket, "socket", refuse)
    monkeypatch.setattr(socket, "getaddrinfo", refuse)
    built = faster_whisper_recognizer(pinned(tmp_path, WHISPER_FILES), model_factory=lambda p, c: load_faster_whisper(p, c, model_class=FakeWhisperClass()), to_audio=lambda pcm: pcm)
    assert (await hear(built)).status is RecognitionStatus.RECOGNIZED


def test_a_recognizer_is_not_built_for_another_endpoint_or_region(tmp_path: Path) -> None:
    from socratic_ai_tutor.family.contracts import EndpointMismatch

    pin = pinned(tmp_path, WHISPER_FILES)
    with pytest.raises(EndpointMismatch):
        faster_whisper_recognizer(pin, endpoints=("https://api.example.com",), model_factory=lambda p, c: FakeWhisper())
    with pytest.raises(EndpointMismatch):
        faster_whisper_recognizer(pin, region="us", model_factory=lambda p, c: FakeWhisper())


def test_the_engine_missing_is_a_typed_refusal(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    import sys

    from socratic_ai_tutor.voice.adapters.model_pin import EngineNotInstalled

    monkeypatch.setitem(sys.modules, "faster_whisper", None)  # an import of it fails
    with pytest.raises(EngineNotInstalled):
        load_faster_whisper(pinned(tmp_path, WHISPER_FILES), WhisperConfig())


@pytest.mark.parametrize("bad", [{"beam_size": 0}, {"cpu_threads": -1}, {"num_workers": 0}, {"max_concurrent": 0}, {"timeout_s": 0}, {"timeout_s": float("nan")}])
def test_a_config_out_of_range_is_refused(bad: dict[str, Any]) -> None:
    with pytest.raises(ValueError):
        WhisperConfig(**bad)
