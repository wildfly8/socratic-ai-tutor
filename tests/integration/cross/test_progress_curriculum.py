"""Progress and the curriculum, as published (specs/002-learner-progress T040, LRN-2026-11-29; specs/003-curriculum CUR-Q7, CUR-D19):
evidence is kept on `curriculum.contracts.ItemRef`s, a due review is a reference the curriculum can answer, `ProgressView.for_curriculum`
is what `CurriculumPort.next_plan` takes, and the guardian's text is written with the labels that `CurriculumReader` gives
(`WordLabels`). The real reader over the in-memory catalogue, a course of two plans with a prerequisite, and `004`'s real gate under the
progress store, in memory and on PostgreSQL."""

from __future__ import annotations

import asyncio

import pytest

from socratic_ai_tutor.curriculum.contracts import ItemRef, NoPlan, PlanRef
from socratic_ai_tutor.curriculum.domain.course import AddPlan, AddPrerequisite, Course, apply
from socratic_ai_tutor.progress.application.queries import ProgressQueries
from socratic_ai_tutor.progress.application.reports import ReportService
from socratic_ai_tutor.progress.application.templates import MissingWordLabel
from socratic_ai_tutor.shared.clock import ManualClock
from tests.integration.cross.rig import Stack
from tests.integration.curriculum.rig import Rig
from tests.property.curriculum.builders import build_content
from tests.property.progress.strategies import BASE, intro, lesson, recall

FIRST = build_content(("brave", "kind"), word_sets={"brave": "A", "kind": "B"})
SECOND = build_content(("banana", "apple"), word_sets={"banana": "A"})


def published_course() -> tuple[Rig, PlanRef]:
    rig = Rig()
    state = Course("course-1")
    for command in (AddPlan("plan-1", ("w-brave", "w-kind"), 0), AddPlan("plan-2", ("w-banana", "w-apple"), 1),
                    AddPrerequisite("w-brave", "w-banana")):
        state = apply(state, command)[0]
    rig.courses.save(state)
    rig.publish_new(FIRST, "plan-1")
    second = rig.publish_new(SECOND, "plan-2")
    return rig, PlanRef("plan-2", 1, second.content_hash)


@pytest.mark.invariant("LRN-I1", "integration")
def test_evidence_on_curriculum_items_decides_the_next_plan_and_the_due_reviews_are_references_the_curriculum_answers(stack: Stack) -> None:
    rig, plan_two = published_course()
    clock = ManualClock(BASE)
    clock.advance(30 * 3600)
    queries = ProgressQueries(stack.store, clock)

    async def scenario() -> None:
        nothing = await queries.progress_view(stack.child)
        assert rig.reader.next_plan("course-1", nothing.for_curriculum()).ref.plan_id == "plan-1"  # nothing met: the first plan
        await stack.deliver(intro("evt-1", 0, item="w-brave"), intro("evt-2", 1, item="w-kind"), recall("evt-3", item="w-brave", hours=2))
        await stack.deliver(intro("evt-8", 0, item="w-kind"), child=stack.sibling)  # the sibling met `kind` only
        view = await queries.progress_view(stack.child)
        assert view.met() == frozenset({"w-brave", "w-kind"})
        # `001` knows that plan-1 was completed: the converted view is what `next_plan` takes, and `brave` is introduced
        assert rig.reader.next_plan("course-1", view.for_curriculum({"plan-1"})).ref == plan_two
        # the sibling has not met `brave`, the prerequisite of plan-2's `banana`: blocked, by the curriculum's own rule
        sibling = await queries.progress_view(stack.sibling)
        assert rig.reader.next_plan("course-1", sibling.for_curriculum({"plan-1"})) == NoPlan("blocked")
        # a due review is a `curriculum.contracts.ItemRef` that the curriculum resolves to a published item
        due = await queries.due_reviews(stack.child, 5)
        assert set(due) == {ItemRef("w-brave", 1), ItemRef("w-kind", 1)} and all(type(ref) is ItemRef for ref in due)
        assert sorted(item.ref.item_id for item in rig.reader.items(due)) == ["w-brave", "w-kind"]

    asyncio.run(scenario())


@pytest.mark.invariant("LRN-I4", "integration")
def test_the_guardians_text_names_the_words_with_the_labels_the_curriculum_gives_and_is_not_made_for_a_word_it_does_not_know(stack: Stack) -> None:
    rig, _ = published_course()
    reports = ReportService(stack.store, rig.reader)  # `CurriculumReader` is the `WordLabels` of the contract (CUR-D19)

    async def scenario() -> None:
        await stack.deliver(intro("evt-1", 0, item="w-brave"), intro("evt-2", 1, item="w-kind"), lesson("life-1", seconds=600))
        english = await reports.text(stack.guardian, stack.child, "en")
        assert "Words met: 2" in english and "- brave (2027-01-18)" in english and "- kind (2027-01-18)" in english
        assert "w-brave" not in english and "w-kind" not in english, "an opaque id was shown to a guardian"
        assert "Lessons completed: 1" in english and "Active minutes: 10" in english
        korean = await reports.text(stack.guardian, stack.child, "ko")
        assert "- brave (2027-01-18)" in korean and "만난 단어: 2개" in korean  # the same labels in the Korean template
        # evidence on an item that no published plan holds: the curriculum leaves it out of its answer, and no text is made
        await stack.deliver(intro("evt-3", 2, item="w-ghost"))
        with pytest.raises(MissingWordLabel, match="^a word has no label$"):
            await reports.text(stack.guardian, stack.child, "en")
        assert "w-ghost" in {d.item_id for d in (await reports.view(stack.guardian, stack.child)).met}  # the typed facts are still served

    asyncio.run(scenario())
