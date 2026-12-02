"""Canonical hashing, content value objects, the licence table and readability (003-curriculum FR-CUR-3, FR-CUR-8, CUR-D9).

Every message is pinned. The words are the spec's examples and invented ones; there is no child data.
"""

from __future__ import annotations

import hashlib
import math
from dataclasses import dataclass
from enum import Enum

import pytest

from arkacademy.curriculum.domain.canonical import canonical_json, content_hash, sha256_hex
from arkacademy.curriculum.domain.content import (
    GRADED,
    AgeBand,
    Asset,
    AssetKind,
    Language,
    PlanParams,
    Source,
    StepKind,
    Usage,
    hint_move,
    session_moves,
    step_moves,
)
from arkacademy.curriculum.domain.licence import admits
from arkacademy.curriculum.domain.readability import readable, sentences, word_count

ARK = Source("ark", "ark-proprietary", external_id="ark-card-17")
OWN = Source("in-house", "in-house")


# --- canonical json and hashes ---------------------------------------------------------------------------------------


class Colour(Enum):
    RED = "red"


@dataclass(frozen=True)
class Box:
    name: str
    parts: tuple[int, ...]
    tags: frozenset[str]
    colour: Colour


def test_canonical_json_is_sorted_compact_and_keeps_korean() -> None:
    assert canonical_json({"b": 1, "a": [1, 2], "c": "용감한"}) == '{"a":[1,2],"b":1,"c":"용감한"}'
    assert canonical_json(None) == "null" and canonical_json(True) == "true" and canonical_json(1.5) == "1.5"


def test_canonical_json_turns_dataclasses_enums_tuples_and_sets_into_plain_data() -> None:
    box = Box("x", (3, 1), frozenset({"b", "a", "c"}), Colour.RED)
    assert canonical_json(box) == '{"colour":"red","name":"x","parts":[3,1],"tags":["a","b","c"]}'


def test_canonical_json_orders_sets_of_structures_by_their_own_form() -> None:
    first = canonical_json(frozenset({Box("b", (), frozenset(), Colour.RED), Box("a", (), frozenset(), Colour.RED)}))
    assert first.index('"name":"a"') < first.index('"name":"b"')


@pytest.mark.parametrize(
    ("value", "error", "message"),
    [
        (object(), TypeError, "^cannot hash a value of type object$"),
        ({1: "a"}, TypeError, "^a mapping key is a string$"),
        (math.nan, ValueError, "^a number is finite$"),
        (math.inf, ValueError, "^a number is finite$"),
    ],
)
def test_canonical_json_refuses_what_it_cannot_state_exactly(value: object, error: type, message: str) -> None:
    with pytest.raises(error, match=message):
        canonical_json(value)


def test_sha256_hex_is_the_hash_of_the_utf8_text() -> None:
    assert sha256_hex("abc") == "ba7816bf8f01cfea414140de5dae2223b00361a396177a9cb410ff61f20015ad"
    assert sha256_hex("용감한") == hashlib.sha256("용감한".encode()).hexdigest()


def test_content_hash_does_not_depend_on_the_order_a_set_was_built_in() -> None:
    one = Box("x", (1,), frozenset(["a", "b", "c"]), Colour.RED)
    two = Box("x", (1,), frozenset(["c", "b", "a"]), Colour.RED)
    assert content_hash(one) == content_hash(two) == sha256_hex(canonical_json(one))
    assert content_hash(one) != content_hash(Box("x", (2,), frozenset(["a", "b", "c"]), Colour.RED))


# --- sources and assets ----------------------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("build", "message"),
    [
        (lambda: Source("mit", "ark-proprietary"), "a source's provider is ark, mit-day-of-ai or in-house"),
        (lambda: Source("ark", ""), "a licence is a name"),
        (lambda: Source("ark", 5), "a licence is a name"),
        (lambda: Source("ark", "ark-proprietary", agreement_ref="has space"), "an agreement reference is a short identifier"),
        (lambda: Source("ark", "ark-proprietary", external_id=""), "an external id is a non-empty text"),
        (lambda: Source("ark", "ark-proprietary", external_id=7), "an external id is a non-empty text"),
    ],
)
def test_an_invalid_source_cannot_be_built(build, message: str) -> None:
    with pytest.raises(ValueError, match=f"^{message}$"):
        build()


def asset(asset_id: str = "a-1", content: str = "The bird was scared.", **changes) -> Asset:
    fields = dict(asset_id=asset_id, kind=AssetKind.TEXT, usage=Usage.TEACHING, language=Language.EN, source=ARK,
                  content=content)
    return Asset(**{**fields, **changes})


def test_an_asset_hash_covers_content_source_usage_kind_and_language_but_not_its_id_or_tags() -> None:
    base = asset()
    assert len(base.content_hash) == 64 and base.content_hash == asset("other-id").content_hash
    assert base.content_hash == asset(tags=frozenset({"robots"})).content_hash
    for changed in (
        asset(content="The bird was brave."), asset(source=OWN), asset(source=Source("ark", "CC-BY-NC-SA-4.0")),
        asset(source=Source("ark", "ark-proprietary", external_id="ark-card-18")),
        asset(source=Source("ark", "ark-proprietary", agreement_ref="agreement-1", external_id="ark-card-17")),
        asset(usage=Usage.ASSESSMENT), asset(kind=AssetKind.PICTURE), asset(content="새가 무서웠어요.", language=Language.KO),
    ):
        assert changed.content_hash != base.content_hash


def test_a_text_asset_has_a_text_hash_that_is_the_sha256_of_its_text_and_a_picture_has_none() -> None:
    assert asset().text_hash == hashlib.sha256("The bird was scared.".encode()).hexdigest()
    assert asset(kind=AssetKind.PICTURE, content="media/bird-01.png").text_hash is None


@pytest.mark.parametrize(
    ("build", "message"),
    [
        (lambda: asset(asset_id="has space"), "an asset id is a short identifier"),
        (lambda: asset(content=""), "an asset has content"),
        (lambda: asset(content="   "), "an asset has content"),
        (lambda: asset(content=5), "an asset has content"),
        (lambda: asset(kind="text"), "kind, usage and language are of their enumerations"),
        (lambda: asset(usage="teaching"), "kind, usage and language are of their enumerations"),
        (lambda: asset(language="en"), "kind, usage and language are of their enumerations"),
        (lambda: asset(source="ark"), "an asset's source is a Source"),
        (lambda: asset(tags=frozenset({""})), "tags are non-empty texts in a frozenset"),
        (lambda: asset(tags={"robots"}), "tags are non-empty texts in a frozenset"),
        (lambda: asset(content="용감한", language=Language.EN), "an English text has no Hangul and a Korean text has some"),
        (lambda: asset(content="brave", language=Language.KO), "an English text has no Hangul and a Korean text has some"),
    ],
)
def test_an_invalid_asset_cannot_be_built(build, message: str) -> None:
    with pytest.raises(ValueError, match=f"^{message}$"):
        build()


def test_a_picture_is_a_locator_in_english_and_is_not_checked_for_hangul() -> None:
    picture = asset(kind=AssetKind.PICTURE, content="media/bird-01.png")
    assert picture.kind is AssetKind.PICTURE and picture.language is Language.EN
    assert asset(content="용감한 새예요.", language=Language.KO).language is Language.KO


# --- age bands and plan parameters -----------------------------------------------------------------------------------


def test_an_age_band_contains_another_that_lies_inside_it() -> None:
    assert AgeBand(4, 7).contains(AgeBand(5, 5)) and AgeBand(5, 5).contains(AgeBand(5, 5))
    assert not AgeBand(5, 5).contains(AgeBand(4, 5)) and not AgeBand(5, 6).contains(AgeBand(5, 7))


@pytest.mark.parametrize("bounds", [(2, 5), (5, 4), (5, 13), (True, 5), (5.0, 6)])
def test_an_age_band_is_two_ages_between_three_and_twelve_in_order(bounds: tuple) -> None:
    with pytest.raises(ValueError, match="^an age band is two ages from 3 to 12, the first not above the second$"):
        AgeBand(*bounds)


def test_plan_parameters_default_to_the_tutoring_defaults() -> None:
    params = PlanParams()
    assert (params.hint_levels, params.redirects, params.frustration_threshold) == (3, 2, 3)
    assert (params.budget_s, params.wrap_up_reserve_s, params.discard_gap_s, params.l1_support) == (720, 60, 30, "none")


@pytest.mark.parametrize(
    "changes",
    [{"hint_levels": 0}, {"hint_levels": 4}, {"redirects": -1}, {"frustration_threshold": 0}, {"budget_s": 60},
     {"budget_s": 30}, {"wrap_up_reserve_s": -1}, {"discard_gap_s": -1}, {"l1_support": "all"}, {"hint_levels": True},
     {"redirects": 1.5}],
)
def test_invalid_plan_parameters_cannot_be_built(changes: dict) -> None:
    with pytest.raises(ValueError, match="^plan parameters: hint levels 1 to 3, redirects at least 0, frustration threshold"
                                         " at least 1, a budget above the wrap-up reserve, l1 support none or hints$"):
        PlanParams(**changes)


def test_the_boundary_values_of_the_plan_parameters_are_valid() -> None:
    assert PlanParams(hint_levels=1, redirects=0, frustration_threshold=1, budget_s=61, wrap_up_reserve_s=60,
                      discard_gap_s=0, l1_support="hints").l1_support == "hints"
    assert PlanParams(hint_levels=3, budget_s=61, wrap_up_reserve_s=60).budget_s == 61  # the budget is strictly above


# --- moves -----------------------------------------------------------------------------------------------------------


def test_the_moves_each_kind_of_step_can_produce() -> None:
    params = PlanParams()
    assert step_moves(StepKind.NARRATE, params) == ("narrate",)
    assert step_moves(StepKind.RECAP, params) == ("recap",)
    assert step_moves(StepKind.ASK_OPEN, params) == ("ask_open", "acknowledge")
    expected = ("ask", "hint1", "hint2", "hint3", "redirect", "reveal", "confirm", "acknowledge")
    assert step_moves(StepKind.ELICIT, params) == step_moves(StepKind.CHECK, params) == expected


def test_a_plan_with_fewer_hint_levels_or_no_redirects_needs_fewer_moves() -> None:
    assert step_moves(StepKind.ELICIT, PlanParams(hint_levels=1, redirects=0)) == (
        "ask", "hint1", "reveal", "confirm", "acknowledge")


def test_hint_moves_are_numbered_and_session_moves_are_fixed() -> None:
    assert hint_move(2) == "hint2" and session_moves() == ("wrap_up", "re_engage")
    assert GRADED == frozenset({StepKind.ELICIT, StepKind.CHECK})


# --- the licence table (CUR-D9) --------------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("licence", "agreement", "use", "expected"),
    [
        ("ark-proprietary", None, "commercial", True), ("in-house", None, "commercial", True),
        ("CC-BY-NC-SA-4.0", None, "commercial", False), ("CC-BY-NC-SA-4.0", "agreement-2027-01", "commercial", True),
        ("CC-BY-NC-SA-4.0", None, "noncommercial", True), ("ark-proprietary", None, "noncommercial", True),
        ("unknown-licence", None, "commercial", False), ("unknown-licence", "agreement-2027-01", "commercial", False),
        ("", "agreement-2027-01", "commercial", False), ("ark-proprietary", None, "resale", False),
        ("cc-by-nc-sa-4.0", "agreement-2027-01", "commercial", False),
    ],
)
def test_the_licence_table(licence: str, agreement: str | None, use: str, expected: bool) -> None:
    assert admits(licence, agreement, use) is expected


# --- readability (FR-CUR-3) ------------------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("text", "expected"),
    [("Hello!", ["Hello!"]), ("Hello! How are you? Fine.", ["Hello!", "How are you?", "Fine."]),
     ("Wow... really?", ["Wow...", "really?"]), ("It costs 3.5 coins.", ["It costs 3.5 coins."]),
     ("  Spaces   around.  ", ["Spaces   around."]), ("", []), ("...", []), ("새가 무서웠어요. 그래도 했어요!", ["새가 무서웠어요.", "그래도 했어요!"]),
     ("One\ntwo. Three", ["One\ntwo.", "Three"])],
)
def test_sentences(text: str, expected: list[str]) -> None:
    assert sentences(text) == expected


def test_word_count_counts_words_with_a_letter_or_digit() -> None:
    assert word_count("The little bird sat.") == 4 and word_count("a - b") == 2 and word_count("...") == 0
    assert word_count("브레이브는 용감한 뜻이에요") == 3 and word_count("") == 0 and word_count("3 coins") == 2


@pytest.mark.parametrize(
    ("text", "expected"),
    [("The little bird was scared but tried again.", True), ("One. Two.", True), ("One. Two. Three.", False),
     (" ".join(["word"] * 12) + ".", True), (" ".join(["word"] * 13) + ".", False),
     (" ".join(["word"] * 12) + ". " + " ".join(["word"] * 12) + ".", True),
     (" ".join(["word"] * 12) + ". " + " ".join(["word"] * 13) + ".", False), ("", False), ("...", False),
     ("새가 무서웠어요. 그래도 했어요!", True)],
)
def test_readable_means_one_or_two_sentences_of_at_most_twelve_words(text: str, expected: bool) -> None:
    assert readable(text) is expected


def test_the_values_of_the_enumerations_are_the_words_of_the_published_language() -> None:
    from arkacademy.curriculum.domain.plan import Status

    assert [kind.value for kind in StepKind] == ["narrate", "ask_open", "elicit", "check", "recap"]
    assert [language.value for language in Language] == ["en", "ko"]
    assert [kind.value for kind in AssetKind] == ["text", "picture"]
    assert [usage.value for usage in Usage] == ["teaching", "assessment", "teacher"]  # `teacher`: a group plan's guide (CUR-D24)
    assert [status.value for status in Status] == ["draft", "in_review", "published", "retired"]


def test_the_boundary_ages_are_valid_and_the_boundary_parameters_are_valid() -> None:
    assert AgeBand(3, 3).min_age == 3 and AgeBand(12, 12).max_age == 12 and AgeBand(3, 12).contains(AgeBand(7, 8))
    assert PlanParams(wrap_up_reserve_s=0).wrap_up_reserve_s == 0
    assert "redirect" in step_moves(StepKind.CHECK, PlanParams(redirects=1))
    assert "redirect" not in step_moves(StepKind.CHECK, PlanParams(redirects=0))


def test_a_move_named_with_an_invalid_asset_id_is_refused_by_its_message() -> None:
    from arkacademy.curriculum.domain.plan import Step

    with pytest.raises(ValueError, match="^an asset id is a short identifier$"):
        Step(StepKind.NARRATE, fallbacks=(("narrate", "has space"),))
    from arkacademy.curriculum.domain.content import as_pairs

    with pytest.raises(ValueError, match="^an asset id is a short identifier$"):
        as_pairs({"ask": "has space"}, "fallbacks")
    with pytest.raises(KeyError):
        step_moves(None, PlanParams())  # a kind it does not know is not a graded one by default
