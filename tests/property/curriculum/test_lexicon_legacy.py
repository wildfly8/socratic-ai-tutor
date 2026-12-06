"""Metamorphic and oracle properties of the withdrawn `socratic_ai_tutor.shared.lexicon.leaks` (003-curriculum T010, FR-CUR-1, CUR-D11).

Kept until the coordinator deletes `LeakSpec` and `leaks` (see `legacy_lexicon.py`); the properties of `states` are in `test_lexicon.py`.

Case and punctuation invariance; injecting a form, the spelling or a transliteration makes a text leak; an allow-pattern
context does not; more variants never remove a leak and more allow-patterns never add one; agreement with the independent
oracle of `oracles.py`; totality on arbitrary Unicode. The examples are in `tests/unit/shared/test_lexicon.py`.
"""

from __future__ import annotations

import dataclasses

from hypothesis import assume, given
from hypothesis import strategies as st

from socratic_ai_tutor.shared.lexicon import LeakSpec, has_hangul, leaks, normalize
from tests.property.curriculum.legacy_lexicon import (
    FAMILIES,
    KOREAN_SYLLABLES,
    NEUTRAL,
    NEUTRAL_KOREAN,
    STRICT_SEPARATORS,
    cases,
    leak_specs,
    oracle_leaks,
    pieces_for,
    texts_of,
)

CLEAN = (*NEUTRAL, *NEUTRAL_KOREAN)
SEPARATOR = st.sampled_from(STRICT_SEPARATORS)


def fields(spec: LeakSpec) -> dict:
    return {"lexeme": spec.lexeme, "variants": spec.variants, "allow_patterns": spec.allow_patterns,
            "transliterations": spec.transliterations}


# --- agreement with the independent oracle -----------------------------------------------------------------------------


@given(cases())
def test_leaks_agrees_with_the_independent_oracle(case: tuple[LeakSpec, str]) -> None:
    spec, text = case
    assert leaks(text, spec) is oracle_leaks(text, **fields(spec)), (spec, text)


@given(cases(strict=True))
def test_leaks_agrees_with_the_oracle_when_every_piece_is_a_separate_word(case: tuple[LeakSpec, str]) -> None:
    spec, text = case
    assert leaks(text, spec) is oracle_leaks(text, **fields(spec)), (spec, text)


# --- metamorphic: what does not change the verdict ---------------------------------------------------------------------


@given(cases())
def test_case_does_not_matter(case: tuple[LeakSpec, str]) -> None:
    spec, text = case
    verdict = leaks(text, spec)
    assert leaks(text.upper(), spec) is verdict and leaks(text.lower(), spec) is verdict
    assert leaks(text.swapcase(), spec) is verdict and leaks(text.title(), spec) is verdict


@st.composite
def reglued_texts(draw: st.DrawFn) -> tuple[LeakSpec, str, str]:
    """One list of pieces glued twice, by two different choices of (never empty, never alphanumeric) separators."""
    family, spec = draw(leak_specs())
    pieces = draw(st.lists(st.sampled_from(pieces_for(family, spec)), max_size=7))
    first = draw(st.lists(SEPARATOR, min_size=len(pieces), max_size=len(pieces)))
    second = draw(st.lists(SEPARATOR, min_size=len(pieces), max_size=len(pieces)))
    glue = lambda separators: "".join(piece + separator for piece, separator in zip(pieces, separators, strict=False))  # noqa: E731
    return spec, glue(first), glue(second)


@given(reglued_texts())
def test_replacing_every_separator_by_another_does_not_matter(drawn: tuple[LeakSpec, str, str]) -> None:
    spec, first, second = drawn
    assert leaks(first, spec) is leaks(second, spec)


@given(cases(), st.sampled_from(["", " ", "\n", "  ...  ", "!"]), st.sampled_from(["", " ", "\n", "  ...  ", "!"]))
def test_blanks_and_punctuation_around_a_text_do_not_matter(case: tuple[LeakSpec, str], before: str, after: str) -> None:
    spec, text = case
    assert leaks(before + text + after, spec) is leaks(text, spec)


@given(cases())
def test_the_normalized_text_gives_the_same_verdict(case: tuple[LeakSpec, str]) -> None:
    spec, text = case
    assert leaks(normalize(text), spec) is leaks(text, spec)
    assert normalize(normalize(text)) == normalize(text)


# --- metamorphic: what makes a text leak -------------------------------------------------------------------------------


@given(leak_specs(allow=False), st.data())
def test_injecting_a_form_as_a_whole_word_makes_any_text_leak(drawn, data: st.DataObject) -> None:
    _family, spec = drawn
    form = data.draw(st.sampled_from([spec.lexeme, *spec.variants]))
    before = data.draw(texts_of(CLEAN, strict=True))
    after = data.draw(texts_of(CLEAN, strict=True))
    separator, other = data.draw(SEPARATOR), data.draw(SEPARATOR)
    assert not leaks(before + after, spec)
    assert leaks(before + separator + data.draw(st.sampled_from([str, str.upper, str.title]))(form) + other + after, spec)


@given(leak_specs(allow=False), st.data())
def test_injecting_the_spelled_out_lexeme_makes_any_text_leak(drawn, data: st.DataObject) -> None:
    _family, spec = drawn
    letters = [ch for ch in spec.lexeme if ch.isalpha()]
    separators = data.draw(st.lists(SEPARATOR, min_size=len(letters), max_size=len(letters)))
    spelled = "".join(letter + separator for letter, separator in zip(letters, separators, strict=False))
    before = data.draw(texts_of(CLEAN, strict=True))
    after = data.draw(texts_of(CLEAN, strict=True))
    assert leaks(before + " " + spelled + " " + after, spec)


@given(leak_specs(allow=False), st.data())
def test_a_transliteration_at_the_start_of_a_korean_word_leaks_whatever_follows(drawn, data: st.DataObject) -> None:
    _family, spec = drawn
    assume(spec.transliterations)
    item = data.draw(st.sampled_from(spec.transliterations))
    word = item + data.draw(KOREAN_SYLLABLES)
    before = data.draw(texts_of(CLEAN, strict=True))
    after = data.draw(texts_of(CLEAN, strict=True))
    assert leaks(before + " " + word + " " + after, spec)
    assert not leaks(before + " " + after, spec)


@given(leak_specs(allow=False), st.data())
def test_a_transliteration_inside_a_longer_korean_word_does_not_leak(drawn, data: st.DataObject) -> None:
    _family, spec = drawn
    assume(spec.transliterations)
    prefix = data.draw(st.text(alphabet="아이", min_size=1, max_size=3))
    for item in spec.transliterations:
        assume(not any((prefix + item).startswith(other) for other in spec.transliterations))
    word = prefix + data.draw(st.sampled_from(spec.transliterations)) + data.draw(KOREAN_SYLLABLES)
    assert not leaks(word, spec) and not leaks("그 " + word + " 이", spec)


@given(st.sampled_from([f for f in FAMILIES if f.allow_patterns]), st.data())
def test_an_allow_pattern_in_a_clean_context_never_leaks(family, data: st.DataObject) -> None:
    spec = LeakSpec(family.lexeme, family.variants, family.allow_patterns, family.transliterations)
    phrase = data.draw(st.sampled_from(family.allow_patterns))
    before = data.draw(texts_of(CLEAN, strict=True))
    after = data.draw(texts_of(CLEAN, strict=True))
    text = before + " " + phrase + " " + after
    assert not leaks(text, spec)
    assert leaks(text, dataclasses.replace(spec, allow_patterns=()))  # it is the allow-pattern that exempts the phrase


# --- metamorphic: monotonicity -----------------------------------------------------------------------------------------


@given(cases(), st.data())
def test_more_variants_or_transliterations_never_remove_a_leak(case: tuple[LeakSpec, str], data: st.DataObject) -> None:
    spec, text = case
    family = next(f for f in FAMILIES if f.lexeme == spec.lexeme)
    wider = dataclasses.replace(
        spec,
        variants=tuple(dict.fromkeys(spec.variants + tuple(data.draw(st.lists(st.sampled_from(family.variants)))))),
        transliterations=tuple(dict.fromkeys(spec.transliterations + tuple(data.draw(st.lists(st.sampled_from(family.transliterations)))))),
    )
    if leaks(text, spec):
        assert leaks(text, wider)


@given(cases(), st.data())
def test_more_allow_patterns_never_add_a_leak(case: tuple[LeakSpec, str], data: st.DataObject) -> None:
    spec, text = case
    family = next(f for f in FAMILIES if f.lexeme == spec.lexeme)
    wider = dataclasses.replace(
        spec,
        allow_patterns=tuple(dict.fromkeys(spec.allow_patterns + tuple(data.draw(st.lists(st.sampled_from(family.allow_patterns or ("x y",))))))),
    )
    if not leaks(text, spec):
        assert not leaks(text, wider)


# --- totality ----------------------------------------------------------------------------------------------------------


@given(st.text(max_size=60), st.sampled_from(FAMILIES))
def test_any_text_gets_a_verdict_and_a_form_injected_after_it_leaks(text: str, family) -> None:
    spec = LeakSpec(family.lexeme, family.variants, (), family.transliterations)
    assert isinstance(leaks(text, spec), bool)
    assert leaks(text + " " + family.lexeme + " ", spec) and leaks(" " + family.lexeme + " " + text, spec)


@given(st.text(max_size=80))
def test_the_normalized_form_of_any_text_is_lower_case_clean_and_stable(text: str) -> None:
    folded = normalize(text)
    assert folded == folded.strip() and "  " not in folded
    assert folded == folded.casefold()
    assert normalize(folded) == folded
    assert isinstance(has_hangul(text), bool)


@given(st.characters(), st.sampled_from(FAMILIES))
def test_a_character_of_any_script_beside_a_word_does_not_hide_it(character: str, family) -> None:
    spec = LeakSpec(family.lexeme, family.variants, (), family.transliterations)
    assert leaks(family.lexeme + " " + character, spec) and leaks(character + " " + family.lexeme, spec)
    for item in family.transliterations:
        assert leaks(item + " " + character, spec) and leaks(character + " " + item, spec)


@given(st.characters(categories=["Cf", "Mn"]), st.sampled_from(FAMILIES), st.data())
def test_an_invisible_character_or_a_mark_inside_a_word_does_not_break_it(character: str, family, data: st.DataObject) -> None:
    spec = LeakSpec(family.lexeme, family.variants, (), family.transliterations)
    word = data.draw(st.sampled_from([family.lexeme, *family.variants, *family.transliterations]))
    at = data.draw(st.integers(0, len(word)))
    assert leaks(word[:at] + character + word[at:], spec)
