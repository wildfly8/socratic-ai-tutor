"""Readability limits of the texts a learner hears or reads (specs/003-curriculum FR-CUR-3, CUR-D33)."""

from __future__ import annotations

import pytest

from socratic_ai_tutor.curriculum.domain.readability import EXPLANATION, LIMITS, SPOKEN, Limits, readable, sentences, word_count


def words(count: int) -> str:
    return " ".join(["word"] * count)


def test_the_limits_of_the_two_classes_are_those_of_the_spec() -> None:
    assert (SPOKEN.max_sentences, SPOKEN.max_words) == (3, 25)
    assert (EXPLANATION.max_sentences, EXPLANATION.max_words) == (6, 30)
    assert LIMITS == {"spoken": SPOKEN, "explanation": EXPLANATION}


@pytest.mark.parametrize(("sentence_count", "word_total"), [(0, 5), (5, 0), (-1, 5), (5, -3), (True, 5), (5, False)])
def test_limits_are_positive_numbers(sentence_count: int, word_total: int) -> None:
    with pytest.raises(ValueError):
        Limits(sentence_count, word_total)


def test_a_sentence_ends_at_a_full_stop_a_question_mark_an_exclamation_mark_or_an_ellipsis_before_a_space() -> None:
    assert sentences("One. Two? Three! Four… Five") == ["One.", "Two?", "Three!", "Four…", "Five"]


def test_a_closing_quote_or_bracket_after_the_full_stop_does_not_make_a_sentence_of_its_own() -> None:
    assert len(sentences('She said "stop." Then we did (quietly.) Next \u2019go.\u2019 Done')) == 4
    assert len(sentences('He said "stop" and left. She stayed.')) == 2  # a quote not after a full stop ends nothing


def test_a_number_with_a_decimal_point_or_a_dotted_abbreviation_without_a_space_does_not_end_a_sentence() -> None:
    assert sentences("It costs 3.5 coins and e.g.that is all.") == ["It costs 3.5 coins and e.g.that is all."]


def test_text_with_no_letter_or_digit_has_no_sentence_and_the_edges_are_trimmed() -> None:
    assert sentences("") == [] and sentences("   ") == [] and sentences("... ?!") == []
    assert sentences("  Hello there.  ") == ["Hello there."]


def test_a_word_is_a_run_of_non_space_characters_that_holds_a_letter_or_a_digit() -> None:
    assert word_count("Hello, world 42 - ... x") == 4  # a lone dash and an ellipsis are not words
    assert word_count("") == 0 and word_count("  ") == 0
    assert word_count("well-known e-mail") == 2


def test_a_spoken_text_has_one_to_three_sentences_of_at_most_25_words() -> None:
    assert readable("A short question?")
    assert readable("One. Two. Three.")
    assert not readable("One. Two. Three. Four.")
    assert readable(words(25) + ".")
    assert not readable(words(26) + ".")
    assert not readable("") and not readable("...")


def test_an_explanation_has_one_to_six_sentences_of_at_most_30_words() -> None:
    six, seven = " ".join(["Yes."] * 6), " ".join(["Yes."] * 7)
    assert readable(six, EXPLANATION) and not readable(seven, EXPLANATION)
    assert readable(words(30) + ".", EXPLANATION) and not readable(words(31) + ".", EXPLANATION)
    assert not readable(words(26) + ".", SPOKEN) and readable(words(26) + ".", EXPLANATION)


def test_the_limit_is_a_parameter_of_the_check_not_of_the_invariant() -> None:
    tight = Limits(1, 3)
    assert readable("Say it twice.", tight) and not readable("Say it twice now.", tight) and not readable("Hi. Hi.", tight)


def test_each_sentence_is_counted_on_its_own_not_the_text_as_a_whole() -> None:
    assert readable((words(25) + ". ") * 3)  # 75 words in all, three sentences of 25
