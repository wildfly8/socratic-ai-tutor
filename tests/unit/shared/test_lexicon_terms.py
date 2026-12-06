"""`TermSpec`, `states`, `covers` and `normalize`: the matcher of the Socratic redefinition (003-curriculum CUR-D16, FR-CUR-1, CUR-I2).

The coordinator wrote the first examples when the new API was added beside the withdrawn `LeakSpec` and `leaks` (2026-12-03); T103 of
`003-curriculum` extends them so that these tests alone carry the mutation score of the new names (`python3 tools/run_mutmut.py shared`
runs `tests/unit/shared` only): the words are invented ("valid", "modus ponens", "begging the question"), English only, no learner data.
The metamorphic and oracle properties are in `tests/property/curriculum/test_lexicon.py`.

What a text is read as: Unicode compatibility forms become plain letters, case is folded, combining marks and invisible format
characters go, and the text is cut into words (a run of letters or of digits; a change from Hangul to any other letter ends a word,
everything else only separates). A *form* is stated when its words occur as consecutive whole words; the principal form spelled out
letter by letter is stated too; a match wholly inside an allow-pattern does not count.
"""

from __future__ import annotations

import dataclasses
import unicodedata

import pytest

from socratic_ai_tutor.shared.lexicon import TermSpec, covers, normalize, states

VALID = TermSpec(("valid", "validity"), ("valid point",))
MODUS = TermSpec(("modus ponens", "mp"))


# --- states: forms as whole words -------------------------------------------------------------------------------------------


@pytest.mark.invariant("CUR-I2", "unit")
def test_a_form_is_stated_as_whole_words_whatever_the_case_and_punctuation() -> None:
    assert states("That argument is VALID.", VALID)
    assert states("the, validity; of it", VALID)
    assert not states("invalid", VALID)
    assert not states("validate it", VALID)


@pytest.mark.parametrize(
    "text",
    ["valid", "Valid!", "VALID", "(valid)", "a valid-looking one", "“valid”", "it is validity", "Is it valid?", "valid…", "valid's", "x valid y",
     "valid\nvalid", "\tvalid\t", "valid2", "2valid", "valid_ish", "a/valid/b", "valid—ish"],
)
def test_a_form_is_stated_whatever_surrounds_it_when_it_stands_as_whole_words(text: str) -> None:
    assert states(text, VALID)


@pytest.mark.parametrize(
    "text",
    ["", "   ", "!!! ... ???", "\n\t", "\N{ZERO WIDTH SPACE}", "123", "invalid", "validate", "validly", "unvalid", "avalid", "validd", "valids",
     "vali d", "val id", "a lid", "the argument is sound"],
)
def test_text_that_holds_no_form_as_a_whole_word_does_not_state_the_term(text: str) -> None:
    assert not states(text, VALID)


@pytest.mark.parametrize("text", ["validity", "Validity.", "of VALIDITY, then"])
def test_every_form_of_the_spec_counts_not_only_the_principal_one(text: str) -> None:
    assert states(text, VALID)
    assert not states(text, TermSpec(("valid",)))  # a form that is not listed is not stated


def test_a_phrase_form_is_consecutive_words_only() -> None:
    assert states("this is Modus   Ponens", MODUS)
    assert states("modus, ponens", MODUS) and states("modus-ponens", MODUS) and states("MODUS\nPONENS", MODUS)
    assert not states("modus then ponens", MODUS)
    assert not states("ponens modus", MODUS)
    assert not states("modus", MODUS) and not states("ponens", MODUS)
    assert not states("modus ponensx", MODUS) and not states("xmodus ponens", MODUS)


def test_an_alias_is_a_form_of_its_own() -> None:
    assert states("by MP we get q", MODUS)
    assert not states("an mps", MODUS)


def test_the_principal_form_spelled_out_is_stated() -> None:
    assert states("v-a-l-i-d", VALID)
    assert states("v a l i d", VALID)
    assert states("V.A.L.I.D!", VALID) and states("v_a_l_i_d", VALID) and states("v\nal\ni d", VALID) is False
    assert not states("v-a-l-i", VALID)
    assert not states("v-a-l", VALID)
    assert not states("d-i-l-a-v", VALID)
    assert VALID.spelled == "v a l i d"


def test_spelling_out_is_the_letters_of_the_principal_form_only() -> None:
    assert states("m-o-d-u-s p-o-n-e-n-s", MODUS)
    assert states("m o d u s p o n e n s", MODUS)
    assert not states("m-p", MODUS)  # an alias is not spelled out
    assert MODUS.spelled == "m o d u s p o n e n s"
    assert TermSpec(("a b", "valid")).spelled == "a b"
    assert not states("v-a-l-i-d", TermSpec(("a b", "valid")))


def test_the_letters_of_a_form_inside_a_longer_spelling_state_it_but_only_in_order() -> None:
    assert states("how to spell it: v-a-l-i-d-i-t-y", VALID)  # it spells valid on its way to validity
    assert states("x v a l i d", VALID) and states("v a l i d x", VALID)


def test_the_spelled_form_is_normalized_and_keeps_digits() -> None:
    assert TermSpec(("Mp3",)).spelled == "m p 3"
    assert TermSpec(("Ｖａｌｉｄ",)).spelled == "v a l i d"
    assert TermSpec(("o'clock",)).spelled == "o c l o c k"
    assert states("o-c-l-o-c-k", TermSpec(("o'clock",)))


def test_a_form_with_digits_is_stated_as_words() -> None:
    spec = TermSpec(("mp3", "modus 4"))
    assert states("a Mp3 file", spec) and states("mp 3", spec) and states("modus 4", spec)
    assert not states("mp 4", spec) and not states("mp30", spec)


# --- states: allow-patterns -------------------------------------------------------------------------------------------------


@pytest.mark.invariant("CUR-I2", "unit")
def test_a_match_wholly_inside_an_allow_pattern_does_not_count() -> None:
    assert not states("that is a valid point", VALID)
    assert states("that is a valid point and the argument is valid", VALID)


def test_an_allow_pattern_exempts_each_occurrence_separately() -> None:
    assert not states("valid point, valid point", VALID)
    assert states("valid point valid", VALID) and states("valid valid point", VALID)
    assert states("valid point of valid", VALID)
    assert not states("a VALID-POINT!", VALID)


def test_an_allow_pattern_must_cover_the_whole_match() -> None:
    narrow = TermSpec(("modus ponens",), ("modus",))
    assert states("modus ponens", narrow)  # the allowed phrase is only part of the match
    overlapping = TermSpec(("ice cream",), ("cream soda",))
    assert states("ice cream soda", overlapping)  # an overlap is not containment
    wide = TermSpec(("ice cream",), ("an ice cream soda",))
    assert not states("an ice cream soda", wide) and not states("AN ICE-CREAM SODA!", wide)
    assert states("ice cream soda", wide) and states("a nice ice cream", wide)


def test_an_allow_pattern_matches_whole_words_too() -> None:
    assert states("a valid pointer", VALID) and states("a valid pointed out", VALID)
    assert not states("avalid point", VALID)  # the pattern does not start a word there, and neither does the form
    assert states("a valid point valid pointer", VALID)


def test_an_allow_pattern_is_normalized_like_the_text() -> None:
    spec = TermSpec(("kind",), ("Kind-Of",))
    assert not states("kind of", spec) and not states("KIND  OF", spec) and states("kind", spec)


def test_an_allow_pattern_that_does_not_contain_the_form_changes_nothing() -> None:
    spec = TermSpec(("kind",), ("a pretty bird",))
    assert states("a pretty kind bird", spec)


def test_several_allow_patterns_each_exempt_their_own_occurrences() -> None:
    spec = TermSpec(("kind",), ("kind of", "kind regards"))
    assert not states("kind of, kind regards", spec)
    assert states("kind of, kind regards, kind", spec)
    assert not states("kind regards", spec) and not states("kind of", spec)


def test_an_allow_pattern_equal_to_the_form_exempts_it_altogether() -> None:
    assert not states("valid valid", TermSpec(("valid",), ("valid",)))


def test_the_allow_pattern_exempts_the_spelled_form_it_contains_too() -> None:
    spec = TermSpec(("valid",), ("v a l i d point",))
    assert not states("v-a-l-i-d point", spec)
    assert states("v-a-l-i-d", spec)


def test_occurrences_may_overlap() -> None:
    spec = TermSpec(("go go",), ("so go go",))
    assert not states("so go go", spec)
    assert states("so go go go", spec)  # the second "go go" overlaps the first, which the allow-pattern covers
    assert not states("go go go", TermSpec(("go go",), ("go go go",)))
    assert states("go go", spec) and states("go go so", spec)
    assert states("a a a", TermSpec(("a a",)))


# --- states: what the matcher reads ------------------------------------------------------------------------------------------


def test_compatibility_forms_marks_and_invisible_characters_are_folded() -> None:
    assert states("ｖａｌｉｄ", VALID)  # full-width letters
    assert states("va\N{ZERO WIDTH SPACE}lid", VALID)  # a zero-width space inside the word
    assert states("válid", VALID)  # an accent
    assert states("𝐯𝐚𝐥𝐢𝐝", VALID) and states("𝐕𝐀𝐋𝐈𝐃", VALID)  # bold, whatever its case
    assert states("ⓥⓐⓛⓘⓓ", VALID)
    assert states("val\N{SOFT HYPHEN}id", VALID) and states("\N{ZERO WIDTH NO-BREAK SPACE}valid", VALID)
    assert states("\N{COMBINING GREEK YPOGEGRAMMENI}valid", VALID)
    assert states("v\N{COMBINING ACUTE ACCENT}a\N{COMBINING ACUTE ACCENT}l\N{COMBINING ACUTE ACCENT}i\N{COMBINING ACUTE ACCENT}d", VALID)


def test_the_form_given_to_the_spec_is_normalized_like_the_text() -> None:
    assert states("valid", TermSpec(("VÁLID",)))
    assert states("v a l i d", TermSpec(("Ｖａｌｉｄ",)))
    assert states("modus ponens", TermSpec(("Modus-Ponens",)))
    assert states("béguin", TermSpec(("BÉGUIN",))) and states("beguin", TermSpec(("béguin",)))


def test_a_script_change_ends_a_word() -> None:
    assert states("valid는 뜻", VALID) and states("용감valid", VALID)
    assert states("valid2", VALID) and states("4valid4", VALID)
    assert not states("validx", VALID) and not states("xvalid", VALID)


def test_words_of_other_scripts_do_not_state_a_term_and_do_not_hide_it() -> None:
    assert not states("그래요 모두", VALID)
    assert states("valid 모두", VALID) and states("모두 valid", VALID)
    assert not states("ｖａｌ ｉｄ", VALID) and not states("vali\N{ZERO WIDTH SPACE} d", VALID)


def test_a_very_long_text_is_matched_and_states_the_term_at_the_end() -> None:
    text = "the little argument sat on the tree " * 3_000 + "valid"
    assert states(text, VALID)
    assert not states(text[:-5], VALID)


def test_states_returns_a_bool() -> None:
    assert states("valid", VALID) is True
    assert states("sound", VALID) is False


# --- covers ------------------------------------------------------------------------------------------------------------------


def test_covers_is_any_spec_of_the_element() -> None:
    accepts = [TermSpec(("soundness",)), VALID]
    assert covers("so it is sound only if valid", accepts)
    assert covers("soundness", accepts) and covers("valid", accepts)
    assert not covers("nothing of the kind", accepts)
    assert not covers("anything", [])
    assert not covers("", accepts)


def test_covers_reads_every_spec_not_only_the_first() -> None:
    accepts = (TermSpec(("alpha",)), TermSpec(("beta",)), TermSpec(("gamma",)))
    assert covers("only gamma here", accepts) and covers("only beta here", accepts) and covers("only alpha here", accepts)


def test_covers_takes_any_collection_of_specs() -> None:
    assert covers("valid", (VALID,)) and covers("valid", {VALID}) and covers("valid", iter([VALID])) and covers("valid", frozenset({VALID}))
    assert covers("valid", (spec for spec in [VALID]))
    assert covers("valid", [VALID]) is True and covers("sound", [VALID]) is False


def test_an_allow_pattern_applies_in_covers_too() -> None:
    assert not covers("a valid point", [VALID])
    assert covers("a valid point and valid", [VALID])


def test_covers_refuses_what_is_not_a_collection_of_specs() -> None:
    for bad in ("valid", VALID, 5, None):
        with pytest.raises(ValueError, match="^accepts is a collection of term specs, not one value$"):
            covers("valid", bad)  # type: ignore[arg-type]
    with pytest.raises(TypeError, match="^spec is a TermSpec$"):
        covers("valid", ["valid"])  # type: ignore[list-item]


def test_covers_checks_its_text_before_its_accepts() -> None:
    with pytest.raises(TypeError, match="^text is a string$"):
        covers(3, "not a collection")  # type: ignore[arg-type]


# --- wrong input -------------------------------------------------------------------------------------------------------------


@pytest.mark.parametrize("bad", [None, 5, b"valid", ["valid"], ("valid",)])
def test_a_text_that_is_not_a_string_is_refused_not_passed(bad: object) -> None:
    with pytest.raises(TypeError, match="^text is a string$"):
        states(bad, VALID)  # type: ignore[arg-type]
    with pytest.raises(TypeError, match="^text is a string$"):
        covers(bad, [VALID])  # type: ignore[arg-type]
    with pytest.raises(TypeError, match="^text is a string$"):
        normalize(bad)  # type: ignore[arg-type]


def test_a_spec_that_is_not_a_term_spec_is_refused() -> None:
    with pytest.raises(TypeError, match="^spec is a TermSpec$"):
        states("valid", "valid")  # type: ignore[arg-type]
    with pytest.raises(TypeError, match="^spec is a TermSpec$"):
        states("valid", None)  # type: ignore[arg-type]


# --- TermSpec ----------------------------------------------------------------------------------------------------------------


def test_a_term_spec_is_immutable_hashable_and_compared_by_value() -> None:
    twin = TermSpec(["valid", "validity"], ["valid point"])  # type: ignore[arg-type]
    assert twin == VALID and hash(twin) == hash(VALID) and len({twin, VALID}) == 1
    assert isinstance(twin.forms, tuple) and isinstance(twin.allow_patterns, tuple)
    with pytest.raises(dataclasses.FrozenInstanceError):
        VALID.forms = ("other",)  # type: ignore[misc]
    assert TermSpec(("valid",)) != TermSpec(("valid", "validity"))
    assert TermSpec(("valid", "validity")) != TermSpec(("validity", "valid"))  # the principal form is the first
    assert TermSpec(("valid",)) != TermSpec(("valid",), ("valid point",))
    assert dataclasses.replace(VALID, allow_patterns=("valid case",)).allow_patterns == ("valid case",)


def test_every_collection_given_to_a_term_spec_becomes_a_tuple() -> None:
    spec = TermSpec(["kind", "kinder"], ["kind of"])  # type: ignore[arg-type]
    assert (spec.forms, spec.allow_patterns) == (("kind", "kinder"), ("kind of",))
    assert hash(spec) == hash(TermSpec(("kind", "kinder"), ("kind of",)))
    assert TermSpec(iter(["kind"])).forms == ("kind",)  # type: ignore[arg-type]
    assert TermSpec(form for form in ["kind", "kinder"]).forms == ("kind", "kinder")  # type: ignore[arg-type]
    assert TermSpec(("kind",), (pattern for pattern in ["kind of"])).allow_patterns == ("kind of",)  # type: ignore[arg-type]


def test_a_term_spec_keeps_its_forms_as_given_and_in_order() -> None:
    spec = TermSpec(("Valid", "VALIDITY", "validly"))
    assert spec.forms == ("Valid", "VALIDITY", "validly")


def test_a_term_spec_defaults_to_no_allow_pattern() -> None:
    assert TermSpec(("valid",)).allow_patterns == ()


def test_positional_arguments_follow_the_contract_order() -> None:
    spec = TermSpec(("kind", "kinder"), ("kind of",))
    assert (spec.forms, spec.allow_patterns) == (("kind", "kinder"), ("kind of",))


@pytest.mark.parametrize(
    ("build", "message"),
    [
        (lambda: TermSpec(()), "a term has at least one form"),
        (lambda: TermSpec([]), "a term has at least one form"),  # type: ignore[arg-type]
        (lambda: TermSpec(("",)), "a form is an English word or phrase with at least one letter"),
        (lambda: TermSpec(("   ",)), "a form is an English word or phrase with at least one letter"),
        (lambda: TermSpec(("!!!",)), "a form is an English word or phrase with at least one letter"),
        (lambda: TermSpec(("123",)), "a form is an English word or phrase with at least one letter"),
        (lambda: TermSpec((3,)), "a form is an English word or phrase with at least one letter"),  # type: ignore[arg-type]
        (lambda: TermSpec((None,)), "a form is an English word or phrase with at least one letter"),  # type: ignore[arg-type]
        (lambda: TermSpec(("모두",)), "a form is an English word or phrase with at least one letter"),
        (lambda: TermSpec(("valid", "모두")), "a form is an English word or phrase with at least one letter"),
        (lambda: TermSpec(("valid 모두",)), "a form is an English word or phrase with at least one letter"),
        (lambda: TermSpec(("valid모두",)), "a form is an English word or phrase with at least one letter"),
        (lambda: TermSpec(("valid", "")), "a form is an English word or phrase with at least one letter"),
        (lambda: TermSpec("valid"), "forms is a collection of strings, not one string"),  # type: ignore[arg-type]
        (lambda: TermSpec(5), "forms is a collection of strings, not one string"),  # type: ignore[arg-type]
        (lambda: TermSpec(None), "forms is a collection of strings, not one string"),  # type: ignore[arg-type]
        (lambda: TermSpec(("valid",), ("",)), "an allow-pattern is a word or phrase"),
        (lambda: TermSpec(("valid",), ("!!!",)), "an allow-pattern is a word or phrase"),
        (lambda: TermSpec(("valid",), (3,)), "an allow-pattern is a word or phrase"),  # type: ignore[arg-type]
        (lambda: TermSpec(("valid",), ("valid point", "")), "an allow-pattern is a word or phrase"),
        (lambda: TermSpec(("valid",), "valid point"), "allow_patterns is a collection of strings, not one string"),  # type: ignore[arg-type]
        (lambda: TermSpec(("valid",), 5), "allow_patterns is a collection of strings, not one string"),  # type: ignore[arg-type]
    ],
)
def test_an_invalid_term_spec_cannot_be_built(build, message: str) -> None:
    with pytest.raises(ValueError, match=f"^{message}$"):
        build()


def test_a_digit_among_the_letters_is_fine_and_an_allow_pattern_needs_no_letter() -> None:
    assert states("the 7th time", TermSpec(("seventh", "7th")))
    assert TermSpec(("mp3",)).forms == ("mp3",)
    assert TermSpec(("valid",), ("7",)).allow_patterns == ("7",)  # a pattern needs a word, a number is one
    assert not states("valid 7", TermSpec(("valid 7",), ("valid 7",)))
    with pytest.raises(ValueError, match="at least one letter"):
        TermSpec(("7",))  # a form needs a letter; only an allow-pattern may be a number


def test_a_hangul_allow_pattern_is_not_refused_but_it_never_matches_english() -> None:
    spec = TermSpec(("valid",), ("모두",))
    assert states("valid", spec)


def test_a_form_may_be_a_phrase_with_punctuation() -> None:
    spec = TermSpec(("o'clock",))
    assert states("It is one o'clock", spec) and states("o clock", spec) and states("O’CLOCK", spec)
    assert not states("oclock", spec)
    assert TermSpec(("non-sequitur",)).forms == ("non-sequitur",)
    assert states("a non sequitur", TermSpec(("non-sequitur",)))


# --- normalize ---------------------------------------------------------------------------------------------------------------


def test_normalize_gives_the_words_lower_case_one_space_apart() -> None:
    assert normalize("  The  Arrow, flies! ") == "the arrow flies"


def test_normalize_is_nfkc_case_folded_with_one_space_between_words() -> None:
    assert normalize("  Ｖalid!! ") == "valid"
    assert normalize("v-a  l.i,d") == "v a l i d"
    assert normalize("STRASSE") == normalize("straße") == "strasse"
    assert normalize("va\N{ZERO WIDTH SPACE}lid\N{SOFT HYPHEN}") == "valid"
    assert normalize("") == "" and normalize("...") == ""
    assert normalize("valid는") == "valid 는"  # a script change ends a word
    assert normalize("valid2") == "valid 2"
    assert normalize("o'clock") == "o clock"
    assert normalize("𝐁𝐑𝐀𝐕𝐄 ⓑⓡⓐⓥⓔ ｂｒａｖｅ") == "brave brave brave"
    assert normalize("Ｃａｆé") == "cafe" and normalize("cafe\N{COMBINING ACUTE ACCENT}") == "cafe"
    assert normalize("a_b") == "a b" and normalize("a1b") == "a 1 b" and normalize("12 34") == "12 34"


def test_normalize_is_idempotent_on_its_examples() -> None:
    for text in ("  Ｖalid!! ", "v-a  l.i,d", "valid는 2개", "ICE-Cream", "𝐁𝐑𝐀𝐕𝐄", "stra\N{LATIN SMALL LETTER SHARP S}e"):
        assert normalize(normalize(text)) == normalize(text)


def test_normalize_of_a_decomposed_text_is_the_composed_one() -> None:
    assert normalize(unicodedata.normalize("NFD", "한국어")) == "한국어"
    assert normalize(unicodedata.normalize("NFD", "ÉCOLE")) == "ecole"
