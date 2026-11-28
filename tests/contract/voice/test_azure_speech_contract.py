"""Contract tests of the Azure AI Speech adapter against recorded and documented responses (006-voice VOX-D13).

They pin the requests the adapter sends (endpoint, parameters, headers, body), the typed failures it raises
(009-platform PLT-D15), and the consent check before any byte leaves the service (004-family FAM-P2).
"""

from __future__ import annotations

import io
import json
import pathlib
import wave
import xml.etree.ElementTree as ET

import httpx
import pytest

from arkacademy.voice.adapters.azure_speech import AzureRecognizer, AzureSpeechConfig, AzureSynthesizer
from arkacademy.voice.application.ports import (
    ProcessorNotPermitted,
    SpeechAuthFailed,
    SpeechContractViolation,
    SpeechError,
    SpeechRequestRejected,
    SpeechUnavailable,
)
from arkacademy.voice.domain.recognition import RecognitionStatus
from arkacademy.voice.domain.speech import VerifiedSpeech
from tests.support import DenyAll, ScriptedTransport, SyntheticDataOnly, run, speak_message

KEY = "test-key-not-a-secret"
FIXTURES = pathlib.Path(__file__).resolve().parents[2] / "fixtures" / "voice" / "azure_speech"
ONE_SECOND = b"\x10\x00" * 16_000
SSML_NS = "{http://www.w3.org/2001/10/synthesis}"


def fixture_response(name: str) -> httpx.Response:
    return httpx.Response(200, json=json.loads((FIXTURES / name).read_text(encoding="utf-8")))


async def recognize_with(transport: ScriptedTransport, permit=None):
    async with transport.client() as client:
        recognizer = AzureRecognizer(AzureSpeechConfig(), KEY, client=client)
        return await recognizer.recognize(
            ONE_SECOND, sample_rate=16_000, language="en-US", permit=permit or SyntheticDataOnly()
        )


async def synthesize_with(transport: ScriptedTransport, speech: VerifiedSpeech, permit=None) -> bytes:
    async with transport.client() as client:
        synthesizer = AzureSynthesizer(AzureSpeechConfig(), KEY, client=client)
        return await synthesizer.synthesize(speech, permit=permit or SyntheticDataOnly())


# --- recognition ---------------------------------------------------------------------------------------------------


def test_recognition_sends_the_documented_short_audio_request() -> None:
    transport = ScriptedTransport(lambda request: fixture_response("short_audio_detailed_success.json"))
    result = run(recognize_with(transport))

    (request,) = transport.requests
    assert request.method == "POST"
    assert (request.url.scheme, request.url.host, request.url.path) == (
        "https",
        "koreacentral.stt.speech.microsoft.com",
        "/speech/recognition/conversation/cognitiveservices/v1",
    )
    assert dict(request.url.params) == {"language": "en-US", "format": "detailed", "profanity": "raw"}
    assert request.headers["Ocp-Apim-Subscription-Key"] == KEY
    assert request.headers["Content-Type"] == "audio/wav; codecs=audio/pcm; samplerate=16000"
    assert request.headers["Accept"] == "application/json"
    assert request.headers["User-Agent"].startswith("arkacademy-voice/")
    with wave.open(io.BytesIO(request.content)) as wav:
        assert (wav.getnchannels(), wav.getsampwidth(), wav.getframerate()) == (1, 2, 16_000)
        assert wav.readframes(wav.getnframes()) == ONE_SECOND

    assert result.status is RecognitionStatus.RECOGNIZED
    assert result.best is not None and result.best.lexical == "brave"


def test_keyterms_are_not_sent_and_the_result_says_it_was_not_biased() -> None:
    """The REST API for short audio has no phrase lists (VOX-Q6): a vendor that did not apply a keyterm must say so."""
    transport = ScriptedTransport(lambda request: fixture_response("short_audio_detailed_success.json"))

    async def go():
        async with transport.client() as client:
            recognizer = AzureRecognizer(AzureSpeechConfig(), KEY, client=client)
            return await recognizer.recognize(
                ONE_SECOND, sample_rate=16_000, language="en-US", permit=SyntheticDataOnly(), keyterms=("brave", "brain")
            )

    result = run(go())
    (request,) = transport.requests
    assert dict(request.url.params) == {"language": "en-US", "format": "detailed", "profanity": "raw"}
    assert b"brave" not in request.content and result.biased is False


def test_recognition_of_silence_returns_no_hypotheses() -> None:
    transport = ScriptedTransport(lambda request: fixture_response("short_audio_no_match.json"))
    assert run(recognize_with(transport)).status is RecognitionStatus.NO_MATCH


def test_recognition_without_permission_sends_nothing() -> None:
    transport = ScriptedTransport(lambda request: fixture_response("short_audio_detailed_success.json"))
    with pytest.raises(ProcessorNotPermitted):
        run(recognize_with(transport, permit=DenyAll()))
    assert transport.requests == []


@pytest.mark.parametrize(
    ("status", "error", "retryable"),
    [
        (400, SpeechRequestRejected, False),
        (401, SpeechAuthFailed, False),
        (403, SpeechAuthFailed, False),
        (415, SpeechRequestRejected, False),
        (408, SpeechUnavailable, True),
        (429, SpeechUnavailable, True),
        (500, SpeechUnavailable, True),
        (503, SpeechUnavailable, True),
    ],
)
def test_recognition_http_failures_are_typed(status: int, error: type[SpeechError], retryable: bool) -> None:
    transport = ScriptedTransport(lambda request: httpx.Response(status, headers={"Retry-After": "3"}, text="nope"))
    with pytest.raises(error) as raised:
        run(recognize_with(transport))
    assert KEY not in str(raised.value)
    if isinstance(raised.value, SpeechUnavailable):
        assert raised.value.retryable is retryable
        assert raised.value.retry_after_s == 3


@pytest.mark.parametrize("failure", [httpx.ReadTimeout, httpx.ConnectTimeout, httpx.ConnectError])
def test_recognition_network_failures_are_retryable_unavailability(failure: type[httpx.TransportError]) -> None:
    def respond(request: httpx.Request) -> httpx.Response:
        raise failure("simulated", request=request)

    with pytest.raises(SpeechUnavailable) as raised:
        run(recognize_with(ScriptedTransport(respond)))
    assert raised.value.retryable
    assert KEY not in str(raised.value)


def test_a_body_that_is_not_json_violates_the_contract() -> None:
    transport = ScriptedTransport(lambda request: httpx.Response(200, text="<html>maintenance</html>"))
    with pytest.raises(SpeechContractViolation):
        run(recognize_with(transport))


# --- synthesis -----------------------------------------------------------------------------------------------------


def test_synthesis_sends_ssml_for_the_english_voice_and_streams_pcm() -> None:
    audio = b"\x01\x02" * 4_000
    transport = ScriptedTransport(lambda request: httpx.Response(200, content=audio))
    speech = VerifiedSpeech.verify(speak_message("Brave! Can you say brave?"))
    assert run(synthesize_with(transport, speech)) == audio

    (request,) = transport.requests
    assert request.method == "POST"
    assert str(request.url) == "https://koreacentral.tts.speech.microsoft.com/cognitiveservices/v1"
    assert request.headers["Ocp-Apim-Subscription-Key"] == KEY
    assert request.headers["Content-Type"] == "application/ssml+xml"
    assert request.headers["X-Microsoft-OutputFormat"] == "raw-16khz-16bit-mono-pcm"
    assert request.headers["User-Agent"].startswith("arkacademy-voice/")
    root = ET.fromstring(request.content.decode("utf-8"))
    assert root.get("{http://www.w3.org/XML/1998/namespace}lang") == "en-US"
    assert root.find(f"{SSML_NS}voice").get("name") == AzureSpeechConfig().english_voice
    assert root.find(f"{SSML_NS}voice").text == "Brave! Can you say brave?"


def test_a_preapproved_korean_line_uses_the_korean_voice() -> None:
    transport = ScriptedTransport(lambda request: httpx.Response(200, content=b"\x00\x00"))
    run(synthesize_with(transport, VerifiedSpeech.verify(speak_message("잘했어요!", kind="Preapproved"))))
    root = ET.fromstring(transport.requests[0].content.decode("utf-8"))
    assert root.get("{http://www.w3.org/XML/1998/namespace}lang") == "ko-KR"
    assert root.find(f"{SSML_NS}voice").get("name") == AzureSpeechConfig().korean_voice


def test_synthesis_without_permission_sends_nothing() -> None:
    transport = ScriptedTransport(lambda request: httpx.Response(200, content=b"\x00\x00"))
    with pytest.raises(ProcessorNotPermitted):
        run(synthesize_with(transport, VerifiedSpeech.verify(speak_message("Brave!")), permit=DenyAll()))
    assert transport.requests == []


@pytest.mark.parametrize(
    ("status", "error"),
    [(400, SpeechRequestRejected), (401, SpeechAuthFailed), (429, SpeechUnavailable), (502, SpeechUnavailable)],
)
def test_synthesis_http_failures_are_typed(status: int, error: type[SpeechError]) -> None:
    transport = ScriptedTransport(lambda request: httpx.Response(status, text="nope"))
    with pytest.raises(error) as raised:
        run(synthesize_with(transport, VerifiedSpeech.verify(speak_message("Brave!"))))
    assert KEY not in str(raised.value)


def test_synthesis_timeouts_are_retryable_unavailability() -> None:
    def respond(request: httpx.Request) -> httpx.Response:
        raise httpx.ReadTimeout("simulated", request=request)

    with pytest.raises(SpeechUnavailable) as raised:
        run(synthesize_with(ScriptedTransport(respond), VerifiedSpeech.verify(speak_message("Brave!"))))
    assert raised.value.retryable


def test_the_synthesizer_accepts_only_verified_speech() -> None:
    transport = ScriptedTransport(lambda request: httpx.Response(200, content=b"\x00\x00"))
    with pytest.raises(TypeError):
        run(synthesize_with(transport, "Brave!"))  # type: ignore[arg-type]
    assert transport.requests == []
