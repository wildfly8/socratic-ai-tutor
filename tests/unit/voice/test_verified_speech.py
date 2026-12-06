"""Only verified speak messages reach a synthesizer (006-voice FR-VOX-4, FR-VOX-9, VOX-I1; 001-tutoring TUT-P1 S-P1.2).

The product speaks English with one voice (VOX-D12 withdrawn, 2026-12-03): a verified message carries an event id and a text, and no
language, and nothing in the text makes a message unspeakable except that it does not match its hash."""

from __future__ import annotations

import hashlib

import pytest
from hypothesis import assume, given
from hypothesis import strategies as st

from socratic_ai_tutor.voice.domain import speech as speech_module
from socratic_ai_tutor.voice.domain.speech import UnverifiedSpeech, VerifiedSpeech
from tests.support import speak_message


def test_a_message_whose_text_matches_its_verdict_hash_is_verified() -> None:
    verified = VerifiedSpeech.verify(speak_message("Does the conclusion follow from the premises?"))
    assert verified.text == "Does the conclusion follow from the premises?"
    assert verified.event_id == "event-synthetic-1"
    assert not hasattr(verified, "language")  # one voice, one language: nothing to choose (FR-VOX-9)


def test_a_message_whose_text_does_not_match_its_hash_is_refused() -> None:
    tampered = speak_message("Modus tollens.", text_hash=hashlib.sha256(b"Modus ponens.").hexdigest())
    with pytest.raises(UnverifiedSpeech):
        VerifiedSpeech.verify(tampered)


def test_an_unknown_verdict_kind_is_refused() -> None:
    with pytest.raises(UnverifiedSpeech):
        VerifiedSpeech.verify(speak_message("Modus tollens.", kind="Block"))


def test_a_preapproved_line_and_a_generated_one_are_both_speakable_when_their_hash_matches() -> None:
    for kind in ("Allow", "Preapproved"):
        assert VerifiedSpeech.verify(speak_message("Take your time.", kind=kind)).text == "Take your time."


def test_text_in_any_script_is_spoken_like_any_other_when_its_hash_matches() -> None:
    """The gateway does not judge the words (FR-VOX-9: one voice, no other language is synthesized: that is the provider's configuration)."""
    for text in ("caf\u00e9 and na\u00efve", "a dash \u2014 and a quote \u201c", "\u03c6 and \u03c8"):
        assert VerifiedSpeech.verify(speak_message(text, kind="Allow")).text == text


def test_the_module_keeps_nothing_of_the_earlier_languages() -> None:
    for name in ("ENGLISH", "KOREAN", "HANGUL"):
        assert not hasattr(speech_module, name)


def test_blank_text_is_refused() -> None:
    with pytest.raises(UnverifiedSpeech):
        VerifiedSpeech.verify(speak_message("   "))


def test_there_is_no_public_constructor() -> None:
    with pytest.raises(TypeError):
        VerifiedSpeech("event-1", "Modus tollens.")  # type: ignore[call-arg]


def test_text_that_cannot_be_encoded_is_refused() -> None:
    with pytest.raises(UnverifiedSpeech):
        VerifiedSpeech.verify(speak_message("modus\ud800", text_hash="0" * 64))


@given(st.text(alphabet=st.characters(blacklist_categories=("Cs",)), min_size=1, max_size=200))
def test_property_verification_accepts_exactly_the_hashed_text(text: str) -> None:
    assume(text.strip())
    assert VerifiedSpeech.verify(speak_message(text)).text == text
    wrong = hashlib.sha256((text + "!").encode("utf-8")).hexdigest()
    with pytest.raises(UnverifiedSpeech):
        VerifiedSpeech.verify(speak_message(text, text_hash=wrong))
