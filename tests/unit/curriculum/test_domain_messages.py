"""What the domain says when it refuses a value or a command: the words of every refusal that a person reads (specs/003-curriculum
data-model.md). The codes are pinned by the aggregate's tests; these pin what each message names, so that a change of wording is a decision."""

from __future__ import annotations

from datetime import UTC, datetime

import pytest

from socratic_ai_tutor.curriculum.domain import leakgen
from socratic_ai_tutor.curriculum.domain.content import DraftRef, Provenance, Source
from socratic_ai_tutor.curriculum.domain.inquiry import (
    Approval,
    Approve,
    AssessmentQuestion,
    CreateDraft,
    DraftCreated,
    Edit,
    Fallbacks,
    Format,
    InquiryVersion,
    Option,
    Preapproval,
    Preapprove,
    Problem,
    Publish,
    Reject,
    Status,
    UnitAuthor,
    completeness,
    decide,
    evolve,
)
from socratic_ai_tutor.curriculum.domain.inquiry import _detail as detail_of  # type: ignore[attr-defined]
from socratic_ai_tutor.curriculum.domain.readability import Limits
from socratic_ai_tutor.shared.result import Rejection
from tests.property.curriculum.builders import INQUIRY_ID, NOW, build_content
from tests.unit.curriculum.test_inquiry_aggregate import CONTENT, VERDICTS, approval_of, drafted, published, reviewed

HASH = "a" * 64
SHA = "sha256:" + HASH


def starts(build: object, text: str) -> None:
    with pytest.raises(ValueError) as raised:
        build()  # type: ignore[operator]
    assert str(raised.value).startswith(text), str(raised.value)


def says(build: object, text: str) -> None:
    with pytest.raises(ValueError) as raised:
        build()  # type: ignore[operator]
    assert str(raised.value) == text


def test_a_value_that_is_not_what_it_should_be_is_refused_naming_what_it_is() -> None:
    starts(lambda: Option("Bad Id", "text", True), "an option id is")
    starts(lambda: Option("o1", 3, True), "an option text is")  # type: ignore[arg-type]
    says(lambda: Option("o1", "text", "yes"), "correct is a boolean")  # type: ignore[arg-type]
    starts(lambda: AssessmentQuestion("Bad Id", "c1", Format.EXPLAIN, "text"), "a question id is")
    starts(lambda: AssessmentQuestion("q1", "Bad Id", Format.EXPLAIN, "text"), "a claim id is")
    starts(lambda: Fallbacks(frame=3), "a fallback text is")  # type: ignore[arg-type]
    says(lambda: Approval("Bad Id", SHA, "reviewer-1", NOW), "an approval names a unit")
    starts(lambda: Approval("title", SHA, "Bad Reviewer", NOW), "a reviewer id is")
    says(lambda: Approval("title", SHA, "reviewer-1", datetime(2027, 1, 1)), "an approval has a UTC time")
    says(lambda: Preapproval("A" * 64, "verdict-1"), "a text hash is 64 lower-case hexadecimal digits")
    starts(lambda: Preapproval(HASH, "Bad Ref"), "a verdict reference is")
    says(lambda: UnitAuthor("Bad Id", None), "an authorship names a unit")  # type: ignore[arg-type]
    says(lambda: UnitAuthor("title", "person"), "authorship is ai-drafted or person")  # type: ignore[arg-type]
    starts(lambda: InquiryVersion("Bad Id", 1, Status.DRAFT, CONTENT, ()), "an inquiry id is")
    says(lambda: InquiryVersion(INQUIRY_ID, 0, Status.DRAFT, CONTENT, ()), "a version is a positive integer")
    says(lambda: Publish(datetime(2027, 1, 1)), "a publication has a UTC time")


def test_an_authorship_names_a_draft_reference_exactly_when_the_unit_is_ai_drafted() -> None:
    from socratic_ai_tutor.curriculum.domain.content import Authorship

    ref = DraftRef("curriculum.draft", "c" * 64, "r" * 64)
    says(lambda: UnitAuthor("title", Authorship.AI_DRAFTED), "an AI-drafted unit has a draft reference and a person's unit has none")
    says(lambda: UnitAuthor("title", Authorship.PERSON, ref), "an AI-drafted unit has a draft reference and a person's unit has none")
    says(lambda: UnitAuthor("title", Authorship.AI_DRAFTED, "ref"), "a draft reference is a DraftRef")  # type: ignore[arg-type]


@pytest.mark.parametrize("bad", ["X" * 64, "a" * 63, "a" * 65, "a" * 63 + "g", "a" * 63 + "A", "", 3])
def test_a_text_hash_is_exactly_sixty_four_lower_case_hexadecimal_digits(bad: object) -> None:
    says(lambda: Preapproval(bad, "verdict-1"), "a text hash is 64 lower-case hexadecimal digits")  # type: ignore[arg-type]
    assert Preapproval("0123456789abcdef" * 4, "verdict-1").verdict_ref == "verdict-1"


def test_a_draft_reference_and_a_source_say_what_is_wrong_with_them() -> None:
    says(lambda: DraftRef("", "c", "r"), "a draft reference is three non-empty strings: route, configuration hash and request hash")
    says(lambda: DraftRef("assistant-session", "none", "r" * 64),
         "a draft written in an assistant's session names no model call: both hashes are none")
    says(lambda: DraftRef("curriculum.draft", "none", "r" * 64),
         "a draft reference to a model call has real hashes: none is for the assistant-session route only")
    moment = datetime(2026, 11, 2, tzinfo=UTC)
    starts(lambda: Provenance("onto-kb", 3, "n", moment, SHA), "a provenance field is")  # type: ignore[arg-type]
    says(lambda: Provenance("onto-kb", "d", "n", "2026-11-02", SHA), "a provenance has a modified time")  # type: ignore[arg-type]
    says(lambda: Limits(0, 5), "limits are positive numbers")
    says(lambda: Limits(5, True), "limits are positive numbers")  # type: ignore[arg-type]
    says(lambda: Source("partner", "in-house"), "a source's provider is in-house")
    says(lambda: Source("in-house", "in-house", "origin"), "a source's origin is a Provenance")  # type: ignore[arg-type]


def test_a_refused_command_says_what_the_version_is_and_what_it_takes() -> None:
    assert decide(drafted(), CreateDraft(INQUIRY_ID, 1, CONTENT)) == Rejection("exists", "that inquiry version already exists")
    assert decide(None, Edit(CONTENT)) == Rejection("unknown_version", "that inquiry version does not exist")
    assert decide(reviewed(), Edit(CONTENT)) == Rejection("not_draft", "only a draft can be edited")
    assert decide(published(), Approve(approval_of(CONTENT, "title"))) == Rejection(
        "not_open", "only a draft or a version in review takes approvals")
    assert decide(published(), Preapprove(next(iter(VERDICTS)))) == Rejection(
        "not_open", "only a draft or a version in review takes pre-approvals")
    assert decide(drafted(), Reject()) == Rejection("not_in_review", "only a version in review can be sent back")


def test_a_version_starts_with_its_creation_and_nothing_else() -> None:
    with pytest.raises(AssertionError) as raised:
        evolve(None, Edit(CONTENT))  # type: ignore[arg-type]
    assert str(raised.value) == "a version starts with DraftCreated"
    assert isinstance(evolve(None, DraftCreated(INQUIRY_ID, 1, CONTENT, ())), InquiryVersion)


def test_the_refusal_of_a_publication_lists_each_failing_check_and_at_most_five_of_its_problems() -> None:
    many = [Problem("unapproved", f"unit.{n}") for n in range(7)]
    assert detail_of([("incomplete", [Problem("missing_field", "title")]), ("unapproved", many)]) == (
        "incomplete (1): missing_field title | unapproved (7): unapproved unit.0, unapproved unit.1, unapproved unit.2, "
        "unapproved unit.3, unapproved unit.4")


def test_a_choice_question_needs_at_least_two_options_of_which_exactly_one_is_correct() -> None:
    base = build_content(1, extras=False)

    def problems(options: tuple[Option, ...]) -> list[Problem]:
        question = AssessmentQuestion("y1", "c1", Format.CHOICE, "Which?", options)
        made = base
        content = type(base)(made.title, made.for_minors, made.source, made.concepts, made.claims, (*made.questions, question),
                             made.materials, made.prerequisites, made.fallbacks)
        return [p for p in completeness(content, INQUIRY_ID) if p.code == "bad_options"]

    assert problems((Option("o1", "a", True), Option("o2", "b", False))) == []
    assert problems((Option("o1", "a", True),)) == [Problem("bad_options", "y1")]
    assert problems((Option("o1", "a", True), Option("o2", "b", True))) == [Problem("bad_options", "y1")]
    assert problems((Option("o1", "a", False), Option("o2", "b", False))) == [Problem("bad_options", "y1")]
    assert problems((Option("o1", "a", True), Option("o2", "b", False), Option("o3", "c", False))) == []


def test_the_proposer_never_doubles_a_final_w_x_or_y_and_never_proposes_the_word_itself(monkeypatch: pytest.MonkeyPatch) -> None:
    assert leakgen.propose_variants("snow", ("verb",)) == ("snowed", "snowing", "snows")
    assert leakgen.propose_variants("box", ("verb",)) == ("boxed", "boxes", "boxing")
    assert leakgen.propose_variants("play", ("verb",)) == ("played", "playing", "plays")
    assert leakgen.propose_variants("stop", ("verb",)) == ("stopped", "stopping", "stops")
    monkeypatch.setitem(leakgen._IRREGULAR, "dog", {"noun": ("dog", "dogs")})
    assert leakgen.propose_variants("dog", ("noun",)) == ("dogs",)


def test_the_parts_of_a_claim_say_what_is_wrong_with_them() -> None:
    from socratic_ai_tutor.curriculum.domain.content import MaterialKind, Usage
    from socratic_ai_tutor.curriculum.domain.inquiry import Material, Misconception, RubricElement
    from socratic_ai_tutor.shared.lexicon import TermSpec

    spec = TermSpec(("term",))
    starts(lambda: RubricElement("Bad Id", "d", (spec,)), "an element id is a slug")
    starts(lambda: RubricElement("e1", 3, (spec,)), "a rubric description is a string")  # type: ignore[arg-type]
    says(lambda: RubricElement("e1", "d", spec), "accepts is a collection")  # type: ignore[arg-type]
    says(lambda: RubricElement("e1", "d", ("term",)), "accepts holds values of the right kind")  # type: ignore[arg-type]
    starts(lambda: Misconception("Bad Id", "d", spec, "p", "c"), "a misconception id is a slug")
    starts(lambda: Misconception("m1", 3, spec, "p", "c"), "a misconception description is a string")  # type: ignore[arg-type]
    says(lambda: Misconception("m1", "d", "term", "p", "c"), "a trigger is a TermSpec")  # type: ignore[arg-type]
    starts(lambda: Misconception("m1", "d", spec, 3, "c"), "a probe is a string")  # type: ignore[arg-type]
    starts(lambda: Misconception("m1", "d", spec, "p", 3), "a challenge is a string")  # type: ignore[arg-type]
    starts(lambda: Material("Bad Id", "q1", Usage.SCAFFOLD, MaterialKind.EXAMPLE, "t"), "a material id is a slug")
    starts(lambda: Material("m1", "Bad Id", Usage.SCAFFOLD, MaterialKind.EXAMPLE, "t"), "a question id is a slug")
    says(lambda: Material("m1", "q1", Usage.ASSESSMENT, MaterialKind.EXAMPLE, "t"), "a material's usage is scaffold or explanation")
    says(lambda: Material("m1", "q1", "scaffold", MaterialKind.EXAMPLE, "t"), "a material's usage is scaffold or explanation")  # type: ignore[arg-type]
    says(lambda: Material("m1", "q1", Usage.SCAFFOLD, "example", "t"), "a material has a kind")  # type: ignore[arg-type]
    starts(lambda: Material("m1", "q1", Usage.SCAFFOLD, MaterialKind.EXAMPLE, 3), "a material text is a string")  # type: ignore[arg-type]
    starts(lambda: Material("m1", "q1", Usage.SCAFFOLD, MaterialKind.EXAMPLE, "t", 3), "a locator is a string")  # type: ignore[arg-type]
    assert Material("m1", "q1", Usage.EXPLANATION, MaterialKind.EXCERPT, "t", "Section 2").locator == "Section 2"
    starts(lambda: AssessmentQuestion("q1", "c1", "explain", "t"), "an assessment question has a format")  # type: ignore[arg-type]
    starts(lambda: AssessmentQuestion("q1", "c1", Format.EXPLAIN, 3), "a question text is a string")  # type: ignore[arg-type]
    says(lambda: AssessmentQuestion("q1", "c1", Format.CHOICE, "t", "o1"), "options is a collection")  # type: ignore[arg-type]
    says(lambda: AssessmentQuestion("q1", "c1", Format.CHOICE, "t", ("o1",)), "options holds values of the right kind")  # type: ignore[arg-type]
