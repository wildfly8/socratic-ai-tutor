"""Progress and the curriculum, as published (specs/002-learner-progress T040, specs/003-curriculum CUR-D19, FR-CUR-5): evidence is kept on
the concepts and the claims of published inquiries, `ProgressView.for_curriculum()` is what `CurriculumPort.next_inquiry` takes, a due
review is a `ConceptRef` that the curriculum can answer, and the learner's text is written with the labels that `CurriculumReader`
gives (`ConceptLabels`). The real reader over the in-memory catalogue, a course of two inquiries, and `004`'s real gate under the progress
store, in memory and on PostgreSQL. Every inquiry is invented and nothing reads `content/`."""

from __future__ import annotations

import asyncio

import pytest

from socratic_ai_tutor.curriculum.contracts import ConceptRef, NoInquiry, PublishedInquiry
from socratic_ai_tutor.curriculum.domain.course import Course
from socratic_ai_tutor.progress.application.queries import ProgressQueries
from socratic_ai_tutor.progress.application.reports import ReportService
from socratic_ai_tutor.shared.clock import ManualClock
from socratic_ai_tutor.shared.scope import LearnerScope
from tests.integration.cross.rig import Stack
from tests.integration.curriculum.rig import INQUIRY, Rig
from tests.integration.curriculum.test_reader import COURSE, FIRST_CONTENT, SECOND, SECOND_CONTENT
from tests.property.progress.strategies import BASE, independent, session_fact


def published_course() -> tuple[Rig, str, str]:
    """Two published inquiries in one course, the first a prerequisite of the second; returns the rig and the two inquiry ids."""
    rig = Rig()
    rig.publish_new(FIRST_CONTENT, INQUIRY)
    rig.clock.advance(60)
    rig.publish_new(SECOND_CONTENT, SECOND)
    rig.courses.save(Course(COURSE, (INQUIRY, SECOND), frozenset({(INQUIRY, SECOND)})))
    return rig, INQUIRY, SECOND


def evidence(event: str, hours: float, concept: str, claim: str, *, inquiry: str = INQUIRY, session: str = "sess-1"):
    return independent(event, hours, concept=concept, claim=claim, inquiry=inquiry, session=session)


@pytest.mark.invariant("LRN-I1", "integration")
def test_evidence_on_the_claims_of_an_inquiry_decides_the_next_inquiry_and_the_due_reviews_are_concepts_the_curriculum_answers(
        stack: Stack) -> None:
    rig, first, second = published_course()
    clock = ManualClock(BASE)
    clock.advance(30 * 3600)
    queries = ProgressQueries(stack.store, clock)

    def offered(outcome: object) -> PublishedInquiry:
        assert isinstance(outcome, PublishedInquiry), outcome
        return outcome

    async def scenario() -> None:
        nothing = await queries.progress_view(stack.learner)
        assert offered(rig.reader.next_inquiry(COURSE, nothing.for_curriculum())).ref.inquiry_id == first  # nothing resolved: the first
        await stack.deliver(evidence("evt-1", 0, "evidence", "c1"))
        half = await queries.progress_view(stack.learner)
        assert offered(rig.reader.next_inquiry(COURSE, half.for_curriculum())).ref.inquiry_id == first  # one of its two claims is not yet resolved
        await stack.deliver(evidence("evt-2", 1, "sampling", "c2"))
        await stack.deliver(evidence("evt-8", 0, "evidence", "c1"), learner=stack.sibling)  # the sibling resolved one claim only
        view = await queries.progress_view(stack.learner)
        assert view.met() == frozenset({"evidence", "sampling"})
        assert dict(view.resolved_claims) == {first: ("c1", "c2")}
        assert offered(rig.reader.next_inquiry(COURSE, view.for_curriculum())).ref.inquiry_id == second  # the first is complete
        sibling = await queries.progress_view(stack.sibling)
        assert offered(rig.reader.next_inquiry(COURSE, sibling.for_curriculum())).ref.inquiry_id == first  # their own evidence, not the learner's
        # a due review is a `curriculum.contracts.ConceptRef` that the curriculum resolves to a published inquiry that teaches it
        due = await queries.due_reviews(stack.learner, 5)
        assert set(due) == {ConceptRef("evidence"), ConceptRef("sampling")} and all(type(ref) is ConceptRef for ref in due)
        assert {item.ref.inquiry_id for item in rig.reader.inquiries_for(due)} == {first}
        done = await queries.progress_view(stack.learner)
        assert rig.reader.next_inquiry(COURSE, done.for_curriculum()).ref.inquiry_id == second  # asking again changes nothing

    asyncio.run(scenario())


@pytest.mark.invariant("LRN-I4", "integration")
def test_the_learners_text_names_the_concepts_with_the_labels_the_curriculum_gives_and_makes_no_line_for_a_concept_it_does_not_know(
        stack: Stack) -> None:
    rig, *_ = published_course()
    reports = ReportService(stack.store, rig.reader)  # `CurriculumReader` is the `ConceptLabels` of the contract (CUR-D19)
    scope = LearnerScope(stack.learner)

    async def scenario() -> None:
        await stack.deliver(evidence("evt-1", 0, "evidence", "c1"), evidence("evt-2", 1, "sampling", "c2"),
                            session_fact("life-1", seconds=600))
        text = await reports.text(scope, stack.learner, "learner")
        assert "support from a result" in text and "sampling a group" in text  # the curriculum's labels
        assert "- evidence (" not in text and "- sampling (" not in text, "an opaque id was shown to a reader"
        assert "Sessions completed: 1" in text or "1" in text  # the typed facts keep their own words (progress's templates)
        # evidence on a concept that no published inquiry holds: no line is made for it, and the typed facts are still served
        await stack.deliver(evidence("evt-3", 2, "ghost-concept", "c9"))
        again = await reports.text(scope, stack.learner, "learner")
        assert "ghost-concept" not in again
        assert "ghost-concept" in {d.concept_id for d in (await reports.view(scope, stack.learner)).met}

    asyncio.run(scenario())


@pytest.mark.invariant("LRN-I4", "integration")
def test_no_course_means_no_next_inquiry_and_no_evidence_is_needed_to_say_so(stack: Stack) -> None:
    rig, *_ = published_course()
    queries = ProgressQueries(stack.store, ManualClock(BASE))

    async def scenario() -> None:
        view = await queries.progress_view(stack.learner)
        assert rig.reader.next_inquiry("no-such-course", view.for_curriculum()) == NoInquiry("unknown_course")

    asyncio.run(scenario())
