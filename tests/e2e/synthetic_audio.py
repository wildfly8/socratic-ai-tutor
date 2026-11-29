"""Synthetic audio for the end-to-end test of the talk screen: arithmetic, never a recording, never a voice.

The browser's fake microphone plays `microphone.wav` in a loop: a burst of speech-like sound (a pulse train at a gliding pitch,
shaped by three formant resonances and a syllable-rate envelope) between stretches of silence, so that the gateway's detector has
something to find. The tutor's "voice" is a soft tone cut into chunks of irregular sizes, some of them ending in the middle of a
sample, which is what a streaming synthesizer's HTTP chunks do.
"""

from __future__ import annotations

import math
import random
import struct
import wave
from pathlib import Path

RATE = 16_000

# The loop of the fake microphone: 200 ms of quiet, a 600 ms burst, 1800 ms of quiet. The tests plan around these numbers.
LEAD_MS, BURST_MS, TAIL_MS = 200, 600, 1800
LOOP_MS = LEAD_MS + BURST_MS + TAIL_MS
BURST_LEVEL = 12000  # peak, on the 16-bit scale


def speechlike(ms: int, *, level: int = BURST_LEVEL, f0_start: float = 180.0, f0_end: float = 240.0, seed: int = 1) -> list[int]:
    rnd = random.Random(seed)
    count = RATE * ms // 1000
    formants = [(700, 110), (1220, 120), (2600, 160)]
    coefficients = []
    for centre, bandwidth in formants:
        radius = math.exp(-math.pi * bandwidth / RATE)
        c1 = 2 * radius * math.cos(2 * math.pi * centre / RATE)
        c2 = -radius * radius
        coefficients.append((c1, c2, 1 - c1 - c2))
    state = [[0.0, 0.0] for _ in formants]
    out: list[float] = []
    phase = 0.0
    for i in range(count):
        t = i / RATE
        phase += (f0_start + (f0_end - f0_start) * i / count) / RATE
        excitation = (1.0 if phase % 1.0 < 0.05 else 0.0) + 0.02 * (rnd.random() - 0.5)
        sample = 0.0
        for index, (c1, c2, gain) in enumerate(coefficients):
            s1, s2 = state[index]
            value = gain * excitation + c1 * s1 + c2 * s2
            state[index] = [value, s1]
            sample += value
        out.append(sample * (0.8 + 0.2 * math.sin(2 * math.pi * 4 * t)))
    peak = max(abs(v) for v in out) or 1.0
    return [int(level * v / peak) for v in out]


def quiet(ms: int) -> list[int]:
    return [0] * (RATE * ms // 1000)


def loop_samples() -> list[int]:
    return quiet(LEAD_MS) + speechlike(BURST_MS) + quiet(TAIL_MS)


def write_wav(path: Path) -> Path:
    samples = loop_samples()
    with wave.open(str(path), "wb") as out:
        out.setnchannels(1)
        out.setsampwidth(2)
        out.setframerate(RATE)
        out.writeframes(b"".join(struct.pack("<h", s) for s in samples))
    return path


def burst_envelope(frame_ms: int = 20) -> list[float]:
    """The loudness of the burst, a frame at a time: what any copy of it that left the browser must follow."""
    burst = speechlike(BURST_MS)
    size = RATE * frame_ms // 1000
    return [math.sqrt(sum(s * s for s in burst[i:i + size]) / size) for i in range(0, len(burst) - size + 1, size)]


def envelope_of(pcm16: bytes, frame_ms: int = 20) -> list[float]:
    count = len(pcm16) // 2
    samples = struct.unpack(f"<{count}h", pcm16[: count * 2])
    size = RATE * frame_ms // 1000
    return [math.sqrt(sum(s * s for s in samples[i:i + size]) / size) for i in range(0, count - size + 1, size)]


def correlation(a: list[float], b: list[float]) -> float:
    """The best normalised correlation of `b` slid along `a` (a Pearson coefficient at the best alignment)."""
    best = -1.0
    n = len(b)
    if n == 0 or len(a) < n:
        return best
    mean_b = sum(b) / n
    var_b = sum((x - mean_b) ** 2 for x in b)
    for shift in range(len(a) - n + 1):
        window = a[shift: shift + n]
        mean_a = sum(window) / n
        var_a = sum((x - mean_a) ** 2 for x in window)
        if var_a == 0 or var_b == 0:
            continue
        covariance = sum((x - mean_a) * (y - mean_b) for x, y in zip(window, b, strict=True))
        best = max(best, covariance / math.sqrt(var_a * var_b))
    return best


def tone_pcm(ms: int, *, frequency: float = 330.0, amplitude: int = 2500) -> bytes:
    count = RATE * ms // 1000
    return b"".join(struct.pack("<h", int(amplitude * math.sin(2 * math.pi * frequency * i / RATE))) for i in range(count))


def irregular_chunks(pcm: bytes, seed: int = 7) -> list[bytes]:
    """The audio cut as a streaming vendor's HTTP chunks are: sizes that vary, many of them odd (a chunk may end mid-sample)."""
    rnd = random.Random(seed)
    chunks: list[bytes] = []
    at = 0
    while at < len(pcm):
        size = rnd.choice([640, 641, 321, 959, 480, 1281, 2048, 639])
        chunks.append(pcm[at: at + size])
        at += size
    return chunks


def loop_envelope(frame_ms: int = 20, periods: int = 3) -> list[float]:
    """The loudness of the whole loop (quiet, burst, quiet), a frame at a time, repeated: any stretch of what the fake microphone
    played, from wherever it started, is a window of this."""
    samples = loop_samples()
    size = RATE * frame_ms // 1000
    one = [math.sqrt(sum(s * s for s in samples[i:i + size]) / size) for i in range(0, len(samples) - size + 1, size)]
    return one * periods
