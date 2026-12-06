"""The ports other contexts call (001-tutoring contracts/ports.md, curriculum-api.md): types only, no behaviour."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from typing import Protocol

from .types import (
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
)


class Retrieval(Protocol):
    def retrieve(self, ref: InquiryRef, question_id: str, k: int, *, phase: Phase = "pre") -> list[Material]:
        """Approved teaching material of the pinned version attached to the question, at most `k` (CUR-P1). For the phase `pre` (the
        default, so that a caller that names no phase cannot be handed the explanation) the `scaffold` materials, for `explain` the
        `scaffold` and then the `explanation` materials; never a draft and never an assessment question. A reference that names no
        published version gets an empty list."""


class CurriculumPort(Protocol):
    def next_inquiry(self, course_id: str, progress: ProgressView) -> PublishedInquiry | NoInquiry:
        """The latest published version of the first inquiry of the course that is not complete, when every prerequisite of it that is
        in the course is complete (`blocked` otherwise; `unpublished` when it has no published version; `course_complete` when none is
        left; `unknown_course`). An unfinished inquiry is returned again."""

    def inquiries_for(self, concepts: Sequence[ConceptRef]) -> list[PublishedInquiry]:
        """For each concept, the newest published inquiry that has a teaching question whose claim bears on it, without repeats."""

    def inquiries(self, refs: Sequence[InquiryRef]) -> list[PublishedInquiry]:
        """The published or retired inquiries at their pinned versions; raises `UnknownInquiry` for a reference no version holds."""

    def claim_terms(self, claims: Sequence[ClaimRef]) -> list[TermSpec]:
        """The concealed terms of the named claims, without repeats (the held-out confinement of `001` and `008`); raises
        `UnknownInquiry` for a claim that no published or retired version holds, so that a confinement never shrinks silently."""

    def concealed_terms(self, concepts: Sequence[ConceptRef]) -> list[TermSpec]:
        """The concealed terms of every claim that bears on the concepts, in the newest published or retired version of every
        inquiry that teaches them, without repeats (`008`'s check of overlaps between its sets)."""

    def retrieve(self, ref: InquiryRef, question_id: str, k: int, *, phase: Phase = "pre") -> list[Material]: ...


class AssessmentPort(Protocol):
    def assessment_questions(self, refs: Sequence[InquiryRef]) -> list[AssessmentQuestion]:
        """The assessment questions of every claim of the pinned published versions, in the inquiries' and the questions' order, and
        nothing for a reference that names no published version (`008-outcomes`)."""


class ConceptLabels(Protocol):
    async def labels(self, concept_ids: Sequence[str]) -> Mapping[str, str]:
        """The label of each concept, from the newest published or retired version that teaches it, by concept id: what
        `002-learner-progress` puts in the learner's report. An id that no published version holds is left out, not an error."""
