"""The default rubric matcher: the share of a rubric that a learner's own words state, and when a person must read the answer instead
(`application/rubric.py`, OUT-D33, `001` TUT-D7). Synthetic answers only."""

from __future__ import annotations

from fractions import Fraction

import pytest

from socratic_ai_tutor.outcomes.application.ports import RubricMatch
from socratic_ai_tutor.outcomes.application.rubric import MIN_WORDS, TermRubricMatcher
from socratic_ai_tutor.outcomes.domain import assessment as A
from socratic_ai_tutor.shared.learnerdata import RedactedText
from socratic_ai_tutor.shared.lexicon import TermSpec
from tests.property.outcomes.strategies import RUBRIC, explain_item

ITEM = explain_item(1)  # two elements: `e1` accepts "first element", `e2` accepts "second element"
MATCHER = TermRubricMatcher()


def heard(words: str, matcher: TermRubricMatcher = MATCHER, item: A.Item = ITEM) -> RubricMatch:
    return matcher.grade(RedactedText(words), item)


def test_an_answer_that_states_every_element_finds_them_all_and_is_heard_with_confidence() -> None:
    assert heard("I would say the first element holds and the second element follows") == RubricMatch(("e1", "e2"), A.Grade.CONFIDENT)


def test_an_answer_that_states_some_elements_finds_those_in_the_rubrics_order() -> None:
    assert heard("the second element is what matters here") == RubricMatch(("e2",), A.Grade.CONFIDENT)
    assert heard("the second element comes first and then the first element") == RubricMatch(("e1", "e2"), A.Grade.CONFIDENT)


def test_an_answer_that_finds_no_element_is_doubtful_for_a_person_to_read() -> None:
    assert heard("it depends on what you mean by the question and on the situation") == RubricMatch((), A.Grade.DOUBTFUL)


def test_an_answer_of_fewer_than_three_words_is_doubtful_even_when_it_finds_an_element() -> None:
    assert MIN_WORDS == 3
    assert heard("first element") == RubricMatch(("e1",), A.Grade.DOUBTFUL)  # two words say it, but cannot be trusted to
    assert heard("the first element") == RubricMatch(("e1",), A.Grade.CONFIDENT)  # three words
    assert heard("...") == RubricMatch((), A.Grade.DOUBTFUL)  # punctuation says nothing (an empty text is no `RedactedText`)
    with pytest.raises(ValueError, match="non-empty text"):
        RedactedText("")


def test_the_word_count_is_the_count_of_the_term_matchers_words_not_of_spaces() -> None:
    assert heard("first-element!!") == RubricMatch(("e1",), A.Grade.DOUBTFUL)  # two words, one token of spaces
    assert heard("first,element,again") == RubricMatch(("e1",), A.Grade.CONFIDENT)  # three words, no spaces at all


def test_an_element_is_stated_as_whole_words_whatever_the_case_or_punctuation() -> None:
    assert heard("THE FIRST ELEMENT, I think") == RubricMatch(("e1",), A.Grade.CONFIDENT)
    assert heard("the firstelement is a different thing entirely") == RubricMatch((), A.Grade.DOUBTFUL)  # not whole words
    assert heard("the elements are first and second in some order") == RubricMatch((), A.Grade.DOUBTFUL)


def test_an_element_accepts_any_of_its_specs_and_a_spec_any_of_its_forms() -> None:
    item = A.Item("q-x", ITEM.claim, A.Format.EXPLAIN, "Explain.", rubric=(
        A.Element("e1", (TermSpec(("alpha",)), TermSpec(("beta", "gamma")))), A.Element("e2", (TermSpec(("delta",), allow_patterns=("delta force",)),))))
    assert heard("it is gamma then", item=item).found == ("e1",)
    assert heard("alpha and also delta", item=item).found == ("e1", "e2")
    assert heard("the delta force of it all", item=item).found == ()  # inside an allow-pattern


def test_the_least_number_of_words_is_a_setting_that_cannot_be_below_one() -> None:
    assert heard("first element", TermRubricMatcher(min_words=2)) == RubricMatch(("e1",), A.Grade.CONFIDENT)
    assert heard("the first element holds", TermRubricMatcher(min_words=5)) == RubricMatch(("e1",), A.Grade.DOUBTFUL)
    assert heard("first", TermRubricMatcher(min_words=1)) == RubricMatch((), A.Grade.DOUBTFUL)  # one word, but it says no element
    with pytest.raises(ValueError, match="^an answer has at least one word$"):
        TermRubricMatcher(min_words=0)


def test_the_match_scores_the_share_of_the_rubric_found_as_the_aggregate_expects() -> None:
    found = heard("the first element alone").found
    response = A.Response(0, A.Outcome.ANSWERED, transcript=RedactedText("the first element alone"), found=found,
                          score=Fraction(len(found), len(RUBRIC)), grade=A.Grade.CONFIDENT)
    assert response.score == Fraction(1, 2) and response.fits(ITEM)


def test_the_matcher_is_a_function_of_the_words_and_the_rubric_alone() -> None:
    words = "I would say the first element holds"
    assert heard(words) == heard(words) == TermRubricMatcher().grade(RedactedText(words), explain_item(1))
