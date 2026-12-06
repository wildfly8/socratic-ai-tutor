"""`Inquiry`: an inquiry version's content, the checks that publication runs, and its lifecycle (specs/003-curriculum data-model.md).

Invariants: CUR-I2 (published means complete, leak-free, readable, licensed and approved for the exact content), CUR-I3 (published
content never changes) and, with `index_rows`, CUR-P1. The aggregate follows the constitution's domain rules: `decide(state, command)`
returns events or a `Rejection`, `evolve(state, event)` returns the next state, both pure.

An **inquiry** is one Socratic unit of content derived from one essay: concepts, claims (each with a rubric, concealed terms and
misconceptions), ordered questions (teaching ones with a scaffold ladder and an honest explanation, assessment ones), materials,
prerequisites and fallback texts. A **unit** is what a reviewer approves, each by its content hash (data-model §4); a **text item**
is a text with the role that decides what it may say and where (§4, §5). Approvals are keyed by hash (S1): a reviewer's approval of
a unit counts for exactly that unit's words and arrangement, so a unit edited after its approval needs a new one. Approvals and
pre-approvals are only ever added (A3).

Concealment is computed along the inquiry (CUR-D28): number the teaching questions `1..n`; a claim's *first position* is its first
teaching question; a pre-explanation text of question `k` says no term of a claim whose first position is `k` or later, an
explanation text of `k` none of a claim whose first position is later than `k`, a generic text none of any claim (`f_pre`, `f_exp`,
`f_gen`). The check is lexical (`states`); a paraphrase of a claim is the reviewer's judgment.
"""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass, field, replace
from datetime import datetime
from enum import StrEnum
from functools import cached_property

from socratic_ai_tutor.shared.ids import require_id
from socratic_ai_tutor.shared.lexicon import TermSpec, states
from socratic_ai_tutor.shared.result import Rejection

from .canonical import content_hash, is_hash, sha256_hex
from .content import (
    Authorship,
    DraftRef,
    Format,
    MaterialKind,
    Source,
    Usage,
    is_unit_id,
    is_utc,
    provenance_ok,
    require_slug,
    require_text,
)
from .licence import COMMERCIAL, admits
from .readability import LIMITS, Limits, readable

MAX_TEXT = 2000  # characters of any text (WF12; a configuration of the publication check)
MAX_MATERIAL = 4000
MAX_TITLE = 120
MAX_LABEL = 80
FALLBACK_NAMES = ("frame", "probe", "summarise", "wrap_up", "re_engage")


# --- content ---------------------------------------------------------------------------------------------------------------


def _tuple_of(values: object, kind: type | tuple[type, ...], what: str) -> tuple[object, ...]:
    if isinstance(values, (str, bytes)) or not isinstance(values, Iterable):
        raise ValueError(f"{what} is a collection")
    found = tuple(values)
    if not all(isinstance(value, kind) for value in found):
        raise ValueError(f"{what} holds values of the right kind")
    return found


@dataclass(frozen=True)
class Concept:
    concept_id: str
    label: str

    def __post_init__(self) -> None:
        require_slug(self.concept_id, "a concept id")
        require_text(self.label, "a concept label")


@dataclass(frozen=True)
class RubricElement:
    """One thing an articulation should say; covered when the learner's words state one of the `accepts` specs."""

    element_id: str
    description: str
    accepts: tuple[TermSpec, ...] = ()

    def __post_init__(self) -> None:
        require_slug(self.element_id, "an element id")
        require_text(self.description, "a rubric description")
        object.__setattr__(self, "accepts", _tuple_of(self.accepts, TermSpec, "accepts"))


@dataclass(frozen=True)
class Misconception:
    """A common error about a claim, recognised in the learner's words by `trigger`, with a probing question and a challenge."""

    misconception_id: str
    description: str
    trigger: TermSpec | None
    probe: str = ""
    challenge: str = ""

    def __post_init__(self) -> None:
        require_slug(self.misconception_id, "a misconception id")
        require_text(self.description, "a misconception description")
        if self.trigger is not None and not isinstance(self.trigger, TermSpec):
            raise ValueError("a trigger is a TermSpec")
        require_text(self.probe, "a probe")
        require_text(self.challenge, "a challenge")


@dataclass(frozen=True)
class Claim:
    claim_id: str
    concepts: tuple[str, ...]  # concept ids, the principal first (CUR-D32)
    statement: str
    rubric: tuple[RubricElement, ...] = ()
    concealed: tuple[TermSpec, ...] = ()
    misconceptions: tuple[Misconception, ...] = ()

    def __post_init__(self) -> None:
        require_slug(self.claim_id, "a claim id")
        concepts = _tuple_of(self.concepts, str, "concepts")
        object.__setattr__(self, "concepts", tuple(require_slug(concept, "a concept id") for concept in concepts))
        require_text(self.statement, "a claim statement")
        object.__setattr__(self, "rubric", _tuple_of(self.rubric, RubricElement, "rubric"))
        object.__setattr__(self, "concealed", _tuple_of(self.concealed, TermSpec, "concealed"))
        object.__setattr__(self, "misconceptions", _tuple_of(self.misconceptions, Misconception, "misconceptions"))


@dataclass(frozen=True)
class Option:
    option_id: str
    text: str
    correct: bool

    def __post_init__(self) -> None:
        require_slug(self.option_id, "an option id")
        require_text(self.text, "an option text")
        if not isinstance(self.correct, bool):
            raise ValueError("correct is a boolean")


@dataclass(frozen=True)
class TeachingQuestion:
    """A guiding question about one claim with its eight texts: the question, the scaffold ladder L1 to L4, the explanation, the
    acknowledgement and the redirect (WF5)."""

    question_id: str
    claim_id: str
    text: str = ""
    l1: str = ""
    l2: str = ""
    l3: str = ""
    l4: str = ""
    explanation: str = ""
    acknowledge: str = ""
    redirect: str = ""

    def __post_init__(self) -> None:
        require_slug(self.question_id, "a question id")
        require_slug(self.claim_id, "a claim id")
        for value in (self.text, self.l1, self.l2, self.l3, self.l4, self.explanation, self.acknowledge, self.redirect):
            require_text(value, "a question text")


@dataclass(frozen=True)
class AssessmentQuestion:
    """A question of an assessment, never asked by the tutor (CUR-D6): `explain` (no options) or `choice` (exactly one holds)."""

    question_id: str
    claim_id: str
    format: Format
    text: str = ""
    options: tuple[Option, ...] = ()

    def __post_init__(self) -> None:
        require_slug(self.question_id, "a question id")
        require_slug(self.claim_id, "a claim id")
        if not isinstance(self.format, Format):
            raise ValueError("an assessment question has a format")
        require_text(self.text, "a question text")
        object.__setattr__(self, "options", _tuple_of(self.options, Option, "options"))


Question = TeachingQuestion | AssessmentQuestion


@dataclass(frozen=True)
class Material:
    """Teaching material attached to a teaching question and retrieved for the realizer (`scaffold` while the question is open,
    `explanation` from its resolution on)."""

    material_id: str
    question_id: str
    usage: Usage
    kind: MaterialKind
    text: str = ""
    locator: str | None = None  # where an excerpt sits in the essay

    def __post_init__(self) -> None:
        require_slug(self.material_id, "a material id")
        require_slug(self.question_id, "a question id")
        if not isinstance(self.usage, Usage) or self.usage not in (Usage.SCAFFOLD, Usage.EXPLANATION):
            raise ValueError("a material's usage is scaffold or explanation")
        if not isinstance(self.kind, MaterialKind):
            raise ValueError("a material has a kind")
        require_text(self.text, "a material text")
        if self.locator is not None:
            require_text(self.locator, "a locator")


@dataclass(frozen=True)
class Fallbacks:
    """The five inquiry-level texts (CUR-D13): one for every move of `001`'s envelope that no question owns."""

    frame: str = ""
    probe: str = ""
    summarise: str = ""
    wrap_up: str = ""
    re_engage: str = ""

    def __post_init__(self) -> None:
        for name in FALLBACK_NAMES:
            require_text(getattr(self, name), "a fallback text")

    def items(self) -> tuple[tuple[str, str], ...]:
        return tuple((name, getattr(self, name)) for name in FALLBACK_NAMES)


@dataclass(frozen=True)
class Problem:
    """One reason an inquiry is not publishable: a stable code and where it was found (an id, never a text)."""

    code: str
    where: str

    def __str__(self) -> str:
        return f"{self.code} {self.where}"


# --- units and text items (data-model §4) -------------------------------------------------------------------------------------


@dataclass(frozen=True)
class Unit:
    """What a reviewer approves: its id (from its place in the inquiry), its kind and the hash of its canonical record."""

    unit_id: str
    kind: str  # text, claim, concept, misconception, material or structure
    hash: str
    licence: str  # the licence of the source the hash covers (CUR-D12)


@dataclass(frozen=True)
class TextItem:
    """A text with the role that decides what it may say and where. `forbidden` are the concealed terms it must not state (§5);
    `readability` is `spoken`, `explanation` or None; `preapproved` says whether `005-safety` must have judged it (it can be said
    as it stands, §4). A misconception's probe and challenge are two items of one unit."""

    text_id: str
    unit_id: str
    role: str
    text: str
    forbidden: tuple[TermSpec, ...]
    readability: str | None
    preapproved: bool


@dataclass(frozen=True)
class InquiryContent:
    """Everything an inquiry version says; its hash is what the pin, the submission and the retrieval index are keyed by."""

    title: str
    for_minors: bool | None
    source: Source
    concepts: tuple[Concept, ...]
    claims: tuple[Claim, ...]
    questions: tuple[Question, ...]
    materials: tuple[Material, ...] = ()
    prerequisites: tuple[str, ...] = ()
    fallbacks: Fallbacks = field(default_factory=Fallbacks)

    def __post_init__(self) -> None:
        require_text(self.title, "a title")
        if self.for_minors is not None and not isinstance(self.for_minors, bool):
            raise ValueError("for_minors is a boolean (or missing in a draft)")
        if not isinstance(self.source, Source) or not isinstance(self.fallbacks, Fallbacks):
            raise ValueError("an inquiry has a source and fallbacks")
        object.__setattr__(self, "concepts", _tuple_of(self.concepts, Concept, "concepts"))
        object.__setattr__(self, "claims", _tuple_of(self.claims, Claim, "claims"))
        object.__setattr__(self, "questions", _tuple_of(self.questions, (TeachingQuestion, AssessmentQuestion), "questions"))
        object.__setattr__(self, "materials", _tuple_of(self.materials, Material, "materials"))
        prerequisites = _tuple_of(self.prerequisites, str, "prerequisites")
        object.__setattr__(self, "prerequisites", tuple(require_slug(item, "an inquiry id") for item in prerequisites))

    @cached_property
    def hash(self) -> str:
        return content_hash(self)

    # --- concealment along the inquiry (§5) ---------------------------------------------------------------------------------

    @cached_property
    def teaching(self) -> tuple[TeachingQuestion, ...]:
        """The teaching questions in order: the position of one is its index here plus one."""
        return tuple(question for question in self.questions if isinstance(question, TeachingQuestion))

    @cached_property
    def first_positions(self) -> dict[str, int]:
        """`first(c)`: the position of each claim's first teaching question."""
        found: dict[str, int] = {}
        for position, question in enumerate(self.teaching, start=1):
            found.setdefault(question.claim_id, position)
        return found

    @cached_property
    def terms(self) -> dict[str, tuple[TermSpec, ...]]:
        """`T(c)`: the concealed term specs of each claim id."""
        merged: dict[str, list[TermSpec]] = {}
        for claim in self.claims:
            merged.setdefault(claim.claim_id, []).extend(claim.concealed)
        return {claim_id: tuple(specs) for claim_id, specs in merged.items()}

    def _union(self, keep: Iterable[str]) -> tuple[TermSpec, ...]:
        return tuple(spec for claim_id in keep for spec in self.terms.get(claim_id, ()))

    def f_pre(self, k: int) -> tuple[TermSpec, ...]:
        """The terms a pre-explanation text of position `k` must not state: claims whose first position is `k` or later."""
        return self._union(claim_id for claim_id, first in self.first_positions.items() if first >= k)

    def f_exp(self, k: int) -> tuple[TermSpec, ...]:
        """The terms an explanation text of position `k` must not state: claims whose first position is later than `k`."""
        return self._union(claim_id for claim_id, first in self.first_positions.items() if first > k)

    def f_gen(self) -> tuple[TermSpec, ...]:
        """The terms a generic text must not state: the terms of every claim that has a teaching question."""
        return self._union(self.first_positions)

    def position_of(self, question_id: str) -> int | None:
        return next((position for position, question in enumerate(self.teaching, start=1) if question.question_id == question_id), None)

    # --- units (§4) ----------------------------------------------------------------------------------------------------------

    @cached_property
    def units(self) -> tuple[Unit, ...]:
        """Every unit, in id order, with its hash. The record is `{kind, id, role, usage, language, fields, source}`: the source is the
        inquiry's provider and licence, and the provenance too for the `structure` unit only."""
        base = {"provider": self.source.provider, "licence": self.source.licence}
        found = []
        for unit_id, kind, role, usage, fields in self._unit_records():
            source = {**base, "origin": self.source.origin} if kind == "structure" else base
            record = {"kind": kind, "id": unit_id, "role": role, "usage": usage, "language": "en", "fields": fields, "source": source}
            found.append(Unit(unit_id, kind, content_hash(record), self.source.licence))
        return tuple(sorted(found, key=lambda unit: unit.unit_id))

    def _unit_records(self) -> Iterable[tuple[str, str, str | None, str | None, object]]:
        yield "title", "text", "title", None, {"text": self.title}
        for name, text in self.fallbacks.items():
            yield f"fallback.{name}", "text", name, None, {"text": text}
        for concept in self.concepts:
            yield f"concept.{concept.concept_id}", "concept", None, None, {"concept_id": concept.concept_id, "label": concept.label}
        for claim in self.claims:
            yield f"claim.{claim.claim_id}", "claim", None, None, {
                "claim_id": claim.claim_id, "concepts": claim.concepts, "statement": claim.statement,
                "rubric": claim.rubric, "concealed": claim.concealed,
            }
            for misconception in claim.misconceptions:
                yield f"misconception.{claim.claim_id}.{misconception.misconception_id}", "misconception", None, None, misconception
        for question in self.questions:
            if isinstance(question, TeachingQuestion):
                for part in ("text", "l1", "l2", "l3", "l4", "explanation", "acknowledge", "redirect"):
                    role = "question" if part == "text" else part
                    yield f"{question.question_id}.{part}", "text", role, "teaching", {"text": getattr(question, part)}
            else:
                yield f"{question.question_id}.text", "text", "assessment_question", "assessment", {"text": question.text}
                for option in question.options:
                    fields = {"text": option.text, "correct": option.correct}
                    yield f"{question.question_id}.option.{option.option_id}", "text", "option", "assessment", fields
        for material in self.materials:
            yield f"material.{material.material_id}", "material", None, material.usage.value, {
                "kind": material.kind, "text": material.text, "locator": material.locator,
            }
        yield "structure", "structure", None, None, self._structure()

    def _structure(self) -> dict[str, object]:
        """The arrangement that decides what is concealed where: the order of the questions and every link between ids, the usage of
        each question and material, the prerequisites and `for_minors`; the provenance is part of the unit's source."""
        return {
            "for_minors": self.for_minors,
            "prerequisites": self.prerequisites,
            "concepts": [concept.concept_id for concept in self.concepts],
            "claims": [claim.claim_id for claim in self.claims],
            "misconceptions": [[claim.claim_id, m.misconception_id] for claim in self.claims for m in claim.misconceptions],
            "questions": [
                {
                    "question_id": question.question_id, "claim_id": question.claim_id,
                    "usage": "teaching" if isinstance(question, TeachingQuestion) else "assessment",
                    "format": None if isinstance(question, TeachingQuestion) else question.format,
                    "options": [] if isinstance(question, TeachingQuestion) else [option.option_id for option in question.options],
                }
                for question in self.questions
            ],
            "materials": [{"material_id": m.material_id, "question_id": m.question_id, "usage": m.usage} for m in self.materials],
        }

    # --- text items (§4, §5) -----------------------------------------------------------------------------------------------

    @cached_property
    def text_items(self) -> tuple[TextItem, ...]:
        """Every text with its role, forbidden terms, readability class and whether it needs `005`'s verdict."""
        generic = self.f_gen()
        items = [TextItem("title", "title", "title", self.title, generic, "spoken", True)]
        for name, text in self.fallbacks.items():
            summary = name == "summarise"
            items.append(TextItem(f"fallback.{name}", f"fallback.{name}", name, text, () if summary else generic,
                                  "explanation" if summary else "spoken", True))
        position = 0
        for question in self.questions:
            qid = question.question_id
            if isinstance(question, TeachingQuestion):
                position += 1
                before, after = self.f_pre(position), self.f_exp(position)
                for role, text, forbidden, readability in (
                    ("question", question.text, before, "spoken"), ("l1", question.l1, before, "spoken"),
                    ("l2", question.l2, before, "spoken"), ("l3", question.l3, before, "spoken"), ("l4", question.l4, before, "spoken"),
                    ("redirect", question.redirect, before, "spoken"), ("explanation", question.explanation, after, "explanation"),
                    ("acknowledge", question.acknowledge, after, "spoken"),
                ):
                    unit_id = f"{qid}.text" if role == "question" else f"{qid}.{role}"
                    items.append(TextItem(unit_id, unit_id, role, text, forbidden, readability, True))
            else:
                own = self.terms.get(question.claim_id, ())
                items.append(TextItem(f"{qid}.text", f"{qid}.text", "assessment_question", question.text, own, "spoken", True))
                for option in question.options:
                    unit_id = f"{qid}.option.{option.option_id}"
                    items.append(TextItem(unit_id, unit_id, "option", option.text, (), "spoken", True))
        for claim in self.claims:
            first = self.first_positions.get(claim.claim_id)
            forbidden = self.f_pre(first) if first is not None else ()
            for misconception in claim.misconceptions:
                unit_id = f"misconception.{claim.claim_id}.{misconception.misconception_id}"
                for role, text in (("probe", misconception.probe), ("challenge", misconception.challenge)):
                    items.append(TextItem(f"{unit_id}.{role}", unit_id, f"misconception_{role}", text, forbidden, "spoken", True))
        for material in self.materials:
            at = self.position_of(material.question_id)
            forbidden = () if at is None else (self.f_pre(at) if material.usage is Usage.SCAFFOLD else self.f_exp(at))
            unit_id = f"material.{material.material_id}"
            items.append(TextItem(unit_id, unit_id, f"material_{material.usage.value}", material.text, forbidden, None, False))
        return tuple(items)


# --- Complete (WF1 to WF12) -----------------------------------------------------------------------------------------------


def _duplicates(ids: Iterable[str]) -> list[str]:
    seen: set[str] = set()
    repeated: list[str] = []
    for item in ids:
        if item in seen and item not in repeated:
            repeated.append(item)
        seen.add(item)
    return repeated


def _identity(content: InquiryContent) -> list[Problem]:
    """WF1: ids are unique within their kind and every reference resolves."""
    found = [Problem("duplicate_id", f"concept.{item}") for item in _duplicates(c.concept_id for c in content.concepts)]
    found += [Problem("duplicate_id", f"claim.{item}") for item in _duplicates(c.claim_id for c in content.claims)]
    found += [Problem("duplicate_id", item) for item in _duplicates(q.question_id for q in content.questions)]
    found += [Problem("duplicate_id", f"material.{item}") for item in _duplicates(m.material_id for m in content.materials)]
    for claim in content.claims:
        found += [Problem("duplicate_id", f"claim.{claim.claim_id}.{item}") for item in _duplicates(e.element_id for e in claim.rubric)]
        found += [Problem("duplicate_id", f"claim.{claim.claim_id}.{item}")
                  for item in _duplicates(m.misconception_id for m in claim.misconceptions)]
    for question in content.questions:
        if isinstance(question, AssessmentQuestion):
            repeated = _duplicates(option.option_id for option in question.options)
            found += [Problem("duplicate_id", f"{question.question_id}.option.{item}") for item in repeated]
    concepts = {concept.concept_id for concept in content.concepts}
    claims = {claim.claim_id for claim in content.claims}
    for claim in content.claims:
        found += [Problem("unknown_reference", f"claim.{claim.claim_id}") for concept in claim.concepts if concept not in concepts]
    found += [Problem("unknown_reference", question.question_id) for question in content.questions if question.claim_id not in claims]
    teaching = {question.question_id for question in content.teaching}
    found += [Problem("unknown_reference", f"material.{m.material_id}") for m in content.materials if m.question_id not in teaching]
    return found


def _shape(content: InquiryContent) -> list[Problem]:
    """WF2, WF11: concepts and claims exist and bear on each other; `for_minors` is present."""
    found: list[Problem] = []
    if not content.concepts:
        found.append(Problem("missing_field", "concepts"))
    if not content.claims:
        found.append(Problem("missing_field", "claims"))
    borne = {concept for claim in content.claims for concept in claim.concepts}
    found += [Problem("missing_field", f"claim.{claim.claim_id}") for claim in content.claims if not claim.concepts]
    found += [Problem("missing_field", f"concept.{concept.concept_id}") for concept in content.concepts if concept.concept_id not in borne]
    if content.for_minors is None:
        found.append(Problem("missing_field", "for_minors"))
    return found


def _concealed_by(form: str, specs: Iterable[TermSpec]) -> bool:
    return any(states(form, spec) for spec in specs)


def _claims(content: InquiryContent) -> list[Problem]:
    """WF3, WF4, WF6: a rubric whose forms are concealed, concealed terms that no other claim states, misconceptions with a trigger."""
    found: list[Problem] = []
    for claim in content.claims:
        where = f"claim.{claim.claim_id}"
        if not claim.rubric:
            found.append(Problem("no_rubric", where))
        if not claim.concealed:
            found.append(Problem("no_concealed_term", where))
        for element in claim.rubric:
            if not element.accepts:
                found.append(Problem("no_rubric", f"{where}.{element.element_id}"))
            elif any(not _concealed_by(form, claim.concealed) for spec in element.accepts for form in spec.forms):
                found.append(Problem("rubric_term_not_concealed", f"{where}.{element.element_id}"))
        for misconception in claim.misconceptions:
            if misconception.trigger is None:
                found.append(Problem("missing_field", f"misconception.{claim.claim_id}.{misconception.misconception_id}"))
    for index, claim in enumerate(content.claims):
        for other_index, other in enumerate(content.claims):
            if index != other_index and any(_concealed_by(form, other.concealed) for spec in claim.concealed for form in spec.forms):
                found.append(Problem("shared_term", f"claim.{claim.claim_id} claim.{other.claim_id}"))
    return found


def _questions(content: InquiryContent) -> list[Problem]:
    """WF5: a teaching question for the inquiry and for every claim; an assessment question's options."""
    found: list[Problem] = []
    if not content.teaching:
        found.append(Problem("no_teaching_question", "questions"))
    taught = {question.claim_id for question in content.teaching}
    found += [Problem("no_teaching_question", f"claim.{claim.claim_id}") for claim in content.claims if claim.claim_id not in taught]
    for question in content.questions:
        if not isinstance(question, AssessmentQuestion):
            continue
        if question.format is Format.EXPLAIN:
            if question.options:
                found.append(Problem("bad_options", question.question_id))
        elif len(question.options) < 2 or sum(option.correct for option in question.options) != 1:
            found.append(Problem("bad_options", question.question_id))
    return found


def _prerequisites(content: InquiryContent, inquiry_id: str | None) -> list[Problem]:
    """WF9: prerequisites are other inquiries, each named once."""
    found = [Problem("duplicate_id", f"prerequisite.{item}") for item in _duplicates(content.prerequisites)]
    if inquiry_id is not None and inquiry_id in content.prerequisites:
        found.append(Problem("bad_prerequisite", f"prerequisite.{inquiry_id}"))
    return found


def _texts(content: InquiryContent) -> list[Problem]:
    """WF8, WF12: every text is present and not longer than its limit."""
    found: list[Problem] = []
    for item in content.text_items:
        if not item.text.strip():
            found.append(Problem("missing_fallback" if item.unit_id.startswith("fallback.") else "missing_text", item.text_id))
        elif len(item.text) > (MAX_MATERIAL if item.readability is None else MAX_TEXT):
            found.append(Problem("unreadable", item.text_id))
    if len(content.title) > MAX_TITLE:
        found.append(Problem("unreadable", "title"))
    prose = [
        (f"claim.{claim.claim_id}", claim.statement) for claim in content.claims
    ] + [
        (f"claim.{claim.claim_id}.{element.element_id}", element.description) for claim in content.claims for element in claim.rubric
    ] + [
        (f"misconception.{claim.claim_id}.{m.misconception_id}", m.description) for claim in content.claims for m in claim.misconceptions
    ]
    for where, text in prose:
        if not text.strip():
            found.append(Problem("missing_text", where))
        elif len(text) > MAX_TEXT:
            found.append(Problem("unreadable", where))
    for concept in content.concepts:
        if not concept.label.strip():
            found.append(Problem("missing_text", f"concept.{concept.concept_id}"))
        elif len(concept.label) > MAX_LABEL:
            found.append(Problem("unreadable", f"concept.{concept.concept_id}"))
    return found


def completeness(content: InquiryContent, inquiry_id: str | None = None) -> list[Problem]:
    """`Complete(content)` (data-model §3): well-formedness WF1 to WF12. `inquiry_id` lets WF9 refuse a prerequisite on itself."""
    found = [*_identity(content), *_shape(content), *_claims(content), *_questions(content), *_prerequisites(content, inquiry_id),
             *_texts(content)]
    if not provenance_ok(content.source.origin):
        found.append(Problem("bad_provenance", "source.origin"))
    return found


# --- LeakFree, Readable, Licensed and Approved -----------------------------------------------------------------------------


def leak_gaps(content: InquiryContent) -> list[Problem]:
    """`LeakFree(content)`: no text states a concealed term of its forbidden set (CUR-D28, CUR-D29)."""
    return [Problem("leak", item.text_id) for item in content.text_items if any(states(item.text, spec) for spec in item.forbidden)]


def readability_gaps(content: InquiryContent, limits: dict[str, Limits] | None = None) -> list[Problem]:
    """`Readable(content)`: every spoken text and explanation text meets the limits of its class (CUR-D33)."""
    chosen = LIMITS if limits is None else limits
    return [Problem("unreadable", item.text_id) for item in content.text_items
            if item.readability is not None and not readable(item.text, chosen[item.readability])]


def licence_gaps(content: InquiryContent) -> list[Problem]:
    """`Licensed(content, commercial)`: every unit's licence admits this product's use (S4)."""
    return [Problem("unlicensed", unit.unit_id) for unit in content.units if not admits(unit.licence, COMMERCIAL)]


@dataclass(frozen=True)
class Approval:
    """A reviewer's sign-off on one unit's hash. Counts for that hash only (S1)."""

    unit_id: str
    hash: str
    reviewer_id: str
    at: datetime

    def __post_init__(self) -> None:
        if not is_unit_id(self.unit_id):
            raise ValueError("an approval names a unit")
        if not is_hash(self.hash):
            raise ValueError("a unit hash is sha256: and 64 lower-case hexadecimal digits")
        require_id(self.reviewer_id, "a reviewer id")
        if not is_utc(self.at):
            raise ValueError("an approval has a UTC time")


@dataclass(frozen=True)
class Preapproval:
    """`005-safety`'s `Preapproved` verdict for one text hash (SAF-I1): the bare SHA-256 of the text."""

    text_hash: str
    verdict_ref: str

    def __post_init__(self) -> None:
        if not isinstance(self.text_hash, str) or len(self.text_hash) != 64 or any(ch not in "0123456789abcdef" for ch in self.text_hash):
            raise ValueError("a text hash is 64 lower-case hexadecimal digits")
        require_id(self.verdict_ref, "a verdict reference")


def approval_gaps(content: InquiryContent, approvals: frozenset[Approval], preapprovals: frozenset[Preapproval]) -> list[Problem]:
    """`Approved(content)`: every unit's current hash has a reviewer's approval, every spoken text a `Preapproved` verdict."""
    approved = {approval.hash for approval in approvals}
    preapproved = {preapproval.text_hash for preapproval in preapprovals}
    found = [Problem("unapproved", unit.unit_id) for unit in content.units if unit.hash not in approved]
    found += [Problem("not_preapproved", item.text_id) for item in content.text_items
              if item.preapproved and sha256_hex(item.text) not in preapproved]
    return found


def publication_gaps(
    content: InquiryContent, inquiry_id: str | None, approvals: frozenset[Approval], preapprovals: frozenset[Preapproval],
) -> list[tuple[str, list[Problem]]]:
    """The predicates of `Publish` that fail, in order, with their problems: `incomplete`, `leak`, `unreadable`, `unlicensed`,
    `unapproved`. Empty when the content is publishable."""
    checks = (
        ("incomplete", completeness(content, inquiry_id)),
        ("leak", leak_gaps(content)),
        ("unreadable", readability_gaps(content)),
        ("unlicensed", licence_gaps(content)),
        ("unapproved", approval_gaps(content, approvals, preapprovals)),
    )
    return [(code, found) for code, found in checks if found]


# --- the retrieval index rows (CUR-P1, S1) ----------------------------------------------------------------------------------


@dataclass(frozen=True)
class IndexRow:
    """One material or assessment question of one frozen version, keyed by the version's identity and content hash."""

    inquiry_id: str
    version: int
    content_hash: str
    question_id: str
    usage: Usage
    unit_id: str


def index_rows(inquiry_id: str, version: int, frozen_hash: str, content: InquiryContent) -> tuple[IndexRow, ...]:
    """The rows of the materials and the assessment questions of `content`, which must be the frozen content of the version being
    published (S1); the query chooses by usage (S3), and no phase allows `assessment`."""
    rows = [IndexRow(inquiry_id, version, frozen_hash, material.question_id, material.usage, f"material.{material.material_id}")
            for material in content.materials]
    rows += [IndexRow(inquiry_id, version, frozen_hash, question.question_id, Usage.ASSESSMENT, f"{question.question_id}.text")
             for question in content.questions if isinstance(question, AssessmentQuestion)]
    return tuple(rows)


# --- authorship (CUR-D31) ---------------------------------------------------------------------------------------------------


@dataclass(frozen=True)
class UnitAuthor:
    """Who wrote a unit: `ai-drafted` with the model call's `DraftRef`, or `person` without one."""

    unit_id: str
    authorship: Authorship
    draft_ref: DraftRef | None = None

    def __post_init__(self) -> None:
        if not is_unit_id(self.unit_id):
            raise ValueError("an authorship names a unit")
        if not isinstance(self.authorship, Authorship):
            raise ValueError("authorship is ai-drafted or person")
        if (self.authorship is Authorship.AI_DRAFTED) != (self.draft_ref is not None):
            raise ValueError("an AI-drafted unit has a draft reference and a person's unit has none")
        if self.draft_ref is not None and not isinstance(self.draft_ref, DraftRef):
            raise ValueError("a draft reference is a DraftRef")


def ai_drafted(content: InquiryContent, draft_ref: DraftRef) -> tuple[UnitAuthor, ...]:
    """Every unit of `content` marked as proposed by the model call `draft_ref`: what the drafting step's import records."""
    return tuple(UnitAuthor(unit.unit_id, Authorship.AI_DRAFTED, draft_ref) for unit in content.units)


def _authors(old: InquiryVersion | None, content: InquiryContent, given: tuple[UnitAuthor, ...] | None) -> tuple[UnitAuthor, ...]:
    """The authorship of every unit of `content`: what the command states; for a unit it does not state, the old author if the unit is
    unchanged, a person if it is new or changed."""
    stated = {author.unit_id: author for author in given or ()}
    kept = {author.unit_id: author for author in (old.authorship if old is not None else ())}
    before = {unit.unit_id: unit.hash for unit in (old.content.units if old is not None else ())}
    chosen: dict[str, UnitAuthor] = {}
    for unit in content.units:
        if unit.unit_id in stated:
            chosen[unit.unit_id] = stated[unit.unit_id]
        elif before.get(unit.unit_id) == unit.hash and unit.unit_id in kept:
            chosen[unit.unit_id] = kept[unit.unit_id]
        else:
            chosen[unit.unit_id] = UnitAuthor(unit.unit_id, Authorship.PERSON)
    return tuple(chosen[unit_id] for unit_id in sorted(chosen))


# --- the aggregate ---------------------------------------------------------------------------------------------------------


class Status(StrEnum):
    DRAFT = "draft"
    IN_REVIEW = "in_review"
    PUBLISHED = "published"
    RETIRED = "retired"


@dataclass(frozen=True)
class InquiryVersion:
    inquiry_id: str
    version: int
    status: Status
    content: InquiryContent
    authorship: tuple[UnitAuthor, ...] = ()
    submitted_hash: str | None = None
    published_hash: str | None = None
    published_at: datetime | None = None
    approvals: frozenset[Approval] = frozenset()
    preapprovals: frozenset[Preapproval] = frozenset()

    def __post_init__(self) -> None:
        require_slug(self.inquiry_id, "an inquiry id")
        if isinstance(self.version, bool) or not isinstance(self.version, int) or self.version < 1:
            raise ValueError("a version is a positive integer")

    @property
    def content_hash(self) -> str:
        return self.content.hash

    def author_of(self, unit_id: str) -> UnitAuthor | None:
        return next((author for author in self.authorship if author.unit_id == unit_id), None)


# commands
@dataclass(frozen=True)
class CreateDraft:
    inquiry_id: str
    version: int
    content: InquiryContent
    authorship: tuple[UnitAuthor, ...] | None = None  # None: every unit is a person's


@dataclass(frozen=True)
class Edit:
    content: InquiryContent
    authorship: tuple[UnitAuthor, ...] | None = None  # None: a unit that changed is a person's, the rest keep their authorship


@dataclass(frozen=True)
class Approve:
    approval: Approval


@dataclass(frozen=True)
class Preapprove:
    preapproval: Preapproval


@dataclass(frozen=True)
class Submit:
    pass


@dataclass(frozen=True)
class Reject:
    pass


@dataclass(frozen=True)
class Publish:
    at: datetime

    def __post_init__(self) -> None:
        if not is_utc(self.at):
            raise ValueError("a publication has a UTC time")


@dataclass(frozen=True)
class Retire:
    pass


@dataclass(frozen=True)
class Fork:
    new_version: int


Command = CreateDraft | Edit | Approve | Preapprove | Submit | Reject | Publish | Retire | Fork


# events (`Type@v1`)
@dataclass(frozen=True)
class DraftCreated:
    inquiry_id: str
    version: int
    content: InquiryContent
    authorship: tuple[UnitAuthor, ...]
    type_ref = "DraftCreated@v1"


@dataclass(frozen=True)
class Edited:
    content: InquiryContent
    authorship: tuple[UnitAuthor, ...]
    type_ref = "Edited@v1"


@dataclass(frozen=True)
class ApprovalRecorded:
    approval: Approval
    type_ref = "ApprovalRecorded@v1"


@dataclass(frozen=True)
class PreapprovalRecorded:
    preapproval: Preapproval
    type_ref = "PreapprovalRecorded@v1"


@dataclass(frozen=True)
class Submitted:
    content_hash: str
    type_ref = "Submitted@v1"


@dataclass(frozen=True)
class Returned:
    type_ref = "Returned@v1"


@dataclass(frozen=True)
class Published:
    content_hash: str
    at: datetime
    type_ref = "Published@v1"


@dataclass(frozen=True)
class Retired:
    type_ref = "Retired@v1"


@dataclass(frozen=True)
class Forked:
    new_version: int
    type_ref = "Forked@v1"


Event = DraftCreated | Edited | ApprovalRecorded | PreapprovalRecorded | Submitted | Returned | Published | Retired | Forked

OPEN = (Status.DRAFT, Status.IN_REVIEW)  # the statuses that take approvals and pre-approvals
FROZEN = (Status.PUBLISHED, Status.RETIRED)


def _detail(failing: list[tuple[str, list[Problem]]]) -> str:
    return " | ".join(f"{code} ({len(found)}): " + ", ".join(str(problem) for problem in found[:5]) for code, found in failing)


def decide(state: InquiryVersion | None, command: Command) -> tuple[Event, ...] | Rejection:
    """What `command` does to an inquiry version, or why it is refused. Nothing here changes `state`."""
    if isinstance(command, CreateDraft):
        if state is not None:
            return Rejection("exists", "that inquiry version already exists")
        return (DraftCreated(command.inquiry_id, command.version, command.content,
                             _authors(None, command.content, command.authorship)),)
    if state is None:
        return Rejection("unknown_version", "that inquiry version does not exist")
    if isinstance(command, Edit):
        if state.status is not Status.DRAFT:
            return Rejection("not_draft", "only a draft can be edited")
        return (Edited(command.content, _authors(state, command.content, command.authorship)),)
    if isinstance(command, Approve):
        if state.status not in OPEN:
            return Rejection("not_open", "only a draft or a version in review takes approvals")
        named = [unit for unit in state.content.units if unit.unit_id == command.approval.unit_id]
        if not named:
            return Rejection("unknown_unit", "that unit is not in this version")
        if all(unit.hash != command.approval.hash for unit in named):
            return Rejection("stale_hash", "that is not the current hash of the unit")
        return (ApprovalRecorded(command.approval),)
    if isinstance(command, Preapprove):
        if state.status not in OPEN:
            return Rejection("not_open", "only a draft or a version in review takes pre-approvals")
        return (PreapprovalRecorded(command.preapproval),)
    if isinstance(command, Submit):
        if state.status is not Status.DRAFT:
            return Rejection("not_draft", "only a draft can be submitted")
        return (Submitted(state.content_hash),)
    if isinstance(command, Reject):
        if state.status is not Status.IN_REVIEW:
            return Rejection("not_in_review", "only a version in review can be sent back")
        return (Returned(),)
    if isinstance(command, Publish):
        if state.status is not Status.IN_REVIEW:
            return Rejection("not_in_review", "only a version in review can be published")
        failing = publication_gaps(state.content, state.inquiry_id, state.approvals, state.preapprovals)
        if failing:
            return Rejection(failing[0][0], _detail(failing))
        return (Published(state.content_hash, command.at),)
    if isinstance(command, Retire):
        if state.status is not Status.PUBLISHED:
            return Rejection("not_published", "only a published version can be retired")
        return (Retired(),)
    if state.status not in FROZEN or command.new_version <= state.version:
        return Rejection("cannot_fork", "only a published or retired version can be forked, into a later version number")
    return (Forked(command.new_version),)


def evolve(state: InquiryVersion | None, event: Event) -> InquiryVersion:
    """The state after `event`. The first event of a version is `DraftCreated`."""
    if isinstance(event, DraftCreated):
        return InquiryVersion(event.inquiry_id, event.version, Status.DRAFT, event.content, event.authorship)
    assert state is not None, "a version starts with DraftCreated"
    if isinstance(event, Edited):
        return replace(state, content=event.content, authorship=event.authorship)
    if isinstance(event, ApprovalRecorded):
        return replace(state, approvals=state.approvals | {event.approval})
    if isinstance(event, PreapprovalRecorded):
        return replace(state, preapprovals=state.preapprovals | {event.preapproval})
    if isinstance(event, Submitted):
        return replace(state, status=Status.IN_REVIEW, submitted_hash=event.content_hash)
    if isinstance(event, Returned):
        return replace(state, status=Status.DRAFT, submitted_hash=None)
    if isinstance(event, Published):
        return replace(state, status=Status.PUBLISHED, published_hash=event.content_hash, published_at=event.at)
    if isinstance(event, Retired):
        return replace(state, status=Status.RETIRED)
    return state  # Forked: the source version is untouched; the new draft is `forked_draft`


def apply(state: InquiryVersion | None, command: Command) -> tuple[InquiryVersion, tuple[Event, ...]] | Rejection:
    """`decide`, then `evolve` over its events: the state after the command and the events that led there."""
    outcome = decide(state, command)
    if isinstance(outcome, Rejection):
        return outcome
    current = state
    for event in outcome:
        current = evolve(current, event)
    assert current is not None
    return current, outcome


def forked_draft(source: InquiryVersion, event: Forked) -> InquiryVersion:
    """The new draft a `Forked` event stands for: the same content and authorship, a later version, none of the approvals (CUR-I3)."""
    return InquiryVersion(source.inquiry_id, event.new_version, Status.DRAFT, source.content, source.authorship)

