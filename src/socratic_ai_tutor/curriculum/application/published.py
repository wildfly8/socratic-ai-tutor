"""The domain's values mapped to the published language (specs/003-curriculum contracts/curriculum-api.md, CUR-D37).

Only a published or retired version is ever mapped: its texts were approved by a person and every spoken one pre-approved by `005-safety`,
so each `Fallback` carries the verdict that lets it be said as it stands. The mapping holds the teaching questions only; assessment
questions are mapped separately (never part of a `PublishedInquiry`, CUR-D6) and materials are retrieved (CUR-P1).
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Literal, cast

from ..contracts import types as published
from ..domain.canonical import sha256_hex
from ..domain.inquiry import AssessmentQuestion, InquiryVersion, Material, RubricElement, TeachingQuestion


def inquiry_ref(state: InquiryVersion) -> published.InquiryRef:
    """The reference a session pins: the version's identity and its content hash."""
    return published.InquiryRef(state.inquiry_id, state.version, state.content_hash)


def _verdicts(state: InquiryVersion) -> Mapping[str, str]:
    return {preapproval.text_hash: preapproval.verdict_ref for preapproval in state.preapprovals}


def _fallback(text: str, verdicts: Mapping[str, str]) -> published.Fallback:
    digest = sha256_hex(text)
    return published.Fallback(text, digest, verdicts.get(digest, ""))


def _rubric(rubric: tuple[RubricElement, ...]) -> tuple[published.RubricElement, ...]:
    return tuple(published.RubricElement(element.element_id, element.description, element.accepts) for element in rubric)


def _claims(state: InquiryVersion, verdicts: Mapping[str, str]) -> tuple[published.PublishedClaim, ...]:
    found = []
    for claim in state.content.claims:
        misconceptions = tuple(
            published.PublishedMisconception(
                m.misconception_id, m.description, m.trigger, _fallback(m.probe, verdicts), _fallback(m.challenge, verdicts),
            )
            for m in claim.misconceptions if m.trigger is not None
        )
        found.append(published.PublishedClaim(
            claim.claim_id, claim.concepts, claim.statement, _rubric(claim.rubric), claim.concealed, misconceptions,
        ))
    return tuple(found)


def published_inquiry(state: InquiryVersion) -> published.PublishedInquiry:
    """The published form of a version: its teaching questions in order, the claims, the five fallbacks and the provenance."""
    content = state.content
    verdicts = _verdicts(state)
    origin = content.source.origin
    assert origin is not None and content.for_minors is not None, "a published version is complete"
    questions = tuple(
        published.PublishedQuestion(
            question.question_id, question.claim_id, position, _fallback(question.text, verdicts),
            published.Ladder(_fallback(question.l1, verdicts), _fallback(question.l2, verdicts), _fallback(question.l3, verdicts),
                             _fallback(question.l4, verdicts)),
            _fallback(question.explanation, verdicts), _fallback(question.acknowledge, verdicts), _fallback(question.redirect, verdicts),
        )
        for position, question in enumerate((q for q in content.questions if isinstance(q, TeachingQuestion)), start=1)
    )
    fallbacks = content.fallbacks
    return published.PublishedInquiry(
        ref=inquiry_ref(state),
        title=_fallback(content.title, verdicts),
        for_minors=content.for_minors,
        source=published.Source(
            content.source.provider, content.source.licence,
            published.Origin(origin.document_id, origin.name, origin.modified_at, origin.content_hash),
        ),
        concepts=tuple(published.PublishedConcept(concept.concept_id, concept.label) for concept in content.concepts),
        claims=_claims(state, verdicts),
        questions=questions,
        fallbacks=published.Fallbacks(
            _fallback(fallbacks.frame, verdicts), _fallback(fallbacks.probe, verdicts), _fallback(fallbacks.summarise, verdicts),
            _fallback(fallbacks.wrap_up, verdicts), _fallback(fallbacks.re_engage, verdicts),
        ),
        prerequisites=content.prerequisites,
    )


def assessment_questions(state: InquiryVersion) -> list[published.AssessmentQuestion]:
    """The assessment questions of a version, in the order of its questions: an `explain` question with its claim's rubric, a `choice`
    question with its options; each carries its claim's concepts and concealed terms."""
    verdicts = _verdicts(state)
    ref = inquiry_ref(state)
    found = []
    for question in state.content.questions:
        if not isinstance(question, AssessmentQuestion):
            continue
        claim = next(claim for claim in state.content.claims if claim.claim_id == question.claim_id)
        options = tuple(
            published.AssessmentOption(option.option_id, _fallback(option.text, verdicts), option.correct) for option in question.options
        )
        found.append(published.AssessmentQuestion(
            ref, question.question_id, question.claim_id, claim.concepts, question.format.value,
            _fallback(question.text, verdicts), options, _rubric(claim.rubric), claim.concealed,
        ))
    return found


def material_of(material: Material) -> published.Material:
    """A material as the published language holds it, with the hash of its text."""
    return published.Material(
        material.material_id, material.question_id, cast(Literal["scaffold", "explanation"], material.usage.value),
        material.kind.value, material.text, sha256_hex(material.text),
        material.locator,
    )
