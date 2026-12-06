"""The contract of a `Synthesizer` adapter (006-voice VOX-D20, VOX-D26, FR-VOX-4, FR-VOX-9, VOX-I1, T036).

What the gateway relies on, whichever engine is behind the port: only `VerifiedSpeech` is spoken (a text is a `TypeError`); a call without a
permit that permits the processor is refused before any text reaches the engine; `stream` yields non-empty chunks of 16-bit samples, and
`synthesize` is the stream joined; a vendor that fails is `SpeechUnavailable`; a stream that is closed early stops the engine. The suite's
fake is the baseline and the Kokoro adapter passes the same tests over a fake pipeline.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

import pytest

from socratic_ai_tutor.voice.adapters.speech_processors import IN_PROCESS, KOKORO_ENTRY, SELF_HOSTED_REGION, guard_for
from socratic_ai_tutor.voice.adapters.tts_kokoro import KokoroConfig, KokoroSynthesizer
from socratic_ai_tutor.voice.application.ports import ProcessorNotPermitted, SpeechUnavailable, Synthesizer
from socratic_ai_tutor.voice.domain.speech import VerifiedSpeech
from tests.fakes_speech import FakePipeline, permit_for
from tests.fakes_voice import FakeSynthesizer
from tests.support import run, speak_message


@dataclass
class Case:
    synthesizer: Synthesizer
    touched: Callable[[], int]  # how many times the engine was given text
    fails: Callable[[], None]


def fake_case() -> Case:
    fake = FakeSynthesizer(chunks=4, chunk_delay_s=0)
    real_stream = fake.stream

    async def guarded(speech: VerifiedSpeech, *, permit: Any) -> Any:
        if not isinstance(speech, VerifiedSpeech):
            raise TypeError("the synthesizer accepts only VerifiedSpeech")
        if permit is None or not permit.permits(KOKORO_ENTRY, "lesson"):
            raise ProcessorNotPermitted("not permitted")
        async for chunk in real_stream(speech, permit=permit):
            yield chunk

    fake.stream = guarded  # type: ignore[method-assign]
    return Case(fake, lambda: len(fake.started), lambda: setattr(fake, "fail_after", 0))


def kokoro_case() -> Case:
    pipeline = FakePipeline()
    synthesizer = KokoroSynthesizer(
        pipeline, guard=guard_for(KOKORO_ENTRY, endpoints=(IN_PROCESS,), region=SELF_HOSTED_REGION), config=KokoroConfig()
    )
    return Case(synthesizer, lambda: len(pipeline.sentences), lambda: setattr(pipeline, "fail_at", 0))


CASES: dict[str, Callable[[], Case]] = {"fake": fake_case, "kokoro": kokoro_case}


@pytest.fixture(params=sorted(CASES))
def case(request: pytest.FixtureRequest) -> Case:
    return CASES[request.param]()


def speech(text: str = "Does the conclusion follow? Take your time.") -> VerifiedSpeech:
    return VerifiedSpeech.verify(speak_message(text))


async def chunks_of(case: Case, **kw: Any) -> list[bytes]:
    return [c async for c in case.synthesizer.stream(kw.pop("speech", speech()), permit=kw.pop("permit", permit_for(KOKORO_ENTRY)))]


def test_a_text_is_not_speakable_only_verified_speech_is(case: Case) -> None:
    async def scenario() -> None:
        await chunks_of(case, speech="hello")

    with pytest.raises(TypeError):
        run(scenario())
    assert case.touched() == 0


@pytest.mark.parametrize("permit", [None, permit_for(KOKORO_ENTRY, consent=False), permit_for(KOKORO_ENTRY, permitted=False)], ids=["none", "no-consent", "not-disclosed"])
def test_a_call_without_a_permit_that_permits_the_processor_is_refused_and_no_text_reaches_the_engine(case: Case, permit: Any) -> None:
    with pytest.raises(ProcessorNotPermitted):
        run(chunks_of(case, permit=permit))
    assert case.touched() == 0


def test_the_stream_yields_non_empty_chunks_of_whole_samples(case: Case) -> None:
    chunks = run(chunks_of(case))
    assert chunks and all(isinstance(c, bytes) and c and len(c) % 2 == 0 for c in chunks)


def test_synthesize_is_the_stream_joined(case: Case) -> None:
    streamed = b"".join(run(chunks_of(case)))
    assert run(case.synthesizer.synthesize(speech(), permit=permit_for(KOKORO_ENTRY))) == streamed


def test_a_failing_vendor_is_unavailable_and_nothing_else(case: Case) -> None:
    case.fails()
    with pytest.raises(SpeechUnavailable):
        run(chunks_of(case))


def test_a_stream_closed_early_can_be_closed_and_the_next_call_works(case: Case) -> None:
    async def scenario() -> list[bytes]:
        stream = case.synthesizer.stream(speech(), permit=permit_for(KOKORO_ENTRY))
        await anext(stream)
        await stream.aclose()  # type: ignore[attr-defined]
        return await chunks_of(case)

    assert run(scenario())
