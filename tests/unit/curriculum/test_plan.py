"""Items, plan content, the three publication predicates and the `LessonPlan` lifecycle (003-curriculum CUR-I2, CUR-I3).

Every refusal is pinned with its exact message. The words are the spec's examples; there is no child data.
"""

from __future__ import annotations

import re
from dataclasses import replace
from datetime import datetime, timedelta, timezone

import pytest

from socratic_ai_tutor.curriculum.domain.content import (
    AgeBand,
    Asset,
    AssetKind,
    Language,
    PlanParams,
    Source,
    StepKind,
    Usage,
    as_pairs,
)
from socratic_ai_tutor.curriculum.domain.item import AssessmentSpec, ItemRef, ItemVersion, Pronunciation
from socratic_ai_tutor.curriculum.domain.plan import (
    Approval,
    Approve,
    CreateDraft,
    Edit,
    Edited,
    Fork,
    L1Lines,
    PlanContent,
    PlanVersion,
    Preapprove,
    Preapproval,
    Problem,
    Publish,
    Reject,
    Retire,
    Status,
    Step,
    Submit,
    apply,
    approval_gaps,
    completeness,
    concealed,
    decide,
    evolve,
    forbidden,
    forked_draft,
    index_rows,
    licence_gaps,
)
from socratic_ai_tutor.shared.lexicon import LeakSpec
from socratic_ai_tutor.shared.result import Rejection
from tests.property.curriculum.builders import (
    AGE,
    BILINGUAL,
    EDUCATOR,
    OTHER_OWN,
    UNLICENSED,
    NOW,
    WORDS,
    build_content,
    defective,
    full_evidence,
    version_of,
)

HASH = "a" * 64


def codes(problems: list[Problem]) -> set[str]:
    return {problem.code for problem in problems}


def wheres(problems: list[Problem], code: str) -> set[str]:
    return {problem.where for problem in problems if problem.code == code}


def refused(outcome: object, code: str, detail: str | None = None) -> None:
    assert isinstance(outcome, Rejection), outcome
    assert outcome.code == code
    if detail is not None:
        assert outcome.detail == detail


BASE = build_content(("brave", "kind"))
BRAVE, KIND = ItemRef("w-brave", 1), ItemRef("w-kind", 1)


# --- items -------------------------------------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("build", "message"),
    [
        (lambda: ItemRef("has space", 1), "an item id is a short identifier"),
        (lambda: ItemRef("w-brave", 0), "a version is a positive integer"),
        (lambda: ItemRef("w-brave", True), "a version is a positive integer"),
        (lambda: ItemRef("w-brave", "1"), "a version is a positive integer"),
        (lambda: Pronunciation(accepted=("",)), "a pronunciation is a non-empty text"),
        (lambda: Pronunciation(korean_transfer=(5,)), "a pronunciation is a non-empty text"),
        (lambda: Pronunciation(tolerance=0.5, wide_tolerance=0.6), "tolerances lie between 0 and 1, the wide one not above the narrow one"),
        (lambda: Pronunciation(tolerance=1.2), "tolerances lie between 0 and 1, the wide one not above the narrow one"),
        (lambda: Pronunciation(wide_tolerance=-0.1), "tolerances lie between 0 and 1, the wide one not above the narrow one"),
        (lambda: Pronunciation(tolerance=True), "tolerances lie between 0 and 1, the wide one not above the narrow one"),
        (lambda: AssessmentSpec(("a", "b", "c"), "a"), "a choice set is four different pictures, one of them the target"),
        (lambda: AssessmentSpec(("a", "a", "b", "c"), "a"), "a choice set is four different pictures, one of them the target"),
        (lambda: AssessmentSpec(("a", "b", "c", "d"), "e"), "a choice set is four different pictures, one of them the target"),
        (lambda: AssessmentSpec(("a", "b", "c", "d"), "a", prompt="has space"), "an asset id is a short identifier"),
        (lambda: AssessmentSpec(("a", "b", "c", "has space"), "a"), "an asset id is a short identifier"),
    ],
)
def test_an_invalid_item_part_cannot_be_built(build, message: str) -> None:
    with pytest.raises(ValueError, match=f"^{re.escape(message)}$"):
        build()


def test_the_boundary_pronunciation_and_assessment_values_are_valid() -> None:
    assert Pronunciation(tolerance=1, wide_tolerance=1).tolerance == 1 and Pronunciation(tolerance=0, wide_tolerance=0)
    assert Pronunciation(accepted=["brave"]).accepted == ("brave",)
    spec = AssessmentSpec(["a", "b", "c", "d"], "d", "prompt-1")
    assert spec.choices == ("a", "b", "c", "d") and spec.prompt == "prompt-1"


BRAVE_ITEM = BASE.items[0]


def item_with(**changes) -> ItemVersion:
    return replace(BRAVE_ITEM, **changes)


@pytest.mark.parametrize(
    ("changes", "message"),
    [
        ({"ref": "w-brave"}, "an item has a reference and a leak spec"),
        ({"leak_spec": "brave"}, "an item has a reference and a leak spec"),
        ({"pronunciation": None}, "an item has a pronunciation and an age band"),
        ({"age_band": (5, 5)}, "an item has a pronunciation and an age band"),
        ({"level": " "}, "a level is a name"),
        ({"level": 3}, "a level is a name"),
        ({"word_set": "D"}, "a word set is A, B or C"),
        ({"assessment": ("a", "b")}, "an assessment is an AssessmentSpec"),
        ({"fallbacks": (("ask", "x"), ("ask", "y"))}, "fallbacks name each move once"),
        ({"fallbacks": (("", "x"),)}, "fallbacks name moves"),
        ({"examples": ("has space",)}, "an asset id is a short identifier"),
        ({"picture": "has space"}, "an asset id is a short identifier"),
    ],
)
def test_an_invalid_item_cannot_be_built(changes: dict, message: str) -> None:
    with pytest.raises(ValueError, match=f"^{re.escape(message)}$"):
        item_with(**changes)


def test_an_item_names_every_asset_it_uses_and_hashes_its_lexical_data() -> None:
    assessed = build_content(("brave",), word_sets={"brave": "A"}).items[0]
    ids = assessed.asset_ids()
    assert ids[0] == "brave-explanation" and "brave-picture" in ids and "brave-assess-prompt" in ids
    assert {f"brave-assess-{n}" for n in (1, 2, 3, 4)} <= set(ids) and "brave-fb-confirm" in ids
    assert len(ids) == 1 + 1 + 2 + 3 + 8 + 1 + 5
    assert BRAVE_ITEM.item_id == "w-brave" and BRAVE_ITEM.lexical_id == "w-brave.v1.lexical"
    assert len(BRAVE_ITEM.lexical_hash) == 64 and BRAVE_ITEM.has_korean_data
    assert not item_with(leak_spec=LeakSpec("brave"), pronunciation=Pronunciation(accepted=("brave",))).has_korean_data
    assert item_with(leak_spec=LeakSpec("brave"), pronunciation=Pronunciation(korean_transfer=("블레이브",))).has_korean_data
    assert item_with(leak_spec=LeakSpec("brave", transliterations=("브레이브",)),
                     pronunciation=Pronunciation()).has_korean_data


def test_the_lexical_hash_covers_the_spec_the_pronunciations_and_the_version() -> None:
    base = BRAVE_ITEM.lexical_hash
    assert item_with(leak_spec=LeakSpec("brave", transliterations=("브레이브", "블레이브"))).lexical_hash != base
    assert item_with(pronunciation=Pronunciation(accepted=("brave",), korean_transfer=("블레이브",))).lexical_hash != base
    assert item_with(ref=ItemRef("w-brave", 2)).lexical_hash != base
    assert item_with(level="pilot-2").lexical_hash == base  # not lexical data
    assert item_with(explanation="other-explanation").lexical_hash == base


def test_a_pair_mapping_is_sorted_and_refuses_a_move_named_twice() -> None:
    assert as_pairs({"b": "x", "a": "y"}, "fallbacks") == (("a", "y"), ("b", "x"))
    assert as_pairs([("b", "x"), ("a", "y")], "fallbacks") == (("a", "y"), ("b", "x"))
    with pytest.raises(ValueError, match="^fallbacks name each move once$"):
        as_pairs([("a", "x"), ("a", "y")], "fallbacks")


# --- plan content ------------------------------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("build", "message"),
    [
        (lambda: Step("narrate"), "a step has a kind"),
        (lambda: Step(StepKind.NARRATE, item="w-brave"), "a step's item is an ItemRef"),
        (lambda: Step(StepKind.NARRATE, l1="x"), "a step's first-language lines are L1Lines"),
        (lambda: Step(StepKind.NARRATE, attached=("has space",)), "an asset id is a short identifier"),
        (lambda: Step(StepKind.NARRATE, fallbacks=(("a", "x"), ("a", "y"))), "fallbacks name each move once"),
        (lambda: L1Lines(instruction="has space"), "an asset id is a short identifier"),
        (lambda: replace(BASE, steps=(1,)), "a plan has steps and items"),
        (lambda: replace(BASE, items=("x",)), "a plan has steps and items"),
        (lambda: replace(BASE, assets=("x",)), "a plan has assets"),
        (lambda: replace(BASE, assets=BASE.assets + BASE.assets[:1]), "asset ids are unique within a plan"),
        (lambda: replace(BASE, items=BASE.items + BASE.items[:1]), "item references are unique within a plan"),
        (lambda: replace(BASE, age_band=(5, 5)), "a plan has an age band and parameters"),
        (lambda: replace(BASE, params="x"), "a plan has an age band and parameters"),
        (lambda: replace(BASE, level=" "), "a level is a name"),
        (lambda: replace(BASE, session_fallbacks=(("wrap_up", "a"), ("wrap_up", "b"))), "session fallbacks name each move once"),
    ],
)
def test_invalid_plan_content_cannot_be_built(build, message: str) -> None:
    with pytest.raises(ValueError, match=f"^{re.escape(message)}$"):
        build()


def test_equal_content_has_one_hash_and_any_change_to_it_changes_the_hash() -> None:
    assert build_content(("brave", "kind")).hash == BASE.hash and len(BASE.hash) == 64
    reordered = replace(BASE, session_fallbacks=tuple(reversed(BASE.session_fallbacks)))
    assert reordered.hash == BASE.hash
    assert replace(BASE, level="other").hash != BASE.hash
    assert replace(BASE, steps=BASE.steps[:-1]).hash != BASE.hash
    assert build_content(("brave", "kind"), source=OTHER_OWN).hash != BASE.hash
    assert BASE.asset("brave-explanation") is not None and BASE.asset("nothing") is None
    assert BASE.item(BRAVE) is BASE.items[0] and BASE.item(ItemRef("w-ghost", 1)) is None


# --- what is concealed where (WF5) ---------------------------------------------------------------------------------------


def test_the_words_concealed_at_each_step_of_a_plan_of_two_words() -> None:
    narrate, elicit, ask_open, check = StepKind.NARRATE, StepKind.ELICIT, StepKind.ASK_OPEN, StepKind.CHECK
    assert [step.kind for step in BASE.steps] == [narrate, elicit, ask_open, narrate, elicit, ask_open, check, check,
                                                  StepKind.RECAP]
    assert [concealed(BASE, j) for j in range(len(BASE.steps))] == [
        (BRAVE, KIND), (BRAVE, KIND), (KIND,), (KIND,), (KIND,), (), (BRAVE,), (KIND,), (),
    ]


def test_the_move_that_resolves_a_question_may_say_its_word() -> None:
    assert forbidden(BASE, 1, "ask") == forbidden(BASE, 1, "hint1") == forbidden(BASE, 1, "redirect") == (BRAVE, KIND)
    for move in ("confirm", "reveal", "acknowledge"):
        assert forbidden(BASE, 1, move) == (KIND,)  # the word of the question may be said; the later word may not
        assert forbidden(BASE, 6, move) == ()  # a check on a word met before
    assert forbidden(BASE, 6, "ask") == (BRAVE,) and forbidden(BASE, 7, "hint3") == (KIND,)
    assert forbidden(BASE, 2, "acknowledge") == (KIND,)  # an ungraded step resolves nothing
    assert forbidden(BASE, 0, "confirm") == (BRAVE, KIND)


# --- Complete ----------------------------------------------------------------------------------------------------------


def test_a_well_built_plan_is_complete_with_or_without_first_language_support() -> None:
    for words in (("brave",), ("brave", "kind"), ("brave", "kind", "banana"), ("apple", "banana")):
        for l1 in (True, False):
            assert completeness(build_content(words, l1=l1)) == []
    assert completeness(build_content(("brave", "kind"), word_sets={"brave": "A", "kind": "B"}, attach_assessment=True)) == []


def test_a_plan_without_steps_or_with_more_than_three_new_words_is_incomplete() -> None:
    assert Problem("no_steps", "plan") in completeness(replace(BASE, steps=()))
    four = build_content(("brave", "kind", "banana", "apple"))
    assert Problem("too_many_new_words", "plan") in completeness(four)
    assert Problem("too_many_new_words", "plan") not in completeness(build_content(("brave", "kind", "banana")))


def test_the_structure_rules_of_a_plan() -> None:
    steps = list(BASE.steps)
    no_item = steps.copy()
    no_item[1] = replace(steps[1], item=None)
    assert Problem("no_item", "step 1") in completeness(replace(BASE, steps=tuple(no_item)))
    unexpected = steps.copy()
    unexpected[2] = replace(steps[2], item=BRAVE)
    assert Problem("unexpected_item", "step 2") in completeness(replace(BASE, steps=tuple(unexpected)))
    recap_item = steps.copy()
    recap_item[8] = replace(steps[8], item=BRAVE)
    assert Problem("unexpected_item", "step 8") in completeness(replace(BASE, steps=tuple(recap_item)))
    unknown = steps.copy()
    unknown[0] = replace(steps[0], item=ItemRef("w-ghost", 1))
    assert Problem("unknown_item", "step 0") in completeness(replace(BASE, steps=tuple(unknown)))
    twice = [*steps, steps[1]]
    assert Problem("two_elicits", "w-brave") in completeness(replace(BASE, steps=tuple(twice)))
    late_story = [*steps[1:], steps[0]]
    assert "story_after_elicit" in codes(completeness(replace(BASE, steps=tuple(late_story))))
    early_check = [steps[6], *steps[:6], *steps[7:]]
    assert Problem("check_before_elicit", "step 0") in completeness(replace(BASE, steps=tuple(early_check)))


def test_a_check_on_a_review_word_needs_no_elicit_in_the_plan() -> None:
    review = [step for step in BASE.steps if step.item != KIND or step.kind is StepKind.CHECK]
    content = replace(BASE, steps=tuple(review))
    assert "check_before_elicit" not in codes(completeness(content)) and "two_elicits" not in codes(completeness(content))


def test_two_items_with_one_lexeme_are_refused() -> None:
    twin = replace(BASE.items[1], leak_spec=LeakSpec("Brave"))
    assert Problem("shared_lexeme", "items") in completeness(replace(BASE, items=(BASE.items[0], twin)))


def test_references_must_exist_and_have_the_shape_of_their_slot() -> None:
    steps = list(BASE.steps)
    ghost = replace(steps[0], attached=("ghost",), fallbacks=(("narrate", "ghost"),))
    found = completeness(replace(BASE, steps=(ghost, *steps[1:])))
    assert wheres(found, "unknown_asset") == {"step 0 attached", "step 0 narrate"}
    picture_as_fallback = replace(steps[0], fallbacks=(("narrate", "brave-picture"),))
    assert Problem("wrong_asset", "step 0 narrate") in completeness(replace(BASE, steps=(picture_as_fallback, *steps[1:])))
    english_as_korean = replace(steps[1], l1=L1Lines("brave-story", "brave-ko-meaning", "brave-ko-reexplain"))
    assert wheres(completeness(replace(BASE, steps=(steps[0], english_as_korean, *steps[2:]))), "wrong_asset") == {
        "step 1 instruction"}
    korean_as_english = replace(steps[0], fallbacks=(("narrate", "brave-ko-instruction"),))
    assert Problem("wrong_asset", "step 0 narrate") in completeness(replace(BASE, steps=(korean_as_english, *steps[1:])))
    assert Problem("wrong_asset", "w-brave picture") in completeness(replace(
        BASE, items=(replace(BRAVE_ITEM, picture="brave-story"), BASE.items[1])))
    assessed = build_content(("brave",), word_sets={"brave": "A"})
    mixed = replace(assessed.items[0], assessment=AssessmentSpec(
        ("brave-assess-1", "brave-assess-2", "brave-assess-3", "brave-picture"), "brave-assess-1", "brave-assess-prompt"))
    assert wheres(completeness(replace(assessed, items=(mixed,))), "wrong_asset") == {"w-brave assessment picture"}
    teaching_prompt = replace(assessed.items[0], assessment=replace(assessed.items[0].assessment, prompt="brave-story"))
    assert Problem("wrong_asset", "w-brave assessment prompt") in completeness(replace(assessed, items=(teaching_prompt,)))
    ghosts = replace(assessed.items[0], explanation="ghost", picture="ghost2",
                     assessment=AssessmentSpec(("g1", "g2", "g3", "g4"), "g1", "g5"))
    assert wheres(completeness(replace(assessed, items=(ghosts,))), "unknown_asset") >= {
        "w-brave explanation", "w-brave picture", "w-brave assessment picture", "w-brave assessment prompt"}


@pytest.mark.parametrize("slot", ["explanation", "example", "story seed", "hint seed"])
def test_every_item_text_slot_is_checked_for_existence(slot: str) -> None:
    changes = {"explanation": {"explanation": "ghost"}, "example": {"examples": ("ghost",)},
               "story seed": {"story_seeds": ("ghost",)}, "hint seed": {"hint_seeds": ("ghost", "ghost", "ghost")}}[slot]
    found = completeness(replace(BASE, items=(replace(BRAVE_ITEM, **changes), BASE.items[1])))
    assert Problem("unknown_asset", f"w-brave {slot}") in found


def test_every_step_kind_needs_a_fallback_for_every_move_it_can_produce() -> None:
    steps = list(BASE.steps)
    for index in (0, 1, 2, 8):  # a story, a question, a use question, a recap
        for move, _ in steps[index].fallbacks:
            fewer = replace(steps[index], fallbacks=tuple(p for p in steps[index].fallbacks if p[0] != move))
            found = completeness(replace(BASE, steps=(*steps[:index], fewer, *steps[index + 1:])))
            assert Problem("missing_fallback", f"step {index} {move}") in found, (index, move)
    assert completeness(replace(BASE, session_fallbacks=(("wrap_up", "wrap-up"),))) == [
        Problem("missing_fallback", "session re_engage")]
    assert completeness(replace(BASE, session_fallbacks=(("re_engage", "re-engage"),))) == [
        Problem("missing_fallback", "session wrap_up")]


def test_a_plan_with_one_hint_level_and_no_redirects_needs_only_those_fallbacks() -> None:
    steps = [replace(step, fallbacks=tuple(p for p in step.fallbacks if p[0] not in ("hint2", "hint3", "redirect")))
             for step in BASE.steps]
    content = replace(BASE, steps=tuple(steps), params=PlanParams(hint_levels=1, redirects=0, l1_support="hints"))
    assert not {p.code for p in completeness(content) if p.where.startswith("step")}
    two = replace(BASE, steps=tuple(steps), params=PlanParams(hint_levels=2, redirects=0, l1_support="hints"))
    assert Problem("missing_fallback", "step 1 hint2") in completeness(two)


def text_of(content: PlanContent, asset_id: str, text: str) -> PlanContent:
    return replace(content, assets=tuple(replace(a, content=text) if a.asset_id == asset_id else a for a in content.assets))


@pytest.mark.invariant("CUR-I2", "unit")
def test_a_hint_that_says_or_spells_the_word_is_a_leak_at_every_level() -> None:
    for level in (1, 2, 3):
        for text in ("It is brave.", "It is b-r-a-v-e.", "Try braver."):
            content = text_of(BASE, f"brave-fb-hint{level}", text)
            assert Problem("leak", f"step 1 hint{level}") in completeness(content), (level, text)
            assert Problem("leak", f"step 6 hint{level}") in completeness(content)
            assert Problem("leak", f"w-brave hint{level}") in completeness(content)


def test_the_first_sound_and_a_synonym_are_not_leaks() -> None:
    content = text_of(BASE, "brave-fb-hint3", "It starts with the sound b r.")
    assert completeness(text_of(content, "brave-fb-hint2", "It means courageous.")) == []


@pytest.mark.invariant("CUR-I2", "unit")
def test_a_korean_hint_with_a_transliteration_blocks_publication_and_the_gloss_does_not() -> None:
    leaking = text_of(BASE, "brave-ko-meaning", "브레이브라는 뜻이에요.")
    assert wheres(completeness(leaking), "leak") == {"step 1 meaning_cue", "step 6 meaning_cue"}
    assert completeness(text_of(BASE, "brave-ko-meaning", "용감한 마음이에요.")) == []
    particle = text_of(BASE, "brave-ko-instruction", "브레이브를 말해 보세요.")  # a particle after the transliteration
    assert wheres(completeness(particle), "leak") == {"step 1 instruction", "step 6 instruction"}
    assert completeness(text_of(BASE, "brave-ko-instruction", "바나나를 말해 보세요.")) == []  # banana is not in this plan


def test_a_korean_line_that_says_a_later_word_leaks_at_the_step_before_it() -> None:
    content = text_of(BASE, "brave-ko-instruction", "카인드한 마음이에요.")
    assert Problem("leak", "step 1 instruction") in completeness(content)  # kind is not yet introduced at step 1
    assert Problem("leak", "step 6 instruction") not in completeness(content)  # but it is by the checks


def test_the_word_may_be_said_by_the_move_that_resolves_its_question_and_not_before() -> None:
    for move in ("confirm", "reveal", "acknowledge"):
        assert completeness(text_of(BASE, f"brave-fb-{move}", "Yes, brave!")) == [], move
    assert Problem("leak", "step 1 ask") in completeness(text_of(BASE, "brave-fb-ask", "Is it brave?"))
    assert Problem("leak", "step 1 redirect") in completeness(text_of(BASE, "brave-fb-redirect", "Say brave."))
    # the word of a later question stays hidden even in a move that resolves this one
    assert Problem("leak", "step 1 confirm") in completeness(text_of(BASE, "brave-fb-confirm", "Yes, brave and kind!"))
    # an item-level fallback (a review check) may say the word only when it resolves
    item_ask = completeness(text_of(BASE, "brave-fb-ask", "Is it brave?"))
    assert Problem("leak", "w-brave ask") in item_ask
    assert Problem("leak", "w-brave confirm") not in completeness(text_of(BASE, "brave-fb-confirm", "Yes, brave!"))


def test_a_story_that_conceals_a_word_must_not_say_it() -> None:
    assert Problem("leak", "step 0 narrate") in completeness(text_of(BASE, "brave-narrate", "A brave bird flew."))
    assert Problem("leak", "step 3 narrate") in completeness(text_of(BASE, "kind-narrate", "A kind girl shared lunch."))
    assert Problem("leak", "step 0 narrate") in completeness(text_of(BASE, "brave-narrate", "A kind bird flew."))  # a later word
    assert Problem("leak", "step 0 narrate") not in completeness(text_of(BASE, "brave-narrate", "Nobody said anything."))


def test_a_use_question_after_the_word_may_say_it_but_not_a_later_word() -> None:
    assert completeness(text_of(BASE, "brave-ask-open", "Can you use brave?")) == []
    assert Problem("leak", "step 2 ask_open") in completeness(text_of(BASE, "brave-ask-open", "Can you use kind?"))


def test_the_closing_and_resume_texts_say_no_word_of_the_plan_at_all() -> None:
    for asset_id, move in (("wrap-up", "wrap_up"), ("re-engage", "re_engage")):
        for text in ("Great job with brave!", "Great job with kind!", "Great job with b-r-a-v-e!"):
            assert Problem("leak", f"session {move}") in completeness(text_of(BASE, asset_id, text))
    assert Problem("leak", "step 8 recap") not in completeness(text_of(BASE, "recap", "We learned brave and kind. Great job!"))


def test_story_and_hint_seeds_never_say_their_own_word_but_examples_and_the_explanation_may() -> None:
    assert Problem("leak", "w-brave seed") in completeness(text_of(BASE, "brave-story", "A brave bird."))
    assert Problem("leak", "w-brave seed") in completeness(text_of(BASE, "brave-seed2", "It is brave."))
    assert Problem("leak", "w-brave seed") in completeness(text_of(BASE, "brave-story-robots", "A braver robot."))
    assert completeness(text_of(text_of(BASE, "brave-example", "The brave bird."), "brave-explanation", "Brave is a word.")) == []


def test_the_texts_a_child_may_hear_are_readable() -> None:
    long = " ".join(["word"] * 13) + "."
    assert wheres(completeness(text_of(BASE, "brave-example", long)), "unreadable") == {"brave-example"}
    assert wheres(completeness(text_of(BASE, "brave-ko-reexplain", "하나. 둘. 셋.")), "unreadable") == {"brave-ko-reexplain"}
    assert wheres(completeness(text_of(BASE, "recap", "One. Two. Three.")), "unreadable") == {"recap"}
    twelve = " ".join(["word"] * 12) + "."
    assert completeness(text_of(BASE, "brave-example", twelve)) == []
    unused = Asset("note-1", AssetKind.PICTURE, Usage.TEACHING, Language.EN, BASE.assets[0].source, "media/" + "x" * 300)
    assert completeness(replace(BASE, assets=(*BASE.assets, unused))) == []  # a picture's locator is not a text


def test_first_language_lines_are_required_with_hints_and_refused_without() -> None:
    steps = list(BASE.steps)
    for index in (1, 6, 7):
        for slot in ("meaning_cue", "reexplain"):
            lines = steps[index].l1
            partial = replace(steps[index], l1=replace(lines, **{slot: None}))
            found = completeness(replace(BASE, steps=(*steps[:index], partial, *steps[index + 1:])))
            assert Problem("missing_l1", f"step {index}") in found, (index, slot)
    assert completeness(replace(BASE, steps=tuple(
        replace(s, l1=replace(s.l1, instruction=None)) if s.l1 else s for s in steps))) == []
    without = build_content(("brave", "kind"), l1=False)
    lines = BASE.steps[1].l1
    with_lines = replace(without, steps=(without.steps[0], replace(without.steps[1], l1=lines), *without.steps[2:]),
                         assets=BASE.assets)
    assert Problem("l1_without_support", "step 1") in completeness(with_lines)
    assert Problem("missing_l1", "step 1") in completeness(replace(without, params=PlanParams(l1_support="hints")))


def test_an_item_needs_examples_story_seeds_three_hint_seeds_a_fitting_age_band_and_its_check_fallbacks() -> None:
    def broken(**changes) -> list[Problem]:
        return completeness(replace(BASE, items=(replace(BRAVE_ITEM, **changes), BASE.items[1])))

    assert Problem("missing_example", "w-brave") in broken(examples=())
    assert Problem("missing_story_seed", "w-brave") in broken(story_seeds=())
    assert Problem("hint_seeds", "w-brave") in broken(hint_seeds=BRAVE_ITEM.hint_seeds[:2])
    assert Problem("hint_seeds", "w-brave") in broken(hint_seeds=(*BRAVE_ITEM.hint_seeds, "brave-example"))
    assert Problem("age_band", "w-brave") in broken(age_band=AgeBand(6, 7))
    assert Problem("age_band", "w-brave") not in broken(age_band=AgeBand(4, 7))
    assert Problem("missing_fallback", "w-brave reveal") in broken(
        fallbacks=tuple(p for p in BRAVE_ITEM.fallbacks if p[0] != "reveal"))
    for word_set in ("A", "B"):
        assert Problem("no_assessment", "w-brave") in broken(word_set=word_set)
    assert not any(p.code == "no_assessment" for p in broken(word_set="C")) and broken(word_set=None) == []


# --- Approved and Licensed ---------------------------------------------------------------------------------------------


def test_every_asset_needs_an_approval_of_its_exact_hash_and_every_text_a_preapproval() -> None:
    approvals, preapprovals = full_evidence(BASE)
    assert approval_gaps(BASE, approvals, preapprovals) == []
    first = BASE.assets[0]
    fewer = frozenset(a for a in approvals if a.content_hash != first.content_hash)
    assert approval_gaps(BASE, fewer, preapprovals) == [Problem("unapproved", first.asset_id)]
    stale = fewer | {Approval(first.asset_id, "0" * 64, EDUCATOR, NOW)}
    assert approval_gaps(BASE, stale, preapprovals) == [Problem("unapproved", first.asset_id)]
    text = next(a for a in BASE.assets if a.kind is AssetKind.TEXT)
    without_verdict = frozenset(p for p in preapprovals if p.text_hash != text.text_hash)
    assert approval_gaps(BASE, approvals, without_verdict) == [Problem("not_preapproved", text.asset_id)]
    assert len(approval_gaps(BASE, frozenset(), frozenset())) == len(BASE.assets) + len(BASE.items) + sum(
        a.kind is AssetKind.TEXT for a in BASE.assets)


def test_an_approval_counts_for_every_asset_with_the_same_content() -> None:
    twin = Asset("twin-1", AssetKind.TEXT, Usage.TEACHING, Language.EN, BASE.assets[0].source, BASE.assets[0].content)
    content = replace(BASE, assets=(*BASE.assets, twin))
    approvals, preapprovals = full_evidence(BASE)
    assert approval_gaps(content, approvals, preapprovals) == []


@pytest.mark.invariant("CUR-I2", "unit")
def test_a_korean_line_needs_a_bilingual_educators_approval_and_so_does_korean_item_data() -> None:
    approvals, preapprovals = full_evidence(BASE)
    korean = next(a for a in BASE.assets if a.language is Language.KO)
    weaker = frozenset(replace(a, bilingual=False) if a.content_hash == korean.content_hash else a for a in approvals)
    gaps = approval_gaps(BASE, weaker, preapprovals)
    assert codes(gaps) == {"not_bilingual"} and korean.asset_id in wheres(gaps, "not_bilingual")
    english = next(a for a in BASE.assets if a.language is Language.EN)
    flagged = frozenset(replace(a, bilingual=True) if a.content_hash == english.content_hash else a for a in approvals)
    assert approval_gaps(BASE, flagged, preapprovals) == []  # an English text needs no bilingual reader
    lexical = BASE.items[0]
    unilingual = frozenset(replace(a, bilingual=False) if a.content_hash == lexical.lexical_hash else a for a in approvals)
    assert approval_gaps(BASE, unilingual, preapprovals) == [Problem("not_bilingual", lexical.lexical_id)]
    plain = replace(lexical, leak_spec=LeakSpec("brave"), pronunciation=Pronunciation(accepted=("brave",)))
    content = replace(BASE, items=(plain, BASE.items[1]))
    plain_evidence = frozenset({a for a in approvals if a.content_hash != lexical.lexical_hash}
                               | {Approval(plain.lexical_id, plain.lexical_hash, EDUCATOR, NOW)})
    assert approval_gaps(content, plain_evidence, preapprovals) == []
    assert approval_gaps(content, plain_evidence - {a for a in plain_evidence if a.content_hash == plain.lexical_hash},
                         preapprovals) == [Problem("unapproved", plain.lexical_id)]


@pytest.mark.invariant("CUR-I2", "unit")
def test_an_asset_under_a_licence_the_table_lacks_blocks_publication() -> None:
    assert licence_gaps(BASE) == []
    unlicensed = build_content(("brave", "kind"), source=UNLICENSED)
    assert len(licence_gaps(unlicensed)) == len(unlicensed.assets) and licence_gaps(unlicensed)[0].code == "unlicensed"
    assert licence_gaps(build_content(("brave", "kind"), source=OTHER_OWN)) == []
    unknown = replace(BASE.assets[0], source=Source("in-house", "all-rights-reserved"))
    assert licence_gaps(replace(BASE, assets=(unknown, *BASE.assets[1:]))) == [Problem("unlicensed", unknown.asset_id)]


# --- the aggregate -----------------------------------------------------------------------------------------------------


def lifecycle(status: Status, **options) -> PlanVersion:
    return version_of(status, **options)


def test_a_new_draft_starts_a_version_and_nothing_else_does() -> None:
    created = apply(None, CreateDraft("plan-1", 1, BASE))
    state, events = created
    assert state == PlanVersion("plan-1", 1, Status.DRAFT, BASE) and [e.type_ref for e in events] == ["DraftCreated@v1"]
    refused(decide(state, CreateDraft("plan-1", 1, BASE)), "exists", "that plan version already exists")
    for command in (Edit(BASE), Submit(), Reject(), Publish(), Retire(), Fork(2), Approve(Approval("a", HASH, "e", NOW)),
                    Preapprove(Preapproval(HASH, "v-1"))):
        refused(decide(None, command), "unknown_version", "that plan version does not exist")


@pytest.mark.parametrize(
    "bad",
    [lambda: PlanVersion("has space", 1, Status.DRAFT, BASE), lambda: PlanVersion("plan-1", 0, Status.DRAFT, BASE),
     lambda: PlanVersion("plan-1", True, Status.DRAFT, BASE)],
)
def test_a_plan_version_has_an_id_and_a_positive_version(bad) -> None:
    with pytest.raises(ValueError):
        bad()
    with pytest.raises(ValueError, match="^a plan id is a short identifier$"):
        PlanVersion("has space", 1, Status.DRAFT, BASE)
    with pytest.raises(ValueError, match="^a version is a positive integer$"):
        PlanVersion("plan-1", 0, Status.DRAFT, BASE)


@pytest.mark.invariant("CUR-I3", "unit")
@pytest.mark.parametrize("status", [Status.IN_REVIEW, Status.PUBLISHED, Status.RETIRED])
def test_only_a_draft_can_be_edited(status: Status) -> None:
    state = lifecycle(status)
    refused(decide(state, Edit(replace(BASE, level="other"))), "not_draft", "only a draft can be edited")
    draft = lifecycle(Status.DRAFT)
    edited, events = apply(draft, Edit(replace(BASE, level="other")))
    assert edited.content.level == "other" and edited.status is Status.DRAFT and [e.type_ref for e in events] == ["Edited@v1"]


def test_submitting_freezes_the_hash_and_sending_back_returns_to_draft() -> None:
    draft = lifecycle(Status.DRAFT)
    review, events = apply(draft, Submit())
    assert review.status is Status.IN_REVIEW and review.submitted_hash == BASE.hash and events[0].type_ref == "Submitted@v1"
    for status in (Status.IN_REVIEW, Status.PUBLISHED, Status.RETIRED):
        refused(decide(lifecycle(status), Submit()), "not_draft", "only a draft can be submitted")
    back, events = apply(review, Reject())
    assert back.status is Status.DRAFT and back.submitted_hash is None and events[0].type_ref == "Returned@v1"
    for status in (Status.DRAFT, Status.PUBLISHED, Status.RETIRED):
        refused(decide(lifecycle(status), Reject()), "not_in_review", "only a version in review can be sent back")


@pytest.mark.invariant("CUR-I2", "unit")
def test_a_plan_with_everything_in_order_publishes_and_records_its_hash() -> None:
    review = lifecycle(Status.IN_REVIEW)
    published, events = apply(review, Publish())
    assert published.status is Status.PUBLISHED and published.published_hash == BASE.hash
    assert [e.type_ref for e in events] == ["Published@v1"] and events[0].content_hash == BASE.hash
    for status in (Status.DRAFT, Status.PUBLISHED, Status.RETIRED):
        refused(decide(lifecycle(status), Publish()), "not_in_review", "only a version in review can be published")


@pytest.mark.invariant("CUR-I2", "unit")
def test_one_unapproved_text_blocks_publication_and_so_does_each_other_defect() -> None:
    expected = {"unapproved": "unapproved (1): unapproved brave-explanation"}
    content, evidence = defective(BASE, (), ("unapproved",))
    refused(decide(lifecycle(Status.IN_REVIEW, content=content, evidence=evidence), Publish()), "unapproved",
            expected["unapproved"])
    from tests.property.curriculum.builders import CONTENT_DEFECTS, EVIDENCE_DEFECTS

    for name, (code, _) in CONTENT_DEFECTS.items():
        content, evidence = defective(BASE, (name,))
        outcome = decide(lifecycle(Status.IN_REVIEW, content=content, evidence=evidence), Publish())
        refused(outcome, code)
    for name in EVIDENCE_DEFECTS:
        content, evidence = defective(BASE, (), (name,))
        refused(decide(lifecycle(Status.IN_REVIEW, content=content, evidence=evidence), Publish()), "unapproved")


@pytest.mark.invariant("CUR-I2", "unit")
def test_a_text_edited_after_its_approval_blocks_publication_until_it_is_approved_again() -> None:
    draft = lifecycle(Status.DRAFT)
    edited = text_of(BASE, "brave-example", "The brave bird flew home.")
    reopened, _ = apply(draft, Edit(edited))
    review, _ = apply(reopened, Submit())
    refused(decide(review, Publish()), "unapproved", "unapproved (2): unapproved brave-example, not_preapproved brave-example")
    changed = next(a for a in edited.assets if a.asset_id == "brave-example")
    both, _ = apply(review, Approve(Approval("brave-example", changed.content_hash, EDUCATOR, NOW)))
    refused(decide(both, Publish()), "unapproved", "unapproved (1): not_preapproved brave-example")
    ready, _ = apply(both, Preapprove(Preapproval(changed.text_hash, "verdict-new")))
    assert isinstance(decide(ready, Publish()), tuple)


@pytest.mark.invariant("CUR-I2", "unit")
def test_a_plan_with_an_asset_under_an_unlisted_licence_does_not_publish() -> None:
    content = build_content(("brave", "kind"), source=UNLICENSED)
    refused(decide(lifecycle(Status.IN_REVIEW, content=content), Publish()), "unlicensed")
    owned = build_content(("brave", "kind"), source=OTHER_OWN)
    assert isinstance(decide(lifecycle(Status.IN_REVIEW, content=owned), Publish()), tuple)


def test_the_rejection_reports_every_failing_predicate_and_names_the_first() -> None:
    content, evidence = defective(BASE, ("missing_fallback", "unlicensed"), ("unapproved",))
    outcome = decide(lifecycle(Status.IN_REVIEW, content=content, evidence=evidence), Publish())
    assert outcome == Rejection(
        "incomplete",
        "incomplete (1): missing_fallback step 1 hint2 | unapproved (1): unapproved brave-explanation"
        " | unlicensed (1): unlicensed brave-explanation")
    many = build_content(("brave", "kind"), source=UNLICENSED)
    detail = decide(lifecycle(Status.IN_REVIEW, content=many), Publish()).detail
    assert detail.startswith(f"unlicensed ({len(many.assets)}): unlicensed ") and detail.count(",") == 4  # at most five shown


def test_retiring_keeps_the_content_and_only_a_published_version_retires() -> None:
    published = lifecycle(Status.PUBLISHED)
    retired, events = apply(published, Retire())
    assert retired.status is Status.RETIRED and retired.content == published.content and events[0].type_ref == "Retired@v1"
    assert retired.published_hash == published.published_hash
    for status in (Status.DRAFT, Status.IN_REVIEW, Status.RETIRED):
        refused(decide(lifecycle(status), Retire()), "not_published", "only a published version can be retired")


@pytest.mark.invariant("CUR-I3", "unit")
def test_a_fork_is_a_new_draft_with_a_later_number_and_the_same_content_and_leaves_the_source_alone() -> None:
    published = lifecycle(Status.PUBLISHED)
    same, events = apply(published, Fork(2))
    assert same == published and events == (events[0],) and events[0].type_ref == "Forked@v1" and events[0].new_version == 2
    draft = forked_draft(published, events[0])
    assert (draft.plan_id, draft.version, draft.status) == ("plan-1", 2, Status.DRAFT)
    assert draft.content is published.content and draft.content_hash == published.content_hash
    assert draft.approvals == published.approvals and draft.preapprovals == published.preapprovals
    assert draft.submitted_hash is None and draft.published_hash is None


@pytest.mark.invariant("CUR-I3", "unit")
@pytest.mark.parametrize("status", [Status.DRAFT, Status.IN_REVIEW, Status.RETIRED])
def test_only_a_published_version_can_be_forked_into_a_later_number(status: Status) -> None:
    detail = "only a published version can be forked, into a later version number"
    refused(decide(lifecycle(status), Fork(2)), "cannot_fork", detail)
    published = lifecycle(Status.PUBLISHED, version=3)
    refused(decide(published, Fork(3)), "cannot_fork", detail)
    refused(decide(published, Fork(2)), "cannot_fork", detail)
    assert isinstance(decide(published, Fork(4)), tuple)


def test_approvals_and_verdicts_are_only_added_in_any_status() -> None:
    approval, verdict = Approval("brave-example", HASH, EDUCATOR, NOW), Preapproval(HASH, "verdict-1")
    for status in Status:
        state = lifecycle(status)
        after, events = apply(state, Approve(approval))
        assert approval in after.approvals and after.approvals >= state.approvals
        assert [e.type_ref for e in events] == ["ApprovalRecorded@v1"] and after.content == state.content
        after, events = apply(state, Preapprove(verdict))
        assert verdict in after.preapprovals and after.preapprovals >= state.preapprovals
        assert [e.type_ref for e in events] == ["PreapprovalRecorded@v1"]
    state = lifecycle(Status.DRAFT)
    once, _ = apply(state, Approve(approval))
    twice, _ = apply(once, Approve(approval))
    assert twice == once


@pytest.mark.parametrize(
    ("build", "message"),
    [
        (lambda: Approval("has space", HASH, "e", NOW), "an asset id is a short identifier"),
        (lambda: Approval("a", HASH, "has space", NOW), "an educator id is a short identifier"),
        (lambda: Approval("a", "A" * 64, "e", NOW), "a content hash is 64 lower-case hexadecimal digits"),
        (lambda: Approval("a", "a" * 63, "e", NOW), "a content hash is 64 lower-case hexadecimal digits"),
        (lambda: Approval("a", 5, "e", NOW), "a content hash is 64 lower-case hexadecimal digits"),
        (lambda: Approval("a", HASH, "e", datetime(2027, 1, 1)), "an approval has a UTC time"),
        (lambda: Approval("a", HASH, "e", datetime(2027, 1, 1, tzinfo=timezone(timedelta(hours=9)))), "an approval has a UTC time"),
        (lambda: Approval("a", HASH, "e", NOW, bilingual=1), "bilingual is a boolean"),
        (lambda: Preapproval("A" * 64, "v"), "a text hash is 64 lower-case hexadecimal digits"),
        (lambda: Preapproval(None, "v"), "a text hash is 64 lower-case hexadecimal digits"),
        (lambda: Preapproval(HASH, "has space"), "a verdict reference is a short identifier"),
    ],
)
def test_invalid_evidence_cannot_be_recorded(build, message: str) -> None:
    with pytest.raises(ValueError, match=f"^{message}$"):
        build()


def test_replaying_the_events_of_a_run_gives_the_same_state() -> None:
    state, log = None, []
    commands = [CreateDraft("plan-1", 1, BASE)] + [Approve(a) for a in sorted(full_evidence(BASE)[0], key=lambda a: a.asset_id)[:3]]
    commands += [Preapprove(p) for p in sorted(full_evidence(BASE)[1], key=lambda p: p.verdict_ref)[:3]] + [
        Edit(replace(BASE, level="other")), Edit(BASE), Submit(), Reject(), Submit()]
    for command in commands:
        state, events = apply(state, command)
        log += events
    rebuilt = None
    for event in log:
        rebuilt = evolve(rebuilt, event)
    assert rebuilt == state and state.status is Status.IN_REVIEW


# --- index rows --------------------------------------------------------------------------------------------------------


@pytest.mark.invariant("CUR-P1", "unit")
def test_the_index_rows_are_the_assets_attached_to_the_steps_of_the_frozen_content() -> None:
    assessed = build_content(("brave", "kind"), word_sets={"brave": "A", "kind": "B"}, attach_assessment=True)
    rows = index_rows("plan-1", 4, "f" * 64, assessed)
    assert all((r.plan_id, r.version, r.content_hash) == ("plan-1", 4, "f" * 64) for r in rows)
    by_step = {}
    for row in rows:
        by_step.setdefault(row.step, []).append(row.asset.asset_id)
    assert by_step[0] == ["brave-story", "brave-story-robots"] and by_step[1] == ["brave-picture", "brave-assess-1"]
    assert by_step[6] == ["brave-example"] and 2 not in by_step and 8 not in by_step
    assert [r.asset.usage for r in rows if r.asset.asset_id == "brave-assess-1"] == [Usage.ASSESSMENT]
    ghost = replace(assessed.steps[0], attached=("ghost", "brave-story"))
    assert [r.asset.asset_id for r in index_rows("p", 1, HASH, replace(assessed, steps=(ghost,)))] == ["brave-story"]
    assert index_rows("p", 1, HASH, replace(assessed, steps=())) == ()


def test_an_item_fingerprint_covers_the_item_and_the_exact_assets_it_names_and_nothing_else() -> None:
    from socratic_ai_tutor.curriculum.domain.plan import item_fingerprint

    item = BASE.items[0]
    base = item_fingerprint(BASE, item)
    assert len(base) == 64 and item_fingerprint(build_content(("brave", "banana")), item) == base  # other words do not matter
    assert item_fingerprint(build_content(("brave",), l1=False), item) == base  # nor do the plan's other assets
    changed = replace(BASE, assets=tuple(replace(a, content="Brave is another word.") if a.asset_id == "brave-explanation" else a
                                         for a in BASE.assets))
    assert item_fingerprint(changed, item) != base  # an asset the item names
    other_source = build_content(("brave", "kind"), source=OTHER_OWN)
    assert item_fingerprint(other_source, item) != base
    assert item_fingerprint(BASE, replace(item, level="pilot-2")) != base  # the item itself
    unrelated = replace(BASE, assets=tuple(replace(a, content="Great job, everyone!") if a.asset_id == "recap" else a
                                           for a in BASE.assets))
    assert item_fingerprint(unrelated, item) == base
    missing = replace(BASE, assets=tuple(a for a in BASE.assets if a.asset_id != "brave-explanation"))
    assert item_fingerprint(missing, item) != base  # a named asset that is not there is told from one that is


def test_every_slot_that_names_an_asset_reports_where_a_missing_or_misshapen_one_is() -> None:
    session = replace(BASE, session_fallbacks=(("re_engage", "re-engage"), ("wrap_up", "ghost")))
    assert Problem("unknown_asset", "session wrap_up") in completeness(session)
    misshapen = replace(BASE, session_fallbacks=(("re_engage", "re-engage"), ("wrap_up", "brave-picture")))
    assert Problem("wrong_asset", "session wrap_up") in completeness(misshapen)
    item = replace(BRAVE_ITEM, fallbacks=tuple((m, "ghost" if m == "reveal" else a) for m, a in BRAVE_ITEM.fallbacks))
    assert Problem("unknown_asset", "w-brave reveal") in completeness(replace(BASE, items=(item, BASE.items[1])))
    korean = replace(BRAVE_ITEM, fallbacks=tuple((m, "brave-ko-meaning" if m == "ask" else a) for m, a in BRAVE_ITEM.fallbacks))
    assert Problem("wrong_asset", "w-brave ask") in completeness(replace(BASE, items=(korean, BASE.items[1])))
    kind = BASE.steps[1].l1
    assert kind is not None
    bad_l1 = replace(BASE.steps[1], l1=replace(kind, reexplain="ghost"))
    assert Problem("unknown_asset", "step 1 reexplain") in completeness(replace(BASE, steps=(BASE.steps[0], bad_l1, *BASE.steps[2:])))


def test_lists_given_to_a_step_and_a_pronunciation_become_tuples() -> None:
    assert Step(StepKind.NARRATE, attached=["a", "b"]).attached == ("a", "b")
    assert Pronunciation(korean_transfer=["브레이브"]).korean_transfer == ("브레이브",)
    assert Pronunciation(accepted=["brave"], korean_transfer=("a",)).korean_transfer == ("a",)


def test_an_assessment_may_have_no_prompt_and_then_names_no_asset_for_it() -> None:
    spec = AssessmentSpec(["a", "b", "c", "d"], "a")
    assert spec.prompt is None and spec.choices == ("a", "b", "c", "d")
    assessed = build_content(("brave",), word_sets={"brave": "A"}).items[0]
    silent = replace(assessed, assessment=AssessmentSpec(assessed.assessment.choices, assessed.assessment.target))
    ids = silent.asset_ids()
    assert "brave-assess-prompt" not in ids and ids[-4:] == tuple(f"brave-assess-{n}" for n in (1, 2, 3, 4))
    assert len(ids) == len(assessed.asset_ids()) - 1


def test_the_next_question_a_step_ahead_is_hidden_even_from_the_move_that_resolves_this_one() -> None:
    back_to_back = replace(BASE, steps=(BASE.steps[1], BASE.steps[4]))  # the question on brave, then straight on kind
    assert [step.kind for step in back_to_back.steps] == [StepKind.ELICIT, StepKind.ELICIT]
    assert forbidden(back_to_back, 0, "ask") == (BRAVE, KIND) and concealed(back_to_back, 0) == (BRAVE, KIND)
    for move in ("confirm", "reveal", "acknowledge"):
        assert forbidden(back_to_back, 0, move) == (KIND,)
        assert forbidden(back_to_back, 1, move) == ()
    assert forbidden(back_to_back, 1, "hint2") == (KIND,) and concealed(back_to_back, 1) == (KIND,)


def test_a_story_after_its_question_is_reported_at_its_step() -> None:
    steps = list(BASE.steps)
    late = [*steps[1:], steps[0]]
    assert Problem("story_after_elicit", "step 8") in completeness(replace(BASE, steps=tuple(late)))


def test_a_version_cannot_begin_with_anything_but_its_creation() -> None:
    with pytest.raises(AssertionError, match="^a version starts with DraftCreated$"):
        evolve(None, Edited(BASE))
