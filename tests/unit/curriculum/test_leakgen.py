"""The generators that propose leak-spec material for educators to approve (003-curriculum FR-CUR-1, CUR-D11).

They only propose: inflections of a word, its Hangul transliteration from a phoneme string, the Korean-transfer variants
of its spelling. Established usage ("바나나" for *banana*) is the educators' to add; the tests say where the rules stop.
"""

from __future__ import annotations

import pytest
from hypothesis import given
from hypothesis import strategies as st

from socratic_ai_tutor.curriculum.domain.leakgen import (
    propose_korean_transfer,
    propose_leak_spec,
    propose_transliteration,
    propose_variants,
)
from socratic_ai_tutor.shared.lexicon import LeakSpec, leaks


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


@pytest.mark.parametrize("bad", ["", "   ", "!!!", "브레이브", 5])
def test_a_proposal_needs_an_english_word(bad) -> None:
    with pytest.raises(ValueError, match="^a lexeme is an English word or phrase$"):
        propose_variants(bad)


@pytest.mark.parametrize(
    ("phonemes", "expected"),
    [
        ("B R EY1 V", "브레이브"),  # brave
        ("K AY1 N D", "카인드"),  # kind
        ("AE1 P AH0 L", "애플"),  # apple, with the syllabic l
        ("S AH1 N", "선"),  # sun
        ("AY1 S K R IY1 M", "아이스크림"),  # ice cream
        ("K AA1 R", "카"),  # car: a final r is not said
        ("P AA1 R K", "파크"),  # park
        ("B AH0 N AE1 N AH0", "버내너"),  # banana by the rules: educators write the established 바나나
        ("S IH1 NG", "싱"),  # sing
        ("D AO1 G", "도그"),  # dog
        ("M UW1 N", "문"),  # moon
        ("HH OW1 M", "홈"),  # home
        ("F EH1 N S", "펜스"),  # fence
        ("T AW1 ER0", "타우어"),  # tower
        ("B OY1", "보이"),  # boy
        ("G R IY1 N", "그린"),  # green
        ("AH0 L", "을"),  # a syllabic l at the end of a word
        ("AE1 P AH1 L", "애펄"),  # but not a stressed vowel
        ("AE1 P AH0 L S", "애펄스"),  # nor one that is not at the end
        ("B AH0 N", "번"),  # nor before another consonant
        ("B AH0 L", "블"),
        ("AY1", "아이"),
        ("AW1", "아우"),
        ("ER0", "어"),
        ("AH0 NG", "엉"),
    ],
)
def test_the_hangul_transliteration_proposed_for_a_phoneme_string(phonemes: str, expected: str) -> None:
    assert propose_transliteration(phonemes) == expected


def test_stress_digits_and_case_do_not_matter_and_a_proposal_fits_a_leak_spec() -> None:
    assert propose_transliteration("b r ey v") == propose_transliteration("B R EY1 V") == "브레이브"
    spec = LeakSpec("brave", transliterations=(propose_transliteration("B R EY1 V"),))
    assert leaks("브레이브한 새", spec) and not leaks("용감한 새", spec)


@pytest.mark.parametrize("bad", ["", "   ", "B R X V", "W AH1 N", "SH IY1", "B R EY1 V!", 5, "AH1 AH1 ZH", "Y UW1", "R", "NG",
                                  "R R", "S NG", None, ["B", "R"]])
def test_a_phoneme_string_the_rules_do_not_cover_is_refused_without_quoting_it(bad) -> None:
    with pytest.raises(ValueError, match="^phonemes are ARPAbet symbols this generator knows$"):
        propose_transliteration(bad)


@given(st.lists(st.sampled_from(["B", "CH", "D", "DH", "F", "G", "HH", "JH", "K", "L", "M", "N", "NG", "P", "R", "S", "T",
                                  "TH", "V", "Z", "AA1", "AE0", "AH0", "AO1", "AW1", "AY1", "EH1", "ER0", "EY1", "IH1",
                                  "IY1", "OW1", "OY1", "UH1", "UW1"]), min_size=1, max_size=8))
def test_any_known_phonemes_give_a_valid_transliteration_or_a_refusal(symbols: list[str]) -> None:
    try:
        text = propose_transliteration(" ".join(symbols))
    except ValueError as nothing:
        assert str(nothing) == "phonemes are ARPAbet symbols this generator knows"  # e.g. an r alone makes no syllable
        return
    assert LeakSpec("word", transliterations=(text,)).transliterations == (text,)


@pytest.mark.parametrize(
    ("lexeme", "expected"),
    [
        ("brave", ("blabe", "blave", "brabe")),
        ("kind", ("kindu",)),
        ("fan", ("fanu", "pan", "panu")),
        ("lap", ("lapu", "rap", "rapu")),
        ("apple", ("appre",)),
        ("bee", ()),
        ("ice cream", ("ice cleam", "ice cleamu", "ice creamu")),
    ],
)
def test_the_korean_transfer_variants_proposed_for_a_spelling(lexeme: str, expected: tuple[str, ...]) -> None:
    assert propose_korean_transfer(lexeme) == expected


def test_a_whole_leak_spec_is_proposed_from_a_word_its_parts_and_its_phonemes() -> None:
    spec = propose_leak_spec("brave", ("adjective",), "B R EY1 V")
    assert spec == LeakSpec("brave", ("bravely", "braver", "bravest"), (), ("브레이브",))
    assert propose_leak_spec("kind", ("adjective",)) == LeakSpec("kind", ("kinder", "kindest", "kindly"))
    assert leaks("바나나", propose_leak_spec("banana", ("noun",), "B AH0 N AE1 N AH0")) is False  # not the usual form
    assert leaks("버내너를 먹어요", propose_leak_spec("banana", ("noun",), "B AH0 N AE1 N AH0"))


def test_a_two_letter_word_ending_in_a_consonant_and_y_takes_ies() -> None:
    assert propose_variants("my", ("noun",)) == ("mies",)


def test_a_final_sonorant_is_not_added_to_a_syllable_that_already_has_a_final_consonant() -> None:
    assert propose_transliteration("F IH1 L M") == "필므"  # the l is the final of 필; the m gets an added vowel
    assert propose_transliteration("AE1 N M") == "앤므"
