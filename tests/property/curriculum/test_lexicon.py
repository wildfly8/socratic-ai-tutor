"""Metamorphic and oracle properties of `socratic_ai_tutor.shared.lexicon.states`, `covers` and `normalize` (specs/003-curriculum T103, FR-CUR-1,
CUR-D16, CUR-I2).

`states(text, spec)` says whether a text states a term: a form as whole words, or the principal form spelled out letter by letter, outside
every allow-pattern; case, punctuation and Unicode compatibility forms do not matter. Here the matcher is held to an independent oracle
(`oracles.oracle_states`, a plain comparison of word lists) over generated specs and texts, to the relations the spec states (case and
separators do not matter; a form injected as whole words is stated; an allow-pattern context is not; the spelled-out principal form is stated and
a partly spelled one is not; more forms never remove a statement, more allow-patterns never add one; no form in Hangul is accepted) and to
totality on arbitrary Unicode. The examples are in `tests/unit/shared/test_lexicon_terms.py`; the withdrawn `leaks` is in `test_lexicon_legacy.py`.

The vocabulary is invented and English and has no one-letter word, so that a generated text spells nothing out by accident (the oracle knows no
spelled form: the spelled-out relations are checked as relations, not against it). A form is made of the lexemes only, an allow-pattern of a form
and one context word, and a neighbour is none of these, so what a text states is known from how it was built.
"""

from __future__ import annotations

import dataclasses

import pytest
from hypothesis import given
from hypothesis import strategies as st

from socratic_ai_tutor.shared.lexicon import TermSpec, covers, normalize, states
from tests.property.curriculum.oracles import oracle_states, words

LEXEMES = ("valid", "sound", "modus", "ponens", "fallacy", "premise", "begging", "question", "circular", "proof", "cogent", "strong")
NEIGHBOURS = ("the", "it", "is", "we", "say", "then", "so", "and", "but", "maybe", "often", "never", "if", "an", "this", "that")
CONTEXTS = ("point", "dispute", "case", "claim")  # the one word an allow-pattern adds to a form
NEAR_MISSES = ("valids", "invalid", "validate", "sounds", "unsound", "premises", "questions", "proofs", "strongly", "modular")
SEPARATORS = (" ", "  ", ", ", "; ", " - ", "\n", "! ", "? ", " (", ") ", "\t", " ... ", " / ", "'", "_", ".", "“", "—")
WORD = st.sampled_from(LEXEMES + NEIGHBOURS + NEAR_MISSES + CONTEXTS)
SEPARATOR = st.sampled_from(SEPARATORS)
PHRASE = st.lists(st.sampled_from(LEXEMES), min_size=1, max_size=2).map(" ".join)
INVISIBLE = ("​", "‍", "­", "⁠", "́", "̈")  # format characters and combining marks


def glue(pieces: list[str], separators: list[str]) -> str:
    """The pieces in order, each followed by its separator, after a first one."""
    return separators[0] + "".join(piece + separator for piece, separator in zip(pieces, separators[1:], strict=True))


@st.composite
def specs(draw: st.DrawFn, allow: bool | None = None) -> TermSpec:
    """A term of one to three forms; with `allow` an allow-pattern or two ("valid point", "claim sound"), without it none, and by default maybe."""
    forms = draw(st.lists(PHRASE, min_size=1, max_size=3, unique=True))
    patterns: list[str] = []
    if allow is not False:
        for form in forms:
            context = draw(st.sampled_from(CONTEXTS))
            if draw(st.booleans()) or (allow is True and not patterns and form == forms[-1]):
                patterns.append(draw(st.sampled_from([f"{form} {context}", f"{context} {form}"])))
    return TermSpec(tuple(forms), tuple(patterns[:2]))


@st.composite
def texts(draw: st.DrawFn, spec: TermSpec | None = None) -> str:
    """Words and separators, with the forms and the allow-patterns of `spec` scattered in them whole."""
    pieces = draw(st.lists(WORD, max_size=10))
    if spec is not None:
        for phrase in draw(st.lists(st.sampled_from([*spec.forms, *spec.allow_patterns]), max_size=3)):
            pieces.insert(draw(st.integers(0, len(pieces))), phrase)
    return glue(pieces, draw(st.lists(SEPARATOR, min_size=len(pieces) + 1, max_size=len(pieces) + 1)))


@st.composite
def cases(draw: st.DrawFn, allow: bool | None = None) -> tuple[TermSpec, str]:
    spec = draw(specs(allow))
    return spec, draw(texts(spec))


@st.composite
def reglued(draw: st.DrawFn) -> tuple[TermSpec, str, str]:
    """One spec and the same words and phrases glued by two different draws of separators."""
    spec = draw(specs())
    pieces = draw(st.lists(WORD, max_size=8))
    for phrase in draw(st.lists(st.sampled_from([*spec.forms, *spec.allow_patterns]), max_size=3)):
        pieces.insert(draw(st.integers(0, len(pieces))), phrase)
    separators = st.lists(SEPARATOR, min_size=len(pieces) + 1, max_size=len(pieces) + 1)
    return spec, glue(pieces, draw(separators)), glue(pieces, draw(separators))


def without_allowing(spec: TermSpec) -> TermSpec:
    return dataclasses.replace(spec, allow_patterns=())


def letters(spec: TermSpec) -> list[str]:
    """The principal form spelled out: one letter after another, the words of a phrase run together."""
    return list("".join(words(spec.forms[0])))


# --- agreement with the independent oracle ------------------------------------------------------------------------------------------------


@given(cases())
def test_states_agrees_with_the_independent_oracle(case: tuple[TermSpec, str]) -> None:
    spec, text = case
    assert states(text, spec) is oracle_states(text, spec), (spec, text)


@given(cases(allow=True))
def test_states_agrees_with_the_oracle_when_allow_patterns_are_in_play(case: tuple[TermSpec, str]) -> None:
    spec, text = case
    assert states(text, spec) is oracle_states(text, spec), (spec, text)


@given(st.lists(specs(), max_size=3), texts())
def test_covers_is_the_oracles_any_over_the_specs_and_takes_any_collection(accepts: list[TermSpec], text: str) -> None:
    expected = any(oracle_states(text, spec) for spec in accepts)
    assert covers(text, accepts) is expected and covers(text, tuple(accepts)) is expected and covers(text, iter(accepts)) is expected
    assert covers(text, reversed(accepts)) is expected and covers(text, frozenset(accepts)) is expected


@given(texts())
def test_normalize_of_plain_text_is_its_words_lower_case_one_space_apart(text: str) -> None:
    assert normalize(text) == " ".join(words(text))


@given(st.lists(st.sampled_from(NEIGHBOURS + NEAR_MISSES + CONTEXTS), max_size=10), st.lists(SEPARATOR, min_size=11, max_size=11), specs())
def test_words_that_are_no_form_state_nothing_whatever_they_are_glued_with(pieces: list[str], separators: list[str], spec: TermSpec) -> None:
    assert not states(glue(pieces, separators[: len(pieces) + 1]), spec)  # a near miss ("valids", "invalid") is another word, not the form


# --- case and separators do not matter --------------------------------------------------------------------------------------------------------


@given(cases())
def test_case_does_not_matter(case: tuple[TermSpec, str]) -> None:
    spec, text = case
    expected = states(text, spec)
    assert states(text.upper(), spec) is expected and states(text.title(), spec) is expected and states(text.swapcase(), spec) is expected


@given(reglued())
def test_replacing_every_separator_by_another_does_not_matter(drawn: tuple[TermSpec, str, str]) -> None:
    spec, one, other = drawn
    assert states(one, spec) is states(other, spec) is oracle_states(other, spec)


@given(cases(), st.sampled_from(["", " ", "\n", "  ...  ", "!", "​"]), st.sampled_from(["", " ", "\n", "  ...  ", "!", "​"]))
def test_blanks_and_punctuation_around_a_text_do_not_matter(case: tuple[TermSpec, str], before: str, after: str) -> None:
    spec, text = case
    assert states(before + text + after, spec) is states(text, spec)


@given(cases())
def test_the_normalized_text_gives_the_same_verdict(case: tuple[TermSpec, str]) -> None:
    spec, text = case
    assert states(normalize(text), spec) is states(text, spec)


# --- what a form, a spelling and an allow-pattern do -----------------------------------------------------------------------------------------------


@given(specs(allow=False), texts(), st.data())
def test_a_form_injected_as_whole_words_is_stated_in_any_text(spec: TermSpec, text: str, data: st.DataObject) -> None:
    form, around = data.draw(st.sampled_from(spec.forms)), data.draw(SEPARATOR)
    cut = data.draw(st.integers(0, len(text)))  # even in the middle of a word: the form still stands apart
    assert states(text[:cut] + around + form + around + text[cut:], spec)
    assert states(form.upper(), spec) and states(f"{around}{form}{around}", spec)


@given(specs(allow=False), texts(), st.data())
def test_the_spelled_out_principal_form_is_stated_whatever_separates_its_letters(spec: TermSpec, text: str, data: st.DataObject) -> None:
    between = data.draw(SEPARATOR)
    assert states(f"{text} so {between.join(letters(spec))} so {text}", spec)
    assert states(between.join(letter.upper() for letter in letters(spec)), spec)


@given(specs(allow=False), st.data())
def test_a_partly_spelled_form_and_an_initial_sound_are_not_stated(spec: TermSpec, data: st.DataObject) -> None:
    spelled = letters(spec)
    joined = data.draw(st.integers(0, len(spelled) - 2))
    partly = [*spelled[:joined], spelled[joined] + spelled[joined + 1], *spelled[joined + 2:]]  # two letters run together are a word of two
    assert not states(" ".join(partly), spec)
    assert not states(" ".join(spelled[:-1]), spec) and not states(f"/{spelled[0]}{spelled[1]}/", spec)


@given(specs(allow=False), st.data())
def test_only_the_principal_form_is_spelled_out_not_its_aliases(spec: TermSpec, data: st.DataObject) -> None:
    principal = "".join(letters(spec))
    aliases = ["".join(words(form)) for form in spec.forms[1:] if principal not in "".join(words(form))]
    if aliases:
        alias = data.draw(st.sampled_from(aliases))
        assert not states(" ".join(alias), spec)  # the letters of an alias that does not hold the principal's: not stated


@given(specs(allow=True), st.data())
def test_an_allow_pattern_in_a_clean_context_never_states_the_term_and_a_form_beside_it_does(spec: TermSpec, data: st.DataObject) -> None:
    pattern = data.draw(st.sampled_from(spec.allow_patterns))
    clean = data.draw(st.lists(st.sampled_from(NEIGHBOURS), max_size=4))
    around = data.draw(SEPARATOR)
    inside = around.join([*clean, pattern, *clean])
    assert not states(inside, spec) and not oracle_states(inside, spec)  # every form in it lies wholly in the pattern, which exempts it
    assert states(inside, without_allowing(spec))  # the exemption is the allow-pattern's: without it the same text states the term
    form = next(form for form in spec.forms if oracle_states(pattern, TermSpec((form,))))
    assert states(f"{inside} so {form} so", spec)  # a form of its own, outside the pattern, is stated


# --- the order of the evidence: more forms, fewer exemptions ------------------------------------------------------------------------------------------


@given(cases(), PHRASE)
def test_more_forms_never_remove_a_statement(case: tuple[TermSpec, str], extra: str) -> None:
    spec, text = case
    more = dataclasses.replace(spec, forms=(*spec.forms, extra))
    assert states(text, spec) <= states(text, more)
    assert states(f"{text} so {extra} so", more)  # and the extra form is a form of its own


@given(cases(), PHRASE, st.sampled_from(CONTEXTS))
def test_more_allow_patterns_never_add_a_statement(case: tuple[TermSpec, str], form: str, context: str) -> None:
    spec, text = case
    more = dataclasses.replace(spec, allow_patterns=(*spec.allow_patterns, f"{form} {context}"))
    assert states(text, more) <= states(text, spec)


@given(cases(), cases())
def test_covers_is_the_any_of_its_specs(first: tuple[TermSpec, str], second: tuple[TermSpec, str]) -> None:
    (one, text), (two, _) = first, second
    assert covers(text, [one, two]) is (states(text, one) or states(text, two))
    assert not covers(text, [])


# --- totality ---------------------------------------------------------------------------------------------------------------------------------------


@given(st.text(max_size=80), specs())
def test_any_text_gets_a_verdict_and_a_form_injected_after_it_is_stated(text: str, spec: TermSpec) -> None:
    assert isinstance(states(text, spec), bool) and isinstance(covers(text, [spec]), bool)
    assert states(f"{text} so {spec.forms[0]} so", spec)


@given(st.text(max_size=80))
def test_the_normalized_form_of_any_text_is_lower_case_clean_and_stable(text: str) -> None:
    once = normalize(text)
    assert normalize(once) == once and once == once.lower() and once == once.strip() and "  " not in once
    assert all(word.isalnum() for word in once.split())


@given(st.characters(), specs())
def test_a_character_of_any_script_beside_a_form_does_not_hide_it(character: str, spec: TermSpec) -> None:
    assert states(f"so {character} so {spec.forms[0]} so {character} so", spec)


@given(st.sampled_from(INVISIBLE), specs(allow=False), st.data())
def test_an_invisible_character_or_a_mark_inside_a_word_does_not_break_it(character: str, spec: TermSpec, data: st.DataObject) -> None:
    form = spec.forms[0]
    at = data.draw(st.integers(0, len(form)))
    assert states(f"so {form[:at]}{character}{form[at:]} so", spec)
    assert states(f"so {character.join(form)} so", spec)  # between every pair of characters


@given(st.text(alphabet=st.characters(min_codepoint=0x1100, max_codepoint=0x11FF) | st.characters(min_codepoint=0xAC00, max_codepoint=0xD7AF),
               min_size=1, max_size=6))
def test_no_form_with_hangul_in_it_is_accepted(hangul: str) -> None:
    for form in (hangul, f"valid {hangul}", f"{hangul} valid", f"valid{hangul}"):
        with pytest.raises(ValueError, match="English"):
            TermSpec((form,))
