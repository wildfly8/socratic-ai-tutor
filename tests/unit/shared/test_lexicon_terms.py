"""`TermSpec`, `states` and `covers`: the matcher of the Socratic redefinition (003-curriculum CUR-D16).

The first examples of the new API, written by the coordinator when it was added beside the withdrawn `LeakSpec` and `leaks`
(2026-12-03); `003-curriculum` T103 extends them with the metamorphic properties and the mutation run of the module.
"""

import pytest

from socratic_ai_tutor.shared.lexicon import TermSpec, covers, normalize, states

VALID = TermSpec(("valid", "validity"), ("valid point",))


def test_a_form_is_stated_as_whole_words_whatever_the_case_and_punctuation() -> None:
    assert states("That argument is VALID.", VALID)
    assert states("the, validity; of it", VALID)
    assert not states("invalid", VALID)
    assert not states("validate it", VALID)


def test_a_phrase_form_is_consecutive_words() -> None:
    term = TermSpec(("modus ponens",))
    assert states("this is Modus   Ponens", term)
    assert not states("modus then ponens", term)


def test_the_principal_form_spelled_out_is_stated() -> None:
    assert states("v-a-l-i-d", VALID)
    assert states("v a l i d", VALID)
    assert not states("v-a-l-i", VALID)
    assert VALID.spelled == "v a l i d"


def test_a_match_wholly_inside_an_allow_pattern_does_not_count() -> None:
    assert not states("that is a valid point", VALID)
    assert states("that is a valid point and the argument is valid", VALID)


def test_compatibility_forms_marks_and_invisible_characters_are_folded() -> None:
    assert states("ｖａｌｉｄ", VALID)  # full-width letters
    assert states("va​lid", VALID)  # a zero-width space inside the word
    assert states("válid", VALID)  # an accent


def test_covers_is_any_spec_of_the_element() -> None:
    accepts = [TermSpec(("soundness",)), VALID]
    assert covers("so it is sound only if valid", accepts)
    assert not covers("nothing of the kind", accepts)
    assert not covers("anything", [])


@pytest.mark.parametrize("forms", [(), ("",), ("123",), ("모두",), "valid", (3,)])
def test_a_term_refuses_what_is_not_a_form(forms: object) -> None:
    with pytest.raises(ValueError):
        TermSpec(forms)  # type: ignore[arg-type]


def test_an_allow_pattern_must_hold_words() -> None:
    with pytest.raises(ValueError):
        TermSpec(("valid",), ("",))


def test_states_and_covers_refuse_the_wrong_types() -> None:
    with pytest.raises(TypeError):
        states(3, VALID)  # type: ignore[arg-type]
    with pytest.raises(TypeError):
        states("valid", "valid")  # type: ignore[arg-type]


def test_normalize_gives_the_words_lower_case_one_space_apart() -> None:
    assert normalize("  The  Arrow, flies! ") == "the arrow flies"
