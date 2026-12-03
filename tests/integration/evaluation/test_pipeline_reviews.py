"""EVL-I5 against PostgreSQL: the weekly sample becomes a batch, and the review page serves only the allowed fields (specs/007-evaluation
FR-EVL-8, EVL-I5). Skipped where PostgreSQL 16 is not installed."""

from __future__ import annotations

import json
import os
from fractions import Fraction

import asyncpg
import pytest

from socratic_ai_tutor.evaluation.application.ports import StreamId
from socratic_ai_tutor.evaluation.application.review_service import (
    assign,
    close_batch,
    create_batch,
    load_batch,
    review_summaries,
    serve_view,
    submit,
    usable_labels,
)
from socratic_ai_tutor.evaluation.application.sampling import LessonSummary, SamplingPolicy, plan_assignments, plan_sample, review_items
from socratic_ai_tutor.evaluation.domain.events import Event
from socratic_ai_tutor.evaluation.domain.review import ALLOWED_VIEW, QuestionMark, ReviewBatch, ReviewSummary
from socratic_ai_tutor.shared.result import Rejection
from tests.integration.evaluation.pipeline_support import run
from tests.integration.evaluation.test_pg_store import World
from tests.unit.evaluation.builders import NOW

pytestmark = pytest.mark.skipif(os.environ.get("HYPOTHESIS_PROFILE") == "mutants",
                                reason="the mutation runs use the in-memory store; the PostgreSQL tests run in the normal suite")

HIDDEN = ("learner_ref", "reasons", "judge_scores", "arm")


def week(count: int = 30) -> list[LessonSummary]:
    return [LessonSummary(f"s-{n:02d}", f"child-{n % 4}", "brave", 5, "emerging", n % 9 == 0, {1: 1 if n % 7 == 0 else 3, 2: 4}, f"arm-{n % 2}-secret")
            for n in range(count)]


def scores(level: int) -> tuple[tuple[int, int], ...]:
    return tuple((c, level) for c in (1, 2, 3, 4, 5))


@pytest.mark.invariant("EVL-I5", "integration")
def test_the_view_the_review_page_serves_from_postgres_holds_the_four_allowed_fields_and_nothing_the_batch_keeps_besides(pg_database) -> None:
    async def scenario() -> None:
        world = await World(pg_database).migrate()
        lessons = week()
        items = review_items(lessons, plan_sample(lessons, "week-1"))
        created = await create_batch(world.events, "week-1", items, "week-1", NOW)
        assert isinstance(created, ReviewBatch)
        stored = json.loads((await world.sql("SELECT payload::text AS p FROM evaluation.events WHERE stream_kind = 'review_batch' AND event_type = 'BatchCreated'"))[0]["p"])
        assert all(name in stored["items"][0]["fields"] for name in HIDDEN)  # the database keeps them (for the analysis), so the test is not vacuous
        plan = plan_assignments(items, created.overlap, ["ann", "bo"])
        assert not isinstance(plan, Rejection)
        for reviewer, item in plan:
            assert isinstance(await assign(world.events, "week-1", reviewer, item, NOW), ReviewBatch)
        fresh = World(pg_database)  # a new process: only what PostgreSQL holds
        for reviewer, item in plan:
            view = await serve_view(fresh.events, "week-1", reviewer, item)
            assert not isinstance(view, Rejection)
            source = next(i for i in items if i.item_id == item)
            assert view == {name: source.fields[name] for name in ALLOWED_VIEW} and tuple(view) == ALLOWED_VIEW
            assert not any(str(source.fields[name]) in json.dumps(view) for name in ("learner_ref", "arm"))
            assert not any(name in view for name in HIDDEN)

    run(scenario())


@pytest.mark.invariant("EVL-I5", "integration")
def test_a_fifth_of_the_batch_is_double_coded_and_it_closes_only_when_it_is_and_its_labels_need_agreement(pg_database) -> None:
    async def scenario() -> None:
        world = await World(pg_database).migrate()
        lessons = week(25)
        items = review_items(lessons, plan_sample(lessons, "week-2"))
        created = await create_batch(world.events, "week-2", items, "week-2", NOW)
        assert isinstance(created, ReviewBatch) and len(created.overlap) * 5 >= len(items) and created.overlap <= {i.item_id for i in items}
        plan = plan_assignments(items, created.overlap, ["ann", "bo"])
        assert not isinstance(plan, Rejection)
        for reviewer, item in plan:
            await assign(world.events, "week-2", reviewer, item, NOW)
        refused = await close_batch(world.events, "week-2", NOW)
        assert isinstance(refused, Rejection) and refused.code == "overlap_incomplete"
        unusable = await usable_labels(world.events, "week-2")
        assert isinstance(unusable, Rejection) and unusable.code == "labels_unusable"  # no review yet: agreement is not measured
        levels = {item.item_id: 1 + n % 4 for n, item in enumerate(items)}
        for reviewer, item in plan:
            assert isinstance(await submit(world.events, "week-2", reviewer, item, scores(levels[item]), NOW), ReviewBatch)
        assert isinstance(await close_batch(world.events, "week-2", NOW), ReviewBatch)
        labels = await usable_labels(world.events, "week-2")
        assert not isinstance(labels, Rejection) and labels == {(item, c): levels[item] for item in levels for c in (1, 2, 3, 4, 5)}
        reloaded = await load_batch(World(pg_database).events, "week-2")
        assert reloaded is not None and reloaded.closed and reloaded.agreement() == {c: 1.0 for c in (1, 2, 3, 4, 5)}

    run(scenario())


@pytest.mark.invariant("EVL-I5", "integration")
def test_a_reviewer_is_never_shown_an_item_again_after_submitting_and_the_database_agrees(pg_database) -> None:
    async def scenario() -> None:
        world = await World(pg_database).migrate()
        lessons = week(10)
        items = review_items(lessons, plan_sample(lessons, "week-3", SamplingPolicy(random_share=Fraction(1))))
        created = await create_batch(world.events, "week-3", items, "week-3", NOW)
        assert isinstance(created, ReviewBatch)
        item = items[0].item_id
        await assign(world.events, "week-3", "ann", item, NOW)
        assert isinstance(await serve_view(world.events, "week-3", "ann", item), dict)
        await submit(world.events, "week-3", "ann", item, scores(3), NOW)
        again = await serve_view(world.events, "week-3", "ann", item)
        assert isinstance(again, Rejection) and again.code == "already_submitted"
        _, version = await world.events.load(StreamId("review_batch", "week-3"))
        payload = {"reviewer": "ann", "item_id": item, "scores": [list(s) for s in scores(4)]}
        with pytest.raises(asyncpg.CheckViolationError):  # a writer that bypasses the aggregate meets the trigger
            await world.events.append(StreamId("review_batch", "week-3"), version, [Event("ReviewSubmitted", payload)], NOW)

    run(scenario())


@pytest.mark.invariant("EVL-I5", "integration")
def test_the_marks_of_each_question_and_the_critical_findings_survive_postgres_and_the_summary_008_reads_comes_from_what_it_holds(pg_database) -> None:
    async def scenario() -> None:
        world = await World(pg_database).migrate()
        lessons = [LessonSummary(f"s-{n:02d}", f"child-{n % 4}", "brave", 5, "emerging", n % 9 == 0, {1: 3}, f"arm-{n % 2}", ("q-2", "q-1")) for n in range(25)]
        items = review_items(lessons, plan_sample(lessons, "week-4"))
        created = await create_batch(world.events, "week-4", items, "week-4", NOW)
        assert isinstance(created, ReviewBatch)
        plan = plan_assignments(items, created.overlap, ["ann", "bo"])
        assert not isinstance(plan, Rejection)
        for reviewer, item in plan:
            await assign(world.events, "week-4", reviewer, item, NOW)
        marked = [QuestionMark("q-2", 3), QuestionMark("q-1", 4, ("too_early",))]  # the page sends them in the transcript's order
        for reviewer, item in plan:
            done = await submit(world.events, "week-4", reviewer, item, scores(3), NOW, marked, critical=(reviewer, item) == plan[0])  # one educator finds one critical failure
            assert isinstance(done, ReviewBatch), done
        assert isinstance(await close_batch(world.events, "week-4", NOW), ReviewBatch)
        stored = json.loads((await world.sql("SELECT payload::text AS p FROM evaluation.events WHERE stream_kind = 'review_batch' "
                                              "AND event_type = 'ReviewSubmitted' ORDER BY version LIMIT 1"))[0]["p"])
        assert stored["questions"] == [["q-1", 4, ["too_early"]], ["q-2", 3, []]] and stored["critical"] in (True, False)  # in order, as the aggregate takes them
        n = len(items)
        found = await review_summaries(World(pg_database).events)  # a new process: only what PostgreSQL holds
        assert found == (ReviewSummary("week-4", n, 2 * n, 2 * n, n, 0, 1),)

    run(scenario())


@pytest.mark.invariant("EVL-I5", "integration")
def test_a_review_stored_before_the_marks_existed_still_reads_and_marks_nothing(pg_database) -> None:
    async def scenario() -> None:
        world = await World(pg_database).migrate()
        lessons = [LessonSummary(f"s-{n:02d}", "child-1", "brave", 5, "emerging", True, {1: 3}) for n in range(5)]  # no graded questions named
        items = review_items(lessons, plan_sample(lessons, "week-5"))
        assert isinstance(await create_batch(world.events, "week-5", items, "week-5", NOW), ReviewBatch)
        assert isinstance(await assign(world.events, "week-5", "ann", items[0].item_id, NOW), ReviewBatch)
        _, version = await world.events.load(StreamId("review_batch", "week-5"))
        old = Event("ReviewSubmitted", {"reviewer": "ann", "item_id": items[0].item_id, "scores": [list(s) for s in scores(3)]})  # the shape before EVL-D21
        await world.events.append(StreamId("review_batch", "week-5"), version, [old], NOW)
        batch = await load_batch(World(pg_database).events, "week-5")
        assert batch is not None and batch.reviews[0].questions == () and batch.reviews[0].critical is False
        assert batch.question_labels() == {} and batch.critical_items() == frozenset()

    run(scenario())
