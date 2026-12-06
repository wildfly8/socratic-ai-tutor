"""A synthetic published inquiry and a minimal in-memory reader, for the tests of the contexts that consume the curriculum.

`synthetic_inquiry` builds a small `PublishedInquiry` of invented content (an invented introduction to arguments: validity, soundness,
fallacies), consistent with the rules of publication: the concealed terms of its claims are disjoint, each claim's rubric forms are
concealed, no pre-explanation text says a term that is still concealed where it is said, every text is short, every `Fallback` has a
verdict reference and the SHA-256 of its text. `synthetic_materials` and `synthetic_assessment_questions` add the retrievable
materials and the assessment questions of such an inquiry. `FakeCurriculum` implements `CurriculumPort`, `AssessmentPort` and
`ConceptLabels` over inquiries given to it, with the semantics of contracts/curriculum-api.md; the real `CurriculumReader` is held to
the same behaviour by `tests/contract/curriculum/test_reader_contract.py`.

Nothing here is a real essay: the content is invented for tests. The module imports the standard library, the contracts' own types
and the shared lexicon only.
"""

from __future__ import annotations

import hashlib
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime

from .types import (
    AssessmentOption,
    AssessmentQuestion,
    ClaimRef,
    ConceptRef,
    Fallback,
    Fallbacks,
    InquiryRef,
    Ladder,
    Material,
    NoInquiry,
    Origin,
    Phase,
    ProgressView,
    PublishedClaim,
    PublishedConcept,
    PublishedInquiry,
    PublishedMisconception,
    PublishedQuestion,
    RubricElement,
    Source,
    TermSpec,
    UnknownInquiry,
)

__all__ = ["FakeCurriculum", "fallback", "synthetic_assessment_questions", "synthetic_inquiry", "synthetic_materials"]

@dataclass(frozen=True)
class _Entry:
    """One invented claim with the texts of its teaching question."""

    concept: tuple[str, str]  # id and label
    claim: str
    element: str
    accepts: tuple[str, ...]
    concealed: tuple[tuple[str, ...], ...]  # the forms of each concealed term
    allow: tuple[tuple[str, ...], ...]  # the allow-patterns of each concealed term
    misconception: tuple[str, tuple[str, ...], str, str]  # description, trigger forms, probe, challenge
    text: str
    ladder: tuple[str, str, str, str]
    explanation: str
    acknowledge: str
    redirect: str


_ENTRIES: tuple[_Entry, ...] = (
    _Entry(
        ("validity", "validity"),
        "An argument is valid when it is impossible for its premises to be true and its conclusion false.",
        "the truth of the premises rules out a false conclusion",
        ("impossible", "impossibility", "cannot be false"),
        (("valid", "validity", "validly"), ("impossible", "impossibility", "cannot be false")),
        (("valid point",), ()),
        (
            "Taking a valid argument to be one with true premises or a true conclusion.",
            ("true conclusion", "a true result is enough"),
            "If an argument ended in a true conclusion by luck, would that make it a good argument?",
            "The grass is green and the sky is blue, so two plus two is four. Does that argument convince you?",
        ),
        "Suppose all the premises of an argument are true. What can you say about its conclusion?",
        (
            "Let me put it another way: if every premise holds, must the conclusion hold as well?",
            "Can you picture an argument whose starting points hold while its ending point fails?",
            "Think of this one: all birds fly; a penguin is a bird; so a penguin flies. What went wrong?",
            "Part of the idea is that the link between the starting points and the ending point can be so tight that nothing can break it.",
        ),
        "An argument is valid when it is impossible for the premises to be true and the conclusion false.",
        "Yes, that is the idea: when the premises are true, the conclusion cannot be false.",
        "Let us come back to the question: what follows if the starting points hold?",
    ),
    _Entry(
        ("soundness", "soundness"),
        "A sound argument is a valid argument whose premises are all true.",
        "it is valid and its premises are true",
        ("true premises", "premises are all true", "all premises are true"),
        (("sound", "soundness", "soundly"), ("true premises", "premises are all true", "all premises are true")),
        ((), ()),
        (
            "Thinking that a valid argument must have a true conclusion.",
            ("valid means true", "valid so true"),
            "Can an argument have a form that guarantees its conclusion and still end in something false?",
            "All dogs can fly; Rex is a dog; so Rex can fly. Is that argument valid in form? Is its conclusion true?",
        ),
        "Take an argument whose form is valid. What more do we need before we trust its conclusion?",
        (
            "In other words, what else must be checked besides the form of the argument?",
            "Think about the starting points: do they need to be anything in particular?",
            "Think of this one: all dogs can fly; Rex is a dog; so Rex can fly. The form is fine, yet we do not trust it. Why?",
            "Part of the idea is that a good form is not enough: the starting points must also hold in the world.",
        ),
        "A sound argument is a valid argument whose premises are all true.",
        "Yes, that is right: we also need the starting points to be true.",
        "Let us return to the question: what more do we need besides the form?",
    ),
    _Entry(
        ("fallacy", "fallacy"),
        "A fallacy is a pattern of reasoning that looks convincing but does not support its conclusion.",
        "it looks convincing but fails to support its conclusion",
        ("looks convincing", "seems convincing", "appears convincing"),
        (("fallacy", "fallacies", "fallacious"), ("looks convincing", "seems convincing", "appears convincing")),
        ((), ()),
        (
            "Thinking that reasoning is bad only when its conclusion is false.",
            ("false conclusion", "conclusion is false"),
            "If the conclusion happens to be true, can the reasoning still be poor?",
            "Everyone I know likes pizza, so pizza is the best food. Is that good reasoning even if you agree?",
        ),
        "Some reasoning feels strong but fails when we look closely. What do we call that, and why does it matter?",
        (
            "Put differently: what is wrong with reasoning that feels strong yet leads us astray?",
            "Can you name a case where an argument persuades you but should not?",
            "Think of this one: I met two rude tourists, so every tourist is rude. Why does that fail?",
            "Part of the idea is that persuading someone and supporting a claim are two different things.",
        ),
        "A fallacy is a pattern of reasoning that looks convincing but does not support its conclusion.",
        "Yes, that is the idea: reasoning can look convincing and still support nothing.",
        "Let us come back to the question: why does strong-feeling reasoning sometimes fail?",
    ),
)

_FALLBACKS = {
    "title": "When does a conclusion have to follow?",
    "frame": "Today we will think together about when a conclusion has to follow from what we are given.",
    "probe": "Can you say a little more about why you think so?",
    "summarise": "We saw that an argument can be built so that its conclusion cannot fail if its premises hold.",
    "wrap_up": "Thank you for thinking this through with me. We can stop here.",
    "re_engage": "Take your time. Shall we pick up where we were?",
}


def _digest(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def fallback(text: str) -> Fallback:
    """A text with a verdict reference of its own and the SHA-256 of the text: what a published text carries."""
    digest = _digest(text)
    return Fallback(text, digest, f"verdict-{digest[:16]}")


def _spec(forms: Sequence[str], allow: Sequence[str] = ()) -> TermSpec:
    return TermSpec(tuple(forms), tuple(allow))


def _entries(claims: int) -> tuple[_Entry, ...]:
    if isinstance(claims, bool) or not isinstance(claims, int) or not 1 <= claims <= len(_ENTRIES):
        raise ValueError(f"a synthetic inquiry has 1 to {len(_ENTRIES)} claims")
    return _ENTRIES[:claims]


def synthetic_inquiry(
    inquiry_id: str = "logic-1", version: int = 1, *, claims: int = 2, for_minors: bool = False,
    prerequisites: Sequence[str] = (),
) -> PublishedInquiry:
    """A small published inquiry of invented content: `claims` claims (1 to 3), each with one concept, one rubric element, two
    concealed terms, one misconception and one teaching question (positions 1 to `claims`), with consistent hashes and verdicts."""
    ref = InquiryRef(inquiry_id, version, "sha256:" + _digest(f"{inquiry_id}@{version}"))
    published_claims, questions, concepts = [], [], []
    for number, entry in enumerate(_entries(claims), start=1):
        concepts.append(PublishedConcept(*entry.concept))
        concealed = tuple(_spec(forms, allow) for forms, allow in zip(entry.concealed, entry.allow, strict=True))
        description, trigger, probe, challenge = entry.misconception
        published_claims.append(PublishedClaim(
            f"c{number}", (entry.concept[0],), entry.claim,
            (RubricElement("e1", entry.element, (_spec(entry.accepts),)),),
            concealed,
            (PublishedMisconception("m1", description, _spec(trigger), fallback(probe), fallback(challenge)),),
        ))
        questions.append(PublishedQuestion(
            f"q{number}", f"c{number}", number, fallback(entry.text), Ladder(*(fallback(text) for text in entry.ladder)),
            fallback(entry.explanation), fallback(entry.acknowledge), fallback(entry.redirect),
        ))
    modified = datetime(2026, 11, 2, 18, 4, tzinfo=UTC)
    origin = Origin(f"doc-{inquiry_id}", f"{inquiry_id}.md", modified, "sha256:" + _digest(f"essay {inquiry_id}"))
    source = Source("in-house", "in-house", origin)
    texts = {name: fallback(text) for name, text in _FALLBACKS.items()}
    return PublishedInquiry(
        ref, texts["title"], for_minors, source, tuple(concepts), tuple(published_claims), tuple(questions),
        Fallbacks(texts["frame"], texts["probe"], texts["summarise"], texts["wrap_up"], texts["re_engage"]), tuple(prerequisites),
    )


def synthetic_materials(inquiry: PublishedInquiry) -> list[Material]:
    """Two materials of the first teaching question: a scaffold example and an explanation excerpt."""
    question = inquiry.questions[0].question_id
    example = "A weather forecaster says: if it rains, the match is cancelled; it is raining; so the match is cancelled."
    excerpt = "In a good argument the conclusion is guaranteed by the premises, however the world happens to be."
    return [
        Material("x1", question, "scaffold", "example", example, _digest(example)),
        Material("x2", question, "explanation", "excerpt", excerpt, _digest(excerpt), "paragraph 3"),
    ]


def synthetic_assessment_questions(inquiry: PublishedInquiry) -> list[AssessmentQuestion]:
    """For the first claim: an `explain` question with its rubric and a `choice` question with four options, one of which holds."""
    claim = inquiry.claims[0]
    explain = "In your own words, what makes the link between premises and conclusion so strong?"
    stem = "Which of these statements about arguments holds?"
    options = (
        ("o1", "An argument is valid when its conclusion is true.", False),
        ("o2", "An argument is valid when it is impossible for its premises to be true and its conclusion false.", True),
        ("o3", "An argument is valid when its premises are true.", False),
        ("o4", "An argument is valid when people agree with its conclusion.", False),
    )
    return [
        AssessmentQuestion(inquiry.ref, "a1", claim.claim_id, claim.concepts, "explain", fallback(explain),
                           rubric=claim.rubric, concealed=claim.concealed),
        AssessmentQuestion(inquiry.ref, "a2", claim.claim_id, claim.concepts, "choice", fallback(stem),
                           tuple(AssessmentOption(option_id, fallback(text), correct) for option_id, text, correct in options),
                           rubric=claim.rubric, concealed=claim.concealed),
    ]


_ALLOWED: Mapping[str, tuple[str, ...]] = {"pre": ("scaffold",), "explain": ("scaffold", "explanation")}


class FakeCurriculum:
    """`CurriculumPort`, `AssessmentPort` and `ConceptLabels` over given inquiries (oldest first: a later one is newer).

    `courses` maps a course id to its inquiry ids in order; the edges of a course are the `prerequisites` that each member's newest
    published version declares and that are themselves members. `retired` are references that stay resolvable and are never offered.
    """

    def __init__(
        self,
        inquiries: Iterable[PublishedInquiry] = (),
        *,
        courses: Mapping[str, Sequence[str]] | None = None,
        retired: Iterable[InquiryRef] = (),
        materials: Iterable[tuple[InquiryRef, Material]] = (),
        assessments: Iterable[AssessmentQuestion] = (),
    ) -> None:
        self._all = list(inquiries)
        self._courses = {key: tuple(value) for key, value in (courses or {}).items()}
        self._retired = set(retired)
        self._materials = list(materials)
        self._assessments = list(assessments)

    # --- lookups ----------------------------------------------------------------------------------------------------------

    def _published(self) -> list[PublishedInquiry]:
        return [inquiry for inquiry in self._all if inquiry.ref not in self._retired]

    def _newest(self, inquiry_id: str, pool: Sequence[PublishedInquiry]) -> PublishedInquiry | None:
        versions = [inquiry for inquiry in pool if inquiry.ref.inquiry_id == inquiry_id]
        return max(versions, key=lambda inquiry: inquiry.ref.version, default=None)

    def _exact(self, ref: InquiryRef) -> PublishedInquiry | None:
        return next((inquiry for inquiry in self._all if inquiry.ref == ref), None)

    def _teaches(self, inquiry: PublishedInquiry, concept_id: str) -> bool:
        taught = {question.claim_id for question in inquiry.questions}
        return any(concept_id in claim.concepts for claim in inquiry.claims if claim.claim_id in taught)

    @staticmethod
    def _complete(inquiry: PublishedInquiry | None, resolved: frozenset[str]) -> bool:
        if inquiry is None:
            return False
        claims = {question.claim_id for question in inquiry.questions}
        return bool(claims) and claims <= resolved

    # --- CurriculumPort ---------------------------------------------------------------------------------------------------

    def next_inquiry(self, course_id: str, progress: ProgressView) -> PublishedInquiry | NoInquiry:
        members = self._courses.get(course_id)
        if members is None:
            return NoInquiry("unknown_course")
        pool = self._published()

        def resolved(inquiry_id: str) -> frozenset[str]:
            return frozenset(progress.resolved_claims.get(inquiry_id, ()))

        def complete(inquiry_id: str) -> bool:
            return self._complete(self._newest(inquiry_id, pool), resolved(inquiry_id))

        upcoming = next((inquiry_id for inquiry_id in members if not complete(inquiry_id)), None)
        if upcoming is None:
            return NoInquiry("course_complete")
        current = self._newest(upcoming, pool)
        if current is None:
            return NoInquiry("unpublished")
        if any(not complete(needed) for needed in current.prerequisites if needed in members):
            return NoInquiry("blocked")
        return current

    def inquiries_for(self, concepts: Sequence[ConceptRef]) -> list[PublishedInquiry]:
        pool = self._published()
        found: list[PublishedInquiry] = []
        for concept in concepts:
            latest = [newest for inquiry_id in dict.fromkeys(i.ref.inquiry_id for i in pool)
                      if (newest := self._newest(inquiry_id, pool)) is not None and self._teaches(newest, concept.concept_id)]
            if latest:
                best = max(latest, key=lambda inquiry: pool.index(inquiry))
                if best not in found:
                    found.append(best)
        return found

    def inquiries(self, refs: Sequence[InquiryRef]) -> list[PublishedInquiry]:
        found = []
        for ref in refs:
            inquiry = self._exact(ref)
            if inquiry is None:
                raise UnknownInquiry(f"{ref.inquiry_id}@{ref.version}")
            found.append(inquiry)
        return found

    def claim_terms(self, claims: Sequence[ClaimRef]) -> list[TermSpec]:
        terms: list[TermSpec] = []
        for claim_ref in claims:
            inquiry = self._exact(claim_ref.inquiry)
            claim = inquiry.claim(claim_ref.claim_id) if inquiry is not None else None
            if claim is None:
                raise UnknownInquiry(f"{claim_ref.inquiry.inquiry_id}@{claim_ref.inquiry.version}#{claim_ref.claim_id}")
            terms.extend(spec for spec in claim.concealed if spec not in terms)
        return terms

    def concealed_terms(self, concepts: Sequence[ConceptRef]) -> list[TermSpec]:
        terms: list[TermSpec] = []
        for concept in concepts:
            for inquiry_id in dict.fromkeys(inquiry.ref.inquiry_id for inquiry in self._all):
                newest = self._newest(inquiry_id, self._all)
                if newest is None or not self._teaches(newest, concept.concept_id):
                    continue
                for claim in newest.claims:
                    if concept.concept_id in claim.concepts:
                        terms.extend(spec for spec in claim.concealed if spec not in terms)
        return terms

    def retrieve(self, ref: InquiryRef, question_id: str, k: int, *, phase: Phase = "pre") -> list[Material]:
        usages = _ALLOWED[phase]
        held = [material for pinned, material in self._materials
                if pinned == ref and material.question_id == question_id and material.usage in usages]
        held.sort(key=lambda material: usages.index(material.usage))
        return held[: max(k, 0)] if self._exact(ref) is not None else []

    # --- AssessmentPort ---------------------------------------------------------------------------------------------------

    def assessment_questions(self, refs: Sequence[InquiryRef]) -> list[AssessmentQuestion]:
        found: list[AssessmentQuestion] = []
        for ref in refs:
            if ref in self._retired or self._exact(ref) is None:
                continue
            found.extend(question for question in self._assessments if question.inquiry == ref)
        return found

    # --- ConceptLabels ----------------------------------------------------------------------------------------------------

    async def labels(self, concept_ids: Sequence[str]) -> Mapping[str, str]:
        found: dict[str, str] = {}
        for inquiry in self._all:  # oldest first: the newest version's label comes last and wins
            for concept in inquiry.concepts:
                if concept.concept_id in concept_ids:
                    found[concept.concept_id] = concept.label
        return found
