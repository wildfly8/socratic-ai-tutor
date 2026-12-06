"""English recognition with faster-whisper (CTranslate2), on each endpointed utterance (006-voice VOX-D26, FR-VOX-3, FR-VOX-8, T036, T111).

The anti-corruption layer behind the `Recognizer` port. What it keeps, and where it is tested
(`tests/unit/voice/test_asr_faster_whisper.py`, `tests/contract/voice/test_recognizer.py`, with a fake model: no model is loaded and
nothing is downloaded):

- **Self-hosted, pinned, never downloaded.** The model is read from a local directory named by a `ModelPin` (its path and the SHA-256 of
  every file, from configuration). `load_faster_whisper` verifies the pin first and asks the engine for that directory with
  `local_files_only=True`; the pin must name `tokenizer.json` too, because the engine fetches a tokenizer from a hub when the directory
  has none. A missing directory, a missing or changed file, or a package that is not installed stops the process at startup
  (`ModelPinError`).
- **A permit for each call (VOX-D20).** `recognize` asks its permit, for the purpose `lesson`, through a `ProcessorGuard` built for one
  registry entry, before it reads the audio or touches the model; a permit that says no, or is not given, is `ProcessorNotPermitted`.
- **Keyterms (VOX-D4, T036).** The open question's terms go to the engine as `hotwords`, which it adds to the decoder's prompt; the
  `Recognition` says `biased` when terms were given. Whisper has no phrase list with weights, so the bias is a hint, and the bake-off
  (T113) measures it.
- **Confidence.** Whisper reports, for each segment, the mean log-probability of its tokens. The utterance's confidence is the
  exponential of the token-weighted mean of those, the geometric mean of the tokens' probabilities, in [0, 1]. It is the vendor's own
  number and not calibrated (VOX-D10); there is one hypothesis (no n-best: the decoder returns its best), so a calibration step has one
  point per utterance.
- **Silence is not sent to the model.** Whisper invents words for digital silence, so audio whose peak is below `SILENCE_PEAK` is
  `SILENCE` with no call; segments the engine itself marks as no-speech (`NO_SPEECH_CUTOFF`, `LOGPROB_FLOOR`) are dropped and counted.
- **Off the event loop, bounded.** The engine's call runs in a worker thread (it releases the interpreter lock), at most
  `max_concurrent` at a time, under `timeout_s`; a call that outlives its timeout is `SpeechUnavailable` (retryable) and the thread
  finishes by itself, holding its slot until it has.

Latency is not claimed: FR-VOX-8 asks for a final transcript within 250 ms of the end of speech and Whisper on a CPU may not meet it for
a long utterance. `Recognition` carries no timing; T113 measures it and records the remedy.
"""

from __future__ import annotations

import asyncio
import math
import re
import sys
from array import array
from collections.abc import Callable, Iterable, Sequence
from dataclasses import dataclass
from typing import Any, Protocol

from socratic_ai_tutor.family.contracts import ProcessorEntry, ProcessorGuard, ProcessorPermit

from ..application.ports import SpeechError, SpeechRequestRejected, SpeechUnavailable
from ..domain.audio import MAX_UTTERANCE_SECONDS, SAMPLE_RATE
from ..domain.recognition import Hypothesis, Recognition, RecognitionStatus, keyterms_of
from .model_pin import EngineNotInstalled, ModelPin, ModelPinError, VerifiedPin
from .speech_processors import FASTER_WHISPER_ENTRY, IN_PROCESS, SELF_HOSTED_REGION, authorize, guard_for

REQUIRED_FILES = ("model.bin", "config.json", "tokenizer.json", "preprocessor_config.json")
VOCABULARY_FILES = ("vocabulary.json", "vocabulary.txt")  # the engine reads one of them
SILENCE_PEAK = 16  # a 16-bit sample this loud or less is digital silence: no call
NO_SPEECH_CUTOFF = 0.6  # the engine's own default: a segment above it with a low log-probability is no speech
LOGPROB_FLOOR = -1.0  # the engine's own default
MAX_HOTWORDS_CHARS = 1000  # the decoder keeps at most half its context for them (224 tokens); the open question's terms come first
_WORDS = re.compile(r"[^\w\s'-]+")


class WhisperSegment(Protocol):
    """The fields of the engine's segment that are read (`faster_whisper.transcribe.Segment`)."""

    @property
    def text(self) -> str: ...
    @property
    def start(self) -> float: ...
    @property
    def end(self) -> float: ...
    @property
    def avg_logprob(self) -> float: ...
    @property
    def no_speech_prob(self) -> float: ...
    @property
    def tokens(self) -> Sequence[int]: ...


class WhisperModelLike(Protocol):
    """`faster_whisper.WhisperModel` as the adapter uses it: `transcribe` returns a lazy iterable of segments and the transcription info."""

    def transcribe(self, audio: Any, **options: Any) -> tuple[Iterable[WhisperSegment], Any]: ...


@dataclass(frozen=True)
class WhisperConfig:
    """How the engine runs. The model (`small.en` or `distil-small.en`, VOX-D26) is the pin's; these are the host's."""

    device: str = "cpu"
    compute_type: str = "int8"  # 8-bit weights on a CPU: smallest and fastest, with Whisper's accuracy kept (to be measured, T113)
    cpu_threads: int = 0  # 0: the engine's default
    num_workers: int = 1
    beam_size: int = 5  # the engine's default, the first thing the bake-off measures against latency
    timeout_s: float = 10.0
    max_concurrent: int = 1

    def __post_init__(self) -> None:
        if self.beam_size < 1 or self.cpu_threads < 0 or self.num_workers < 1 or self.max_concurrent < 1:
            raise ValueError("beam_size, num_workers and max_concurrent are positive and cpu_threads is not negative")
        if not (self.timeout_s > 0 and math.isfinite(self.timeout_s)):
            raise ValueError("the timeout is a positive number of seconds")


def pcm16_to_float32(pcm16: bytes) -> object:
    """The engine's input: 16 kHz mono float32 in [-1, 1) (numpy comes with the `voice-speech` group)."""
    import numpy

    return numpy.frombuffer(pcm16, dtype="<i2").astype(numpy.float32) / 32768.0


def load_faster_whisper(
    pin: ModelPin, config: WhisperConfig, *, model_class: Callable[..., WhisperModelLike] | None = None
) -> WhisperModelLike:
    """The engine's model from the pinned directory: verified first, then loaded with `local_files_only=True`. Never a download."""
    verified = pin.verify()
    _require_whisper_files(verified)
    if model_class is None:
        try:
            from faster_whisper import WhisperModel
        except ImportError as missing:
            raise EngineNotInstalled("faster-whisper is not installed (the optional group voice-speech)") from missing
        model_class = WhisperModel
    return model_class(
        str(verified.directory),
        device=config.device,
        compute_type=config.compute_type,
        cpu_threads=config.cpu_threads,
        num_workers=config.num_workers,
        local_files_only=True,
    )


def _require_whisper_files(verified: VerifiedPin) -> None:
    verified.require(*REQUIRED_FILES)
    if not any(name in verified.paths for name in VOCABULARY_FILES):
        raise ModelPinError("the pin does not name the vocabulary file that the engine reads (vocabulary.json or vocabulary.txt)")


class FasterWhisperRecognizer:
    """`Recognizer` over one `WhisperModelLike`, for one registry entry."""

    def __init__(
        self,
        model: WhisperModelLike,
        *,
        guard: ProcessorGuard,
        config: WhisperConfig = WhisperConfig(),
        to_audio: Callable[[bytes], object] = pcm16_to_float32,
    ) -> None:
        self._model, self._guard, self._config, self._to_audio = model, guard, config, to_audio
        self._slots = asyncio.Semaphore(config.max_concurrent)
        self.entry = guard.entry

    async def recognize(
        self, pcm16: bytes, *, sample_rate: int, permit: ProcessorPermit, keyterms: Sequence[str] = ()
    ) -> Recognition:
        authorize(self._guard, permit)  # first: no audio is read and no model is touched without it (VOX-D20)
        if sample_rate != SAMPLE_RATE:
            raise SpeechRequestRejected("the recognizer takes 16 kHz audio")
        if not isinstance(pcm16, (bytes, bytearray)) or not pcm16 or len(pcm16) % 2:
            raise SpeechRequestRejected("16-bit PCM has a positive, even number of bytes")
        if len(pcm16) > MAX_UTTERANCE_SECONDS * SAMPLE_RATE * 2:
            raise SpeechRequestRejected("an utterance is cut at the cap of the endpointer, so this one is too long")
        try:
            terms = keyterms_of(keyterms)
        except ValueError as problem:
            raise SpeechRequestRejected("the keyterms are not valid") from problem
        audio = bytes(pcm16)
        if _peak(audio) <= SILENCE_PEAK:
            return Recognition(RecognitionStatus.SILENCE, (), biased=bool(terms))
        return await self._run(audio, terms)

    async def _run(self, pcm16: bytes, terms: tuple[str, ...]) -> Recognition:
        timeout = self._config.timeout_s
        try:
            await asyncio.wait_for(self._slots.acquire(), timeout)
        except TimeoutError:
            raise SpeechUnavailable("recognition is busy", retryable=True) from None
        job = asyncio.ensure_future(asyncio.to_thread(self._transcribe, pcm16, terms))
        job.add_done_callback(self._finished)  # the slot is the thread's, whatever happened to the caller
        try:
            return await asyncio.wait_for(asyncio.shield(job), timeout)
        except TimeoutError:
            raise SpeechUnavailable("recognition took too long", retryable=True) from None
        except SpeechError:
            raise
        except Exception as failure:
            raise SpeechUnavailable("the recognition engine failed", retryable=False) from failure

    def _finished(self, job: asyncio.Future[Recognition]) -> None:
        self._slots.release()
        if not job.cancelled():
            job.exception()  # read, so that a failure nobody is waiting for is not reported as never retrieved

    def _transcribe(self, pcm16: bytes, terms: tuple[str, ...]) -> Recognition:
        segments, _info = self._model.transcribe(self._to_audio(pcm16), **self._options(terms))
        return interpret(list(segments), biased=bool(terms))  # the engine's generator is consumed here, in the worker thread

    def _options(self, terms: tuple[str, ...]) -> dict[str, Any]:
        return {
            "language": "en",
            "task": "transcribe",
            "beam_size": self._config.beam_size,
            "temperature": 0.0,  # no fallback loop of retries at higher temperatures: the latency of a call is bounded
            "condition_on_previous_text": False,
            "vad_filter": False,  # the endpointer (VOX-D23) decided that this is an utterance
            "word_timestamps": False,
            "multilingual": False,
            "hotwords": ", ".join(terms)[:MAX_HOTWORDS_CHARS] if terms else None,
            "initial_prompt": None,
        }


def _peak(pcm16: bytes) -> int:
    samples = array("h")
    samples.frombytes(pcm16)
    if sys.byteorder == "big":
        samples.byteswap()
    return max(max(samples), -min(samples)) if samples else 0


def _lexical(text: str) -> str:
    return " ".join(_WORDS.sub(" ", text).lower().split())


def _finite(*values: float) -> bool:
    return all(isinstance(v, (int, float)) and math.isfinite(v) for v in values)


def interpret(segments: Sequence[WhisperSegment], *, biased: bool) -> Recognition:
    """The engine's segments as one `Recognition` (see the module's note on confidence): one hypothesis, or none."""
    kept: list[WhisperSegment] = []
    dropped = 0
    noise = 0
    for segment in segments:
        text = segment.text if isinstance(segment.text, str) else ""
        if not _lexical(text) or not _finite(segment.avg_logprob, segment.no_speech_prob, segment.start, segment.end):
            dropped += 1
        elif segment.no_speech_prob >= NO_SPEECH_CUTOFF and segment.avg_logprob < LOGPROB_FLOOR:
            dropped += 1
            noise += 1
        else:
            kept.append(segment)
    if not kept:
        status = RecognitionStatus.NOISE if noise and noise == len(segments) else RecognitionStatus.NO_MATCH
        return Recognition(status, (), dropped=dropped, biased=biased)
    display = " ".join(s.text.strip() for s in kept)
    weights = [float(len(s.tokens)) if s.tokens else max(s.end - s.start, 1e-3) for s in kept]
    mean = sum(w * s.avg_logprob for w, s in zip(weights, kept, strict=True)) / sum(weights)
    confidence = min(1.0, max(0.0, math.exp(mean)))
    first, last = kept[0], kept[-1]
    offset_ms = max(0, round(first.start * 1000))
    duration_ms = max(0, round((last.end - first.start) * 1000))
    return Recognition(
        RecognitionStatus.RECOGNIZED,
        (Hypothesis(_lexical(display), display, confidence),),
        offset_ms=offset_ms,
        duration_ms=duration_ms,
        dropped=dropped,
        biased=biased,
    )


def faster_whisper_recognizer(
    pin: ModelPin,
    *,
    config: WhisperConfig = WhisperConfig(),
    entry: ProcessorEntry = FASTER_WHISPER_ENTRY,
    endpoints: Sequence[str] = (IN_PROCESS,),
    region: str = SELF_HOSTED_REGION,
    model_factory: Callable[[ModelPin, WhisperConfig], WhisperModelLike] = load_faster_whisper,
    to_audio: Callable[[bytes], object] = pcm16_to_float32,
) -> FasterWhisperRecognizer:
    """The recognizer for one registry entry. It refuses to be built (`EndpointMismatch`) when the endpoints or the region it is configured
    with are not all the entry's (FAM-P2 S5), and (`ModelPinError`) when the pinned model is not on the disk as pinned."""
    guard = guard_for(entry, endpoints=endpoints, region=region)
    return FasterWhisperRecognizer(model_factory(pin, config), guard=guard, config=config, to_audio=to_audio)
