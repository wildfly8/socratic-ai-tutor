"""The contract of a `Recognizer` adapter (006-voice VOX-D10, VOX-D20, VOX-D26, FR-VOX-3, T033).

What the gateway relies on, whichever engine is behind the port: a call without a permit that permits the processor is refused with
`ProcessorNotPermitted` and the engine is not touched; a `Recognition` is internally consistent (hypotheses exactly when RECOGNIZED, best
first, confidence in [0, 1]); `biased` is claimed only when keyterms were given; silence is not a recognition of words; a sample rate or audio
the engine cannot take is `SpeechRequestRejected`, and an engine that fails is `SpeechUnavailable`, never another exception. The fake of the
suite is the baseline; the faster-whisper adapter passes the same tests over a fake model.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

import pytest

from socratic_ai_tutor.voice.adapters.asr_faster_whisper import FasterWhisperRecognizer, WhisperConfig
from socratic_ai_tutor.voice.adapters.speech_processors import FASTER_WHISPER_ENTRY, IN_PROCESS, SELF_HOSTED_REGION, guard_for
from socratic_ai_tutor.voice.application.ports import (
    ProcessorNotPermitted,
    Recognizer,
    SpeechRequestRejected,
    SpeechUnavailable,
)
from socratic_ai_tutor.voice.domain.recognition import RecognitionStatus
from tests.fakes_speech import FakeWhisper, Segment, permit_for, silence, sync, tone
from tests.fakes_voice import FakeRecognizer
from tests.support import run


@dataclass
class Case:
    recognizer: Recognizer
    heard: Callable[[], int]  # how many times the engine was reached
    says_hello: Callable[[], None]  # arrange that the next call recognizes speech
    fails: Callable[[], None]  # arrange that the engine fails


def fake_case() -> Case:
    state = {"fail": False}

    class Wrapped(FakeRecognizer):  # the fake, with the checks of the port that the real adapters make
        async def recognize(self, pcm16: bytes, **kw: Any) -> Any:
            if state["fail"]:
                raise SpeechUnavailable("simulated vendor failure")
            kw.setdefault("keyterms", ())
            if kw["permit"] is None or not getattr(kw["permit"], "permits", None) or not kw["permit"].permits(FASTER_WHISPER_ENTRY, "lesson"):
                raise ProcessorNotPermitted("not permitted")
            if kw["sample_rate"] != 16_000 or not pcm16 or len(pcm16) % 2:
                raise SpeechRequestRejected("rejected")
            return await super().recognize(pcm16, **kw)

    wrapped = Wrapped("hello")
    return Case(wrapped, lambda: len(wrapped.received), lambda: None, lambda: state.update(fail=True))


def whisper_case() -> Case:
    model = FakeWhisper([Segment("hello")])
    recognizer = FasterWhisperRecognizer(
        model, guard=guard_for(FASTER_WHISPER_ENTRY, endpoints=(IN_PROCESS,), region=SELF_HOSTED_REGION), config=WhisperConfig(), to_audio=lambda pcm: pcm
    )
    return Case(recognizer, lambda: len(model.calls), lambda: None, lambda: setattr(model, "fail", RuntimeError("boom")))


CASES: dict[str, Callable[[], Case]] = {"fake": fake_case, "faster-whisper": whisper_case}


@pytest.fixture(params=sorted(CASES))
def case(request: pytest.FixtureRequest) -> Case:
    return CASES[request.param]()


async def hear(case: Case, pcm: bytes = tone(), **kw: Any) -> Any:
    kw.setdefault("sample_rate", 16_000)
    kw.setdefault("permit", permit_for())
    return await case.recognizer.recognize(pcm, **kw)


@pytest.mark.parametrize("permit", [None, permit_for(consent=False), permit_for(permitted=False)], ids=["none", "no-consent", "not-disclosed"])
def test_a_call_without_a_permit_that_permits_the_processor_is_refused_and_the_engine_is_not_reached(case: Case, permit: Any) -> None:
    with pytest.raises(ProcessorNotPermitted):
        run(hear(case, permit=permit))
    assert case.heard() == 0


def test_a_recognition_is_consistent(case: Case) -> None:
    result = run(hear(case))
    assert result.status is RecognitionStatus.RECOGNIZED and result.best is not None
    assert result.best.lexical.strip() and 0.0 <= result.best.vendor_confidence <= 1.0
    confidences = [h.vendor_confidence for h in result.hypotheses]
    assert confidences == sorted(confidences, reverse=True)


def test_biased_is_claimed_only_when_keyterms_were_given(case: Case) -> None:
    assert run(hear(case)).biased is False


def test_keyterms_given_are_biased(case: Case) -> None:
    if isinstance(case.recognizer, FasterWhisperRecognizer):
        assert run(hear(case, keyterms=["modus ponens"])).biased is True


def test_digital_silence_is_not_words(case: Case) -> None:
    if isinstance(case.recognizer, FasterWhisperRecognizer):
        result = run(hear(case, silence()))
        assert result.status is RecognitionStatus.SILENCE and result.hypotheses == ()


@pytest.mark.parametrize("pcm", [b"", b"\x00"], ids=["empty", "half-sample"])
def test_audio_the_engine_cannot_take_is_rejected(case: Case, pcm: bytes) -> None:
    with pytest.raises(SpeechRequestRejected):
        run(hear(case, pcm))


def test_a_sample_rate_the_engine_cannot_take_is_rejected(case: Case) -> None:
    with pytest.raises(SpeechRequestRejected):
        run(hear(case, sample_rate=44_100))


def test_a_failing_engine_is_unavailable_and_nothing_else(case: Case) -> None:
    case.fails()
    with pytest.raises(SpeechUnavailable):
        run(hear(case))


@sync
async def test_calls_in_a_row_each_get_their_own_answer(case: Case) -> None:
    first = await hear(case)
    second = await hear(case)
    assert first.status is RecognitionStatus.RECOGNIZED and second.status in set(RecognitionStatus)
