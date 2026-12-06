"""The contract of a `Vad` adapter (006-voice VOX-D15, VOX-D26, FR-VOX-2, T031, T111).

`is_speech` takes a chunk of whole 16-bit samples and answers whether the audio, as far as the adapter has heard, is speech. An adapter may
look at more than the chunk (Silero takes 32 ms windows and lags by at most one), so the contract is about sustained audio: loud audio, a
few chunks long, is speech and digital silence is not, the answer goes back to "not speech" when the speech stops, an empty chunk or a half
sample is a `ValueError`, and two connections' detectors never share audio. Every adapter passes the same tests: the energy detector (the
baseline) and Silero over a model that answers by loudness, so that no model file is needed.
"""

from __future__ import annotations

import struct
from collections.abc import Callable, Sequence

import pytest

from socratic_ai_tutor.voice.adapters.energy_vad import EnergyVad
from socratic_ai_tutor.voice.adapters.vad_silero import SileroVadFactory
from socratic_ai_tutor.voice.application.ports import Vad

CHUNK = 160  # 10 ms at 16 kHz


class LoudnessStream:
    """A stand-in for the model: the probability of speech is 1 for a loud window and 0 for a quiet one."""

    def probability(self, window: Sequence[float]) -> float:
        rms = (sum(x * x for x in window) / len(window)) ** 0.5
        return 1.0 if rms >= 500 / 32768 else 0.0


class LoudnessSession:
    def new_stream(self) -> LoudnessStream:
        return LoudnessStream()


VADS: dict[str, Callable[[], Vad]] = {
    "energy": EnergyVad,
    "silero": SileroVadFactory(LoudnessSession()).new_vad,
}


@pytest.fixture(params=sorted(VADS))
def new_vad(request: pytest.FixtureRequest) -> Callable[[], Vad]:
    return VADS[request.param]


def chunk(level: int) -> bytes:
    return struct.pack("<h", level) * CHUNK


def feed(vad: Vad, level: int, chunks: int) -> bool:
    answer = False
    for _ in range(chunks):
        answer = vad.is_speech(chunk(level))
    return answer


def test_sustained_loud_audio_is_speech(new_vad: Callable[[], Vad]) -> None:
    assert feed(new_vad(), 4000, 10) is True


def test_sustained_digital_silence_is_not_speech(new_vad: Callable[[], Vad]) -> None:
    assert feed(new_vad(), 0, 10) is False


def test_the_answer_goes_back_to_not_speech_when_the_speech_stops(new_vad: Callable[[], Vad]) -> None:
    vad = new_vad()
    assert feed(vad, 4000, 10) is True
    assert feed(vad, 0, 10) is False


def test_the_answer_is_a_bool(new_vad: Callable[[], Vad]) -> None:
    assert type(new_vad().is_speech(chunk(4000))) is bool


@pytest.mark.parametrize("bad", [b"", b"\x00", b"\x00\x00\x00"])
def test_a_chunk_that_is_not_whole_samples_is_a_value_error(new_vad: Callable[[], Vad], bad: bytes) -> None:
    with pytest.raises(ValueError, match="^16-bit PCM has a positive, even number of bytes$"):
        new_vad().is_speech(bad)


def test_the_two_detectors_of_two_connections_share_nothing(new_vad: Callable[[], Vad]) -> None:
    loud, quiet = new_vad(), new_vad()
    assert feed(loud, 4000, 10) is True
    assert feed(quiet, 0, 10) is False
    assert feed(loud, 4000, 3) is True


def test_a_chunk_of_any_whole_number_of_samples_is_taken(new_vad: Callable[[], Vad]) -> None:
    vad = new_vad()
    for samples in (1, 7, 160, 320, 1600):
        assert isinstance(vad.is_speech(struct.pack("<h", 4000) * samples), bool)
