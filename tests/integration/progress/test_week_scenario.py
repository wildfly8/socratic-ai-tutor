"""A week of lessons through the whole progress service: the progress side of GS-LEARN-03, GS-LEARN-04 and GS-ASR-04
(specs/007-evaluation/golden-scenarios.md; the T0 and T1 runs of those scenarios belong to `007`).

Independent, unverified, supported and failed recalls arrive out of order and twice; the next lesson asks for the words due; the
guardian's weekly report is rendered and re-rendered by the nightly audit. Synthetic learner and words."""

from __future__ import annotations

from datetime import date

import pytest

from socratic_ai_tutor.progress.application.audit import audit_outbox, audit_reports
from socratic_ai_tutor.progress.application.ports import Handled
from socratic_ai_tutor.progress.application.queries import ProgressQueries
from socratic_ai_tutor.progress.application.reports import ReportService
from socratic_ai_tutor.progress.contracts import DatedWord, ItemRef, ReportPeriodView
from socratic_ai_tutor.progress.domain.evidence import Outcome
from socratic_ai_tutor.progress.domain.word import WordState
from socratic_ai_tutor.shared.clock import ManualClock
from socratic_ai_tutor.shared.childdata import Nickname
from socratic_ai_tutor.shared.scope import GuardianScope
from tests.integration.progress.harness import FakeLabels, World, closed_row, evidence_row, run
from tests.property.progress import oracles
from tests.property.progress.strategies import BASE, LEARNER, intro, lesson, recall

I, U, S, F = Outcome.INDEPENDENT, Outcome.UNVERIFIED, Outcome.SUPPORTED, Outcome.FAILED
LABELS = {"item-brave": "brave", "item-calm": "calm", "item-dog": "dog"}
WEEK = ReportPeriodView(date(2027, 1, 18), date(2027, 1, 24))

MONDAY = [intro("e01", 0, item="item-brave"), intro("e02", 0.1, item="item-calm", outcome=Outcome.REVEALED),
          recall("e03", I, 0.3, item="item-brave"), recall("e04", U, 0.4, item="item-calm"), lesson("l1", hours=0.5, seconds=600)]
TUESDAY = [recall("e05", I, 24.2, item="item-brave", session="sess-2"), recall("e06", S, 24.3, item="item-calm", session="sess-2"),
           intro("e07", 24.4, item="item-dog", session="sess-2"), recall("e08", F, 24.5, item="item-dog", session="sess-2"),
           lesson("l2", hours=24.6, session="sess-2", seconds=540)]
WEDNESDAY = [recall("e09", I, 48.2, item="item-calm", session="sess-3"), lesson("l3", hours=48.4, session="sess-3", completed=False, seconds=125)]


async def deliver(world: World, records) -> list:
    return [await world.consumer.handle(closed_row(r) if hasattr(r, "closed_at") else evidence_row(r)) for r in records]


def clock_at(hours: float) -> ManualClock:
    clock = ManualClock(BASE)
    clock.advance(hours * 3600)
    return clock


@pytest.mark.invariant("LRN-I4", "integration")
@pytest.mark.invariant("LRN-I1", "integration")
def test_a_week_of_lessons_out_of_order_and_twice_gives_the_state_and_the_report_the_evidence_shows() -> None:
    async def scenario() -> None:
        world = World()
        week = MONDAY + TUESDAY + WEDNESDAY
        arrivals = list(reversed(TUESDAY)) + WEDNESDAY + MONDAY + TUESDAY[:2]  # Tuesday first and backwards, two rows twice
        results = await deliver(world, arrivals)
        assert [r.handled for r in results].count(Handled.DUPLICATE) == 2

        state = await world.progress()
        assert oracles.j1(state) and state.version == len(week)
        brave, calm, dog = (state.word(f"item-{w}") for w in ("brave", "calm", "dog"))
        assert brave.state is WordState.MASTERED and brave.box == 3  # two sessions on two days (GS-LEARN-03)
        assert calm.state is WordState.PRACTICING and calm.box == 2  # a doubtful answer and a supported one did not count (GS-ASR-04)
        assert dog.state is WordState.INTRODUCED and dog.box == 1  # revealed at the check: failed recall

        reports = ReportService(world.uow, FakeLabels(LABELS))
        guardian = GuardianScope("guardian-synthetic-1", frozenset({LEARNER}))
        view = await reports.view(guardian, LEARNER, WEEK)
        assert view.met == (DatedWord("item-brave", date(2027, 1, 18)), DatedWord("item-calm", date(2027, 1, 18)),
                            DatedWord("item-dog", date(2027, 1, 19)))
        assert view.recalled == (DatedWord("item-brave", date(2027, 1, 18)), DatedWord("item-calm", date(2027, 1, 20)))
        assert view.mastered == ("item-brave",) and (view.lessons_completed, view.active_minutes) == (2, 21)  # (GS-LEARN-04)

        english = await reports.text(guardian, LEARNER, "en", WEEK, Nickname("Mina"))
        korean = await reports.text(guardian, LEARNER, "ko", WEEK, Nickname("Mina"))
        assert english.splitlines()[2:10] == ["Words met: 3", "- brave (2027-01-18)", "- calm (2027-01-18)", "- dog (2027-01-19)",
                                               "Words recalled on their own: 2", "- brave (2027-01-18)", "- calm (2027-01-20)",
                                               "Words mastered: 1"]
        assert "만난 단어: 3개" in korean and "완료한 수업: 2회" in korean and "학습 시간: 21분" in korean

        stored = await reports.render(LEARNER, WEEK)
        assert stored == view.__class__(**{**vars(view), "cut_off": state.version})
        assert (await audit_reports(world.uow)).ok
        published = [r.event_id for r in week]
        assert audit_outbox(published, await world.store.processed_records()).ok

    run(scenario())


@pytest.mark.invariant("LRN-I3", "integration")
def test_the_next_lesson_asks_for_the_words_due_most_overdue_first_two_at_most() -> None:
    async def scenario() -> None:
        world = World()
        await deliver(world, MONDAY + TUESDAY + WEDNESDAY)
        # Thursday 09:00 in Seoul (00:00 UTC): only the word that was revealed at its check is due
        assert await ProgressQueries(world.uow, clock_at(72)).due_reviews(LEARNER) == [ItemRef("item-dog", 1)]
        # Thursday afternoon: dog is the most overdue; brave and calm fall due at the very same time and are told apart by their item
        assert await ProgressQueries(world.uow, clock_at(84)).due_reviews(LEARNER) == [ItemRef("item-dog", 1), ItemRef("item-brave", 1)]
        assert [r.item_id for r in await ProgressQueries(world.uow, clock_at(84)).due_reviews(LEARNER, 5)] == ["item-dog", "item-brave", "item-calm"]
        assert await ProgressQueries(world.uow, clock_at(10)).due_reviews(LEARNER, 5) == []  # before anything was scheduled to return

    run(scenario())


def test_the_week_of_the_scenario_is_the_monday_to_sunday_week_of_its_days() -> None:
    from socratic_ai_tutor.progress.domain.report import ReportPeriod

    assert ReportPeriod.week_of(date(2027, 1, 20)) == ReportPeriod(WEEK.start, WEEK.end)
