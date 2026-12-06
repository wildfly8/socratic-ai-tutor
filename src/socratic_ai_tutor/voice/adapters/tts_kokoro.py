"""English synthesis with Kokoro-82M, streaming (006-voice VOX-D26, FR-VOX-3 of the tutor's voice, FR-VOX-8, T033, T111).

The anti-corruption layer behind the `Synthesizer` port. What it keeps, and where it is tested (`tests/unit/voice/test_tts_kokoro.py`,
`tests/contract/voice/test_synthesizer.py`, with a fake pipeline: no model is loaded and nothing is downloaded):

- **Verified speech only (TUT-P1).** `stream` takes a `VerifiedSpeech` and nothing else; the port's other adapters refuse the same.
- **A permit for each call, and for every chunk (VOX-D20).** The permit is asked, for the purpose `lesson` and through a
  `ProcessorGuard` built for one registry entry, before the text reaches the pipeline, and again before each piece of audio is given on:
  a gate token that has ended (the transaction was released, `max_hold_s` passed) permits nothing, and the stream stops with
  `ProcessorNotPermitted`.
- **Self-hosted, pinned, never downloaded.** The model weights, their configuration and the one voice that is used are files of a
  `ModelPin` (`config.json`, `kokoro-v1_0.pth`, `voices/<voice>.pt`), verified at startup. The pipeline is built with the local paths,
  so the engine's hub downloads (`hf_hub_download`) are never reached; its English grapheme-to-phoneme step downloads a spaCy model when
  one is not installed (`spacy.cli.download`), which is a run-time download too, so `load_kokoro` refuses to start unless
  `en_core_web_sm` is installed already.
- **Streaming.** The text is cut into sentences and the engine, a blocking generator, is advanced one piece at a time in a worker
  thread: the first audio is the first sentence's, not the whole utterance's (FR-VOX-8: first audio within 200 ms of a speak message, to
  be measured, T113), and a stream that is cancelled (a barge-in) stops at the next piece. The engine speaks at 24 kHz; the port carries
  16 kHz mono PCM16 (the protocol of voice-protocol.md), so each piece goes through `RationalResampler`, a continuous 3:2 polyphase
  filter across pieces, and is given on in chunks of at most `OUT_CHUNK_BYTES` (100 ms), each a whole number of 10 ms frames (what
  does not fill a frame waits for the next piece); the stream ends padded with silence to a whole frame.

Kokoro's phonemizer fallback, `espeak-ng`, is GPL-3.0 (and the Python package that drives it, `phonemizer-fork`, GPL-3.0 or later): the
owner's licence decision is pending (docs/voice-stack-decision.md, VOX-D26); the packages are in the optional group `voice-speech` only.
"""

from __future__ import annotations

import asyncio
import importlib.util
import math
import re
import sys
from array import array
from collections.abc import AsyncIterator, Callable, Iterator, Sequence
from dataclasses import dataclass
from typing import Any, Protocol

from socratic_ai_tutor.family.contracts import ProcessorEntry, ProcessorGuard, ProcessorPermit

from ..application.ports import SpeechUnavailable
from ..domain.audio import SAMPLE_RATE
from ..domain.speech import VerifiedSpeech
from .model_pin import EngineNotInstalled, ModelPin, VerifiedPin
from .speech_processors import IN_PROCESS, KOKORO_ENTRY, SELF_HOSTED_REGION, authorize, guard_for

ENGINE_RATE = 24_000  # Kokoro's output rate
OUT_CHUNK_BYTES = SAMPLE_RATE * 2 // 10  # 100 ms of 16 kHz PCM16
FRAME_BYTES = SAMPLE_RATE * 2 // 100  # 10 ms
MODEL_FILES = ("config.json", "kokoro-v1_0.pth")
SPACY_MODEL = "en_core_web_sm"
_VOICE = re.compile(r"[a-z]{2}_[a-z0-9]+")
_SENTENCES = re.compile(r"(?<=[.!?…])\s+|\n+")
_DONE = object()


class SpeechPipeline(Protocol):
    """The engine as the adapter uses it: pieces of speech (24 kHz mono floats in [-1, 1]), a generator over a list of sentences."""

    def segments(self, sentences: Sequence[str]) -> Iterator[Sequence[float]]: ...


class _KModel(Protocol):
    def to(self, device: str) -> _KModel: ...
    def eval(self) -> _KModel: ...


@dataclass(frozen=True)
class KokoroConfig:
    voice: str = "af_heart"  # the tutor's voice (VOX-Q3 is the owner's); the pin names `voices/<voice>.pt`
    speed: float = 1.0
    device: str = "cpu"
    lang_code: str = "a"  # American English
    repo_id: str = "hexgrad/Kokoro-82M"  # a label: nothing is fetched from it
    piece_timeout_s: float = 20.0

    def __post_init__(self) -> None:
        if not _VOICE.fullmatch(self.voice):
            raise ValueError("a voice is a name such as af_heart")
        if not (0.5 <= self.speed <= 2.0):
            raise ValueError("the speed is between 0.5 and 2.0")
        if not (self.piece_timeout_s > 0 and math.isfinite(self.piece_timeout_s)):
            raise ValueError("the timeout is a positive number of seconds")

    @property
    def voice_file(self) -> str:
        return f"voices/{self.voice}.pt"


# --- the engine, from the pinned directory ------------------------------------------------------------------------------------


class _KokoroPipeline:
    """`kokoro.KPipeline` as a `SpeechPipeline`: the one place that touches the engine's tensors."""

    def __init__(self, pipeline: Callable[..., Iterator[Any]], voice_path: str, speed: float) -> None:
        self._pipeline, self._voice_path, self._speed = pipeline, voice_path, speed

    def segments(self, sentences: Sequence[str]) -> Iterator[Sequence[float]]:
        for result in self._pipeline(list(sentences), voice=self._voice_path, speed=self._speed, split_pattern=None):
            audio = result.audio
            if audio is not None:
                yield audio.detach().cpu().flatten().tolist()


def spacy_model_installed() -> bool:
    return importlib.util.find_spec(SPACY_MODEL) is not None


def load_kokoro(
    pin: ModelPin,
    config: KokoroConfig = KokoroConfig(),
    *,
    model_class: Callable[..., _KModel] | None = None,
    pipeline_class: Callable[..., Callable[..., Iterator[Any]]] | None = None,
    spacy_installed: Callable[[], bool] = spacy_model_installed,
) -> SpeechPipeline:
    """The engine's pipeline from the pinned directory: verified first, built from local paths only, never a download."""
    verified = pin.verify()
    verified.require(*MODEL_FILES, config.voice_file)
    if not spacy_installed():
        raise EngineNotInstalled(
            f"the spaCy model {SPACY_MODEL} is not installed, and the engine's phonemizer would download it: "
            "install the pinned wheel first"
        )
    if model_class is None or pipeline_class is None:
        try:
            from kokoro import KModel, KPipeline
        except ImportError as missing:
            raise EngineNotInstalled("kokoro is not installed (the optional group voice-speech)") from missing
        model_class = model_class or KModel
        pipeline_class = pipeline_class or KPipeline
    return _build(verified, config, model_class, pipeline_class)


def _build(
    verified: VerifiedPin,
    config: KokoroConfig,
    model_class: Callable[..., _KModel],
    pipeline_class: Callable[..., Callable[..., Iterator[Any]]],
) -> SpeechPipeline:
    model = model_class(
        repo_id=config.repo_id, config=str(verified.path("config.json")), model=str(verified.path("kokoro-v1_0.pth"))
    ).to(config.device).eval()
    pipeline = pipeline_class(lang_code=config.lang_code, repo_id=config.repo_id, model=model, device=config.device)
    return _KokoroPipeline(pipeline, str(verified.path(config.voice_file)), config.speed)


# --- 24 kHz to 16 kHz -------------------------------------------------------------------------------------------------------------


def _bessel_i0(x: float) -> float:
    total = term = 1.0
    k = 1
    while term > 1e-12 * total:
        term *= (x / (2 * k)) ** 2
        total += term
        k += 1
    return total


class RationalResampler:
    """A streaming 3:2 down-sampler (24 kHz to 16 kHz) with a Kaiser-windowed sinc low-pass, continuous across the pieces pushed.

    Output sample `n` lies at input time `1.5 n`, so there are two phases (a whole input sample and a half one) and a kernel of `2 *
    half_width` taps for each, normalised to unit gain at DC. The cutoff, 6.75 kHz of the output's 8 kHz Nyquist, with the Kaiser
    window's 2.5 kHz transition for 48 taps, keeps what folds back below 8 kHz at about -80 dB. Pure Python (`math.sumprod`): no numpy
    needed for the arithmetic."""

    def __init__(self, *, half_width: int = 24, cutoff_hz: float = 6750.0, beta: float = 8.0) -> None:
        self._h = half_width
        norm = _bessel_i0(beta)
        fc = cutoff_hz / ENGINE_RATE
        self._kernels: list[list[float]] = []
        for frac in (0.0, 0.5):
            taps = []
            for k in range(-half_width + 1, half_width + 1):
                d = k - frac
                x = 2 * fc * d
                sinc = 1.0 if x == 0 else math.sin(math.pi * x) / (math.pi * x)
                ratio = d / half_width
                window = _bessel_i0(beta * math.sqrt(max(0.0, 1 - ratio * ratio))) / norm
                taps.append(2 * fc * sinc * window)
            gain = sum(taps)
            self._kernels.append([t / gain for t in taps])
        self._buffer: list[float] = [0.0] * half_width  # the silence before the first sample, at absolute positions -h .. -1
        self._start = -half_width  # the absolute position of `_buffer[0]`
        self._received = 0  # input samples pushed
        self._emitted = 0  # output samples made

    def push(self, samples: Sequence[float]) -> bytes:
        self._buffer.extend(samples)
        self._received += len(samples)
        return self._drain(limit=None)

    def finish(self) -> bytes:
        """The last outputs of what was pushed (the filter's tail), and the resampler is spent."""
        self._buffer.extend([0.0] * self._h)
        return self._drain(limit=(self._received * 2) // 3)

    def _drain(self, *, limit: int | None) -> bytes:
        h = self._h
        out = array("h")
        end = self._start + len(self._buffer)
        while limit is None or self._emitted < limit:
            n = self._emitted
            i, phase = divmod(3 * n, 2)
            if i + h >= end:
                break
            lo = i - h + 1 - self._start
            window = self._buffer[lo:lo + 2 * h]
            value = math.sumprod(self._kernels[phase], window)
            out.append(max(-32768, min(32767, round(value * 32767))))
            self._emitted += 1
        keep_from = (3 * self._emitted) // 2 - h + 1  # the earliest sample the next output needs
        drop = keep_from - self._start
        if drop > 0:
            del self._buffer[:drop]
            self._start = keep_from
        if sys.byteorder == "big":
            out.byteswap()
        return out.tobytes()


def split_sentences(text: str) -> list[str]:
    """The text in the pieces that are spoken one after the other: a sentence is the unit of the first audio."""
    return [piece.strip() for piece in _SENTENCES.split(text.strip()) if piece.strip()]


def _frames(pcm: bytes) -> bytes:
    """Padded with silence to a whole number of 10 ms frames."""
    return pcm + b"\x00" * (-len(pcm) % FRAME_BYTES)


# --- the synthesizer --------------------------------------------------------------------------------------------------------------


class KokoroSynthesizer:
    """`Synthesizer` over one `SpeechPipeline`, for one registry entry."""

    def __init__(self, pipeline: SpeechPipeline, *, guard: ProcessorGuard, config: KokoroConfig = KokoroConfig()) -> None:
        self._pipeline, self._guard, self._config = pipeline, guard, config
        self.entry = guard.entry

    async def stream(self, speech: VerifiedSpeech, *, permit: ProcessorPermit) -> AsyncIterator[bytes]:
        if not isinstance(speech, VerifiedSpeech):
            raise TypeError("the synthesizer accepts only VerifiedSpeech")
        authorize(self._guard, permit)  # before the text reaches the engine
        pieces = self._pipeline.segments(split_sentences(speech.text))
        resampler = RationalResampler()
        running: asyncio.Future[Any] | None = None
        carry = b""
        try:
            while True:
                running = asyncio.ensure_future(asyncio.to_thread(next, pieces, _DONE))
                try:
                    piece = await asyncio.wait_for(asyncio.shield(running), self._config.piece_timeout_s)
                except TimeoutError:
                    raise SpeechUnavailable("synthesis took too long", retryable=True) from None
                except Exception as failure:
                    raise SpeechUnavailable("the synthesis engine failed", retryable=False) from failure
                running = None
                if piece is _DONE:
                    break
                authorize(self._guard, permit)  # a token that has ended permits nothing: the stream stops here
                carry += resampler.push(piece)
                whole = len(carry) - len(carry) % FRAME_BYTES  # only whole 10 ms frames leave; the rest waits for the next piece
                for at in range(0, whole, OUT_CHUNK_BYTES):
                    yield carry[at:min(at + OUT_CHUNK_BYTES, whole)]
                carry = carry[whole:]
            tail = _frames(carry + resampler.finish())  # the last frame is padded with silence
            for at in range(0, len(tail), OUT_CHUNK_BYTES):
                authorize(self._guard, permit)
                yield tail[at:at + OUT_CHUNK_BYTES]
        finally:
            _close_when_idle(pieces, running)

    async def synthesize(self, speech: VerifiedSpeech, *, permit: ProcessorPermit) -> bytes:
        return b"".join([chunk async for chunk in self.stream(speech, permit=permit)])


def _close_when_idle(pieces: Iterator[Sequence[float]], running: asyncio.Future[Any] | None) -> None:
    """Close the engine's generator. A cancelled stream may leave its worker thread inside `next`, and a generator that is running cannot
    be closed: it is closed when that thread has come back."""
    close = getattr(pieces, "close", None)
    if close is None:
        return
    if running is None or running.done():
        close()
        return

    def closer(job: asyncio.Future[Any]) -> None:
        if not job.cancelled():
            job.exception()  # read, so that a failure nobody waits for is not reported as never retrieved
        close()

    running.add_done_callback(closer)


def kokoro_synthesizer(
    pin: ModelPin,
    *,
    config: KokoroConfig = KokoroConfig(),
    entry: ProcessorEntry = KOKORO_ENTRY,
    endpoints: Sequence[str] = (IN_PROCESS,),
    region: str = SELF_HOSTED_REGION,
    pipeline_factory: Callable[[ModelPin, KokoroConfig], SpeechPipeline] = load_kokoro,
) -> KokoroSynthesizer:
    """The synthesizer for one registry entry. It refuses to be built (`EndpointMismatch`) when the endpoints or the region it is
    configured with are not all the entry's (FAM-P2 S5), and (`ModelPinError`) when the pinned model is not on the disk as pinned."""
    guard = guard_for(entry, endpoints=endpoints, region=region)
    return KokoroSynthesizer(pipeline_factory(pin, config), guard=guard, config=config)
