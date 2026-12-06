"""The content of an inquiry and the checks of publication (specs/003-curriculum data-model.md §2 to §6, FR-CUR-1 to FR-CUR-4).

Values, concealment along the inquiry (CUR-D28), the units and their hashes (§4), the text items (§4, §5), completeness WF1 to WF12 (§3), the leak check,
readability, the licence, approval, the retrieval index rows and the authorship of units. The aggregate's commands are in `test_inquiry_aggregate.py`.
Every inquiry is invented (`tests/property/curriculum/builders.py`): there is no learner and no real essay in it.
"""

from __future__ import annotations

import unicodedata
from dataclasses import replace

import pytest

from socratic_ai_tutor.curriculum.domain.canonical import is_hash
from socratic_ai_tutor.curriculum.domain.content import Authorship, DraftRef, Format, MaterialKind, Provenance, Source, Usage
from socratic_ai_tutor.curriculum.domain.inquiry import (
    FALLBACK_NAMES,
    MAX_LABEL,
    MAX_MATERIAL,
    MAX_TEXT,
    MAX_TITLE,
    AssessmentQuestion,
    Claim,
    Concept,
    Fallbacks,
    InquiryContent,
    Material,
    Misconception,
    Option,
    Problem,
    RubricElement,
    TeachingQuestion,
    UnitAuthor,
    ai_drafted,
    completeness,
    index_rows,
    leak_gaps,
    licence_gaps,
    readability_gaps,
)
from socratic_ai_tutor.curriculum.domain.readability import LIMITS, Limits
from tests.property.curriculum.builders import (
    FALLBACKS,
    INQUIRY_ID,
    OWN,
    UNLICENSED,
    build_content,
    say,
    spec,
    with_claim,
    with_material,
    with_question,
)

TWO = build_content(2)  # c1 taught first, then c2; each with an assessment question of each format and two materials
SMALL = build_content(1, extras=False)


def forms(specs) -> set[str]:
    return {form for each in specs for form in each.forms}


def problems(found) -> set[tuple[str, str]]:
    return {(problem.code, problem.where) for problem in found}


def item_of(content: InquiryContent, text_id: str):
    return next(item for item in content.text_items if item.text_id == text_id)


def unit_hashes(content: InquiryContent) -> dict[str, str]:
    return {unit.unit_id: unit.hash for unit in content.units}


def changed_units(before: InquiryContent, after: InquiryContent) -> set[str]:
    old, new = unit_hashes(before), unit_hashes(after)
    return {unit_id for unit_id in old.keys() | new.keys() if old.get(unit_id) != new.get(unit_id)}


# --- the values --------------------------------------------------------------------------------------------------------------------


def test_the_invented_inquiries_are_what_the_tests_below_assume() -> None:
    assert completeness(TWO, INQUIRY_ID) == [] and completeness(SMALL, INQUIRY_ID) == []
    assert [q.question_id for q in TWO.teaching] == ["q1", "q2"] and TWO.first_positions == {"c1": 1, "c2": 2}


@pytest.mark.parametrize("make", [
    lambda: Concept("Bad Id", "x"), lambda: Concept("c", None), lambda: Concept("", "x"),
    lambda: RubricElement("E1", "d"), lambda: RubricElement("e1", 3), lambda: RubricElement("e1", "d", accepts="forms"),
    lambda: RubricElement("e1", "d", accepts=("not a spec",)), lambda: RubricElement("e1", "d", accepts=3),
    lambda: Misconception("M", "d", None), lambda: Misconception("m1", "d", "not a spec"), lambda: Misconception("m1", "d", None, probe=3),
    lambda: Misconception("m1", "d", None, challenge=None),
    lambda: Claim("C1", ("a",), "s"), lambda: Claim("c1", "a", "s"), lambda: Claim("c1", ("A",), "s"), lambda: Claim("c1", ("a",), 3),
    lambda: Claim("c1", ("a",), "s", rubric=("x",)), lambda: Claim("c1", ("a",), "s", concealed=("x",)),
    lambda: Claim("c1", ("a",), "s", misconceptions=("x",)), lambda: Claim("c1", (1,), "s"),
    lambda: Option("O", "t", True), lambda: Option("o", 3, True), lambda: Option("o", "t", "yes"), lambda: Option("o", "t", 1),
    lambda: TeachingQuestion("Q", "c1"), lambda: TeachingQuestion("q", "C"), lambda: TeachingQuestion("q", "c1", text=3),
    lambda: TeachingQuestion("q", "c1", redirect=None),
    lambda: AssessmentQuestion("x", "c1", "explain"), lambda: AssessmentQuestion("X", "c1", Format.EXPLAIN),
    lambda: AssessmentQuestion("x", "c1", Format.EXPLAIN, text=2), lambda: AssessmentQuestion("x", "c1", Format.CHOICE, options=("x",)),
    lambda: Material("M", "q1", Usage.SCAFFOLD, MaterialKind.EXAMPLE), lambda: Material("m", "Q", Usage.SCAFFOLD, MaterialKind.EXAMPLE),
    lambda: Material("m", "q1", Usage.ASSESSMENT, MaterialKind.EXAMPLE), lambda: Material("m", "q1", "scaffold", MaterialKind.EXAMPLE),
    lambda: Material("m", "q1", Usage.SCAFFOLD, "example"), lambda: Material("m", "q1", Usage.SCAFFOLD, MaterialKind.EXAMPLE, text=1),
    lambda: Material("m", "q1", Usage.SCAFFOLD, MaterialKind.EXAMPLE, locator=3),
    lambda: Fallbacks(frame=1), lambda: Fallbacks(re_engage=None),
])
def test_what_no_author_can_mean_is_refused(make) -> None:
    with pytest.raises(ValueError):
        make()


def test_what_a_draft_may_leave_out_is_held_for_the_checks_of_publication_to_report() -> None:
    assert Concept("c", "").label == "" and Claim("c1", (), "").concepts == () and Option("o", "", False).text == ""
    assert TeachingQuestion("q", "c1").text == "" and Misconception("m1", "", None).trigger is None
    assert Material("m", "q1", Usage.EXPLANATION, MaterialKind.COUNTER_EXAMPLE).locator is None
    assert Fallbacks().items() == tuple((name, "") for name in FALLBACK_NAMES)
    assert FALLBACK_NAMES == ("frame", "probe", "summarise", "wrap_up", "re_engage")


def test_collections_are_held_as_tuples_whatever_sequence_they_were_given_as() -> None:
    term = spec(["x"])
    element = RubricElement("e1", "d", [term])
    claim = Claim("c1", ["a", "b"], "s", [element], [term], [Misconception("m1", "d", term)])
    assert claim.concepts == ("a", "b") and claim.rubric == (element,) and claim.concealed == (term,) and element.accepts == (term,)
    assert AssessmentQuestion("x", "c1", Format.CHOICE, "t", [Option("o", "t", True)]).options == (Option("o", "t", True),)


@pytest.mark.parametrize("make", [
    lambda: replace(SMALL, title=None), lambda: replace(SMALL, for_minors="no"), lambda: replace(SMALL, for_minors=1),
    lambda: replace(SMALL, source="in-house"), lambda: replace(SMALL, fallbacks="text"), lambda: replace(SMALL, concepts=("x",)),
    lambda: replace(SMALL, claims="claims"), lambda: replace(SMALL, questions=(1,)), lambda: replace(SMALL, materials=("m",)),
    lambda: replace(SMALL, prerequisites=("Bad Id",)), lambda: replace(SMALL, prerequisites="inquiry-2"), lambda: replace(SMALL, prerequisites=(3,)),
])
def test_an_inquiry_content_refuses_what_is_not_an_inquiry(make) -> None:
    with pytest.raises(ValueError):
        make()


def test_for_minors_may_be_missing_in_a_draft() -> None:
    assert replace(SMALL, for_minors=None).for_minors is None and replace(SMALL, for_minors=True).for_minors is True


def test_a_unit_authorship_pairs_ai_with_a_reference_and_a_person_with_none() -> None:
    ref = DraftRef("curriculum.draft", "c", "r")
    assert UnitAuthor("title", Authorship.AI_DRAFTED, ref).draft_ref == ref and UnitAuthor("title", Authorship.PERSON).draft_ref is None
    for bad in (lambda: UnitAuthor("title", Authorship.AI_DRAFTED), lambda: UnitAuthor("title", Authorship.PERSON, ref),
                lambda: UnitAuthor("Bad", Authorship.PERSON), lambda: UnitAuthor("title", "person"),
                lambda: UnitAuthor("title", Authorship.AI_DRAFTED, "ref")):
        with pytest.raises(ValueError):
            bad()


def test_every_unit_of_a_content_can_be_marked_as_proposed_by_one_model_call() -> None:
    ref = DraftRef("assistant-session", "none", "none")
    marked = ai_drafted(SMALL, ref)
    assert [m.unit_id for m in marked] == [u.unit_id for u in SMALL.units] and all(m.draft_ref == ref and m.authorship is Authorship.AI_DRAFTED for m in marked)


def test_a_problem_names_a_code_and_a_place_never_a_text() -> None:
    assert str(Problem("leak", "q1.l2")) == "leak q1.l2"


# --- concealment along the inquiry (CUR-D28) -------------------------------------------------------------------------------------------


@pytest.mark.invariant("CUR-I2", "unit")
def test_the_first_position_of_a_claim_is_its_first_teaching_question_numbered_from_one() -> None:
    three = build_content(3, order=[2, 0, 1])
    assert three.first_positions == {"c3": 1, "c1": 2, "c2": 3}
    assert [q.question_id for q in three.teaching] == ["q1", "q2", "q3"] and all(isinstance(q, TeachingQuestion) for q in three.teaching)
    assert three.position_of("q2") == 2 and three.position_of("x1") is None and three.position_of("nope") is None


@pytest.mark.invariant("CUR-I2", "unit")
def test_a_claim_with_two_teaching_questions_is_first_where_its_first_question_is() -> None:
    questions = (*SMALL.questions, TeachingQuestion("q2", "c1"))
    assert replace(SMALL, questions=questions).first_positions == {"c1": 1}


@pytest.mark.invariant("CUR-I2", "unit")
def test_assessment_questions_take_no_position() -> None:
    assert [q.question_id for q in TWO.teaching] == ["q1", "q2"] and TWO.position_of("x1") is None


@pytest.mark.invariant("CUR-I2", "unit")
def test_the_forbidden_sets_are_the_terms_of_the_claims_not_yet_resolved() -> None:
    three = build_content(3, order=[2, 0, 1])  # taught: c3 (position 1), c1 (2), c2 (3)
    terms = {claim: forms(three.terms[claim]) for claim in ("c1", "c2", "c3")}
    assert forms(three.f_pre(1)) == terms["c1"] | terms["c2"] | terms["c3"]
    assert forms(three.f_pre(2)) == terms["c1"] | terms["c2"] and forms(three.f_pre(3)) == terms["c2"] and three.f_pre(4) == ()
    assert forms(three.f_exp(1)) == terms["c1"] | terms["c2"] and forms(three.f_exp(2)) == terms["c2"] and three.f_exp(3) == ()
    assert forms(three.f_gen()) == terms["c1"] | terms["c2"] | terms["c3"]
    assert next(forms([s]) for s in three.f_pre(1)) == forms(three.terms["c3"][:1])  # the claims come in teaching order


@pytest.mark.invariant("CUR-I2", "unit")
def test_a_claim_with_no_teaching_question_hides_nothing_and_is_hidden_nowhere() -> None:
    content = replace(TWO, questions=tuple(q for q in TWO.questions if q.claim_id != "c2"), materials=())
    assert content.first_positions == {"c1": 1} and forms(content.f_gen()) == forms(content.terms["c1"])
    assert forms(content.f_pre(1)) == forms(content.terms["c1"])


@pytest.mark.invariant("CUR-I2", "unit")
def test_the_terms_of_a_claim_are_its_concealed_specs_and_claims_that_repeat_an_id_merge() -> None:
    twin = replace(SMALL.claims[0], concealed=(spec(["extra term"]),))
    content = replace(SMALL, claims=(*SMALL.claims, twin))
    assert forms(content.terms["c1"]) == forms(SMALL.claims[0].concealed) | {"extra term"}


# --- units and hashes (§4) ----------------------------------------------------------------------------------------------------------------


@pytest.mark.invariant("CUR-I2", "unit")
@pytest.mark.invariant("CUR-I3", "unit")
def test_the_units_of_an_inquiry_are_its_texts_concepts_claims_misconceptions_materials_and_the_structure() -> None:
    expected = {"title", "structure", *(f"fallback.{name}" for name in FALLBACK_NAMES), "concept.evidence", "concept.sampling", "claim.c1", "claim.c2",
                "misconception.c1.m1", "misconception.c2.m1", "material.m1a", "material.m1b", "material.m2a", "material.m2b",
                "x1.text", "y1.text", "y1.option.o1", "y1.option.o2", "y1.option.o3", "x2.text", "y2.text", "y2.option.o1", "y2.option.o2", "y2.option.o3"}
    expected |= {f"q{n}.{part}" for n in (1, 2) for part in ("text", "l1", "l2", "l3", "l4", "explanation", "acknowledge", "redirect")}
    assert {unit.unit_id for unit in TWO.units} == expected and len(TWO.units) == 43


@pytest.mark.invariant("CUR-I2", "unit")
@pytest.mark.invariant("CUR-I3", "unit")
def test_units_come_in_id_order_with_a_kind_a_hash_and_the_licence_of_the_source() -> None:
    units = TWO.units
    assert [u.unit_id for u in units] == sorted(u.unit_id for u in units)
    assert all(is_hash(u.hash) and u.licence == "in-house" for u in units)
    assert {u.unit_id: u.kind for u in units}["structure"] == "structure" and {u.unit_id: u.kind for u in units}["claim.c1"] == "claim"
    kinds = {u.unit_id: u.kind for u in units}
    assert kinds["title"] == kinds["q1.l1"] == kinds["y1.option.o1"] == "text"
    assert kinds["concept.evidence"] == "concept" and kinds["misconception.c1.m1"] == "misconception" and kinds["material.m1a"] == "material"


@pytest.mark.invariant("CUR-I2", "unit")
@pytest.mark.invariant("CUR-I3", "unit")
def test_a_content_has_one_unit_per_thing_to_approve_and_no_two_share_an_id() -> None:
    ids = [u.unit_id for u in TWO.units]
    assert len(ids) == len(set(ids))
    assert len([i for i in ids if i.startswith("q") and i.count(".") == 1]) == 16  # eight texts of each of two teaching questions


@pytest.mark.invariant("CUR-I2", "unit")
@pytest.mark.invariant("CUR-I3", "unit")
def test_a_hash_does_not_depend_on_how_the_content_was_built() -> None:
    again = build_content(2)
    assert again is not TWO and again.hash == TWO.hash and unit_hashes(again) == unit_hashes(TWO)


@pytest.mark.invariant("CUR-I2", "unit")
@pytest.mark.invariant("CUR-I3", "unit")
def test_the_content_hash_is_cached_and_is_the_hash_of_the_whole_content() -> None:
    assert is_hash(TWO.hash) and TWO.hash == TWO.hash and TWO.hash != SMALL.hash


@pytest.mark.parametrize(("edit", "units"), [
    (lambda c: replace(c, title="Another title"), {"title"}),
    (lambda c: replace(c, fallbacks=replace(c.fallbacks, wrap_up="Goodbye for now.")), {"fallback.wrap_up"}),
    (lambda c: with_question(c, "q1", l2="A different second hint?"), {"q1.l2"}),
    (lambda c: with_question(c, "q2", explanation="A different explanation."), {"q2.explanation"}),
    (lambda c: with_question(c, "x1", text="A different assessment question?"), {"x1.text"}),
    (lambda c: replace(c, concepts=(replace(c.concepts[0], label="a new label"), *c.concepts[1:])), {"concept.evidence"}),
    (lambda c: with_claim(c, "c1", statement="A different statement."), {"claim.c1"}),
    (lambda c: with_claim(c, "c1", rubric=(RubricElement("e1", "another thing to say", c.claims[0].rubric[0].accepts),)), {"claim.c1"}),
    (lambda c: with_claim(c, "c1", concealed=(*c.claims[0].concealed, spec(["more"]))), {"claim.c1"}),
    (lambda c: with_claim(c, "c1", misconceptions=(replace(c.claims[0].misconceptions[0], description="another error"),)), {"misconception.c1.m1"}),
    (lambda c: with_claim(c, "c1", misconceptions=(replace(c.claims[0].misconceptions[0], probe="Another probe?"),)), {"misconception.c1.m1"}),
    (lambda c: with_material(c, "m1a", text="Another example."), {"material.m1a"}),
    (lambda c: with_material(c, "m1b", locator="Section 9"), {"material.m1b"}),
    (lambda c: with_material(c, "m1b", kind=MaterialKind.ANALOGY), {"material.m1b"}),
])
@pytest.mark.invariant("CUR-I2", "unit")
@pytest.mark.invariant("CUR-I3", "unit")
def test_an_edit_changes_the_hash_of_the_unit_it_touches_and_of_no_other(edit, units) -> None:
    after = edit(TWO)
    assert changed_units(TWO, after) == units and after.hash != TWO.hash


@pytest.mark.invariant("CUR-I2", "unit")
@pytest.mark.invariant("CUR-I3", "unit")
def test_an_option_is_a_unit_of_its_own_with_its_correctness_in_its_hash() -> None:
    flipped = replace(TWO, questions=tuple(
        replace(q, options=tuple(replace(o, correct=(o.option_id == "o2")) for o in q.options)) if q.question_id == "y1" else q for q in TWO.questions))
    assert changed_units(TWO, flipped) == {"y1.option.o1", "y1.option.o2"}


@pytest.mark.invariant("CUR-I2", "unit")
@pytest.mark.invariant("CUR-I3", "unit")
def test_the_arrangement_is_the_structure_unit_and_nothing_else() -> None:
    reordered = replace(TWO, questions=(TWO.questions[1], TWO.questions[0], *TWO.questions[2:]))
    assert changed_units(TWO, reordered) == {"structure"}
    assert changed_units(TWO, replace(TWO, for_minors=True)) == {"structure"} and changed_units(TWO, replace(TWO, for_minors=None)) == {"structure"}
    assert changed_units(TWO, replace(TWO, prerequisites=("inquiry-9",))) == {"structure"}
    moved = with_material(TWO, "m1a", question_id="q2")
    assert changed_units(TWO, moved) == {"structure"}
    retargeted = with_question(TWO, "x1", claim_id="c2")
    assert changed_units(TWO, retargeted) == {"structure"}


@pytest.mark.invariant("CUR-I2", "unit")
@pytest.mark.invariant("CUR-I3", "unit")
def test_the_provenance_is_part_of_the_structure_unit_only() -> None:
    other = replace(OWN, origin=replace(OWN.origin, content_hash="sha256:" + "1" * 64))
    assert changed_units(TWO, replace(TWO, source=other)) == {"structure"}
    renamed = replace(OWN, origin=replace(OWN.origin, name="another-name.md"))
    assert changed_units(TWO, replace(TWO, source=renamed)) == {"structure"}
    assert changed_units(TWO, replace(TWO, source=Source("in-house", "in-house", None))) == {"structure"}


@pytest.mark.invariant("CUR-I2", "unit")
@pytest.mark.invariant("CUR-I3", "unit")
def test_the_licence_is_part_of_every_unit_so_a_change_of_licence_needs_every_approval_again() -> None:
    relicensed = replace(TWO, source=UNLICENSED)
    assert changed_units(TWO, relicensed) == {unit.unit_id for unit in TWO.units}
    assert {unit.licence for unit in relicensed.units} == {"synthetic-unlicensed"}


@pytest.mark.invariant("CUR-I2", "unit")
@pytest.mark.invariant("CUR-I3", "unit")
def test_the_same_words_typed_with_composed_or_decomposed_accents_hash_alike() -> None:
    composed = replace(TWO, title="Café society")
    decomposed = replace(TWO, title=unicodedata.normalize("NFD", "Café society"))
    assert composed.hash == decomposed.hash and unit_hashes(composed) == unit_hashes(decomposed)


@pytest.mark.invariant("CUR-I2", "unit")
@pytest.mark.invariant("CUR-I3", "unit")
def test_the_hash_of_a_unit_is_the_same_in_any_content_that_holds_it_unchanged() -> None:
    shorter = replace(TWO, materials=TWO.materials[:2])
    assert unit_hashes(shorter)["title"] == unit_hashes(TWO)["title"] and unit_hashes(shorter)["q1.l1"] == unit_hashes(TWO)["q1.l1"]


# --- text items and their forbidden terms (§4, §5) -----------------------------------------------------------------------------------------


@pytest.mark.invariant("CUR-I2", "unit")
def test_every_text_of_the_content_is_a_text_item_with_the_id_of_its_unit() -> None:
    items = {item.text_id: item for item in TWO.text_items}
    unit_ids = {unit.unit_id for unit in TWO.units}
    assert len(items) == len(TWO.text_items) and {item.unit_id for item in items.values()} <= unit_ids
    assert items["q1.text"].unit_id == "q1.text" and items["q1.l3"].unit_id == "q1.l3" and items["x1.text"].unit_id == "x1.text"
    assert items["misconception.c1.m1.probe"].unit_id == items["misconception.c1.m1.challenge"].unit_id == "misconception.c1.m1"
    assert items["material.m1a"].unit_id == "material.m1a" and items["y1.option.o1"].unit_id == "y1.option.o1"
    assert items["q1.l1"].text == TWO.teaching[0].l1 and items["title"].text == TWO.title and items["fallback.frame"].text == FALLBACKS.frame


@pytest.mark.invariant("CUR-I2", "unit")
def test_a_pre_explanation_text_hides_every_claim_whose_first_question_is_this_one_or_later() -> None:
    for text_id in ("q1.text", "q1.l1", "q1.l2", "q1.l3", "q1.l4", "q1.redirect"):
        item = item_of(TWO, text_id)
        assert forms(item.forbidden) == forms(TWO.f_pre(1)) == forms(TWO.terms["c1"]) | forms(TWO.terms["c2"]) and item.readability == "spoken"
    for text_id in ("q2.text", "q2.l1", "q2.l4", "q2.redirect"):
        assert forms(item_of(TWO, text_id).forbidden) == forms(TWO.terms["c2"])


@pytest.mark.invariant("CUR-I2", "unit")
def test_the_explanation_and_the_acknowledgement_may_state_their_own_claims_terms_but_not_a_later_claims() -> None:
    assert forms(item_of(TWO, "q1.explanation").forbidden) == forms(TWO.terms["c2"]) and forms(item_of(TWO, "q1.acknowledge").forbidden) == forms(TWO.terms["c2"])
    assert item_of(TWO, "q2.explanation").forbidden == () and item_of(TWO, "q2.acknowledge").forbidden == ()
    assert item_of(TWO, "q1.explanation").readability == "explanation" and item_of(TWO, "q1.acknowledge").readability == "spoken"


@pytest.mark.invariant("CUR-I2", "unit")
def test_the_title_and_the_generic_fallbacks_hide_every_claim_with_a_question_and_the_summary_none() -> None:
    everything = forms(TWO.terms["c1"]) | forms(TWO.terms["c2"])
    for text_id in ("title", "fallback.frame", "fallback.probe", "fallback.wrap_up", "fallback.re_engage"):
        item = item_of(TWO, text_id)
        assert forms(item.forbidden) == everything and item.readability == "spoken", text_id
    summary = item_of(TWO, "fallback.summarise")
    assert summary.forbidden == () and summary.readability == "explanation"


@pytest.mark.invariant("CUR-I2", "unit")
def test_an_assessment_question_hides_its_own_claims_terms_and_an_option_hides_nothing() -> None:
    assert forms(item_of(TWO, "x1.text").forbidden) == forms(TWO.terms["c1"]) and forms(item_of(TWO, "y2.text").forbidden) == forms(TWO.terms["c2"])
    assert item_of(TWO, "y1.option.o1").forbidden == () and item_of(TWO, "y1.option.o1").readability == "spoken"
    assert item_of(TWO, "x1.text").readability == "spoken"


@pytest.mark.invariant("CUR-I2", "unit")
def test_a_misconception_probe_and_challenge_hide_what_is_still_concealed_where_their_claim_is_first_asked() -> None:
    for part in ("probe", "challenge"):
        assert forms(item_of(TWO, f"misconception.c1.m1.{part}").forbidden) == forms(TWO.terms["c1"]) | forms(TWO.terms["c2"])
        assert forms(item_of(TWO, f"misconception.c2.m1.{part}").forbidden) == forms(TWO.terms["c2"])
    reversed_ = build_content(2, order=[1, 0])  # c2 is asked first now: its misconception hides both, c1's only its own
    assert forms(item_of(reversed_, "misconception.c1.m1.probe").forbidden) == forms(reversed_.terms["c1"])
    assert forms(item_of(reversed_, "misconception.c2.m1.probe").forbidden) == forms(reversed_.terms["c1"]) | forms(reversed_.terms["c2"])


@pytest.mark.invariant("CUR-I2", "unit")
def test_a_misconception_of_a_claim_that_is_never_asked_hides_nothing() -> None:
    content = replace(TWO, questions=tuple(q for q in TWO.questions if q.claim_id != "c2"), materials=())
    assert item_of(content, "misconception.c2.m1.probe").forbidden == ()


@pytest.mark.invariant("CUR-I2", "unit")
def test_a_scaffold_material_hides_what_a_question_hides_before_its_explanation_and_an_explanation_material_what_it_hides_after() -> None:
    assert forms(item_of(TWO, "material.m1a").forbidden) == forms(TWO.f_pre(1)) and forms(item_of(TWO, "material.m1b").forbidden) == forms(TWO.f_exp(1))
    assert forms(item_of(TWO, "material.m2a").forbidden) == forms(TWO.f_pre(2)) and item_of(TWO, "material.m2b").forbidden == ()
    for text_id in ("material.m1a", "material.m1b"):
        assert item_of(TWO, text_id).readability is None and item_of(TWO, text_id).preapproved is False and item_of(TWO, text_id).role.startswith("material_")


@pytest.mark.invariant("CUR-I2", "unit")
def test_a_material_that_names_no_teaching_question_hides_nothing_here_and_is_a_problem_of_completeness() -> None:
    content = with_material(TWO, "m1a", question_id="q9")
    assert item_of(content, "material.m1a").forbidden == ()
    assert ("unknown_reference", "material.m1a") in problems(completeness(content, INQUIRY_ID))


@pytest.mark.invariant("CUR-I2", "unit")
def test_every_text_but_a_material_needs_a_verdict_of_005() -> None:
    assert all(item.preapproved for item in TWO.text_items if not item.text_id.startswith("material."))
    assert not any(item.preapproved for item in TWO.text_items if item.text_id.startswith("material."))
    assert {item.role for item in TWO.text_items} >= {"title", "frame", "probe", "summarise", "wrap_up", "re_engage", "question", "l1", "l2", "l3", "l4",
                                                        "explanation", "acknowledge", "redirect", "assessment_question", "option", "misconception_probe",
                                                        "misconception_challenge", "material_scaffold", "material_explanation"}


# --- completeness (WF1 to WF12) ------------------------------------------------------------------------------------------------------------


def duplicate(items, index=0):
    return (*items, items[index])


@pytest.mark.parametrize(("edit", "expected"), [
    (lambda c: replace(c, concepts=duplicate(c.concepts)), ("duplicate_id", "concept.evidence")),
    (lambda c: replace(c, claims=duplicate(c.claims)), ("duplicate_id", "claim.c1")),
    (lambda c: replace(c, questions=duplicate(c.questions)), ("duplicate_id", "q1")),
    (lambda c: replace(c, materials=duplicate(c.materials)), ("duplicate_id", "material.m1a")),
    (lambda c: with_claim(c, "c1", rubric=duplicate(c.claims[0].rubric)), ("duplicate_id", "claim.c1.e1")),
    (lambda c: with_claim(c, "c1", misconceptions=duplicate(c.claims[0].misconceptions)), ("duplicate_id", "claim.c1.m1")),
    (lambda c: with_question(c, "y1", options=duplicate(c.questions[2 + 1].options)), ("duplicate_id", "y1.option.o1")),
    (lambda c: replace(c, prerequisites=("inquiry-2", "inquiry-2")), ("duplicate_id", "prerequisite.inquiry-2")),
    (lambda c: with_claim(c, "c1", concepts=("evidence", "ghost")), ("unknown_reference", "claim.c1")),
    (lambda c: with_question(c, "q1", claim_id="c9"), ("unknown_reference", "q1")),
    (lambda c: with_question(c, "x1", claim_id="c9"), ("unknown_reference", "x1")),
    (lambda c: with_material(c, "m2b", question_id="x1"), ("unknown_reference", "material.m2b")),
    (lambda c: replace(c, concepts=()), ("missing_field", "concepts")),
    (lambda c: replace(c, claims=()), ("missing_field", "claims")),
    (lambda c: with_claim(c, "c1", concepts=()), ("missing_field", "claim.c1")),
    (lambda c: replace(c, concepts=(*c.concepts, Concept("unused", "an idea no claim bears on"))), ("missing_field", "concept.unused")),
    (lambda c: replace(c, for_minors=None), ("missing_field", "for_minors")),
    (lambda c: with_claim(c, "c1", misconceptions=(replace(c.claims[0].misconceptions[0], trigger=None),)), ("missing_field", "misconception.c1.m1")),
    (lambda c: with_claim(c, "c1", rubric=()), ("no_rubric", "claim.c1")),
    (lambda c: with_claim(c, "c1", rubric=(RubricElement("e1", "say it"),)), ("no_rubric", "claim.c1.e1")),
    (lambda c: with_claim(c, "c1", concealed=()), ("no_concealed_term", "claim.c1")),
    (lambda c: with_claim(c, "c1", rubric=(RubricElement("e1", "say it", (spec(["a phrase nobody conceals"]),)),)), ("rubric_term_not_concealed", "claim.c1.e1")),
    (lambda c: with_claim(c, "c2", concealed=(*c.claims[1].concealed, spec(["evidence"]))), ("shared_term", "claim.c2 claim.c1")),
    (lambda c: replace(c, questions=tuple(q for q in c.questions if q.claim_id != "c2")), ("no_teaching_question", "claim.c2")),
    (lambda c: replace(c, questions=(), materials=()), ("no_teaching_question", "questions")),
    (lambda c: with_question(c, "x1", options=(Option("o1", "an option", True),)), ("bad_options", "x1")),
    (lambda c: with_question(c, "y1", options=(Option("o1", "only one", True),)), ("bad_options", "y1")),
    (lambda c: with_question(c, "y1", options=tuple(replace(o, correct=False) for o in c.questions[3].options)), ("bad_options", "y1")),
    (lambda c: with_question(c, "y1", options=tuple(replace(o, correct=True) for o in c.questions[3].options)), ("bad_options", "y1")),
    (lambda c: replace(c, prerequisites=(INQUIRY_ID,)), ("bad_prerequisite", "prerequisite.inquiry-1")),
    (lambda c: replace(c, title="  "), ("missing_text", "title")),
    (lambda c: replace(c, fallbacks=replace(c.fallbacks, frame="")), ("missing_fallback", "fallback.frame")),
    (lambda c: with_question(c, "q2", l3=" \n"), ("missing_text", "q2.l3")),
    (lambda c: with_material(c, "m1a", text=""), ("missing_text", "material.m1a")),
    (lambda c: with_claim(c, "c1", statement=""), ("missing_text", "claim.c1")),
    (lambda c: with_claim(c, "c1", rubric=(RubricElement("e1", " ", c.claims[0].rubric[0].accepts),)), ("missing_text", "claim.c1.e1")),
    (lambda c: with_claim(c, "c1", misconceptions=(replace(c.claims[0].misconceptions[0], description=""),)), ("missing_text", "misconception.c1.m1")),
    (lambda c: replace(c, concepts=(Concept("evidence", ""), *c.concepts[1:])), ("missing_text", "concept.evidence")),
    (lambda c: replace(c, source=replace(c.source, origin=None)), ("bad_provenance", "source.origin")),
])
@pytest.mark.invariant("CUR-I2", "unit")
def test_each_rule_of_completeness_reports_its_code_and_where(edit, expected) -> None:
    assert completeness(TWO, INQUIRY_ID) == []
    assert expected in problems(completeness(edit(TWO), INQUIRY_ID))


@pytest.mark.invariant("CUR-I2", "unit")
def test_a_content_that_is_complete_has_no_problem_and_the_inquiry_id_only_matters_to_wf9() -> None:
    assert completeness(TWO) == [] and completeness(TWO, "inquiry-77") == []
    with_self = replace(TWO, prerequisites=("inquiry-77",))
    assert completeness(with_self) == [] and ("bad_prerequisite", "prerequisite.inquiry-77") in problems(completeness(with_self, "inquiry-77"))


@pytest.mark.invariant("CUR-I2", "unit")
def test_the_limits_on_the_length_of_a_text_are_those_of_wf12() -> None:
    assert (MAX_TEXT, MAX_MATERIAL, MAX_TITLE, MAX_LABEL) == (2000, 4000, 120, 80)
    assert ("unreadable", "q1.l1") in problems(completeness(with_question(TWO, "q1", l1="x" * (MAX_TEXT + 1)), INQUIRY_ID))
    assert ("unreadable", "q1.l1") not in problems(completeness(with_question(TWO, "q1", l1="x" * MAX_TEXT), INQUIRY_ID))
    assert ("unreadable", "material.m1a") not in problems(completeness(with_material(TWO, "m1a", text="x" * MAX_MATERIAL), INQUIRY_ID))
    assert ("unreadable", "material.m1a") in problems(completeness(with_material(TWO, "m1a", text="x" * (MAX_MATERIAL + 1)), INQUIRY_ID))
    assert ("unreadable", "title") in problems(completeness(replace(TWO, title="t" * (MAX_TITLE + 1)), INQUIRY_ID))
    assert ("unreadable", "title") not in problems(completeness(replace(TWO, title="t" * MAX_TITLE), INQUIRY_ID))
    assert ("unreadable", "concept.evidence") in problems(completeness(replace(TWO, concepts=(Concept("evidence", "c" * (MAX_LABEL + 1)), *TWO.concepts[1:])), INQUIRY_ID))
    assert ("unreadable", "concept.evidence") not in problems(completeness(replace(TWO, concepts=(Concept("evidence", "c" * MAX_LABEL), *TWO.concepts[1:])), INQUIRY_ID))
    assert ("unreadable", "claim.c1") in problems(completeness(with_claim(TWO, "c1", statement="s" * (MAX_TEXT + 1)), INQUIRY_ID))
    assert ("unreadable", "claim.c1") not in problems(completeness(with_claim(TWO, "c1", statement="s" * MAX_TEXT), INQUIRY_ID))


@pytest.mark.invariant("CUR-I2", "unit")
def test_a_provenance_is_well_formed_or_the_inquiry_is_incomplete() -> None:
    for origin in (replace(OWN.origin, system="drive"), replace(OWN.origin, content_hash=""), replace(OWN.origin, name=" "),
                   replace(OWN.origin, document_id=""), None):
        assert ("bad_provenance", "source.origin") in problems(completeness(replace(TWO, source=replace(OWN, origin=origin)), INQUIRY_ID))
    assert isinstance(OWN.origin, Provenance)


@pytest.mark.invariant("CUR-I2", "unit")
def test_a_rubric_form_must_be_stated_by_a_concealed_term_of_the_same_claim_not_of_another() -> None:
    other_claims_term = TWO.claims[1].concealed[0].forms[0]
    borrowed = with_claim(TWO, "c1", rubric=(RubricElement("e1", "d", (spec([other_claims_term]),)),))
    assert ("rubric_term_not_concealed", "claim.c1.e1") in problems(completeness(borrowed, INQUIRY_ID))


@pytest.mark.invariant("CUR-I2", "unit")
def test_every_accepted_form_of_every_accepted_spec_is_checked_not_the_first_only() -> None:
    good = TWO.claims[0].rubric[0].accepts[0]
    mixed = with_claim(TWO, "c1", rubric=(RubricElement("e1", "d", (replace(good, forms=(*good.forms, "an unconcealed phrase")),)),))
    assert ("rubric_term_not_concealed", "claim.c1.e1") in problems(completeness(mixed, INQUIRY_ID))


@pytest.mark.invariant("CUR-I2", "unit")
def test_concealed_forms_that_one_claim_states_for_another_are_shared_terms_in_both_directions() -> None:
    twin = with_claim(TWO, "c2", concealed=(*TWO.claims[1].concealed, spec(["EVIDENCE"])))  # case does not make a different term
    found = problems(completeness(twin, INQUIRY_ID))
    assert ("shared_term", "claim.c2 claim.c1") in found and ("shared_term", "claim.c1 claim.c2") in found


# --- LeakFree (§5, CUR-D28, CUR-D29) --------------------------------------------------------------------------------------------------------


@pytest.mark.invariant("CUR-I2", "unit")
def test_the_invented_inquiries_leak_nothing() -> None:
    assert leak_gaps(TWO) == [] and leak_gaps(SMALL) == []


def leaking(content: InquiryContent, text_id: str) -> bool:
    return Problem("leak", text_id) in leak_gaps(content)


@pytest.mark.invariant("CUR-I2", "unit")
def test_a_scaffold_at_level_two_or_the_partial_explanation_at_level_four_that_says_a_concealed_term_is_a_leak() -> None:
    term = TWO.claims[0].concealed[0].forms[0]
    assert leaking(with_question(TWO, "q1", l2=say(TWO.teaching[0].l2, term)), "q1.l2")
    assert leaking(with_question(TWO, "q1", l4=say(TWO.teaching[0].l4, term)), "q1.l4")
    assert leaking(with_question(TWO, "q1", text=say(TWO.teaching[0].text, term)), "q1.text")
    assert leaking(with_question(TWO, "q1", redirect=say(TWO.teaching[0].redirect, term)), "q1.redirect")


@pytest.mark.invariant("CUR-I2", "unit")
def test_the_explanation_and_the_acknowledgement_of_the_same_question_may_say_the_term() -> None:
    term = TWO.claims[0].concealed[0].forms[0]
    said = with_question(TWO, "q1", explanation=say(TWO.teaching[0].explanation, term), acknowledge=say(TWO.teaching[0].acknowledge, term))
    assert leak_gaps(said) == []


@pytest.mark.invariant("CUR-I2", "unit")
def test_an_explanation_that_says_a_term_of_a_later_question_is_a_leak() -> None:
    later = TWO.claims[1].concealed[0].forms[0]
    assert leaking(with_question(TWO, "q1", explanation=say(TWO.teaching[0].explanation, later)), "q1.explanation")
    assert leaking(with_question(TWO, "q1", acknowledge=say(TWO.teaching[0].acknowledge, later)), "q1.acknowledge")
    earlier = TWO.claims[0].concealed[0].forms[0]
    assert not leaking(with_question(TWO, "q2", explanation=say(TWO.teaching[1].explanation, earlier)), "q2.explanation")


@pytest.mark.invariant("CUR-I2", "unit")
def test_the_title_and_the_generic_fallbacks_say_no_term_of_any_claim_but_the_summary_may_say_any() -> None:
    term = TWO.claims[1].concealed[0].forms[0]
    assert leaking(replace(TWO, title=say(TWO.title, term)), "title")
    for name in ("frame", "probe", "wrap_up", "re_engage"):
        assert leaking(replace(TWO, fallbacks=replace(TWO.fallbacks, **{name: say(getattr(TWO.fallbacks, name), term)})), f"fallback.{name}"), name
    assert leak_gaps(replace(TWO, fallbacks=replace(TWO.fallbacks, summarise=say(TWO.fallbacks.summarise, term)))) == []


@pytest.mark.invariant("CUR-I2", "unit")
def test_an_assessment_question_may_not_say_its_own_claims_terms_but_may_say_anothers_and_an_option_any() -> None:
    own, other = TWO.claims[0].concealed[0].forms[0], TWO.claims[1].concealed[0].forms[0]
    assert leaking(with_question(TWO, "x1", text=say(TWO.questions[4].text, own)), "x1.text")
    assert not leaking(with_question(TWO, "x1", text=say(TWO.questions[4].text, other)), "x1.text")
    options = (replace(TWO.questions[5].options[0], text=say(TWO.questions[5].options[0].text, own)), *TWO.questions[5].options[1:])
    assert leak_gaps(with_question(TWO, "y1", options=options)) == []


@pytest.mark.invariant("CUR-I2", "unit")
def test_a_misconception_probe_or_challenge_says_no_term_still_concealed_where_its_claim_is_first_asked() -> None:
    claim = TWO.claims[0]
    for part, text in (("probe", claim.misconceptions[0].probe), ("challenge", claim.misconceptions[0].challenge)):
        for term in (claim.concealed[0].forms[0], TWO.claims[1].concealed[0].forms[0]):  # both are still concealed at the first question
            edited = with_claim(TWO, "c1", misconceptions=(replace(claim.misconceptions[0], **{part: say(text, term)}),))
            assert leaking(edited, f"misconception.c1.m1.{part}")
    second = TWO.claims[1]  # c2 is asked second: c1's terms are by then resolved
    ok = with_claim(TWO, "c2", misconceptions=(replace(second.misconceptions[0], probe=say(second.misconceptions[0].probe, claim.concealed[0].forms[0])),))
    assert leak_gaps(ok) == []


@pytest.mark.invariant("CUR-I2", "unit")
def test_a_scaffold_material_says_no_concealed_term_and_an_explanation_material_may_say_the_terms_resolved_by_then() -> None:
    first, second = TWO.claims[0].concealed[0].forms[0], TWO.claims[1].concealed[0].forms[0]
    assert leaking(with_material(TWO, "m1a", text=say(TWO.materials[0].text, first)), "material.m1a")
    assert leak_gaps(with_material(TWO, "m1b", text=say(TWO.materials[1].text, first))) == []
    assert leaking(with_material(TWO, "m1b", text=say(TWO.materials[1].text, second)), "material.m1b")
    assert leak_gaps(with_material(TWO, "m2b", text=say(TWO.materials[3].text, first))) == []


@pytest.mark.invariant("CUR-I2", "unit")
def test_an_allow_pattern_keeps_the_phrase_it_names_from_counting() -> None:
    allowed = say(TWO.teaching[0].l1, "evidence of absence")
    assert leak_gaps(with_question(TWO, "q1", l1=allowed)) == []
    assert leaking(with_question(TWO, "q1", l1=say(allowed, "evidence")), "q1.l1")


@pytest.mark.invariant("CUR-I2", "unit")
def test_a_term_is_stated_whatever_its_case_punctuation_or_inflection_listed_as_a_form() -> None:
    assert leaking(with_question(TWO, "q1", l1="Think about EVIDENCE, if you can!"), "q1.l1")
    assert leaking(with_question(TWO, "q1", l1="Is it evidentially sound?"), "q1.l1")
    assert not leaking(with_question(TWO, "q1", l1="Think about evidences."), "q1.l1")  # a form is a whole word, not a stem


@pytest.mark.invariant("CUR-I2", "unit")
def test_a_claim_nobody_asks_about_is_concealed_nowhere() -> None:
    content = replace(TWO, questions=tuple(q for q in TWO.questions if q.claim_id != "c2"), materials=())
    term = TWO.claims[1].concealed[0].forms[0]
    assert leak_gaps(replace(content, title=say(content.title, term))) == []


@pytest.mark.invariant("CUR-I2", "unit")
def test_each_text_that_leaks_is_reported_once_with_its_id() -> None:
    term = TWO.claims[0].concealed[0].forms[0]
    edited = with_question(TWO, "q1", l1=say(TWO.teaching[0].l1, term), l2=say(TWO.teaching[0].l2, term))
    assert sorted(p.where for p in leak_gaps(edited)) == ["q1.l1", "q1.l2"]


# --- Readable (CUR-D33) --------------------------------------------------------------------------------------------------------------------


@pytest.mark.invariant("CUR-I2", "unit")
def test_the_invented_inquiries_are_readable() -> None:
    assert readability_gaps(TWO) == []


@pytest.mark.invariant("CUR-I2", "unit")
def test_a_spoken_text_of_four_sentences_a_long_sentence_and_a_long_explanation_are_not_readable() -> None:
    assert readability_gaps(with_question(TWO, "q1", text="One. Two. Three. Four.")) == [Problem("unreadable", "q1.text")]
    assert readability_gaps(with_question(TWO, "q1", l3=" ".join(["word"] * 26) + ".")) == [Problem("unreadable", "q1.l3")]
    assert readability_gaps(with_question(TWO, "q1", explanation=" ".join(["Yes."] * 7))) == [Problem("unreadable", "q1.explanation")]
    assert readability_gaps(with_question(TWO, "q1", explanation=" ".join(["Yes."] * 6))) == []
    assert readability_gaps(replace(TWO, fallbacks=replace(TWO.fallbacks, summarise=" ".join(["Yes."] * 6)))) == []
    assert readability_gaps(replace(TWO, fallbacks=replace(TWO.fallbacks, wrap_up="One. Two. Three. Four."))) == [Problem("unreadable", "fallback.wrap_up")]


@pytest.mark.invariant("CUR-I2", "unit")
def test_a_text_with_no_sentence_is_not_readable_and_a_material_is_reviewed_not_counted() -> None:
    assert readability_gaps(with_question(TWO, "q1", l1="")) == [Problem("unreadable", "q1.l1")]
    assert readability_gaps(with_material(TWO, "m1a", text="One. Two. Three. Four. Five. Six. Seven. Eight.")) == []


@pytest.mark.invariant("CUR-I2", "unit")
def test_the_limits_are_a_parameter_of_the_check() -> None:
    spoken = {item.text_id for item in TWO.text_items if item.readability == "spoken"}
    explained = {item.text_id for item in TWO.text_items if item.readability == "explanation"}
    assert explained == {"q1.explanation", "q2.explanation", "fallback.summarise"} and {"q1.text", "title"} <= spoken
    tight_speech = {"spoken": Limits(1, 4), "explanation": LIMITS["explanation"]}
    found = {problem.where for problem in readability_gaps(TWO, tight_speech)}
    assert {"q1.text", "q1.l1", "title"} <= found <= spoken
    tight_explanation = {"spoken": LIMITS["spoken"], "explanation": Limits(1, 3)}
    assert {problem.where for problem in readability_gaps(TWO, tight_explanation)} == explained
    assert readability_gaps(TWO, {"spoken": Limits(9, 99), "explanation": Limits(9, 99)}) == []


# --- Licensed (S4) -----------------------------------------------------------------------------------------------------------------------------


@pytest.mark.invariant("CUR-I2", "unit")
def test_an_own_content_source_is_licensed_and_a_licence_the_table_lacks_blocks_every_unit() -> None:
    assert licence_gaps(TWO) == []
    gaps = licence_gaps(replace(TWO, source=UNLICENSED))
    assert {problem.where for problem in gaps} == {unit.unit_id for unit in TWO.units} and {problem.code for problem in gaps} == {"unlicensed"}
    assert len(licence_gaps(replace(TWO, source=Source("in-house", "")))) == len(TWO.units)


# --- the retrieval index rows (CUR-P1, S1) -----------------------------------------------------------------------------------------------


@pytest.mark.invariant("CUR-P1", "unit")
def test_the_rows_of_a_version_are_its_materials_and_its_assessment_questions_and_nothing_else() -> None:
    rows = index_rows(INQUIRY_ID, 3, TWO.hash, TWO)
    assert [(row.unit_id, row.question_id, row.usage) for row in rows] == [
        ("material.m1a", "q1", Usage.SCAFFOLD), ("material.m1b", "q1", Usage.EXPLANATION),
        ("material.m2a", "q2", Usage.SCAFFOLD), ("material.m2b", "q2", Usage.EXPLANATION),
        ("x1.text", "x1", Usage.ASSESSMENT), ("y1.text", "y1", Usage.ASSESSMENT), ("x2.text", "x2", Usage.ASSESSMENT), ("y2.text", "y2", Usage.ASSESSMENT),
    ]
    assert {(row.inquiry_id, row.version, row.content_hash) for row in rows} == {(INQUIRY_ID, 3, TWO.hash)}


@pytest.mark.invariant("CUR-P1", "unit")
def test_a_version_with_neither_material_nor_assessment_question_has_no_row() -> None:
    assert index_rows(INQUIRY_ID, 1, SMALL.hash, SMALL) == ()


@pytest.mark.invariant("CUR-P1", "unit")
def test_the_rows_carry_the_hash_they_are_given_and_the_content_they_are_given_decides_them() -> None:
    assert {row.content_hash for row in index_rows("inquiry-2", 9, "sha256:" + "a" * 64, SMALL)} == set()
    only_one = replace(TWO, materials=TWO.materials[:1])
    assert [row.unit_id for row in index_rows(INQUIRY_ID, 1, "h", only_one)][:1] == ["material.m1a"]
    assert all(row.content_hash == "h" for row in index_rows(INQUIRY_ID, 1, "h", only_one))
