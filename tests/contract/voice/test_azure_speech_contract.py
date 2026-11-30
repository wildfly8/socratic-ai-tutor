"""Contract tests of the Azure AI Speech adapter against recorded and documented responses (006-voice VOX-D13).

They pin the requests the adapter sends (endpoint, parameters, headers, body), the typed failures it raises
(009-platform PLT-D15), and the consent check before any byte leaves the service (004-family FAM-P2): the adapters are built for one
registry entry (`ProcessorGuard`, S5) and ask the child gate's own `GateToken` for the purpose `lesson` before they send (S3, S4).
"""

from __future__ import annotations

import io
import json
import pathlib
import wave
import xml.etree.ElementTree as ET

import httpx
import pytest

from arkacademy.family.contracts import EndpointMismatch, GateToken, ProcessorEntry
from arkacademy.family.contracts import ProcessorNotPermitted as FamilyNotPermitted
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
from tests.support import ScriptedTransport, run, speak_message

KEY = "test-key-not-a-secret"
FIXTURES = pathlib.Path(__file__).resolve().parents[2] / "fixtures" / "voice" / "azure_speech"
ONE_SECOND = b"\x10\x00" * 16_000
SSML_NS = "{http://www.w3.org/2001/10/synthesis}"
ENTRY = AzureSpeechConfig().processor_entry()


def token(*, granted: bool = True, scopes: frozenset[str] = frozenset({"core"}), entries: tuple[ProcessorEntry, ...] = (ENTRY,)) -> GateToken:
    """A token as `004`'s gate hands it out for a child whose guardian accepted `entries` (unbound: a test's own)."""
    return GateToken(granted, scopes if granted else frozenset(), 1, frozenset(entry.hash for entry in entries))


class AskedFor:
    """A permit that remembers what it was asked for and says yes: the adapters must ask `permits(entry, purpose)`."""

    def __init__(self) -> None:
        self.asked: list[tuple[ProcessorEntry, str]] = []

    def permits(self, entry: ProcessorEntry, purpose: str = "lesson") -> bool:
        self.asked.append((entry, purpose))
        return True


def fixture_response(name: str) -> httpx.Response:
    return httpx.Response(200, json=json.loads((FIXTURES / name).read_text(encoding="utf-8")))


async def recognize_with(transport: ScriptedTransport, permit=None):
    async with transport.client() as client:
        recognizer = AzureRecognizer(AzureSpeechConfig(), KEY, client=client)
        return await recognizer.recognize(ONE_SECOND, sample_rate=16_000, language="en-US", permit=permit or token())


async def synthesize_with(transport: ScriptedTransport, speech: VerifiedSpeech, permit=None) -> bytes:
    async with transport.client() as client:
        synthesizer = AzureSynthesizer(AzureSpeechConfig(), KEY, client=client)
        return await synthesizer.synthesize(speech, permit=permit or token())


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
                ONE_SECOND, sample_rate=16_000, language="en-US", permit=token(), keyterms=("brave", "brain")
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
        run(recognize_with(transport, permit=token(granted=False)))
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
        run(synthesize_with(transport, VerifiedSpeech.verify(speak_message("Brave!")), permit=token(granted=False)))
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


# --- the processor guard (004 FAM-P2 S3, S4, S5) -----------------------------------------------------------------------

MOVED = ProcessorEntry(ENTRY.processor, ENTRY.legal_entity, "japaneast", ("japaneast.stt.speech.microsoft.com", "japaneast.tts.speech.microsoft.com"),
                       ENTRY.purpose, ENTRY.data_categories)  # the vendor moved its processing: a new entry, not an edit (S1)


class EndedTx:
    tx_id, is_open = "tx-ended", False


REFUSED = {
    "revoked": token(granted=False),
    "no core scope": token(scopes=frozenset({"audio"})),
    "never accepted": token(entries=()),
    "accepted the vendor in another region": token(entries=(MOVED,)),
    "a token whose transaction has ended": GateToken(True, frozenset({"core"}), 1, frozenset({ENTRY.hash}), "child-synthetic-1", EndedTx()),
}


@pytest.mark.invariant("FAM-P2", "integration")
@pytest.mark.parametrize("permit", list(REFUSED.values()), ids=list(REFUSED))
def test_a_consent_that_does_not_cover_this_entry_for_a_lesson_sends_nothing_either_way(permit: GateToken) -> None:
    transport = ScriptedTransport(lambda request: httpx.Response(200, content=b"\x00\x00"))
    with pytest.raises(ProcessorNotPermitted, match="^recognition: the consent in force does not permit Azure AI Speech$") as heard:
        run(recognize_with(transport, permit=permit))
    assert isinstance(heard.value.__cause__, FamilyNotPermitted) and isinstance(heard.value, SpeechError)
    with pytest.raises(ProcessorNotPermitted, match="^synthesis: the consent in force does not permit Azure AI Speech$") as said:
        run(synthesize_with(transport, VerifiedSpeech.verify(speak_message("Brave!")), permit=permit))
    assert isinstance(said.value.__cause__, FamilyNotPermitted)
    assert transport.requests == [], "a byte reached the vendor without a permit"


@pytest.mark.invariant("FAM-P2", "integration")
def test_the_adapters_ask_the_token_for_their_own_entry_and_the_purpose_lesson() -> None:
    transport = ScriptedTransport(lambda request: fixture_response("short_audio_detailed_success.json"))
    permit = AskedFor()
    run(recognize_with(transport, permit=permit))
    assert permit.asked == [(ENTRY, "lesson")]
    audio = ScriptedTransport(lambda request: httpx.Response(200, content=b"\x00\x00"))
    synthesis_permit = AskedFor()
    run(synthesize_with(audio, VerifiedSpeech.verify(speak_message("Brave!")), permit=synthesis_permit))
    assert synthesis_permit.asked == [(ENTRY, "lesson")]


@pytest.mark.invariant("FAM-P2", "integration")
def test_a_stream_that_is_not_permitted_sends_nothing_even_when_it_is_never_iterated_and_is_refused_at_its_first_chunk() -> None:
    transport = ScriptedTransport(lambda request: httpx.Response(200, content=b"\x00\x00" * 100))

    async def scenario() -> None:
        async with transport.client() as client:
            synthesizer = AzureSynthesizer(AzureSpeechConfig(), KEY, client=client)
            speech = VerifiedSpeech.verify(speak_message("Brave!"))
            unused = synthesizer.stream(speech, permit=token(granted=False))  # an async generator: nothing runs until it is iterated
            assert transport.requests == []
            await unused.aclose()
            with pytest.raises(ProcessorNotPermitted):
                async for _chunk in synthesizer.stream(speech, permit=token(granted=False)):
                    raise AssertionError("a chunk was produced without a permit")
            assert transport.requests == []
            chunks = [chunk async for chunk in synthesizer.stream(speech, permit=token())]
            assert b"".join(chunks) == b"\x00\x00" * 100 and len(transport.requests) == 1

    run(scenario())


@pytest.mark.invariant("FAM-P2", "integration")
def test_an_adapter_is_built_for_one_registry_entry_and_refuses_to_start_for_a_vendor_that_moved() -> None:
    for build in (lambda entry: AzureRecognizer(AzureSpeechConfig(), KEY, entry=entry), lambda entry: AzureSynthesizer(AzureSpeechConfig(), KEY, entry=entry)):
        with pytest.raises(EndpointMismatch, match="^the configured endpoints are not all in the processor entry$"):
            build(MOVED)  # the registry's entry is the Japanese one; the configuration still says Korea Central
        wrong_region = ProcessorEntry(ENTRY.processor, ENTRY.legal_entity, "japaneast", ENTRY.endpoints, ENTRY.purpose, ENTRY.data_categories)
        with pytest.raises(EndpointMismatch, match="^the configured region is not the processor entry's region$"):
            build(wrong_region)
        assert build(ENTRY).entry == ENTRY and build(None).entry == ENTRY  # the default is the entry the adapter declares
    only_tts = ProcessorEntry(ENTRY.processor, ENTRY.legal_entity, ENTRY.region, (AzureSpeechConfig().tts_host,), ENTRY.purpose, ENTRY.data_categories)
    with pytest.raises(EndpointMismatch):
        AzureRecognizer(AzureSpeechConfig(), KEY, entry=only_tts)  # the recognizer's host is not in this entry
    assert AzureSynthesizer(AzureSpeechConfig(), KEY, entry=only_tts).entry == only_tts  # the synthesizer's is


@pytest.mark.invariant("FAM-P2", "integration")
def test_a_reconfigured_region_is_a_different_entry_and_no_old_disclosure_covers_it() -> None:
    config = AzureSpeechConfig(region="japaneast")
    assert config.processor_entry() == MOVED and config.processor_entry().hash != ENTRY.hash
    transport = ScriptedTransport(lambda request: fixture_response("short_audio_detailed_success.json"))

    async def scenario() -> None:
        async with transport.client() as client:
            recognizer = AzureRecognizer(config, KEY, client=client)
            with pytest.raises(ProcessorNotPermitted):
                await recognizer.recognize(ONE_SECOND, sample_rate=16_000, language="en-US", permit=token())  # accepted: the Korean entry
            assert transport.requests == []
            result = await recognizer.recognize(ONE_SECOND, sample_rate=16_000, language="en-US", permit=token(entries=(MOVED,)))
            assert result.best is not None and len(transport.requests) == 1

    run(scenario())
