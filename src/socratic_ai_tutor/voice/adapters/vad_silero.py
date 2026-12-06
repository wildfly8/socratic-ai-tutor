"""Silero voice activity detection behind the `Vad` port (006-voice VOX-D26, VOX-D2, FR-VOX-2, T031, T111).

Silero VAD (MIT) is a small neural detector that is given 32 ms windows (512 samples at 16 kHz) and answers with the probability that
the window holds speech. The model is the project's own ONNX file, read from a pinned local path (`ModelPin`: never downloaded) and run
with `onnxruntime`; there is no PyTorch in this path. One `SileroVadFactory` holds the loaded session and makes a detector for each
connection (the model is recurrent: a connection's detector keeps its own state and its own 64 samples of context, so two learners'
audio never meet).

What `is_speech` answers. The `Vad` port is called with chunks of whole 10 ms frames, and a window is 32 ms, so the detector buffers
samples and runs the model on each window that is complete. Its answer is the state after the windows that this chunk completed, with
the two thresholds of the model's own reference code: speech starts when a window's probability reaches `threshold` and ends when it
falls below `neg_threshold` (`threshold - 0.15`), which keeps a word's quiet middle from flickering. The answer therefore lags the audio
by at most one window (32 ms), and a chunk that completes no window repeats the last answer. The endpointer decides the end of an
utterance on its own silence window (VOX-D23); the detector only says speech or not.

The model's file is the one of the `silero-vad` package (`silero_vad/data/silero_vad.onnx`, inputs `input`, `state` and `sr`); the file
that `faster-whisper` bundles is another export (inputs `h` and `c`) and is not read here.
"""

from __future__ import annotations

import sys
from array import array
from collections.abc import Callable, Sequence
from typing import Any, Protocol

from .model_pin import EngineNotInstalled, ModelPin, VerifiedPin

WINDOW_SAMPLES = 512  # 32 ms at 16 kHz: the only window the model takes at this rate
CONTEXT_SAMPLES = 64  # the model's input is the previous window's last 64 samples followed by the window
MODEL_FILE = "silero_vad.onnx"
DEFAULT_THRESHOLD = 0.5
HYSTERESIS = 0.15


class SileroStream(Protocol):
    """One connection's recurrent model: it keeps its own state between windows."""

    def probability(self, window: Sequence[float]) -> float:
        """The probability, in [0, 1], that this window of `WINDOW_SAMPLES` samples (floats in [-1, 1)) holds speech."""


class SileroSession(Protocol):
    def new_stream(self) -> SileroStream: ...


def _thresholds(threshold: float) -> tuple[float, float]:
    if not (isinstance(threshold, (int, float)) and not isinstance(threshold, bool) and 0.0 < threshold < 1.0):
        raise ValueError("threshold is a probability between 0 and 1, exclusive")
    return float(threshold), max(0.01, float(threshold) - HYSTERESIS)


class SileroVad:
    """The `Vad` of one connection."""

    def __init__(self, stream: SileroStream, *, threshold: float = DEFAULT_THRESHOLD) -> None:
        self._stream = stream
        self._start, self._end = _thresholds(threshold)
        self._pending: list[float] = []
        self._speaking = False

    def is_speech(self, pcm16: bytes) -> bool:
        if not pcm16 or len(pcm16) % 2:
            raise ValueError("16-bit PCM has a positive, even number of bytes")
        samples = array("h")
        samples.frombytes(pcm16)
        if sys.byteorder == "big":
            samples.byteswap()
        self._pending.extend(sample / 32768.0 for sample in samples)
        while len(self._pending) >= WINDOW_SAMPLES:
            window = self._pending[:WINDOW_SAMPLES]
            del self._pending[:WINDOW_SAMPLES]
            probability = self._stream.probability(window)
            if self._speaking:
                self._speaking = probability >= self._end
            else:
                self._speaking = probability >= self._start
        return self._speaking


class SileroVadFactory:
    """The loaded model, and a detector for each connection (`GatewayHub`'s `new_vad`)."""

    def __init__(self, session: SileroSession, *, threshold: float = DEFAULT_THRESHOLD) -> None:
        _thresholds(threshold)  # checked now, at startup, and not at the first connection
        self._session, self._threshold = session, threshold

    def new_vad(self) -> SileroVad:
        return SileroVad(self._session.new_stream(), threshold=self._threshold)


# --- the model, from the pinned file -------------------------------------------------------------------------------------------------


class OnnxSileroStream:
    """One connection's state over a shared `onnxruntime` session. The arrays are numpy's (the group `voice-speech`)."""

    def __init__(self, session: Any) -> None:
        import numpy

        self._numpy = numpy
        self._session = session
        self._state = numpy.zeros((2, 1, 128), dtype=numpy.float32)
        self._context = numpy.zeros((1, CONTEXT_SAMPLES), dtype=numpy.float32)
        self._rate = numpy.array(16_000, dtype=numpy.int64)

    def probability(self, window: Sequence[float]) -> float:
        numpy = self._numpy
        if len(window) != WINDOW_SAMPLES:
            raise ValueError("the model takes windows of 512 samples")
        frame = numpy.concatenate([self._context, numpy.asarray(window, dtype=numpy.float32).reshape(1, -1)], axis=1)
        output, self._state = self._session.run(None, {"input": frame, "state": self._state, "sr": self._rate})
        self._context = frame[:, -CONTEXT_SAMPLES:]
        return float(min(1.0, max(0.0, float(output[0][0]))))


class OnnxSileroSession:
    def __init__(self, session: Any) -> None:
        self._session = session

    def new_stream(self) -> OnnxSileroStream:
        return OnnxSileroStream(self._session)


def load_onnx_session(verified: VerifiedPin, *, runtime: Any = None) -> OnnxSileroSession:
    """The model file's session, single-threaded on the CPU. `runtime` is `onnxruntime`, injected by a test."""
    verified.require(MODEL_FILE)
    if runtime is None:
        try:
            import onnxruntime
        except ImportError as missing:
            raise EngineNotInstalled("onnxruntime is not installed (the optional group voice-speech)") from missing
        runtime = onnxruntime
    options = runtime.SessionOptions()
    options.inter_op_num_threads = 1
    options.intra_op_num_threads = 1
    options.enable_cpu_mem_arena = False
    options.log_severity_level = 4
    path = str(verified.path(MODEL_FILE))
    return OnnxSileroSession(runtime.InferenceSession(path, sess_options=options, providers=["CPUExecutionProvider"]))


def silero_vad(
    pin: ModelPin,
    *,
    threshold: float = DEFAULT_THRESHOLD,
    session_loader: Callable[[VerifiedPin], SileroSession] = load_onnx_session,
) -> SileroVadFactory:
    """The detectors of a deployment, from the pinned model file (`ModelPinError` when it is not on the disk as pinned)."""
    return SileroVadFactory(session_loader(pin.verify()), threshold=threshold)
