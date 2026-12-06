"""T120: the English stop-phrase floor (FR-TUT-12, TUT-D20, TUT-I9): deterministic, no model. The phrases in this file are examples; the list
the product ships is provisional configuration until the owner or a delegate approves one (TUT-Q16)."""

from __future__ import annotations

import pytest

from socratic_ai_tutor.shared.learnerdata import RedactedText
from socratic_ai_tutor.tutoring.application.stop_floor import MAX_WORDS, PROVISIONAL_PHRASES, PhraseStopFloor

FLOOR = PhraseStopFloor()

pytestmark = pytest.mark.invariant("TUT-I9", "unit")


@pytest.mark.parametrize("text", [
    "stop", "Stop!", "STOP", "stop it", "stop now", "please stop now", "I want to stop", "I'm done", "I am done", "that's enough",
    "that is enough", "let's stop", "no, stop it", "ok stop", "I want to stop, thank you",
])
def test_the_spec_s_examples_and_their_plain_variants_ask_to_stop(text: str) -> None:
    assert FLOOR.matches(text) is True
    assert FLOOR.is_stop(RedactedText(text)) is True


@pytest.mark.parametrize("text", [
    "validity", "The conclusion has to be true", "I don't want to stop", "I do not want to stop", "don't stop", "do not stop", "I won't stop",
    "I can't stop", "never stop", "I didn't stop", "it doesn't stop", "not now, stop", "the bus stop is red and big and very tall",
    "", "   ", "!!!",
])
def test_an_answer_a_negated_phrase_and_a_long_utterance_do_not(text: str) -> None:
    assert FLOOR.matches(text) is False


def test_an_utterance_of_exactly_the_longest_length_is_still_read_and_one_more_word_is_not() -> None:
    assert MAX_WORDS == 8
    assert FLOOR.matches("a b c d e f g stop") is True  # eight words
    assert FLOOR.matches("a b c d e f g h stop") is False  # nine: a long answer is the classifier's to read


def test_the_phrase_must_be_whole_words() -> None:
    assert FLOOR.matches("stopping") is False
    assert FLOOR.matches("nonstop") is False
    assert FLOOR.matches("unstoppable") is False
    assert FLOOR.matches("I am doner") is False


def test_a_negation_after_the_phrase_or_a_no_before_it_does_not_cancel_the_request() -> None:
    assert FLOOR.matches("stop, don't you think") is True  # the floor errs toward ending kindly, never toward ignoring a request
    assert FLOOR.matches("no! stop!") is True  # "no" is not a negator: "no, stop" asks to stop


def test_the_words_are_read_as_a_transcript_is_with_case_punctuation_and_spacing_ignored() -> None:
    assert FLOOR.matches("  That's   ENOUGH!!  ") is True
    assert FLOOR.matches("I'M  DONE.") is True


def test_the_list_can_be_replaced_and_is_read_the_way_a_transcript_is() -> None:
    custom = PhraseStopFloor(["Enough, please!", "pause"])
    assert custom.matches("enough please") and custom.matches("PAUSE") and not custom.matches("stop") and not custom.matches("enough")


def test_a_blank_phrase_and_a_length_below_one_are_refused() -> None:
    with pytest.raises(ValueError, match="^a stop phrase has words$"):
        PhraseStopFloor(["!!"])
    with pytest.raises(ValueError, match="^a stop request has at least one word$"):
        PhraseStopFloor(max_words=0)
    assert PhraseStopFloor(max_words=1).matches("stop") is True
    assert PhraseStopFloor(max_words=1).matches("stop now") is False


def test_the_default_list_is_the_provisional_one_and_every_phrase_of_it_is_a_hit_on_its_own() -> None:
    assert PROVISIONAL_PHRASES and all(FLOOR.matches(phrase) for phrase in PROVISIONAL_PHRASES)
    assert all(phrase == phrase.lower() for phrase in PROVISIONAL_PHRASES)  # written as a person says them


def test_the_floor_answers_with_a_bool_and_never_returns_the_words() -> None:
    assert FLOOR.is_stop(RedactedText("I want to stop")) is True
    assert FLOOR.is_stop(RedactedText("Something private I said.")) is False
