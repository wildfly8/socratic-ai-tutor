"""Keyterms: the words a vendor may be biased toward (006-voice FR-VOX-3, VOX-D4), and the honesty of `biased`."""

from __future__ import annotations

import re

import pytest
from hypothesis import given
from hypothesis import strategies as st

from socratic_ai_tutor.voice.domain.recognition import (
    MAX_KEYTERM_CHARS,
    MAX_KEYTERMS,
    Recognition,
    RecognitionStatus,
    keyterms_of,
)


def exactly(text: str) -> str:
    return "^" + re.escape(text) + "$"


def test_keyterms_are_trimmed_deduplicated_and_kept_in_order() -> None:
    assert keyterms_of(["  brave ", "brain", "brave", "용감한"]) == ("brave", "brain", "용감한")
    assert keyterms_of([]) == () and keyterms_of(()) == ()


def test_the_limits_are_exactly_fifty_terms_of_a_hundred_characters() -> None:
    assert len(keyterms_of([f"t{i}" for i in range(MAX_KEYTERMS)])) == 50
    assert keyterms_of(["x" * MAX_KEYTERM_CHARS]) == ("x" * 100,)
    with pytest.raises(ValueError, match=exactly("at most 50 keyterms")):
        keyterms_of([f"t{i}" for i in range(MAX_KEYTERMS + 1)])
    with pytest.raises(ValueError, match=exactly("a keyterm is a non-empty string of at most 100 characters")):
        keyterms_of(["x" * (MAX_KEYTERM_CHARS + 1)])


@pytest.mark.parametrize("bad", ["", "   ", None, 5, b"brave"])
def test_a_keyterm_is_a_non_empty_string(bad: object) -> None:
    with pytest.raises(ValueError, match=exactly("a keyterm is a non-empty string of at most 100 characters")):
        keyterms_of(["brave", bad])  # type: ignore[list-item]


def test_a_bare_string_is_not_a_list_of_terms() -> None:
    with pytest.raises(ValueError, match=exactly("keyterms are a list of strings")):
        keyterms_of("brave")  # type: ignore[arg-type]


@given(st.lists(st.text(min_size=1, max_size=20).filter(lambda t: t.strip()), max_size=60))
def test_property_keyterms_of_is_idempotent_and_bounded(terms: list[str]) -> None:
    try:
        once = keyterms_of(terms)
    except ValueError:
        assert len({t.strip() for t in terms}) > MAX_KEYTERMS or len(terms) > MAX_KEYTERMS or any(len(t.strip()) > 100 for t in terms)
        return
    assert keyterms_of(once) == once and len(once) <= MAX_KEYTERMS and len(set(once)) == len(once)


def test_a_recognition_says_whether_the_vendor_applied_the_keyterms() -> None:
    assert Recognition(RecognitionStatus.NO_MATCH, (), "en-US").biased is False
    assert Recognition(RecognitionStatus.NO_MATCH, (), "en-US", biased=True).biased is True
