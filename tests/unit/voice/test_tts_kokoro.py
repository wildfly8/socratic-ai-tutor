"""The Kokoro synthesizer, over a fake pipeline (006-voice VOX-D26, VOX-D20, FR-VOX-4, FR-VOX-11, T036, T111)."""

from __future__ import annotations

import asyncio
import math
import socket
import threading
from array import array
from pathlib import Path
from typing import Any, ClassVar

import pytest
from hypothesis import given
from hypothesis import strategies as st

from socratic_ai_tutor.voice.adapters import tts_kokoro as tts
from socratic_ai_tutor.voice.adapters.model_pin import EngineNotInstalled, ModelPinError
from socratic_ai_tutor.voice.adapters.speech_processors import IN_PROCESS, KOKORO_ENTRY, SELF_HOSTED_REGION, guard_for
from socratic_ai_tutor.voice.adapters.tts_kokoro import (
    FRAME_BYTES,
    OUT_CHUNK_BYTES,
    KokoroConfig,
    KokoroSynthesizer,
    RationalResampler,
    kokoro_synthesizer,
    load_kokoro,
    split_sentences,
)
from socratic_ai_tutor.voice.application.ports import ProcessorNotPermitted, SpeechUnavailable
from socratic_ai_tutor.voice.domain.speech import VerifiedSpeech
from tests.fakes_speech import KOKORO_FILES, FakePipeline, permit_for, pinned, sync
from tests.support import speak_message


def verified(text: str = "Does the conclusion follow? Take your time.") -> VerifiedSpeech:
    return VerifiedSpeech.verify(speak_message(text))


def synthesizer(pipeline: FakePipeline, **config: Any) -> KokoroSynthesizer:
    return KokoroSynthesizer(pipeline, guard=guard_for(KOKORO_ENTRY, endpoints=(IN_PROCESS,), region=SELF_HOSTED_REGION), config=KokoroConfig(**config))


def permit(**kw: Any) -> Any:
    return permit_for(KOKORO_ENTRY, **kw)


class Toggled:
    """A permit that stops permitting after `allowed` questions."""

    def __init__(self, allowed: int) -> None:
        self.allowed, self.asked = allowed, 0

    def permits(self, entry: object, purpose: str) -> bool:
        self.asked += 1
        return self.asked <= self.allowed


# --- the permit -----------------------------------------------------------------------------------------------------------------


@pytest.mark.parametrize("p", [None, permit(consent=False), permit(permitted=False)], ids=["none", "no-consent", "not-disclosed"])
@sync
async def test_a_call_without_a_permit_is_refused_before_the_text_reaches_the_engine(p: Any) -> None:
    pipeline = FakePipeline()
    with pytest.raises(ProcessorNotPermitted):
        await synthesizer(pipeline).synthesize(verified(), permit=p)
    assert pipeline.sentences == []


@sync
async def test_only_verified_speech_is_accepted() -> None:
    pipeline = FakePipeline()
    with pytest.raises(TypeError):
        await synthesizer(pipeline).synthesize("hello", permit=permit())  # type: ignore[arg-type]
    assert pipeline.sentences == []


@sync
async def test_a_permit_that_ends_in_the_middle_stops_the_stream() -> None:
    pipeline = FakePipeline()
    toggled = Toggled(2)  # the check before the first piece and the one before its first chunk
    with pytest.raises(ProcessorNotPermitted):
        await synthesizer(pipeline).synthesize(verified("One. Two. Three. Four."), permit=toggled)  # type: ignore[arg-type]
    assert toggled.asked >= 3 and pipeline.closed == 1


# --- the audio ------------------------------------------------------------------------------------------------------------------


@sync
async def test_the_text_is_spoken_sentence_by_sentence_in_16khz_pcm_of_whole_10ms_frames() -> None:
    pipeline = FakePipeline(samples_per_sentence=2400)
    chunks = [c async for c in synthesizer(pipeline).stream(verified("One. Two! Three?"), permit=permit())]
    assert pipeline.sentences == [["One.", "Two!", "Three?"]]
    assert all(0 < len(c) <= OUT_CHUNK_BYTES for c in chunks)
    assert all(len(c) % FRAME_BYTES == 0 for c in chunks)  # every chunk is whole 10 ms frames, not only the last
    assert sum(len(c) for c in chunks) // 2 >= 3 * 1600  # 2400 samples at 24 kHz are 1600 at 16 kHz, three times
    assert pipeline.closed == 1


@sync
async def test_synthesize_is_the_stream_joined() -> None:
    s = synthesizer(FakePipeline())
    streamed = b"".join([c async for c in s.stream(verified(), permit=permit())])
    assert await s.synthesize(verified(), permit=permit()) == streamed


@sync
async def test_the_first_chunk_is_made_before_the_last_sentence_is_asked_for() -> None:
    order: list[str] = []

    class Lazy(FakePipeline):
        def segments(self, sentences: Any) -> Any:
            for index, _ in enumerate(sentences):
                order.append(f"made {index}")
                yield [0.1] * 4800

    stream = synthesizer(Lazy()).stream(verified("A. B. C."), permit=permit())
    first = await anext(stream)
    assert first and order == ["made 0"]
    await stream.aclose()


@sync
async def test_an_engine_failure_is_unavailable_and_not_retryable_and_closes_the_generator() -> None:
    pipeline = FakePipeline(fail_at=1)
    with pytest.raises(SpeechUnavailable) as raised:
        await synthesizer(pipeline).synthesize(verified("One. Two."), permit=permit())
    assert raised.value.retryable is False and pipeline.closed == 1


@sync
async def test_a_piece_that_takes_too_long_is_retryable_and_the_generator_is_closed_when_its_thread_returns() -> None:
    release = threading.Event()

    class Stuck(FakePipeline):
        def segments(self, sentences: Any) -> Any:
            try:
                release.wait(5)
                yield [0.1] * 2400
            finally:
                self.closed += 1

    pipeline = Stuck()
    with pytest.raises(SpeechUnavailable) as raised:
        await synthesizer(pipeline, piece_timeout_s=0.05).synthesize(verified("One."), permit=permit())
    assert raised.value.retryable is True and pipeline.closed == 0
    release.set()
    await asyncio.sleep(0.2)
    assert pipeline.closed == 1


@sync
async def test_a_cancelled_stream_closes_the_generator() -> None:
    pipeline = FakePipeline()
    stream = synthesizer(pipeline).stream(verified("One. Two. Three."), permit=permit())
    await anext(stream)
    await stream.aclose()
    await asyncio.sleep(0.05)
    assert pipeline.closed == 1


# --- the resampler -------------------------------------------------------------------------------------------------------------


def sine(hz: float, n: int, rate: int = 24_000, level: float = 0.5) -> list[float]:
    return [level * math.sin(2 * math.pi * hz * i / rate) for i in range(n)]


def pcm_of(data: bytes) -> list[int]:
    out = array("h")
    out.frombytes(data)
    return list(out)


def rms(values: list[int]) -> float:
    return math.sqrt(sum(v * v for v in values) / len(values))


def test_the_resampler_makes_two_samples_for_three_and_keeps_a_tone_in_the_band() -> None:
    r = RationalResampler()
    out = pcm_of(r.push(sine(1000, 24_000)) + r.finish())
    assert len(out) == 16_000
    middle = out[2000:-2000]
    assert rms(middle) == pytest.approx(0.5 * 32767 / math.sqrt(2), rel=0.02)


def test_the_resampler_removes_what_would_fold_back_into_the_band() -> None:
    r = RationalResampler()
    out = pcm_of(r.push(sine(10_000, 24_000)) + r.finish())  # above the 8 kHz Nyquist of the output
    assert rms(out[2000:-2000]) < 0.02 * 0.5 * 32767


@given(st.lists(st.integers(1, 3000), min_size=1, max_size=6), st.integers(1, 7000))
def test_the_output_does_not_depend_on_how_the_input_was_cut_into_pieces(cuts: list[int], extra: int) -> None:
    samples = sine(440, sum(cuts) + extra)
    whole = RationalResampler()
    expected = whole.push(samples) + whole.finish()
    pieces = RationalResampler()
    out, at = b"", 0
    for size in [*cuts, extra]:
        out += pieces.push(samples[at:at + size])
        at += size
    assert out + pieces.finish() == expected
    assert len(expected) // 2 == (len(samples) * 2) // 3


def test_a_loud_input_clips_instead_of_wrapping() -> None:
    r = RationalResampler()
    out = pcm_of(r.push([1.0, -1.0] * 2000) + r.finish())
    assert max(out) <= 32767 and min(out) >= -32768


# --- the sentences --------------------------------------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("text", "expected"),
    [("One. Two!  Three?", ["One.", "Two!", "Three?"]), ("  Hello there  ", ["Hello there"]), ("Line one\nLine two", ["Line one", "Line two"]),
     ("", []), ("   \n ", []), ("It is 3.5 metres.", ["It is 3.5 metres."])],
)
def test_the_text_is_split_into_sentences(text: str, expected: list[str]) -> None:
    assert split_sentences(text) == expected


# --- the engine, from the pinned directory ------------------------------------------------------------------------------------


class FakeKModel:
    built: ClassVar[list[dict[str, Any]]] = []

    def __init__(self, **kwargs: Any) -> None:
        self.kwargs = kwargs
        FakeKModel.built.append(kwargs)

    def to(self, device: str) -> FakeKModel:
        self.device = device
        return self

    def eval(self) -> FakeKModel:
        return self


class FakeKPipeline:
    built: ClassVar[list[dict[str, Any]]] = []

    def __init__(self, **kwargs: Any) -> None:
        FakeKPipeline.built.append(kwargs)

    def __call__(self, sentences: Any, **kwargs: Any) -> Any:
        return iter(())


def test_the_loader_builds_the_engine_from_local_paths_only(tmp_path: Path) -> None:
    FakeKModel.built, FakeKPipeline.built = [], []
    pin = pinned(tmp_path, KOKORO_FILES)
    load_kokoro(pin, KokoroConfig(), model_class=FakeKModel, pipeline_class=FakeKPipeline, spacy_installed=lambda: True)
    root = tmp_path.resolve()
    (model,), (pipeline,) = FakeKModel.built, FakeKPipeline.built
    assert model["config"] == str(root / "config.json") and model["model"] == str(root / "kokoro-v1_0.pth")
    assert pipeline["lang_code"] == "a" and isinstance(pipeline["model"], FakeKModel)  # a model object: the engine fetches no weights


def test_the_loader_refuses_a_directory_that_is_missing_changed_or_without_the_voice(tmp_path: Path) -> None:
    pin = pinned(tmp_path, KOKORO_FILES)
    kw: dict[str, Any] = {"model_class": FakeKModel, "pipeline_class": FakeKPipeline, "spacy_installed": lambda: True}
    with pytest.raises(ModelPinError, match="does not exist"):
        load_kokoro(type(pin)(tmp_path / "none", pin.sha256), **kw)
    with pytest.raises(ModelPinError, match="voices/af_bella.pt"):
        load_kokoro(pin, KokoroConfig(voice="af_bella"), **kw)
    (tmp_path / "kokoro-v1_0.pth").write_bytes(b"swapped")
    with pytest.raises(ModelPinError, match="SHA-256 differs"):
        load_kokoro(pin, KokoroConfig(), **kw)


def test_the_loader_refuses_to_start_when_the_phonemizer_would_download_its_language_model(tmp_path: Path) -> None:
    pin = pinned(tmp_path, KOKORO_FILES)
    with pytest.raises(EngineNotInstalled, match="en_core_web_sm"):
        load_kokoro(pin, KokoroConfig(), model_class=FakeKModel, pipeline_class=FakeKPipeline, spacy_installed=lambda: False)


def test_the_engine_missing_is_a_typed_refusal(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    import sys

    monkeypatch.setitem(sys.modules, "kokoro", None)
    with pytest.raises(EngineNotInstalled, match="voice-speech"):
        load_kokoro(pinned(tmp_path, KOKORO_FILES), KokoroConfig(), spacy_installed=lambda: True)


def test_building_the_synthesizer_opens_no_network_connection(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    def refuse(*args: object, **kwargs: object) -> None:
        raise AssertionError("a speech adapter opened a network connection")

    monkeypatch.setattr(socket, "socket", refuse)
    monkeypatch.setattr(socket, "getaddrinfo", refuse)
    pin = pinned(tmp_path, KOKORO_FILES)
    built = kokoro_synthesizer(
        pin, pipeline_factory=lambda p, c: load_kokoro(p, c, model_class=FakeKModel, pipeline_class=FakeKPipeline, spacy_installed=lambda: True)
    )
    assert isinstance(built, KokoroSynthesizer)


def test_the_default_spacy_probe_does_not_import_or_download_anything() -> None:
    assert isinstance(tts.spacy_model_installed(), bool)


@pytest.mark.parametrize("bad", [{"voice": "../x"}, {"voice": ""}, {"speed": 0.1}, {"speed": 3}, {"piece_timeout_s": 0}, {"piece_timeout_s": float("inf")}])
def test_a_config_out_of_range_is_refused(bad: dict[str, Any]) -> None:
    with pytest.raises(ValueError):
        KokoroConfig(**bad)


@given(st.lists(st.integers(1, 5000), min_size=1, max_size=5))
def test_whatever_the_size_of_the_pieces_every_chunk_is_whole_frames_and_nothing_is_lost(sizes: list[int]) -> None:
    class Sized(FakePipeline):
        def segments(self, sentences: Any) -> Any:
            for size in sizes:
                yield [0.1] * size

    text = " ".join(f"Sentence {i}." for i in range(len(sizes)))
    chunks = asyncio.run(_collect(synthesizer(Sized()), verified(text)))
    total = sum(len(c) for c in chunks)
    assert all(0 < len(c) <= OUT_CHUNK_BYTES and len(c) % FRAME_BYTES == 0 for c in chunks)
    spoken = (sum(sizes) * 2) // 3 * 2  # bytes of 16 kHz audio the pieces make
    assert spoken <= total < spoken + FRAME_BYTES


async def _collect(s: KokoroSynthesizer, speech: VerifiedSpeech) -> list[bytes]:
    return [c async for c in s.stream(speech, permit=permit())]
