"""Anti-corruption layer to Azure AI Speech (006-voice VOX-D13).

Recognition uses the REST API for short audio: one request per finished utterance (at most 60 seconds), final results
only, `format=detailed` so that every alternative carries the vendor's confidence (VOX-D10). Synthesis uses the REST
text-to-speech API: SSML in, 16 kHz 16-bit mono PCM streamed out. Streaming recognition with phrase lists and language
identification through the Speech SDK is the next step for the live gateway (`006` T036).

The subscription key never appears in code, fixtures, logs, error messages or the configuration hash. In production it
comes from the platform's secret manager (`009` PLT-D7); in a cloud development session the session proxy injects it
into requests to the two Azure hosts, and `AZURE_SPEECH_KEY` may hold any placeholder there.

What leaves the service leaves under the child's consent (004 FAM-P2; INTEGRATION 1, 2026-11-29, VOX-D20). Each adapter is built for
exactly one registry entry, through a `ProcessorGuard`: it refuses to be built (`EndpointMismatch`) when its configured host or
region is not the entry's, so that a process that would send a child's audio somewhere the guardian was not shown does not start,
and it asks the gate token it is given for the purpose `lesson` before any byte leaves (`ProcessorGuard.call`: the request is only made
when the token permits this entry). The default entry is the one `AzureSpeechConfig.processor_entry` declares; the composition root
passes the registry's own. A refusal is this context's `ProcessorNotPermitted`, a `SpeechError` that the gateway handles like any
other failure of the vendor, with the family's own exception as its cause.
"""

from __future__ import annotations

import contextlib
import hashlib
import io
import json
import math
import os
import re
import wave
from collections.abc import AsyncGenerator, AsyncIterator, Mapping, Sequence
from dataclasses import dataclass
from typing import Any
from xml.sax.saxutils import escape, quoteattr

import httpx

from arkacademy.family.contracts import LESSON, ProcessorEntry, ProcessorGuard, ProcessorPermit
from arkacademy.family.contracts import ProcessorNotPermitted as FamilyNotPermitted

from ..application.ports import (
    ProcessorNotPermitted,
    SpeechAuthFailed,
    SpeechContractViolation,
    SpeechRequestRejected,
    SpeechUnavailable,
)
from ..domain.audio import SAMPLE_RATE
from ..domain.recognition import Hypothesis, Recognition, RecognitionStatus
from ..domain.speech import ENGLISH, KOREAN, VerifiedSpeech

ADAPTER_VERSION = "azure_speech/1"
USER_AGENT = "arkacademy-voice/0.0.1"
KEY_HEADER = "Ocp-Apim-Subscription-Key"
MAX_AUDIO_SECONDS = 60  # the REST API for short audio takes at most 60 seconds
_TICKS_PER_MS = 10_000  # Offset and Duration come in 100-nanosecond ticks

XML_INVALID = re.compile("[\x00-\x08\x0b\x0c\x0e-\x1f\ud800-\udfff￾￿]")
_REGION = re.compile(r"[a-z0-9]{3,40}")
_LANGUAGE = re.compile(r"[a-z]{2,3}-[A-Z]{2}")
_VOICE = re.compile(r"[a-z]{2,3}-[A-Z]{2}-[A-Za-z0-9]+(?::[A-Za-z0-9]+)?")
_OUTPUT_FORMAT = re.compile(r"[a-z0-9-]{3,64}")
_PROFANITY = frozenset({"raw", "masked", "removed"})
_RETRY_AFTER = re.compile(r"[0-9]{1,6}")
_NON_SUCCESS = {
    "NoMatch": RecognitionStatus.NO_MATCH,
    "InitialSilenceTimeout": RecognitionStatus.SILENCE,
    "BabbleTimeout": RecognitionStatus.NOISE,
}


@dataclass(frozen=True)
class AzureSpeechConfig:
    region: str = "koreacentral"  # data stays in the resource's region (owner's decision 2026-11-27, VOX-D3)
    english_voice: str = "en-US-JennyNeural"  # provisional until the owner and educators choose (VOX-Q3)
    korean_voice: str = "ko-KR-SunHiNeural"  # provisional (VOX-Q3); speaks pre-approved Korean lines only (VOX-D12)
    tts_output_format: str = "raw-16khz-16bit-mono-pcm"
    profanity: str = "raw"  # the safety rules (005) see the words as said; redaction happens at the edge (FR-VOX-3)
    connect_timeout_s: float = 2.0
    read_timeout_s: float = 6.0

    def __post_init__(self) -> None:
        if not _REGION.fullmatch(self.region):
            raise ValueError("region is an Azure region name such as 'koreacentral'")
        if not (_VOICE.fullmatch(self.english_voice) and _VOICE.fullmatch(self.korean_voice)):
            raise ValueError("malformed voice name")
        if not _OUTPUT_FORMAT.fullmatch(self.tts_output_format):
            raise ValueError("malformed output format")
        if self.profanity not in _PROFANITY:
            raise ValueError("profanity is raw, masked or removed")
        if not (self.connect_timeout_s > 0 and self.read_timeout_s > 0):
            raise ValueError("timeouts are positive")

    @property
    def stt_host(self) -> str:
        return f"{self.region}.stt.speech.microsoft.com"

    @property
    def tts_host(self) -> str:
        return f"{self.region}.tts.speech.microsoft.com"

    @property
    def stt_url(self) -> str:
        return f"https://{self.stt_host}/speech/recognition/conversation/cognitiveservices/v1"

    @property
    def tts_url(self) -> str:
        return f"https://{self.tts_host}/cognitiveservices/v1"

    def voice_for(self, language: str) -> str:
        if language == ENGLISH:
            return self.english_voice
        if language == KOREAN:
            return self.korean_voice
        raise ValueError(f"no voice is configured for {language!r}")

    def configuration_hash(self) -> str:
        """The exact configuration a capability benchmark is bound to (007 EVL-I6; 009 PLT-D15). No secret in it."""
        canonical = {
            "adapter": ADAPTER_VERSION,
            "region": self.region,
            "recognition": {"url": self.stt_url, "format": "detailed", "profanity": self.profanity},
            "synthesis": {
                "url": self.tts_url,
                "output_format": self.tts_output_format,
                "voices": {ENGLISH: self.english_voice, KOREAN: self.korean_voice},
            },
        }
        encoded = json.dumps(canonical, sort_keys=True, separators=(",", ":")).encode("utf-8")
        return hashlib.sha256(encoded).hexdigest()

    def processor_entry(self) -> ProcessorEntry:
        return ProcessorEntry(
            processor="Azure AI Speech",
            legal_entity="Microsoft",
            region=self.region,
            endpoints=(self.stt_host, self.tts_host),
            purpose="recognition of the child's spoken answers; synthesis of the tutor's verified utterances",
            data_categories=("child speech audio", "transcripts", "tutor utterance text"),
        )


def key_from_environment(environ: Mapping[str, str] | None = None) -> str:
    env = os.environ if environ is None else environ
    key = env.get("AZURE_SPEECH_KEY", "").strip()
    if not key:
        raise SpeechAuthFailed(
            "AZURE_SPEECH_KEY is not set (in a cloud session any placeholder works: the session proxy injects the key)"
        )
    return key


# --- translation (pure) --------------------------------------------------------------------------------------------


def translate_short_audio_result(payload: Mapping[str, Any], *, language: str) -> Recognition:
    """Translate a `format=detailed` short-audio response into the domain's `Recognition`.

    Total over every JSON value: an alternative without words or without a confidence in [0, 1] is dropped and
    counted, never given a default; a response outside the documented contract raises `SpeechContractViolation`.
    """
    if not isinstance(payload, Mapping):
        raise SpeechContractViolation("recognition: the response is not a JSON object")
    status = payload.get("RecognitionStatus")
    offset_ms = _ticks_to_ms(payload.get("Offset"))
    duration_ms = _ticks_to_ms(payload.get("Duration"))
    if status in _NON_SUCCESS:
        return Recognition(_NON_SUCCESS[status], (), language, offset_ms, duration_ms)
    if status == "Error":
        raise SpeechUnavailable("recognition: the service reported an internal error", retryable=True)
    if status != "Success":
        raise SpeechContractViolation("recognition: unknown recognition status")
    alternatives = payload.get("NBest")
    if not isinstance(alternatives, list):
        raise SpeechContractViolation("recognition: a successful detailed result has no NBest list")

    best_by_wording: dict[str, Hypothesis] = {}
    dropped = 0
    for alternative in alternatives:
        hypothesis = _hypothesis(alternative)
        if hypothesis is None:
            dropped += 1
            continue
        kept = best_by_wording.get(hypothesis.lexical)
        if kept is None or hypothesis.vendor_confidence > kept.vendor_confidence:
            best_by_wording[hypothesis.lexical] = hypothesis
    hypotheses = tuple(sorted(best_by_wording.values(), key=lambda h: h.vendor_confidence, reverse=True))
    recognized = RecognitionStatus.RECOGNIZED if hypotheses else RecognitionStatus.NO_MATCH
    return Recognition(recognized, hypotheses, language, offset_ms, duration_ms, dropped=dropped)


def _hypothesis(alternative: object) -> Hypothesis | None:
    if not isinstance(alternative, Mapping):
        return None
    confidence = alternative.get("Confidence")
    if isinstance(confidence, bool) or not isinstance(confidence, (int, float)):
        return None
    confidence = float(confidence)
    if not (math.isfinite(confidence) and 0.0 <= confidence <= 1.0):
        return None
    lexical = alternative.get("Lexical")
    if not isinstance(lexical, str) or not lexical.strip():
        return None
    display = alternative.get("Display")
    if not isinstance(display, str) or not display.strip():
        display = lexical
    return Hypothesis(lexical=" ".join(lexical.split()), display=display.strip(), vendor_confidence=confidence)


def _ticks_to_ms(value: object) -> int | None:
    if isinstance(value, bool) or not isinstance(value, int) or value < 0:
        return None
    return value // _TICKS_PER_MS


# --- request bodies (pure) -----------------------------------------------------------------------------------------


def build_ssml(text: str, *, voice: str, language: str) -> str:
    """SSML that speaks `text` verbatim: markup in the text is escaped, never interpreted."""
    if not isinstance(text, str) or not text.strip():
        raise ValueError("nothing to say")
    if XML_INVALID.search(text):
        raise ValueError("the text holds characters that XML cannot carry")
    if not _LANGUAGE.fullmatch(language):
        raise ValueError("malformed language tag")
    if not _VOICE.fullmatch(voice):
        raise ValueError("malformed voice name")
    body = escape(text, {"\r": "&#13;"})  # a literal carriage return would be normalized away by XML parsers
    return (
        f'<speak version="1.0" xmlns="http://www.w3.org/2001/10/synthesis" xml:lang={quoteattr(language)}>'
        f"<voice name={quoteattr(voice)}>{body}</voice></speak>"
    )


def pcm16_to_wav(pcm: bytes, *, sample_rate: int = SAMPLE_RATE) -> bytes:
    if sample_rate != SAMPLE_RATE:
        raise ValueError(f"the voice channel carries {SAMPLE_RATE} Hz audio")
    if not pcm:
        raise ValueError("no audio")
    if len(pcm) % 2:
        raise ValueError("16-bit PCM has an even number of bytes")
    if len(pcm) > MAX_AUDIO_SECONDS * sample_rate * 2:
        raise ValueError(f"the short-audio API takes at most {MAX_AUDIO_SECONDS} seconds")
    buffer = io.BytesIO()
    with wave.open(buffer, "wb") as wav:
        wav.setnchannels(1)
        wav.setsampwidth(2)
        wav.setframerate(sample_rate)
        wav.writeframes(pcm)
    return buffer.getvalue()


# --- HTTP ----------------------------------------------------------------------------------------------------------


class AzureRecognizer:
    """`Recognizer` over the REST API for short audio."""

    def __init__(
        self, config: AzureSpeechConfig, key: str, *, client: httpx.AsyncClient | None = None, entry: ProcessorEntry | None = None
    ) -> None:
        if not key:
            raise ValueError("an Azure Speech key (or, in a cloud session, a placeholder) is required")
        self._config = config
        self._key = key
        self._client = client
        entry = config.processor_entry() if entry is None else entry
        self._guard = ProcessorGuard(entry, endpoints=(config.stt_host,), region=config.region)  # EndpointMismatch if it is not its

    def __repr__(self) -> str:  # never the key
        return f"AzureRecognizer(region={self._config.region!r})"

    @property
    def entry(self) -> ProcessorEntry:
        """The registry entry this adapter was built for: what the guardian was shown and accepted."""
        return self._guard.entry

    async def recognize(
        self,
        pcm16: bytes,
        *,
        sample_rate: int = SAMPLE_RATE,
        language: str = ENGLISH,
        permit: ProcessorPermit,
        keyterms: Sequence[str] = (),  # the REST API for short audio has no phrase lists: never sent, `biased` stays False
    ) -> Recognition:
        if not _LANGUAGE.fullmatch(language):
            raise ValueError("malformed language tag")
        try:
            request = self._guard.call(permit, LESSON, lambda: self._request(pcm16, sample_rate, language))  # built only when permitted
        except FamilyNotPermitted as refusal:
            raise ProcessorNotPermitted("recognition: the consent in force does not permit Azure AI Speech") from refusal
        return await request

    async def _request(self, pcm16: bytes, sample_rate: int, language: str) -> Recognition:
        body = pcm16_to_wav(pcm16, sample_rate=sample_rate)
        headers = {
            KEY_HEADER: self._key,
            "Content-Type": f"audio/wav; codecs=audio/pcm; samplerate={sample_rate}",
            "Accept": "application/json",
            "User-Agent": USER_AGENT,
        }
        params = {"language": language, "format": "detailed", "profanity": self._config.profanity}
        async with _client(self._client) as client:
            try:
                response = await client.post(
                    self._config.stt_url, params=params, headers=headers, content=body, timeout=_timeout(self._config)
                )
            except httpx.TimeoutException as exc:
                raise SpeechUnavailable("recognition: the service did not answer in time") from exc
            except httpx.TransportError as exc:
                raise SpeechUnavailable("recognition: the service could not be reached") from exc
        _raise_for_status(response, "recognition")
        try:
            payload = response.json()
        except ValueError as exc:
            raise SpeechContractViolation("recognition: the response is not JSON") from exc
        return translate_short_audio_result(payload, language=language)


class AzureSynthesizer:
    """`Synthesizer` over the REST text-to-speech API. Accepts only `VerifiedSpeech` (TUT-P1)."""

    def __init__(
        self, config: AzureSpeechConfig, key: str, *, client: httpx.AsyncClient | None = None, entry: ProcessorEntry | None = None
    ) -> None:
        if not key:
            raise ValueError("an Azure Speech key (or, in a cloud session, a placeholder) is required")
        self._config = config
        self._key = key
        self._client = client
        entry = config.processor_entry() if entry is None else entry
        self._guard = ProcessorGuard(entry, endpoints=(config.tts_host,), region=config.region)  # EndpointMismatch if it is not its

    def __repr__(self) -> str:  # never the key
        return f"AzureSynthesizer(region={self._config.region!r})"

    @property
    def entry(self) -> ProcessorEntry:
        """The registry entry this adapter was built for: what the guardian was shown and accepted."""
        return self._guard.entry

    async def stream(self, speech: VerifiedSpeech, *, permit: ProcessorPermit) -> AsyncIterator[bytes]:
        if not isinstance(speech, VerifiedSpeech):
            raise TypeError("the synthesizer accepts only VerifiedSpeech")
        try:
            request = self._guard.call(permit, LESSON, lambda: self._request(speech))  # a generator: nothing is sent until it is read
        except FamilyNotPermitted as refusal:
            raise ProcessorNotPermitted("synthesis: the consent in force does not permit Azure AI Speech") from refusal
        async with contextlib.aclosing(request) as chunks:  # a stream that is stopped closes the vendor's stream with it
            async for chunk in chunks:
                yield chunk

    async def _request(self, speech: VerifiedSpeech) -> AsyncGenerator[bytes, None]:
        ssml = build_ssml(speech.text, voice=self._config.voice_for(speech.language), language=speech.language)
        headers = {
            KEY_HEADER: self._key,
            "Content-Type": "application/ssml+xml",
            "X-Microsoft-OutputFormat": self._config.tts_output_format,
            "User-Agent": USER_AGENT,
        }
        async with _client(self._client) as client:
            try:
                async with client.stream(
                    "POST", self._config.tts_url, headers=headers, content=ssml.encode("utf-8"),
                    timeout=_timeout(self._config),
                ) as response:
                    if response.status_code >= 400:
                        await response.aread()
                        _raise_for_status(response, "synthesis")
                    async for chunk in response.aiter_bytes():
                        if chunk:
                            yield chunk
            except httpx.TimeoutException as exc:
                raise SpeechUnavailable("synthesis: the service did not answer in time") from exc
            except httpx.TransportError as exc:
                raise SpeechUnavailable("synthesis: the service could not be reached") from exc

    async def synthesize(self, speech: VerifiedSpeech, *, permit: ProcessorPermit) -> bytes:
        return b"".join([chunk async for chunk in self.stream(speech, permit=permit)])


@contextlib.asynccontextmanager
async def _client(shared: httpx.AsyncClient | None) -> AsyncIterator[httpx.AsyncClient]:
    if shared is not None:
        yield shared
    else:
        async with httpx.AsyncClient() as client:  # trusts the environment's proxy and CA settings
            yield client


def _timeout(config: AzureSpeechConfig) -> httpx.Timeout:
    return httpx.Timeout(config.read_timeout_s, connect=config.connect_timeout_s)


def _raise_for_status(response: httpx.Response, operation: str) -> None:
    status = response.status_code
    if status < 400:
        return
    if status in (401, 403):
        raise SpeechAuthFailed(f"{operation}: the service refused the credentials (HTTP {status})")
    if status in (408, 429) or status >= 500:
        raise SpeechUnavailable(
            f"{operation}: the service is unavailable (HTTP {status})",
            retryable=True,
            retry_after_s=_retry_after(response.headers.get("Retry-After")),
        )
    raise SpeechRequestRejected(f"{operation}: the service rejected the request (HTTP {status})")


def _retry_after(value: str | None) -> int | None:
    if value is None or not _RETRY_AFTER.fullmatch(value.strip()):
        return None
    return int(value.strip())
