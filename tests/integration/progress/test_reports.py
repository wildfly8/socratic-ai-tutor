"""LRN-I4 through the application layer: the report service, the guardian's scope, the nightly re-render audit (SC-LRN-4) and the
outbox audit (SC-LRN-2), over the in-memory store."""

from __future__ import annotations

import asyncio
import dataclasses
from datetime import date

import pytest

from socratic_ai_tutor.progress.application.audit import audit_outbox, audit_reports
from socratic_ai_tutor.progress.application.ports import Handled, ProcessedRecord
from socratic_ai_tutor.progress.application.reports import ReportService, to_view
from socratic_ai_tutor.progress.application.templates import MissingWordLabel
from socratic_ai_tutor.progress.contracts import DatedWord, GuardianReportView, ReportPeriodView
from socratic_ai_tutor.progress.domain.evidence import Outcome
from socratic_ai_tutor.shared.childdata import Nickname
from socratic_ai_tutor.shared.scope import GuardianScope, ScopeError
from tests.integration.progress.fakes import DELETED, REVOKED
from tests.integration.progress.harness import FakeLabels, World, closed_row, evidence_row, run
from tests.property.progress import oracles
from tests.property.progress.strategies import LEARNER, intro, lesson, recall

I = Outcome.INDEPENDENT
SIBLING = "child-synthetic-2"
WEEK = ReportPeriodView(date(2027, 1, 18), date(2027, 1, 24))
LABELS = {"item-brave": "brave", "item-calm": "calm", "item-dog": "dog"}


async def seed(world: World, *records, learner: str = LEARNER) -> None:
    for record in records:
        row = closed_row(record, learner=learner) if hasattr(record, "closed_at") else evidence_row(record, learner=learner)
        await world.consumer.handle(row)


def service(world: World) -> ReportService:
    return ReportService(world.uow, FakeLabels(LABELS))


def guardian(*children: str) -> GuardianScope:
    return GuardianScope("guardian-synthetic-1", frozenset(children))


async def stored_reports(world: World, learner: str = LEARNER):
    return (await world.progress(learner)).reports


async def week_of_lessons(world: World) -> None:
    await seed(world, intro("evt-1", 0), recall("evt-2", I, 1, session="sess-1"), recall("evt-3", I, 25, session="sess-2"),
               intro("evt-4", 26, item="item-calm"), lesson("life-1", hours=2, seconds=600),
               lesson("life-2", hours=26, session="sess-2", seconds=660))


@pytest.mark.invariant("LRN-I4", "integration")
def test_the_weekly_job_stores_the_report_and_returns_what_the_evidence_shows() -> None:
    async def scenario() -> None:
        world = World()
        await week_of_lessons(world)
        view = await service(world).render(LEARNER, WEEK)
        assert view == GuardianReportView(
            LEARNER, 6, WEEK, (DatedWord("item-brave", date(2027, 1, 18)), DatedWord("item-calm", date(2027, 1, 19))),
            (DatedWord("item-brave", date(2027, 1, 18)),), ("item-brave",), 2, 21)
        (stored,) = await stored_reports(world)
        assert to_view(stored) == view and oracles.j4(await world.progress())

    run(scenario())


@pytest.mark.invariant("LRN-I4", "integration")
def test_rendering_again_at_the_same_cut_off_stores_nothing_new_and_a_later_cut_off_stores_another() -> None:
    async def scenario() -> None:
        world = World()
        await week_of_lessons(world)
        first = await service(world).render(LEARNER, WEEK)
        assert await service(world).render(LEARNER, WEEK) == first and len(await stored_reports(world)) == 1
        await seed(world, recall("evt-5", Outcome.UNVERIFIED, 50, item="item-dog"))
        later = await service(world).render(LEARNER, WEEK)
        assert later.cut_off == 7 and len(await stored_reports(world)) == 2
        assert [d.item_id for d in later.met] == ["item-brave", "item-calm", "item-dog"] and later.recalled == first.recalled

    run(scenario())


@pytest.mark.invariant("LRN-I4", "integration")
@pytest.mark.parametrize("status", [REVOKED, DELETED])
def test_no_report_is_stored_for_a_learner_whose_consent_is_not_active(status: str) -> None:
    async def scenario() -> None:
        world = World()
        await week_of_lessons(world)
        await world.gate.change(LEARNER, status=status)
        assert await service(world).render(LEARNER, WEEK) is None
        assert await stored_reports(world) == ()

    run(scenario())


@pytest.mark.invariant("LRN-I4", "integration")
def test_a_report_rendered_while_evidence_is_being_applied_is_one_snapshot_and_audits_clean() -> None:
    async def scenario() -> None:
        world = World()
        reports = service(world)
        records = [intro("evt-00", 0)] + [recall(f"evt-{n:02d}", I if n % 3 else Outcome.UNVERIFIED, n * 7, session=f"sess-{n % 3 + 1}")
                                          for n in range(1, 13)] + [lesson(f"life-{n}", hours=n * 5, seconds=100 * n) for n in range(4)]

        async def apply_all() -> None:
            for record in records:
                await seed(world, record)
                await asyncio.sleep(0)

        async def render_often() -> None:
            for _ in range(len(records)):
                await reports.render(LEARNER, None)
                await asyncio.sleep(0)

        await asyncio.gather(apply_all(), render_often())
        state = await world.progress()
        assert len(state.reports) > 3 and oracles.j4(state)  # every stored report states what E<=v and Life<=v show
        assert len({r.cut_off for r in state.reports}) == len(state.reports)
        assert (await audit_reports(world.uow)).mismatched == ()

    run(scenario())


@pytest.mark.invariant("LRN-I4", "integration")
def test_the_nightly_audit_re_renders_every_report_and_finds_a_report_that_was_changed() -> None:
    async def scenario() -> None:
        world = World()
        await week_of_lessons(world)
        await service(world).render(LEARNER, WEEK)
        await service(world).render(LEARNER, None)
        await seed(world, intro("evt-9", 3, item="item-dog"), learner=SIBLING)
        await service(world).render(SIBLING, None)
        locks = world.gate.share_locks_taken
        clean = await audit_reports(world.uow)
        assert (clean.checked, clean.mismatched) == (3, ()) and clean.ok
        assert world.gate.share_locks_taken == locks  # the audit reads one snapshot per learner and locks nothing

        async with world.store.begin(LEARNER) as tx:  # a report that claims more than the evidence shows
            state = await tx.load()
            forged = dataclasses.replace(state.reports[0], mastered=("item-brave", "item-calm"))
            await tx.save(dataclasses.replace(state, reports=(forged, *state.reports[1:])))
        found = await audit_reports(world.uow)
        assert found.checked == 3 and found.mismatched == ((LEARNER, forged.cut_off),) and not found.ok

        async with world.store.begin(LEARNER) as tx:  # a report from a version the learner has not reached
            state = await tx.load()
            beyond = dataclasses.replace(state.reports[1], cut_off=99)
            await tx.save(dataclasses.replace(state, reports=(state.reports[0], beyond)))
        assert (LEARNER, 99) in (await audit_reports(world.uow)).mismatched

    run(scenario())


@pytest.mark.invariant("LRN-I4", "integration")
def test_the_guardians_view_is_served_only_for_a_child_in_the_guardians_scope() -> None:
    async def scenario() -> None:
        world = World()
        await week_of_lessons(world)
        await seed(world, intro("evt-9", 3, item="item-dog"), recall("evt-8", I, 4, item="item-dog"), learner=SIBLING)
        reports = service(world)
        mine = await reports.view(guardian(LEARNER), LEARNER)
        assert {d.item_id for d in mine.met} == {"item-brave", "item-calm"} and mine.learner_id == LEARNER
        with pytest.raises(ScopeError, match="^the child is not in this guardian's scope$"):
            await reports.view(guardian(LEARNER), SIBLING)
        with pytest.raises(ScopeError):
            await reports.text(guardian(LEARNER), SIBLING, "en")
        both = guardian(LEARNER, SIBLING)  # siblings of one household are different children (PLT-P2)
        assert {d.item_id for d in (await reports.view(both, SIBLING)).met} == {"item-dog"}
        assert "dog" not in await reports.text(both, LEARNER, "en") and "brave" not in await reports.text(both, SIBLING, "en")

    run(scenario())


@pytest.mark.invariant("LRN-I4", "integration")
def test_the_guardians_view_is_read_only_and_covers_a_period() -> None:
    async def scenario() -> None:
        world = World()
        await week_of_lessons(world)
        locks = world.gate.share_locks_taken
        reports = service(world)
        whole = await reports.view(guardian(LEARNER), LEARNER)
        monday = await reports.view(guardian(LEARNER), LEARNER, ReportPeriodView(date(2027, 1, 18), date(2027, 1, 18)))
        assert (whole.lessons_completed, whole.active_minutes, whole.period) == (2, 21, None)
        assert (monday.lessons_completed, monday.active_minutes, monday.period) == (1, 10, ReportPeriodView(date(2027, 1, 18), date(2027, 1, 18)))
        assert world.gate.share_locks_taken == locks and await stored_reports(world) == ()  # nothing stored by looking

    run(scenario())


@pytest.mark.invariant("LRN-I4", "integration")
def test_a_guardian_still_sees_the_progress_of_a_child_whose_consent_was_withdrawn_and_an_empty_one_after_deletion() -> None:
    async def scenario() -> None:
        world = World()
        await week_of_lessons(world)
        await world.gate.change(LEARNER, status=REVOKED)
        assert (await service(world).view(guardian(LEARNER), LEARNER)).cut_off == 6
        await world.gate.change(LEARNER, status=DELETED)
        await world.consumer.handle_deletion(LEARNER)
        empty = await service(world).view(guardian(LEARNER), LEARNER)
        assert (empty.cut_off, empty.met, empty.lessons_completed) == (0, (), 0)

    run(scenario())


@pytest.mark.invariant("LRN-I4", "integration")
def test_the_text_comes_from_the_fixed_templates_with_the_words_of_the_curriculum() -> None:
    async def scenario() -> None:
        world = World()
        await week_of_lessons(world)
        labels = FakeLabels(LABELS)
        reports = ReportService(world.uow, labels)
        english = await reports.text(guardian(LEARNER), LEARNER, "en", WEEK, Nickname("Mina"))
        korean = await reports.text(guardian(LEARNER), LEARNER, "ko", WEEK, Nickname("Mina"))
        assert english.splitlines()[:4] == ["Mina's English progress", "Period: 2027-01-18 to 2027-01-24", "Words met: 2", "- brave (2027-01-18)"]
        assert korean.splitlines()[:3] == ["Mina의 영어 학습 현황", "기간: 2027-01-18 ~ 2027-01-24", "만난 단어: 2개"]
        assert labels.calls == [("item-brave", "item-calm")] * 2  # the words of the report, once per text
        with pytest.raises(MissingWordLabel):
            await ReportService(world.uow, FakeLabels({"item-brave": "brave"})).text(guardian(LEARNER), LEARNER, "en")

    run(scenario())


@pytest.mark.invariant("LRN-I4", "integration")
def test_a_report_with_no_words_asks_the_curriculum_for_none() -> None:
    async def scenario() -> None:
        world = World()
        labels = FakeLabels(LABELS)
        text = await ReportService(world.uow, labels).text(guardian(LEARNER), LEARNER, "en")
        assert text.splitlines()[1] == "Nothing has been recorded yet." and labels.calls == [()]

    run(scenario())


# --- the outbox audit (SC-LRN-2) ------------------------------------------------------------------------------------------


def row(event_id: str, handled: Handled = Handled.APPLIED, reason: str | None = None) -> ProcessedRecord:
    return ProcessedRecord(event_id, "tutoring.evidence", handled, reason, LEARNER)


@pytest.mark.invariant("LRN-P1", "integration")
def test_every_published_evidence_id_is_applied_or_dropped_for_a_recorded_reason() -> None:
    clean = audit_outbox(["e1", "e2", "e3", "e1"], [row("e1"), row("e2", Handled.DROPPED, "consent_revoked"), row("e3", Handled.DUPLICATE)])
    assert (clean.published, clean.missing, clean.ok) == (3, (), True)
    missing = audit_outbox(["e1", "e2", "e3", "e4"], [row("e1"), row("e3", Handled.IGNORED), row("e4", Handled.DROPPED), row("e9")])
    assert (missing.published, missing.missing, missing.ok) == (4, ("e2", "e3", "e4"), False)  # a drop needs its reason
    assert audit_outbox([], []).ok and audit_outbox([], [row("e1")]).published == 0


@pytest.mark.invariant("LRN-P1", "integration")
def test_the_audit_of_a_consumer_run_finds_no_event_unaccounted_for() -> None:
    async def scenario() -> None:
        world = World()
        records = [intro("evt-1", 0), recall("evt-2", I, 1), intro("evt-3", 2, item="item-calm")]
        for record in records[:2]:
            await world.consumer.handle(evidence_row(record))
        await world.gate.change(LEARNER, status=REVOKED)
        await world.consumer.handle(evidence_row(records[2]))
        audit = audit_outbox([r.event_id for r in records], await world.store.processed_records())
        assert audit.ok and audit.published == 3

    run(scenario())
