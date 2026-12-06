"""The generator that proposes forms of a concealed term for a reviewer to approve (003-curriculum FR-CUR-1, CUR-D11, CUR-D29).

It only proposes: the inflections of a word (the last word of a phrase) and a `TermSpec` of the term with them. Aliases that are
not inflections are the reviewer's to add; the tests say where the rules stop. The Hangul and Korean-transfer proposers of the
earlier design are gone: the matcher is English only.
"""

from __future__ import annotations

import pytest

from socratic_ai_tutor.curriculum.domain.leakgen import PARTS, propose_term_spec, propose_variants
from socratic_ai_tutor.shared.lexicon import TermSpec, states


@pytest.mark.parametrize(
    ("lexeme", "parts", "expected"),
    [
        ("brave", ("noun", "verb", "adjective"), ("braved", "bravely", "braver", "braves", "bravest", "braving")),
        ("brave", ("adjective",), ("bravely", "braver", "bravest")),
        ("kind", ("adjective",), ("kinder", "kindest", "kindly")),
        ("banana", ("noun",), ("bananas",)),
        ("apple", ("noun",), ("apples",)),
        ("ice cream", ("noun",), ("ice creams",)),
        ("happy", ("adjective",), ("happier", "happiest", "happily")),
        ("baby", ("noun",), ("babies",)),
        ("gentle", ("adjective",), ("gentler", "gentlest", "gently")),
        ("bus", ("noun",), ("buses",)),
        ("watch", ("noun", "verb"), ("watched", "watches", "watching")),
        ("box", ("noun",), ("boxes",)),
        ("play", ("noun", "verb"), ("played", "playing", "plays")),
        ("stop", ("verb",), ("stopped", "stopping", "stops")),
        ("run", ("verb",), ("ran", "running", "runs")),
        ("visit", ("verb",), ("visited", "visiting", "visits")),
        ("die", ("verb",), ("died", "dies", "dying")),
        ("big", ("adjective",), ("bigger", "biggest")),
        ("go", ("verb",), ("goes", "going", "gone", "went")),
        ("be", ("verb",), ("am", "are", "been", "being", "is", "was", "were")),
        ("child", ("noun",), ("children",)),
        ("Mouse", ("noun",), ("mice",)),
        ("photo", ("noun",), ("photoes", "photos")),
        ("music", ("adjective",), ("musically", "musicer", "musicest")),
        ("y", ("noun",), ("ys",)),  # a lone y is not a consonant before a y
        ("up", ("verb",), ("uped", "uping", "ups")),  # a word of two letters never doubles
        ("begin", ("verb",), ("begined", "begining", "begins")),  # nor one of five
        ("hop", ("verb",), ("hopped", "hopping", "hops")),
        ("bag", ("verb",), ("bagged", "bagging", "bags")),
        ("fix", ("verb",), ("fixed", "fixes", "fixing")),  # x, w and y do not double
        ("snow", ("verb",), ("snowed", "snowing", "snows")),
        ("cry", ("verb",), ("cried", "cries", "crying")),
        ("happy", ("verb",), ("happied", "happies", "happying")),
        ("free", ("verb",), ("freed", "freeing", "frees")),  # ee, ye and oe keep their e before -ing
        ("eye", ("verb",), ("eyed", "eyeing", "eyes")),
        ("toe", ("verb",), ("toed", "toeing", "toes")),
        ("hope", ("verb",), ("hoped", "hopes", "hoping")),
        ("lie", ("verb",), ("lied", "lies", "lying")),
        ("kiss", ("noun",), ("kisses",)),
        ("buzz", ("noun",), ("buzzes",)),
        ("church", ("noun",), ("churches",)),
        ("wish", ("noun",), ("wishes",)),
        ("city", ("noun",), ("cities",)),
        ("toy", ("noun",), ("toys",)),
        ("ox", ("noun",), ("oxes",)),
        ("a", ("noun",), ("as",)),
        ("big", ("noun",), ("bigs",)),  # an irregular form is for its own part of speech only
        ("fan", ("adjective",), ("fanly", "fanner", "fannest")),
        ("quiet", ("adjective",), ("quieter", "quietest", "quietly")),
        ("bad", ("adjective",), ("worse", "worst")),
        ("dry", ("adjective",), ("drier", "driest", "drily")),
        ("magic", ("adjective",), ("magically", "magicer", "magicest")),
        ("simple", ("adjective",), ("simpler", "simplest", "simply")),
        ("ICE-CREAM", ("noun",), ("ice creams",)),
    ],
)
def test_the_inflections_proposed_for_a_word(lexeme: str, parts: tuple[str, ...], expected: tuple[str, ...]) -> None:
    assert propose_variants(lexeme, parts) == expected


def test_a_word_by_default_gets_every_part_and_never_itself() -> None:
    forms = propose_variants("sun")
    assert forms == ("sunly", "sunned", "sunner", "sunnest", "sunning", "suns")
    assert "sun" not in forms and list(forms) == sorted(set(forms))
    assert propose_variants("brave") == propose_variants("brave", ("noun", "verb", "adjective"))


@pytest.mark.parametrize("bad", [("noun", "adverb"), ("",), "verb"])
def test_an_unknown_part_of_speech_is_refused(bad) -> None:
    with pytest.raises(ValueError, match="^a part of speech is noun, verb or adjective$"):
        propose_variants("brave", bad)


@pytest.mark.parametrize("bad", ["", "   ", "!!!", "브레이브", 5, "123"])
def test_a_proposal_needs_an_english_word(bad) -> None:
    with pytest.raises(ValueError, match="^a form is an English word or phrase with at least one letter$"):
        propose_variants(bad)


def test_a_two_letter_word_ending_in_a_consonant_and_y_takes_ies() -> None:
    assert propose_variants("my", ("noun",)) == ("mies",)


def test_a_phrase_is_inflected_at_its_last_word_and_keeps_its_head() -> None:
    assert propose_variants("beg the question", ("noun",)) == ("beg the questions",)
    assert propose_variants("Modus  Ponens", ("noun",)) == ("modus ponenses",)
    assert propose_variants("affirm the consequent", ("verb",))[0] == "affirm the consequented"


def test_the_parts_default_to_all_three() -> None:
    assert PARTS == ("noun", "verb", "adjective")


def test_a_term_spec_is_proposed_from_a_term_its_parts_and_its_allow_patterns() -> None:
    spec = propose_term_spec("valid", ("adjective",), ("valid point",))
    assert spec == TermSpec(("valid", "valider", "validest", "validly"), ("valid point",))
    assert propose_term_spec("fallacy", ("noun",)) == TermSpec(("fallacy", "fallacies"))
    assert propose_term_spec("fallacy", ("noun",)).forms[0] == "fallacy"  # the principal form, as given, comes first


def test_the_principal_form_keeps_the_spelling_it_was_given() -> None:
    assert propose_term_spec("Modus Ponens", ("noun",)).forms == ("Modus Ponens", "modus ponenses")
    assert propose_term_spec("Modus Ponens", ("noun",)).spelled == "m o d u s p o n e n s"


def test_a_proposed_spec_states_the_term_and_its_proposals_and_nothing_else() -> None:
    spec = propose_term_spec("premise", ("noun",))
    assert states("Every premise matters.", spec) and states("Both premises matter.", spec)
    assert not states("A premised idea", spec) and not states("The conclusion", spec)


def test_the_defaults_are_every_part_and_no_allow_pattern() -> None:
    spec = propose_term_spec("sun")
    assert spec == TermSpec(("sun", *propose_variants("sun")))
    assert spec.allow_patterns == ()


@pytest.mark.parametrize("bad", ["", "   ", "!!!", "브레이브", 5, "123"])
def test_a_term_spec_proposal_needs_an_english_term(bad) -> None:
    with pytest.raises(ValueError, match="^a form is an English word or phrase with at least one letter$"):
        propose_term_spec(bad)
