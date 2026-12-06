"""What `curriculum.contracts` offers the other contexts, by name and by shape (specs/003-curriculum contracts/curriculum-api.md, CUR-D37).

`001-tutoring` assembles a session from a `PublishedInquiry`, `002-learner-progress` conforms to `ConceptRef` and `ConceptLabels`, `008-outcomes`
reads `AssessmentQuestion`. A rename or a removed field here breaks them, so each type's fields are written out and a change is a decision, not
an accident. The synthetic inquiry the other contexts build their tests on is held to the rules of publication, so that a test that passes on it
is not passing on something the real catalog could never serve.
"""

from __future__ import annotations

import ast
import dataclasses
import hashlib
import inspect
import sys
from pathlib import Path
from typing import get_args, get_type_hints

import pytest

import socratic_ai_tutor.curriculum.contracts as contracts
import socratic_ai_tutor.curriculum.contracts.ports as ports
import socratic_ai_tutor.curriculum.contracts.types as types
import socratic_ai_tutor.shared.lexicon as lexicon
from socratic_ai_tutor.curriculum.contracts import (
    ClaimRef,
    ConceptRef,
    Fallback,
    InquiryRef,
    ProgressView,
    PublishedClaim,
    RubricElement,
    TermSpec,
    fallback,
    states,
    synthetic_inquiry,
)

SHAPES = {
    "AssessmentOption": ("option_id", "text", "correct"),
    "AssessmentQuestion": ("inquiry", "question_id", "claim_id", "concepts", "format", "text", "options", "rubric", "concealed"),
    "ClaimRef": ("inquiry", "claim_id"),
    "ConceptRef": ("concept_id",),
    "Fallback": ("text", "text_hash", "verdict_ref"),
    "Fallbacks": ("frame", "probe", "summarise", "wrap_up", "re_engage"),
    "InquiryRef": ("inquiry_id", "version", "content_hash"),
    "Ladder": ("l1", "l2", "l3", "l4"),
    "Material": ("material_id", "question_id", "usage", "kind", "text", "text_hash", "locator"),
    "NoInquiry": ("reason",),
    "Origin": ("document_id", "name", "modified_at", "content_hash"),
    "ProgressView": ("resolved_claims", "met_concepts"),
    "PublishedClaim": ("claim_id", "concepts", "statement", "rubric", "concealed", "misconceptions"),
    "PublishedConcept": ("concept_id", "label"),
    "PublishedInquiry": ("ref", "title", "for_minors", "source", "concepts", "claims", "questions", "fallbacks", "prerequisites"),
    "PublishedMisconception": ("misconception_id", "description", "trigger", "probe", "challenge"),
    "PublishedQuestion": ("question_id", "claim_id", "position", "text", "ladder", "explanation", "acknowledge", "redirect"),
    "RubricElement": ("element_id", "description", "accepts"),
    "Source": ("provider", "licence", "origin"),
}
PORTS = {
    "CurriculumPort": {
        "next_inquiry": ["self", "course_id", "progress"], "inquiries_for": ["self", "concepts"], "inquiries": ["self", "refs"],
        "claim_terms": ["self", "claims"], "concealed_terms": ["self", "concepts"], "retrieve": ["self", "ref", "question_id", "k", "phase"],
    },
    "Retrieval": {"retrieve": ["self", "ref", "question_id", "k", "phase"]},
    "AssessmentPort": {"assessment_questions": ["self", "refs"]},
    "ConceptLabels": {"labels": ["self", "concept_ids"]},
}
WITHDRAWN = ("ItemRef", "PlanRef", "LeakSpec", "PublishedPlan", "PublishedItem", "PublishedStep", "Asset", "AssessmentAssets", "Pronunciation",
             "L1Lines", "PlanParams", "NoPlan", "UnknownItem", "WordLabels", "leaks", "has_hangul")
CONTRACTS = Path(types.__file__).parent


def test_the_contracts_name_what_the_consuming_contexts_import() -> None:
    for name in (*SHAPES, "CurriculumPort", "Retrieval", "AssessmentPort", "ConceptLabels", "Phase", "UnknownInquiry", "TermSpec", "states",
                 "covers", "normalize", "FakeCurriculum", "synthetic_inquiry", "synthetic_materials", "synthetic_assessment_questions", "fallback"):
        assert name in contracts.__all__ and hasattr(contracts, name), name
    assert len(contracts.__all__) == len(set(contracts.__all__)) and contracts.__all__ == sorted(contracts.__all__)


def test_the_earlier_word_and_lesson_plan_language_is_gone() -> None:
    for name in WITHDRAWN:
        assert name not in contracts.__all__ and not hasattr(contracts, name) and not hasattr(types, name) and not hasattr(ports, name), name


def test_the_kernels_term_matcher_is_re_exported_as_the_same_objects() -> None:
    assert contracts.TermSpec is lexicon.TermSpec and contracts.states is lexicon.states
    assert contracts.covers is lexicon.covers and contracts.normalize is lexicon.normalize


@pytest.mark.parametrize(("name", "fields"), sorted(SHAPES.items()))
def test_each_type_has_the_fields_the_consumers_read_and_is_a_frozen_dataclass(name: str, fields: tuple[str, ...]) -> None:
    kind = getattr(contracts, name)
    assert dataclasses.is_dataclass(kind) and tuple(field.name for field in dataclasses.fields(kind)) == fields
    assert kind.__dataclass_params__.frozen, name
    assert getattr(types, name) is kind


def test_a_published_value_cannot_be_changed_in_place() -> None:
    inquiry = synthetic_inquiry()
    for target, field in ((inquiry, "title"), (inquiry.ref, "version"), (inquiry.claims[0], "statement"), (inquiry.questions[0], "position")):
        with pytest.raises(dataclasses.FrozenInstanceError):
            setattr(target, field, None)


def test_a_reference_is_a_value_that_can_key_a_mapping() -> None:
    ref = InquiryRef("logic-1", 1, "sha256:" + "a" * 64)
    claim = ClaimRef(ref, "c1")
    assert ref == InquiryRef("logic-1", 1, "sha256:" + "a" * 64) and {ref: 1, claim: 2, ConceptRef("validity"): 3}[ClaimRef(ref, "c1")] == 2
    assert len({ref, InquiryRef("logic-1", 2, ref.content_hash), InquiryRef("logic-1", 1, "sha256:" + "b" * 64)}) == 3


def test_a_sequence_given_is_kept_as_a_tuple_so_that_a_published_value_stays_hashable() -> None:
    spec = TermSpec(("valid",))
    element = RubricElement("e1", "a thing to say", [spec])  # type: ignore[arg-type]
    claim = PublishedClaim("c1", ["validity"], "A statement.", [element], [spec], [])  # type: ignore[arg-type]
    assert (element.accepts, claim.concepts, claim.rubric, claim.concealed, claim.misconceptions) == ((spec,), ("validity",), (element,), (spec,), ())
    inquiry = synthetic_inquiry(prerequisites=["logic-0"])  # type: ignore[arg-type]
    assert inquiry.prerequisites == ("logic-0",) and isinstance(inquiry.claims, tuple) and isinstance(inquiry.questions, tuple)
    assert hash(inquiry.ref) == hash(synthetic_inquiry().ref) and isinstance(hash(claim), int)


def test_a_progress_view_is_ids_only_and_refuses_one_id_where_a_collection_is_meant() -> None:
    view = ProgressView({"logic-1": ["c1", "c1", "c2"]}, ["validity"])
    assert view.resolved_claims == {"logic-1": frozenset({"c1", "c2"})} and view.met_concepts == frozenset({"validity"})
    assert ProgressView() == ProgressView({}, ()) and [f.name for f in dataclasses.fields(ProgressView)] == ["resolved_claims", "met_concepts"]
    with pytest.raises(ValueError, match="collection of ids"):
        ProgressView({"logic-1": "c1"})  # type: ignore[dict-item]
    with pytest.raises(ValueError, match="collection of ids"):
        ProgressView(met_concepts="validity")


def test_a_ladder_gives_the_text_of_its_level_and_refuses_every_other() -> None:
    ladder = synthetic_inquiry().questions[0].ladder
    assert [ladder.at(level) for level in (1, 2, 3, 4)] == [ladder.l1, ladder.l2, ladder.l3, ladder.l4]
    for level in (0, 5, -1, True, "1", 1.0):
        with pytest.raises(ValueError, match="1 to 4"):
            ladder.at(level)  # type: ignore[arg-type]


def test_a_published_inquiry_finds_its_claims_and_questions_by_id() -> None:
    inquiry = synthetic_inquiry(claims=3)
    assert [inquiry.claim(f"c{n}").claim_id for n in (1, 2, 3)] == ["c1", "c2", "c3"] and inquiry.claim("c4") is None
    assert inquiry.question("q2").claim_id == "c2" and inquiry.question("x1") is None
    assert [question.position for question in inquiry.questions] == [1, 2, 3]


def test_a_text_with_its_verdict_carries_the_hash_of_that_text_and_nothing_else() -> None:
    text = fallback("Why might that be so?")
    assert text == Fallback("Why might that be so?", text.text_hash, text.verdict_ref) and len(text.text_hash) == 64
    assert text.verdict_ref == f"verdict-{text.text_hash[:16]}" and fallback("Why might that be so ?").text_hash != text.text_hash


@pytest.mark.parametrize(("port", "methods"), sorted(PORTS.items()))
def test_each_port_has_the_methods_and_arguments_the_consumers_call(port: str, methods: dict[str, list[str]]) -> None:
    kind = getattr(contracts, port)
    assert getattr(ports, port) is kind
    public = sorted(name for name, member in inspect.getmembers(kind, inspect.isfunction) if not name.startswith("_"))
    assert public == sorted(methods)
    for name, arguments in methods.items():
        assert list(inspect.signature(getattr(kind, name)).parameters) == arguments, f"{port}.{name}"


def test_only_the_concept_labels_are_asynchronous_because_002_declares_them_so() -> None:
    assert inspect.iscoroutinefunction(contracts.ConceptLabels.labels)
    for port in ("CurriculumPort", "Retrieval", "AssessmentPort"):
        assert not any(inspect.iscoroutinefunction(member) for _, member in inspect.getmembers(getattr(contracts, port), inspect.isfunction))


@pytest.mark.parametrize("port", [contracts.CurriculumPort, contracts.Retrieval])
def test_retrieval_names_its_phase_by_keyword_and_defaults_to_the_one_before_the_explanation(port: type) -> None:
    phase = inspect.signature(port.retrieve).parameters["phase"]
    assert phase.kind is inspect.Parameter.KEYWORD_ONLY and phase.default == "pre"  # a caller that names none cannot be handed the explanation


def test_the_two_phases_and_the_four_reasons_are_the_ones_the_contract_names() -> None:
    assert get_args(types.Phase) == ("pre", "explain")
    assert set(get_args(get_type_hints(types.NoInquiry)["reason"])) == {"unknown_course", "course_complete", "unpublished", "blocked"}
    assert issubclass(contracts.UnknownInquiry, Exception)


@pytest.mark.parametrize("module", sorted(CONTRACTS.glob("*.py")), ids=lambda path: path.name)
def test_the_contracts_import_only_the_standard_library_the_kernels_lexicon_and_each_other(module: Path) -> None:
    imported = []
    for node in ast.walk(ast.parse(module.read_text(encoding="utf-8"))):
        if isinstance(node, ast.Import):
            imported += [alias.name for alias in node.names]
        elif isinstance(node, ast.ImportFrom):
            imported.append(("." * node.level) + (node.module or ""))
    for name in imported:
        if name.startswith("."):
            assert not name.startswith(".."), f"{module.name} reaches out of the package: {name}"
        else:
            assert name.split(".")[0] in sys.stdlib_module_names or name == "socratic_ai_tutor.shared.lexicon", f"{module.name}: {name}"


# --- the synthetic inquiry the other contexts test on -----------------------------------------------------------------------------------


def values(item: object) -> list[Fallback]:
    """The fields of a dataclass of texts, in order (`astuple` would turn each text into a tuple)."""
    return [getattr(item, field.name) for field in dataclasses.fields(item)]  # type: ignore[arg-type]


@pytest.mark.parametrize("claims", [1, 2, 3])
def test_the_synthetic_inquiry_keeps_the_rules_of_publication(claims: int) -> None:
    inquiry = synthetic_inquiry(claims=claims)
    texts = [inquiry.title, *values(inquiry.fallbacks)]
    for question in inquiry.questions:
        texts += [question.text, *values(question.ladder), question.explanation, question.acknowledge, question.redirect]
    for claim in inquiry.claims:
        for misconception in claim.misconceptions:
            texts += [misconception.probe, misconception.challenge]
    assert all(isinstance(text, Fallback) and text.text and text.verdict_ref == f"verdict-{text.text_hash[:16]}" for text in texts)
    assert all(text.text_hash == hashlib.sha256(text.text.encode("utf-8")).hexdigest() for text in texts)
    forms = [lexicon.normalize(form) for claim in inquiry.claims for spec in claim.concealed for form in spec.forms]
    assert len(forms) == len(set(forms))  # the concealed terms of the claims are pairwise disjoint (WF4)
    for claim in inquiry.claims:  # what a rubric accepts is concealed too (WF3)
        for element in claim.rubric:
            assert all(any(states(form, spec) for spec in claim.concealed) for accepted in element.accepts for form in accepted.forms)


@pytest.mark.parametrize("claims", [2, 3])
def test_no_text_of_the_synthetic_inquiry_states_a_term_before_it_may_be_said(claims: int) -> None:
    inquiry = synthetic_inquiry(claims=claims)
    first = {question.claim_id: question.position for question in inquiry.questions}

    def concealed_from(position: int) -> list[TermSpec]:
        """The terms of the claims first taught at `position` or later."""
        return [spec for claim in inquiry.claims if first[claim.claim_id] >= position for spec in claim.concealed]

    for question in inquiry.questions:
        k = question.position
        before = [question.text, *values(question.ladder), question.redirect]
        after = [question.explanation, question.acknowledge]
        assert not any(states(text.text, spec) for text in before for spec in concealed_from(k)), question.question_id  # F_pre
        assert not any(states(text.text, spec) for text in after for spec in concealed_from(k + 1)), question.question_id  # F_exp
    generic = [inquiry.title, *values(inquiry.fallbacks)]
    assert not any(states(text.text, spec) for text in generic for spec in concealed_from(1))  # F_gen
