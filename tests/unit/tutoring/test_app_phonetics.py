"""T042: child-tolerant phonetic similarity (FR-TUT-4, TUT-D7, research R5, R10)."""

from __future__ import annotations

import pytest
from hypothesis import given
from hypothesis import strategies as st

from socratic_ai_tutor.tutoring.application.phonetics import closeness, distance, similarity, sound_key

WORDS = st.text(alphabet="abcdefghijklmnopqrstuvwxyz", min_size=1, max_size=9)


@pytest.mark.parametrize(("written", "sounds"), [
    ("brave", "brav"), ("Brav", "brav"), ("bwave", "bwav"), ("cave", "kav"), ("think", "Tink"), ("phone", "fon"), ("knee", "ne"),
    ("write", "rit"), ("what", "wat"), ("chip", "Cip"), ("ship", "Sip"), ("watch", "waC"), ("sing", "siN"), ("quick", "kwik"),
    ("box", "boks"), ("city", "siti"), ("judge", "JuJ"), ("night", "nit"), ("happy", "hapi"), ("balloon", "balon"), ("beautiful", "betiful"),
    ("B-r-a-v-e!", "brav"), ("", ""), ("123", ""),
])
def test_a_written_word_is_reduced_to_rough_sounds(written: str, sounds: str) -> None:
    assert sound_key(written) == sounds


@pytest.mark.parametrize(("heard", "wanted", "expected"), [
    ("brave", "brave", 1.0), ("brav", "brave", 1.0),  # a silent final e is no sound
    ("bwave", "brave", 0.925), ("blave", "brave", 0.925),  # /w/ and /l/ for /r/: children's and Korean speakers' swaps
    ("bravu", "brave", 0.94),  # a vowel added at the end (the Korean epenthetic vowel)
    ("bave", "brave", 0.9),  # /r/ dropped from the cluster
    ("prave", "brave", 0.9),  # voicing
    ("brive", "brave", 0.75),  # a wrong vowel is a whole edit
    ("rave", "brave", 0.75), ("grave", "brave", 0.625),  # a missing and a wrong first sound
    ("cave", "brave", 0.525), ("happy", "brave", 0.2),
    ("fink", "think", 0.925), ("tink", "think", 0.925), ("wed", "red", 0.9), ("lead", "read", 0.9),
])
def test_the_similarity_of_two_words_weighs_the_errors_children_make_less(heard: str, wanted: str, expected: float) -> None:
    assert similarity(heard, wanted) == pytest.approx(expected, abs=1e-9)
    assert similarity(wanted, heard) == pytest.approx(expected, abs=1e-9)


def test_the_similarity_of_nothing_to_nothing_is_zero() -> None:
    assert similarity("", "") == 0.0
    assert similarity("", "brave") == 0.0
    assert similarity("123", "!!!") == 0.0


def test_the_distance_is_the_weighted_cost_of_the_edits() -> None:
    assert distance("brav", "brav") == 0
    assert distance("bwav", "brav") == pytest.approx(0.3)  # one swap
    assert distance("bravu", "brav") == pytest.approx(0.3)  # an added final vowel
    assert distance("bav", "brav") == pytest.approx(0.4)  # a liquid dropped from a cluster
    assert distance("gav", "bav") == pytest.approx(1.5)  # a wrong first sound
    assert distance("brov", "brav") == pytest.approx(1.0)  # a wrong vowel
    assert distance("ra", "rav") == pytest.approx(1.0)  # a final consonant left out
    assert distance("", "ab") == pytest.approx(2.0)


@given(a=WORDS, b=WORDS)
def test_similarity_lies_in_the_unit_interval_and_is_symmetric(a: str, b: str) -> None:
    assert 0.0 <= similarity(a, b) <= 1.0
    assert similarity(a, b) == pytest.approx(similarity(b, a))
    assert closeness(a, b) == pytest.approx(closeness(b, a))


@given(a=WORDS)
def test_a_word_is_the_same_as_itself(a: str) -> None:
    assert similarity(a, a) == (1.0 if sound_key(a) else 0.0)


@pytest.mark.parametrize(("heard", "wanted", "expected"), [
    ("brave", "brave", 1.0), ("bwave", "brave", 0.925), ("brive", "brave", 0.75),  # start alike and end alike
    ("blah", "brave", 0.0),  # another last consonant: another word
    ("rave", "brave", 0.0), ("grave", "brave", 0.0),  # another first sound
    ("be", "bo", 0.0),  # a word of one or two sounds is close only to itself
    ("be", "bee", 1.0),  # the same sounds
    ("the", "he", 0.0),  # short words are close only to themselves
    ("", "", 0.0),
])
def test_closeness_needs_the_same_first_sound_and_the_same_last_consonant(heard: str, wanted: str, expected: float) -> None:
    assert closeness(heard, wanted) == pytest.approx(expected)


def test_a_swap_of_the_first_sound_or_the_last_consonant_children_make_is_still_close() -> None:
    assert closeness("wed", "red") == pytest.approx(0.9)  # /w/ for /r/ at the start
    assert closeness("tink", "think") == pytest.approx(0.925)
    assert closeness("bravu", "brave") == pytest.approx(0.94)  # a vowel after the last consonant is ignored
