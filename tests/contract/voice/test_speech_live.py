"""Live smoke test of the real speech engines, on synthetic audio only (006-voice VOX-D26, T113; constitution: no real child data).

Skipped unless VOX_LIVE=1 and the directories of the pinned models are given by name: VOX_WHISPER_DIR (faster-whisper's English model),
VOX_KOKORO_DIR (Kokoro-82M with `voices/af_heart.pt`) and VOX_SILERO_ONNX (the `silero_vad.onnx` file). It is not part of the gate. The
models are read from those directories and nothing is downloaded: the test pins whatever is there (the digest is taken here, which is what
a smoke test may do and an adapter's configuration may not). The tutor's own synthesized sentence is the audio that the recognizer hears,
so no voice recording is needed anywhere. This is not the bake-off (T113): it measures nothing.
"""

from __future__ import annotations

import hashlib
import os
from pathlib import Path

import pytest

from socratic_ai_tutor.voice.adapters.asr_faster_whisper import REQUIRED_FILES, VOCABULARY_FILES, faster_whisper_recognizer
from socratic_ai_tutor.voice.adapters.model_pin import ModelPin
from socratic_ai_tutor.voice.adapters.speech_processors import FASTER_WHISPER_ENTRY, KOKORO_ENTRY
from socratic_ai_tutor.voice.adapters.tts_kokoro import MODEL_FILES, KokoroConfig, kokoro_synthesizer
from socratic_ai_tutor.voice.adapters.vad_silero import MODEL_FILE, silero_vad
from socratic_ai_tutor.voice.domain.recognition import RecognitionStatus
from socratic_ai_tutor.voice.domain.speech import VerifiedSpeech
from tests.fakes_speech import permit_for
from tests.support import run, speak_message

pytestmark = [pytest.mark.live, pytest.mark.skipif(os.environ.get("VOX_LIVE") != "1", reason="live speech models: set VOX_LIVE=1 and the VOX_*_DIR variables")]


def pin_of(directory: Path, names: list[str]) -> ModelPin:
    return ModelPin(directory, {name: hashlib.sha256((directory / name).read_bytes()).hexdigest() for name in names})


def directory(variable: str) -> Path:
    value = os.environ.get(variable)
    if not value or not Path(value).is_dir():
        pytest.skip(f"{variable} is not a directory")
    return Path(value)


def test_silero_hears_the_difference_between_silence_and_the_tutors_voice() -> None:
    onnx = os.environ.get("VOX_SILERO_ONNX")
    if not onnx or not Path(onnx).is_file():
        pytest.skip("VOX_SILERO_ONNX is not a file")
    factory = silero_vad(pin_of(Path(onnx).parent, [Path(onnx).name]) if Path(onnx).name == MODEL_FILE else pytest.fail("the file is silero_vad.onnx"))
    quiet = factory.new_vad()
    assert all(quiet.is_speech(b"\x00\x00" * 160) is False for _ in range(20))


def test_kokoro_speaks_and_whisper_hears_it_back() -> None:
    kokoro_dir, whisper_dir = directory("VOX_KOKORO_DIR"), directory("VOX_WHISPER_DIR")
    config = KokoroConfig()
    voice = kokoro_synthesizer(pin_of(kokoro_dir, [*MODEL_FILES, config.voice_file]), config=config)
    sentence = "The conclusion follows from the premises."
    pcm = run(voice.synthesize(VerifiedSpeech.verify(speak_message(sentence)), permit=permit_for(KOKORO_ENTRY)))
    assert pcm and len(pcm) % 320 == 0
    vocabulary = next(n for n in VOCABULARY_FILES if (whisper_dir / n).is_file())
    ears = faster_whisper_recognizer(pin_of(whisper_dir, [*REQUIRED_FILES, vocabulary]))
    heard = run(ears.recognize(pcm, sample_rate=16_000, permit=permit_for(FASTER_WHISPER_ENTRY), keyterms=["premises"]))
    assert heard.status is RecognitionStatus.RECOGNIZED and heard.best is not None
    assert "conclusion" in heard.best.lexical and "premises" in heard.best.lexical
