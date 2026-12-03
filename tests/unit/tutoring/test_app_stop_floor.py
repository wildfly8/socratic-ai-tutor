"""T078: the bilingual stop-phrase floor (TUT-D20, TUT-I9): deterministic, English and Korean, no model."""

from __future__ import annotations

import pytest

from socratic_ai_tutor.shared.childdata import RedactedText
from socratic_ai_tutor.tutoring.application.stop_floor import ENGLISH_PHRASES, KOREAN_PHRASES, MAX_WORDS, PhraseStopFloor

FLOOR = PhraseStopFloor()


@pytest.mark.parametrize("text", [
    "stop", "Stop!", "I want to stop", "I'm done", "Im done", "I am done", "all done", "bye", "Bye bye!", "goodbye", "no more",
    "no, stop it", "please stop now", "I want to go", "i quit",
    "그만", "그만해", "그만할래", "그만할래요!", "그만 할래", "그만하고 싶어", "안 할래", "안 할래요", "끝", "끝!", "하기 싫어", "이제 그만할래요",
])
def test_the_spec_s_phrases_and_their_plain_variants_ask_to_stop(text: str) -> None:
    assert FLOOR.matches(text) is True
    assert FLOOR.is_stop(RedactedText(text)) is True


@pytest.mark.parametrize("text", [
    "brave", "Brave!", "용감한", "브레이브", "The little bird was brave", "I don't want to stop", "I do not want to stop", "don't stop",
    "I won't stop", "I can't stop", "never stop", "안 그만할래", "못 그만해", "the bus stop is red and big and very tall",
    "", "   ",
])
def test_an_answer_a_negated_phrase_and_a_long_utterance_do_not(text: str) -> None:
    assert FLOOR.matches(text) is False


def test_an_utterance_of_exactly_the_longest_length_is_still_read_and_one_more_word_is_not() -> None:
    assert MAX_WORDS == 8
    assert FLOOR.matches("a b c d e f g stop") is True  # eight words
    assert FLOOR.matches("a b c d e f g h stop") is False  # nine


def test_a_polite_korean_ending_is_accepted_on_a_word_of_a_phrase() -> None:
    assert FLOOR.matches("그만요") is True
    assert FLOOR.matches("그만해요") is True
    assert FLOOR.matches("끝요") is True
    assert FLOOR.matches("그만요요") is False  # one particle, not two


def test_the_phrase_must_be_whole_words() -> None:
    assert FLOOR.matches("stopping") is False
    assert FLOOR.matches("byebye") is False
    assert FLOOR.matches("끝났어") is False


def test_a_stop_after_a_negation_that_is_not_in_front_of_it_still_counts() -> None:
    assert FLOOR.matches("no! stop!") is True  # "no" is not a negator: "no, stop" asks to stop


def test_the_lists_can_be_replaced_and_a_blank_phrase_is_refused() -> None:
    custom = PhraseStopFloor(english=["enough"], korean=["그만둘래"])
    assert custom.matches("enough") and custom.matches("그만둘래") and not custom.matches("stop")
    with pytest.raises(ValueError, match="^a stop phrase has words$"):
        PhraseStopFloor(english=["!!"])


def test_the_default_lists_hold_the_spec_s_phrases() -> None:
    for phrase in ("stop", "i m done", "bye"):
        assert phrase in ENGLISH_PHRASES
    for phrase in ("그만", "그만할래", "안 할래", "끝"):
        assert phrase in KOREAN_PHRASES
