"""Only verified speak messages reach a synthesizer (006-voice FR-VOX-4, VOX-I1; 001-tutoring TUT-P1 S-P1.2, TUT-D19)."""

from __future__ import annotations

import hashlib

import pytest
from hypothesis import assume, given
from hypothesis import strategies as st

from socratic_ai_tutor.voice.domain.speech import HANGUL, UnverifiedSpeech, VerifiedSpeech
from tests.support import speak_message


def test_a_message_whose_text_matches_its_verdict_hash_is_verified_in_english() -> None:
    verified = VerifiedSpeech.verify(speak_message("Brave! Can you say brave?"))
    assert verified.text == "Brave! Can you say brave?"
    assert verified.language == "en-US"
    assert verified.event_id == "event-synthetic-1"


def test_a_message_whose_text_does_not_match_its_hash_is_refused() -> None:
    tampered = speak_message("Brave!", text_hash=hashlib.sha256(b"Brav!").hexdigest())
    with pytest.raises(UnverifiedSpeech):
        VerifiedSpeech.verify(tampered)


def test_an_unknown_verdict_kind_is_refused() -> None:
    with pytest.raises(UnverifiedSpeech):
        VerifiedSpeech.verify(speak_message("Brave!", kind="Block"))


def test_a_preapproved_korean_line_is_spoken_in_korean() -> None:
    verified = VerifiedSpeech.verify(speak_message("잘했어요! brave!", kind="Preapproved"))
    assert verified.language == "ko-KR"


def test_generated_text_with_hangul_is_never_spoken() -> None:
    with pytest.raises(UnverifiedSpeech):
        VerifiedSpeech.verify(speak_message("용감한 means brave", kind="Allow"))


def test_blank_text_is_refused() -> None:
    with pytest.raises(UnverifiedSpeech):
        VerifiedSpeech.verify(speak_message("   "))


def test_there_is_no_public_constructor() -> None:
    with pytest.raises(TypeError):
        VerifiedSpeech("event-1", "Brave!", "en-US")  # type: ignore[call-arg]


def test_text_that_cannot_be_encoded_is_refused() -> None:
    with pytest.raises(UnverifiedSpeech):
        VerifiedSpeech.verify(speak_message("brave\ud800", text_hash="0" * 64))


@given(st.text(alphabet=st.characters(blacklist_categories=("Cs",)), min_size=1, max_size=200))
def test_property_verification_accepts_exactly_the_hashed_text(text: str) -> None:
    assume(text.strip() and not HANGUL.search(text))
    assert VerifiedSpeech.verify(speak_message(text)).text == text
    wrong = hashlib.sha256((text + "!").encode("utf-8")).hexdigest()
    with pytest.raises(UnverifiedSpeech):
        VerifiedSpeech.verify(speak_message(text, text_hash=wrong))
