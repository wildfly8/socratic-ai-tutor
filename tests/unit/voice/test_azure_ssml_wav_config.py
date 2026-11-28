"""SSML, WAV and configuration of the Azure AI Speech adapter (006-voice VOX-D13; 009-platform PLT-D15)."""

from __future__ import annotations

import io
import re
import wave
import xml.etree.ElementTree as ET

import pytest
from hypothesis import assume, given
from hypothesis import strategies as st

from arkacademy.voice.adapters.azure_speech import (
    MAX_AUDIO_SECONDS,
    XML_INVALID,
    AzureSpeechConfig,
    build_ssml,
    pcm16_to_wav,
)

SSML_NS = "{http://www.w3.org/2001/10/synthesis}"


def spoken_text(ssml: str) -> str | None:
    root = ET.fromstring(ssml)
    assert root.tag == f"{SSML_NS}speak"
    voices = list(root)
    assert len(voices) == 1 and voices[0].tag == f"{SSML_NS}voice" and len(voices[0]) == 0
    return voices[0].text


def test_markup_in_the_text_is_spoken_not_interpreted() -> None:
    text = 'Say "brave" & <break time="5s"/> smile'
    ssml = build_ssml(text, voice="en-US-JennyNeural", language="en-US")
    assert spoken_text(ssml) == text


def test_the_voice_and_language_are_set() -> None:
    root = ET.fromstring(build_ssml("잘했어요!", voice="ko-KR-SunHiNeural", language="ko-KR"))
    assert root.get("{http://www.w3.org/XML/1998/namespace}lang") == "ko-KR"
    assert root[0].get("name") == "ko-KR-SunHiNeural"


def test_carriage_returns_survive_xml_normalization() -> None:
    assert spoken_text(build_ssml("one\r\ntwo\rthree", voice="en-US-JennyNeural", language="en-US")) == (
        "one\r\ntwo\rthree"
    )


@pytest.mark.parametrize("bad", ["brave\x00", "\x1b[31mbrave", "brave\ud800", "brave￿", "\x0b"])
def test_characters_xml_cannot_carry_are_refused(bad: str) -> None:
    with pytest.raises(ValueError):
        build_ssml(bad, voice="en-US-JennyNeural", language="en-US")


@pytest.mark.parametrize("blank", ["", "   ", "\n\t"])
def test_blank_text_is_refused(blank: str) -> None:
    with pytest.raises(ValueError):
        build_ssml(blank, voice="en-US-JennyNeural", language="en-US")


@pytest.mark.parametrize(
    ("voice", "language"),
    [('en-US-Jenny"Neural', "en-US"), ("en-US-JennyNeural", "english"), ("<voice>", "en-US"), ("", "en-US")],
)
def test_malformed_voice_or_language_is_refused(voice: str, language: str) -> None:
    with pytest.raises(ValueError):
        build_ssml("brave", voice=voice, language=language)


@given(st.text(min_size=1, max_size=300))
def test_property_any_speakable_text_round_trips_through_ssml(text: str) -> None:
    assume(text.strip() and not XML_INVALID.search(text))
    assert spoken_text(build_ssml(text, voice="en-US-JennyNeural", language="en-US")) == text


def test_pcm_is_wrapped_as_16_khz_mono_16_bit_wav() -> None:
    pcm = b"\x00\x01" * 16_000  # one second
    with wave.open(io.BytesIO(pcm16_to_wav(pcm, sample_rate=16_000))) as wav:
        assert (wav.getnchannels(), wav.getsampwidth(), wav.getframerate(), wav.getnframes()) == (1, 2, 16_000, 16_000)
        assert wav.readframes(16_000) == pcm


@pytest.mark.parametrize(
    ("pcm", "rate"),
    [
        (b"", 16_000),
        (b"\x00", 16_000),
        (b"\x00\x00" * (16_000 * MAX_AUDIO_SECONDS + 1), 16_000),
        (b"\x00\x00" * 8_000, 8_000),
    ],
    ids=["empty", "odd-length", "over-sixty-seconds", "unsupported-rate"],
)
def test_audio_the_short_audio_api_cannot_take_is_refused(pcm: bytes, rate: int) -> None:
    with pytest.raises(ValueError):
        pcm16_to_wav(pcm, sample_rate=rate)


def test_default_configuration_targets_korea_central() -> None:
    config = AzureSpeechConfig()
    assert config.stt_url == (
        "https://koreacentral.stt.speech.microsoft.com/speech/recognition/conversation/cognitiveservices/v1"
    )
    assert config.tts_url == "https://koreacentral.tts.speech.microsoft.com/cognitiveservices/v1"
    entry = config.processor_entry()
    assert entry.region == "koreacentral"
    assert set(entry.endpoints) == {"koreacentral.stt.speech.microsoft.com", "koreacentral.tts.speech.microsoft.com"}


@pytest.mark.parametrize("region", ["korea central", "evil.example/x", "", "KoreaCentral"])
def test_a_malformed_region_is_refused(region: str) -> None:
    with pytest.raises(ValueError):
        AzureSpeechConfig(region=region)


def test_voices_are_chosen_by_language() -> None:
    config = AzureSpeechConfig()
    assert config.voice_for("en-US") == config.english_voice
    assert config.voice_for("ko-KR") == config.korean_voice
    with pytest.raises(ValueError):
        config.voice_for("fr-FR")


def test_the_configuration_hash_is_stable_and_covers_what_changes_behaviour() -> None:
    base = AzureSpeechConfig()
    assert re.fullmatch(r"[0-9a-f]{64}", base.configuration_hash())
    assert base.configuration_hash() == AzureSpeechConfig().configuration_hash()
    assert base.configuration_hash() != AzureSpeechConfig(english_voice="en-US-AvaNeural").configuration_hash()
    assert base.configuration_hash() != AzureSpeechConfig(region="japaneast").configuration_hash()
    assert base.configuration_hash() == AzureSpeechConfig(read_timeout_s=9.0).configuration_hash()
