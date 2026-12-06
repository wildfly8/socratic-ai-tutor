"""`CurriculumReader`: the `CurriculumPort`, the `AssessmentPort` and `ConceptLabels` over the stored versions (specs/003-curriculum
contracts/curriculum-api.md, FR-CUR-5, FR-CUR-18, FR-CUR-20, CUR-D19, CUR-D37).

Everything it gives comes from a published or retired version (a draft or a version in review is never read: a draft names no concept to a
learner and no inquiry to a session). `next_inquiry` offers published versions only; a retired version stays resolvable by exact reference
(`inquiries`, `claim_terms`) and by `concealed_terms` and `labels`, and is never offered or asked about for assessment. The reader's ports
are synchronous but `labels`, which `002` declares async: the caller is async and the answer is already in memory.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from datetime import datetime

from ..contracts.types import (
    AssessmentQuestion,
    ClaimRef,
    ConceptRef,
    InquiryRef,
    Material,
    NoInquiry,
    Phase,
    ProgressView,
    PublishedInquiry,
    TermSpec,
    UnknownInquiry,
)
from ..domain.inquiry import FROZEN, InquiryVersion, Status, TeachingQuestion
from .ports import CourseRepository, InquiryRepository
from .published import assessment_questions, published_inquiry
from .retrieval import RetrievalService


def _unique(specs: Sequence[TermSpec]) -> list[TermSpec]:
    return list(dict.fromkeys(specs))


def _teaches(state: InquiryVersion, concept_id: str) -> bool:
    """Whether a teaching question of the version has a claim that bears on the concept."""
    taught = {question.claim_id for question in state.content.questions if isinstance(question, TeachingQuestion)}
    return any(concept_id in claim.concepts for claim in state.content.claims if claim.claim_id in taught)


def _order(state: InquiryVersion) -> tuple[datetime, str, int]:
    """The publication order of two frozen versions: by publication time, then by id and version (a frozen version always has its time)."""
    assert state.published_at is not None, "a published or retired version has its publication time"
    return state.published_at, state.inquiry_id, state.version


def _taught_claims(state: InquiryVersion) -> frozenset[str]:
    return frozenset(question.claim_id for question in state.content.questions if isinstance(question, TeachingQuestion))


class CurriculumReader:
    def __init__(self, inquiries: InquiryRepository, courses: CourseRepository, retrieval: RetrievalService) -> None:
        self._inquiries = inquiries
        self._courses = courses
        self._retrieval = retrieval

    # --- lookups ------------------------------------------------------------------------------------------------------------

    def _frozen(self) -> list[InquiryVersion]:
        return [state for state in self._inquiries.all_versions() if state.status in FROZEN]

    def _newest(self, inquiry_id: str, *, published_only: bool) -> InquiryVersion | None:
        """The version of an inquiry with the latest publication time: published only, or published and retired."""
        wanted = (Status.PUBLISHED,) if published_only else FROZEN
        found = [state for state in self._inquiries.versions(inquiry_id) if state.status in wanted]
        return max(found, key=_order, default=None)

    def _exact(self, ref: InquiryRef) -> InquiryVersion | None:
        state = self._inquiries.get(ref.inquiry_id, ref.version)
        if state is None or state.status not in FROZEN or state.published_hash != ref.content_hash:
            return None
        return state

    @staticmethod
    def _complete(state: InquiryVersion | None, resolved: frozenset[str]) -> bool:
        if state is None:
            return False
        claims = _taught_claims(state)
        return bool(claims) and claims <= resolved

    # --- CurriculumPort -----------------------------------------------------------------------------------------------------

    def next_inquiry(self, course_id: str, progress: ProgressView) -> PublishedInquiry | NoInquiry:
        course = self._courses.get(course_id)
        if course is None:
            return NoInquiry("unknown_course")

        def resolved(inquiry_id: str) -> frozenset[str]:
            return frozenset(progress.resolved_claims.get(inquiry_id, ()))

        def complete(inquiry_id: str) -> bool:
            return self._complete(self._newest(inquiry_id, published_only=True), resolved(inquiry_id))

        upcoming = next((inquiry_id for inquiry_id in course.members if not complete(inquiry_id)), None)
        if upcoming is None:
            return NoInquiry("course_complete")
        current = self._newest(upcoming, published_only=True)
        if current is None:
            return NoInquiry("unpublished")
        needed = {first for first, then in course.prerequisites if then == upcoming} | {
            first for first in current.content.prerequisites if first in course.members}
        if any(not complete(first) for first in needed):
            return NoInquiry("blocked")
        return published_inquiry(current)

    def inquiries_for(self, concepts: Sequence[ConceptRef]) -> list[PublishedInquiry]:
        found: list[InquiryVersion] = []
        latest = (self._newest(inquiry_id, published_only=True) for inquiry_id in self._inquiry_ids())
        newest = {state.inquiry_id: state for state in latest if state is not None}
        for concept in concepts:
            candidates = [state for state in newest.values() if _teaches(state, concept.concept_id)]
            if candidates:
                best = max(candidates, key=_order)
                if best not in found:
                    found.append(best)
        return [published_inquiry(state) for state in found]

    def inquiries(self, refs: Sequence[InquiryRef]) -> list[PublishedInquiry]:
        found = []
        for ref in refs:
            state = self._exact(ref)
            if state is None:
                raise UnknownInquiry(f"{ref.inquiry_id}@{ref.version}")
            found.append(published_inquiry(state))
        return found

    def claim_terms(self, claims: Sequence[ClaimRef]) -> list[TermSpec]:
        terms: list[TermSpec] = []
        for claim_ref in claims:
            state = self._exact(claim_ref.inquiry)
            claim = next((c for c in state.content.claims if c.claim_id == claim_ref.claim_id), None) if state is not None else None
            if claim is None:
                raise UnknownInquiry(f"{claim_ref.inquiry.inquiry_id}@{claim_ref.inquiry.version}#{claim_ref.claim_id}")
            terms.extend(claim.concealed)
        return _unique(terms)

    def concealed_terms(self, concepts: Sequence[ConceptRef]) -> list[TermSpec]:
        terms: list[TermSpec] = []
        newest = [state for state in (self._newest(i, published_only=False) for i in self._inquiry_ids()) if state is not None]
        for concept in concepts:
            for state in newest:
                if _teaches(state, concept.concept_id):
                    for claim in state.content.claims:
                        if concept.concept_id in claim.concepts:
                            terms.extend(claim.concealed)
        return _unique(terms)

    def retrieve(self, ref: InquiryRef, question_id: str, k: int, *, phase: Phase = "pre") -> list[Material]:
        return self._retrieval.retrieve(ref, question_id, k, phase=phase)

    # --- AssessmentPort -----------------------------------------------------------------------------------------------------

    def assessment_questions(self, refs: Sequence[InquiryRef]) -> list[AssessmentQuestion]:
        found: list[AssessmentQuestion] = []
        for ref in refs:
            state = self._exact(ref)
            if state is not None and state.status is Status.PUBLISHED:
                found.extend(assessment_questions(state))
        return found

    # --- ConceptLabels ------------------------------------------------------------------------------------------------------

    async def labels(self, concept_ids: Sequence[str]) -> Mapping[str, str]:
        wanted = set(concept_ids)
        found: dict[str, str] = {}
        for state in sorted(self._frozen(), key=_order):
            for concept in state.content.concepts:
                if concept.concept_id in wanted:
                    found[concept.concept_id] = concept.label  # the newest publication's label comes last and wins
        return found

    # ------------------------------------------------------------------------------------------------------------------------

    def _inquiry_ids(self) -> list[str]:
        return list(dict.fromkeys(state.inquiry_id for state in self._frozen()))
