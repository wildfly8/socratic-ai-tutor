"""A voice activity detector by loudness, for development and tests (006-voice VOX-D15).

It is not a production detector: a noisy home defeats it. Silero (through Pipecat or its own package) takes its place
behind the same `Vad` port; this one keeps the gateway runnable, and testable with synthetic audio, without a model.
"""

from __future__ import annotations

import math
import sys
from array import array


class EnergyVad:
    def __init__(self, threshold: float = 500.0) -> None:
        if not (isinstance(threshold, (int, float)) and not isinstance(threshold, bool) and 0 < threshold <= 32767):
            raise ValueError("threshold is a root-mean-square level between 0 and 32767")
        self._threshold = float(threshold)

    def is_speech(self, pcm16: bytes) -> bool:
        if not pcm16 or len(pcm16) % 2:
            raise ValueError("16-bit PCM has a positive, even number of bytes")
        samples = array("h")
        samples.frombytes(pcm16)
        if sys.byteorder == "big":
            samples.byteswap()
        level = math.sqrt(sum(sample * sample for sample in samples) / len(samples))
        return level >= self._threshold
