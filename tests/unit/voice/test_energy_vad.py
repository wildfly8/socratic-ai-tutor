"""The development voice activity detector (006-voice VOX-D15): loudness, to the sample."""

from __future__ import annotations

import struct

import pytest

from socratic_ai_tutor.voice.adapters.energy_vad import EnergyVad


def constant(level: int, samples: int = 160) -> bytes:
    return struct.pack("<h", level) * samples


def test_a_chunk_is_speech_from_exactly_the_threshold() -> None:
    vad = EnergyVad(threshold=500)
    assert vad.is_speech(constant(499)) is False
    assert vad.is_speech(constant(500)) is True
    assert vad.is_speech(constant(-500)) is True  # the sign of the wave does not matter
    assert vad.is_speech(constant(0)) is False


def test_the_default_threshold_is_five_hundred() -> None:
    assert EnergyVad().is_speech(constant(499)) is False and EnergyVad().is_speech(constant(500)) is True


def test_the_level_is_the_root_mean_square_of_the_whole_chunk() -> None:
    mostly_quiet = constant(0, 150) + constant(2000, 10)  # rms = 2000 * sqrt(10/160) = 500
    assert EnergyVad(threshold=500).is_speech(mostly_quiet) is True
    assert EnergyVad(threshold=501).is_speech(mostly_quiet) is False


@pytest.mark.parametrize("chunk", [b"", b"\x00"])
def test_a_chunk_must_be_whole_samples(chunk: bytes) -> None:
    with pytest.raises(ValueError, match="^16-bit PCM has a positive, even number of bytes$"):
        EnergyVad().is_speech(chunk)


@pytest.mark.parametrize("bad", [0, -1, 32768, True, None, "500"])
def test_the_threshold_is_a_level_in_range(bad: object) -> None:
    with pytest.raises(ValueError, match="^threshold is a root-mean-square level between 0 and 32767$"):
        EnergyVad(threshold=bad)  # type: ignore[arg-type]
    EnergyVad(threshold=32767)
