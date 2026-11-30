"""Live smoke test of Azure AI Speech: a synthesized word is recognized back (006-voice VOX-D13).

Synthetic data only (constitution, Testing Requirements: never with child data). Skipped unless AZURE_SPEECH_LIVE=1.
The key comes from AZURE_SPEECH_KEY; in a cloud development session the session's proxy injects the real key into
requests to the two Azure hosts, so the variable may hold any placeholder there.
"""

from __future__ import annotations

import os

import pytest

from arkacademy.family.contracts import GateToken
from arkacademy.voice.adapters.azure_speech import AzureRecognizer, AzureSpeechConfig, AzureSynthesizer, key_from_environment
from arkacademy.voice.domain.recognition import RecognitionStatus
from arkacademy.voice.domain.speech import VerifiedSpeech
from tests.support import run, speak_message

pytestmark = [
    pytest.mark.live,
    pytest.mark.skipif(os.environ.get("AZURE_SPEECH_LIVE") != "1", reason="live Azure test: set AZURE_SPEECH_LIVE=1"),
]


def test_a_synthesized_word_is_recognized_back() -> None:
    config = AzureSpeechConfig(region=os.environ.get("AZURE_SPEECH_REGION", "koreacentral"))
    key = key_from_environment()
    permit = GateToken(True, frozenset({"core"}), 1, frozenset({config.processor_entry().hash}))  # a guardian who accepted this entry (a test's own)

    pcm = run(AzureSynthesizer(config, key).synthesize(VerifiedSpeech.verify(speak_message("Brave.")), permit=permit))
    assert len(pcm) >= 16_000  # at least half a second of 16 kHz, 16-bit mono audio

    result = run(AzureRecognizer(config, key).recognize(pcm, sample_rate=16_000, language="en-US", permit=permit))
    assert result.status is RecognitionStatus.RECOGNIZED
    assert result.best is not None and "brave" in result.best.lexical.lower()
    assert 0.0 <= result.best.vendor_confidence <= 1.0
