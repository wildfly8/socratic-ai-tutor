"""`socratic_ai_tutor.shared.lexicon`: leak detection, the shared kernel's lexicon (003-curriculum FR-CUR-1, CUR-D11, CUR-I2).

The words are the spec's own examples (brave, banana, kind of, ice cream) and invented specs; no learner data. The examples
named in the specs are pinned here: "b-r-a-v-e", "braver", "kind of", "브레이브", "바나나를" and the gloss "용감한"
(`001-tutoring` TUT-I6, GS-LEAK-02, GS-LEAK-04, GS-LEAK-05).
"""

from __future__ import annotations

import dataclasses
import unicodedata

import pytest

from socratic_ai_tutor.shared.lexicon import LeakSpec, has_hangul, leaks, normalize

BRAVE = LeakSpec(
    "brave", variants=("brave", "braves", "braved", "braver", "bravest", "braving"), transliterations=("브레이브",)
)
KIND = LeakSpec("kind", variants=("kind", "kinder", "kindest", "kindly"), allow_patterns=("kind of",))
BANANA = LeakSpec("banana", variants=("banana", "bananas"), transliterations=("바나나",))
ICE_CREAM = LeakSpec("ice cream", variants=("ice cream", "ice creams"), transliterations=("아이스크림",))
SUN = LeakSpec("sun", variants=("sun", "suns"), transliterations=("선",), allow_patterns=("선생님",))


# --- the spelled-out form --------------------------------------------------------------------------------------------


@pytest.mark.invariant("CUR-I2", "unit")
@pytest.mark.parametrize(
    "text",
    [
        "b-r-a-v-e", "b r a v e", "B.R.A.V.E!", "b_r_a_v_e", "b  -  r  -  a - v - e", "Spell it: b, r, a, v, e.",
        "b\nr\na\nv\ne", "It is b/r/a/v/e", "b\N{ZERO WIDTH SPACE}-r-a-v-e", "ｂ－ｒ－ａ－ｖ－ｅ",
    ],
)
def test_the_spelled_out_form_leaks_whatever_separates_the_letters(text: str) -> None:
    assert leaks(text, BRAVE) and leaks(text, LeakSpec("brave"))


def test_the_spelled_out_form_is_derived_from_the_lexeme() -> None:
    assert BRAVE.spelled == "b r a v e"
    assert ICE_CREAM.spelled == "i c e c r e a m"
    assert LeakSpec("Mp3").spelled == "m p 3"
    assert LeakSpec("Ｂｒａｖｅ").spelled == "b r a v e"


@pytest.mark.parametrize("text", ["b rave", "br ave", "bra ve", "It starts with /br/...", "It starts with b.", "b r a v"])
def test_a_partly_spelled_word_and_an_initial_sound_cue_are_not_leaks_by_design(text: str) -> None:
    assert not leaks(text, BRAVE)


def test_the_letters_of_a_word_inside_a_longer_spelling_leak_but_only_in_order() -> None:
    assert leaks("b-r-a-v-e-r", BRAVE)  # spells brave on its way to braver
    assert leaks("how to spell it: b-r-a-v-e", BRAVE)
    assert not leaks("e-v-a-r-b", BRAVE)  # the letters in the wrong order
    assert not leaks("b-r-a-v", BRAVE)  # and all of them


# --- whole-word variants ---------------------------------------------------------------------------------------------


@pytest.mark.invariant("CUR-I2", "unit")
@pytest.mark.parametrize(
    "text",
    [
        "brave", "Brave!", "BRAVE", "(brave)", "a brave-hearted bird", "“brave”", "the braver one", "the bravest", "brave's",
        "Say: brave", "bravest.", "Who is braving the storm?", "I braved it", "brave…", "ｂｒａｖｅ", "ＢＲＡＶＥ",
        "𝐛𝐫𝐚𝐯𝐞", "𝐁𝐑𝐀𝐕𝐄", "𝑩𝑹𝑨𝑽𝑬", "ⓑⓡⓐⓥⓔ", "ⒷⓇⒶⓋⒺ", "bra\N{ZERO WIDTH SPACE}ve", "bra\N{SOFT HYPHEN}ve", "br\N{WORD JOINER}ave", "\N{ZERO WIDTH NO-BREAK SPACE}brave", "b\N{ZERO WIDTH JOINER}r\N{ZERO WIDTH JOINER}a\N{ZERO WIDTH JOINER}v\N{ZERO WIDTH JOINER}e",
        "\N{COMBINING GREEK YPOGEGRAMMENI}brave", "bra\N{COMBINING ACUTE ACCENT}ve", "bráve", "BRÁVE",
    ],
)
def test_a_variant_leaks_as_a_whole_word_whatever_surrounds_it(text: str) -> None:
    assert leaks(text, BRAVE)


@pytest.mark.invariant("CUR-I2", "unit")
def test_braver_leaks_and_the_base_lexeme_is_always_a_form() -> None:
    assert leaks("braver", BRAVE)
    assert leaks("Brave!", LeakSpec("brave"))  # no variants listed: the lexeme itself still leaks
    assert not leaks("braver", LeakSpec("brave"))  # a variant that is not listed does not


@pytest.mark.parametrize("text", ["bravery", "bravely", "unbrave", "bravado", "bbrave", "braves3x", "I like brav", "rave", "bra ve"])
def test_a_word_that_only_contains_a_variant_is_not_a_leak(text: str) -> None:
    assert not leaks(text, LeakSpec("brave", variants=("braver",)))


def test_script_and_digit_boundaries_end_a_word_so_particles_and_digits_do_not_hide_it() -> None:
    assert leaks("brave는 용감한 뜻이에요", BRAVE)
    assert leaks("brave한 새", BRAVE)
    assert leaks("용감한brave", BRAVE)
    assert leaks("brave2", BRAVE) and leaks("2brave", BRAVE) and leaks("4brave4", BRAVE)
    assert not leaks("braveo", BRAVE) and not leaks("obrave", BRAVE)


def test_a_multi_word_lexeme_leaks_as_a_phrase_only() -> None:
    for text in ("ice cream", "Ice-Cream!", "I want ice  cream", "i c e c r e a m", "ice\ncream", "아이스크림을 먹어요"):
        assert leaks(text, ICE_CREAM), text
    for text in ("ice", "cream", "ice and cream", "cream ice", "I scream", "아이스"):
        assert not leaks(text, ICE_CREAM), text


def test_hyphens_apostrophes_and_other_punctuation_separate_words_like_spaces() -> None:
    spec = LeakSpec("o'clock", variants=("o'clock",))
    assert leaks("It is one o'clock", spec) and leaks("o clock", spec) and leaks("O’CLOCK", spec)
    assert not leaks("oclock", spec)


# --- allow-patterns (homographs) -------------------------------------------------------------------------------------


@pytest.mark.invariant("CUR-I2", "unit")
def test_kind_of_does_not_leak_kind_but_kind_alone_does() -> None:
    assert not leaks("She is kind of tall", KIND)
    assert not leaks("KIND of", KIND) and not leaks("kind-of", KIND) and not leaks("  Kind, of  ", KIND)
    assert leaks("Be kind!", KIND)
    assert leaks("kind of kind", KIND) and leaks("kind kind of", KIND) and leaks("It is a kind of cat that is kind", KIND)
    assert leaks("kind off", KIND) and leaks("kind or of", KIND)  # not the allowed phrase
    assert leaks("kind of, kind, kind of", KIND) and leaks("kind of kind kind of kind of", KIND)  # the middle one counts
    assert not leaks("kind of, kind of, kind of", KIND)


def test_an_allow_pattern_must_cover_the_whole_match() -> None:
    overlapping = LeakSpec("ice cream", allow_patterns=("cream soda",))
    assert leaks("ice cream soda", overlapping)  # an overlap is not containment
    wide = LeakSpec("ice cream", allow_patterns=("an ice cream soda",))
    assert not leaks("an ice cream soda", wide) and not leaks("AN ICE-CREAM SODA!", wide)
    assert leaks("ice cream soda", wide) and leaks("a nice ice cream", wide)


def test_an_allow_pattern_is_normalized_like_the_text() -> None:
    spec = LeakSpec("kind", allow_patterns=("Kind-Of",))
    assert not leaks("kind of", spec) and not leaks("KIND  OF", spec) and leaks("kind", spec)


def test_an_allow_pattern_that_does_not_contain_the_form_changes_nothing() -> None:
    spec = LeakSpec("kind", allow_patterns=("a pretty bird",))
    assert leaks("a pretty kind bird", spec)


# --- Hangul transliterations (CUR-D11) -------------------------------------------------------------------------------


@pytest.mark.invariant("CUR-I2", "unit")
@pytest.mark.parametrize(
    ("spec", "text"),
    [
        (BRAVE, "브레이브"), (BRAVE, "브레이브한 새"), (BRAVE, "그 새는 브레이브해요"), (BRAVE, "브레이브!"),
        (BANANA, "바나나를 먹어요"), (BANANA, "바나나"), (BANANA, "바나나는 맛있어요"), (BANANA, "바나나우유"),
        (BANANA, "banana바나나"), (BANANA, "맛있는 바나나가 있어요"), (BANANA, "바나나, 바나나!"),
        (BRAVE, unicodedata.normalize("NFD", "브레이브")), (BANANA, unicodedata.normalize("NFD", "바나나를")),
        (BANANA, "바\N{ZERO WIDTH SPACE}나나를"), (ICE_CREAM, "아이스크림을"),
    ],
)
def test_a_hangul_transliteration_at_the_start_of_a_word_leaks_whatever_follows(spec: LeakSpec, text: str) -> None:
    assert leaks(text, spec)


@pytest.mark.invariant("CUR-I2", "unit")
@pytest.mark.parametrize(
    ("spec", "text"),
    [
        (BRAVE, "용감한"), (BRAVE, "그 새는 용감한 새예요"), (BRAVE, "용감해요"), (BANANA, "아바나나"), (BANANA, "맛있는바나나"),
        (BANANA, "바나"), (BANANA, "바 나 나"), (BRAVE, "브레"), (ICE_CREAM, "아이스"), (BANANA, ""),
    ],
)
def test_a_korean_gloss_and_a_transliteration_inside_a_word_are_not_leaks(spec: LeakSpec, text: str) -> None:
    assert not leaks(text, spec)


def test_a_transliteration_is_matched_at_the_start_of_each_korean_word_and_only_there() -> None:
    assert leaks("맛있는 바나나", BANANA) and not leaks("맛있는바나나", BANANA)
    assert leaks("원숭이는 바나나를 좋아해요", BANANA)


def test_a_hangul_allow_pattern_exempts_the_word_that_starts_with_it() -> None:
    assert not leaks("선생님이 오셨어요", SUN) and not leaks("선생님", SUN) and not leaks("선생님을 만나요", SUN)
    assert leaks("선물", SUN) and leaks("선", SUN) and leaks("선생", SUN)
    assert leaks("선생님 선", SUN) and leaks("선 선생님", SUN)
    assert leaks("The Sun!", SUN)  # the English forms are unaffected by a Hangul allow-pattern


def test_a_hangul_allow_pattern_shorter_than_the_match_does_not_cover_it() -> None:
    spec = LeakSpec("teacher", transliterations=("선생님",), allow_patterns=("선",))
    assert leaks("선생님이 오셨어요", spec)  # the allowed start "선" is only part of the transliteration found
    assert not leaks("선생님이 오셨어요", LeakSpec("teacher", transliterations=("선생님",), allow_patterns=("선생님",)))
    assert not leaks("선생님이 오셨어요", LeakSpec("teacher", transliterations=("선생",), allow_patterns=("선생님",)))


def test_a_transliteration_and_the_english_forms_are_independent_parts_of_one_spec() -> None:
    assert leaks("바나나", BANANA) and leaks("banana", BANANA) and leaks("b-a-n-a-n-a", BANANA)
    assert leaks("banana", LeakSpec("banana", transliterations=("바나나",)))  # the lexeme is always a form
    assert not leaks("바나나", LeakSpec("banana"))  # a spec without transliterations has nothing to match in Hangul


# --- blank, wrong and hostile input ----------------------------------------------------------------------------------


@pytest.mark.parametrize("text", ["", "   ", "!!! ... ???", "\n\t", "\N{ZERO WIDTH SPACE}\N{ZERO WIDTH SPACE}", "123", "그래요"])
def test_text_without_the_word_is_not_a_leak(text: str) -> None:
    assert not leaks(text, BRAVE)


@pytest.mark.parametrize("bad", [None, 5, b"brave", ["brave"], ("brave",)])
def test_a_text_that_is_not_a_string_is_refused_not_passed(bad: object) -> None:
    with pytest.raises(TypeError, match="^text is a string$"):
        leaks(bad, BRAVE)  # type: ignore[arg-type]


def test_a_spec_that_is_not_a_leak_spec_is_refused() -> None:
    with pytest.raises(TypeError, match="^spec is a LeakSpec$"):
        leaks("brave", "brave")  # type: ignore[arg-type]


def test_a_very_long_text_is_matched_and_leaks_at_the_end() -> None:
    text = "the little bird sat on the tree " * 3_000 + "brave"
    assert leaks(text, BRAVE)
    assert not leaks(text[:-5], BRAVE)


# --- normalize -------------------------------------------------------------------------------------------------------


def test_normalize_is_nfkc_case_folded_with_one_space_between_words() -> None:
    assert normalize("  Ｂrave!! ") == "brave"
    assert normalize("b-r  a.v,e") == "b r a v e"
    assert normalize("STRASSE") == normalize("straße") == "strasse"
    assert normalize("bra\N{ZERO WIDTH SPACE}ve\N{SOFT HYPHEN}") == "brave"
    assert normalize("") == "" and normalize("...") == ""
    assert normalize(unicodedata.normalize("NFD", "브레이브")) == "브레이브"
    assert normalize("brave는") == "brave 는"  # a script change ends a word
    assert normalize("brave2") == "brave 2"
    assert normalize("o'clock") == "o clock"


def test_normalize_is_idempotent_on_its_examples() -> None:
    for text in ("  Ｂrave!! ", "b-r  a.v,e", "브레이브한 새", "ICE-Cream", "brave는 2개"):
        assert normalize(normalize(text)) == normalize(text)


def test_has_hangul_says_whether_a_text_holds_korean() -> None:
    assert has_hangul("용감한") and has_hangul("brave는") and has_hangul(unicodedata.normalize("NFD", "한"))
    assert has_hangul("ㅂ") and has_hangul("ﾡ")  # compatibility and half-width jamo
    assert not has_hangul("brave") and not has_hangul("") and not has_hangul("勇敢") and not has_hangul("ブレイブ")


# --- LeakSpec --------------------------------------------------------------------------------------------------------


def test_a_leak_spec_is_immutable_hashable_and_compared_by_value() -> None:
    twin = LeakSpec("brave", variants=["brave", "braves", "braved", "braver", "bravest", "braving"], transliterations=["브레이브"])
    assert twin == BRAVE and hash(twin) == hash(BRAVE) and len({twin, BRAVE}) == 1
    assert isinstance(twin.variants, tuple) and isinstance(twin.allow_patterns, tuple)
    assert isinstance(twin.transliterations, tuple)
    with pytest.raises(dataclasses.FrozenInstanceError):
        BRAVE.lexeme = "other"  # type: ignore[misc]
    assert LeakSpec("brave") != LeakSpec("brave", variants=("braver",))
    assert dataclasses.replace(BRAVE, allow_patterns=("brave new world",)).allow_patterns == ("brave new world",)


def test_every_list_given_to_a_leak_spec_becomes_a_tuple() -> None:
    spec = LeakSpec("kind", variants=["kinder"], allow_patterns=["kind of"], transliterations=["카인드"])
    assert (spec.variants, spec.allow_patterns, spec.transliterations) == (("kinder",), ("kind of",), ("카인드",))
    assert hash(spec) == hash(LeakSpec("kind", ("kinder",), ("kind of",), ("카인드",)))
    assert LeakSpec("kind", variants=iter(["kinder"])).variants == ("kinder",)


def test_a_leak_spec_defaults_to_the_lexeme_alone() -> None:
    spec = LeakSpec("brave")
    assert (spec.variants, spec.allow_patterns, spec.transliterations) == ((), (), ())


def test_positional_arguments_follow_the_contract_order() -> None:
    spec = LeakSpec("kind", ("kinder",), ("kind of",), ("카인드",))
    assert (spec.lexeme, spec.variants, spec.allow_patterns, spec.transliterations) == (
        "kind", ("kinder",), ("kind of",), ("카인드",))


@pytest.mark.parametrize(
    ("build", "message"),
    [
        (lambda: LeakSpec(""), "a lexeme is an English word or phrase"),
        (lambda: LeakSpec("   "), "a lexeme is an English word or phrase"),
        (lambda: LeakSpec("!!!"), "a lexeme is an English word or phrase"),
        (lambda: LeakSpec(5), "a lexeme is an English word or phrase"),
        (lambda: LeakSpec("용감한"), "a lexeme is an English word or phrase"),
        (lambda: LeakSpec("brave", variants=("",)), "a variant is an English word or phrase"),
        (lambda: LeakSpec("brave", variants=(5,)), "a variant is an English word or phrase"),
        (lambda: LeakSpec("brave", variants=("브레이브",)), "a variant is an English word or phrase"),
        (lambda: LeakSpec("brave", variants="braver"), "variants is a collection of strings, not one string"),
        (lambda: LeakSpec("brave", variants=5), "variants is a collection of strings, not one string"),
        (lambda: LeakSpec("brave", allow_patterns=("",)), "an allow-pattern is a word or phrase"),
        (lambda: LeakSpec("brave", allow_patterns=(3,)), "an allow-pattern is a word or phrase"),
        (lambda: LeakSpec("brave", allow_patterns="kind of"), "allow_patterns is a collection of strings, not one string"),
        (lambda: LeakSpec("brave", transliterations=("",)), "a transliteration is one Korean word in Hangul"),
        (lambda: LeakSpec("brave", transliterations=("브레이브 한",)), "a transliteration is one Korean word in Hangul"),
        (lambda: LeakSpec("brave", transliterations=("brave",)), "a transliteration is one Korean word in Hangul"),
        (lambda: LeakSpec("brave", transliterations=("브레이브!",)), "a transliteration is one Korean word in Hangul"),
        (lambda: LeakSpec("brave", transliterations=(7,)), "a transliteration is one Korean word in Hangul"),
        (lambda: LeakSpec("brave", transliterations="브레이브"), "transliterations is a collection of strings, not one string"),
    ],
)
def test_an_invalid_leak_spec_cannot_be_built(build, message: str) -> None:
    with pytest.raises(ValueError, match=f"^{message}$"):
        build()


def test_a_digit_form_is_a_valid_variant_but_a_lexeme_needs_a_letter() -> None:
    assert leaks("I have 7 apples", LeakSpec("seven", variants=("7",)))
    assert leaks("Mp3", LeakSpec("mp3")) and LeakSpec("mp3").lexeme == "mp3"


def test_a_decomposed_transliteration_is_stored_as_given_and_matched_composed() -> None:
    decomposed = unicodedata.normalize("NFD", "브레이브")
    spec = LeakSpec("brave", transliterations=(decomposed,))
    assert spec.transliterations == (decomposed,)
    assert leaks("브레이브", spec) and leaks(decomposed, spec)


def test_occurrences_may_overlap() -> None:
    spec = LeakSpec("go go", allow_patterns=("so go go",))
    assert not leaks("so go go", spec)
    assert leaks("so go go go", spec)  # the second "go go" overlaps the first, which the allow-pattern covers
    assert not leaks("go go go", LeakSpec("go go", allow_patterns=("go go go",)))
    assert leaks("go go", spec) and leaks("go go so", spec)
