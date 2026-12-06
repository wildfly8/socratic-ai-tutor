"""A week of sessions through the whole progress service: the progress side of GS-LEARN-03, GS-LEARN-04 and GS-ASR-04
(specs/007-evaluation/golden-scenarios.md; the T0 and T1 runs of those scenarios belong to `007`).

Independent, unverified, supported and explained articulations of several concepts arrive out of order and twice, one resolved question
credits two concepts; the next session asks for the concepts due; the weekly report is rendered for both audiences and re-rendered by
the nightly audit. Synthetic learner and concepts. Times are hours after Monday 00:00 in the test zone."""

from __future__ import annotations

from datetime import date

import pytest

from socratic_ai_tutor.curriculum.contracts import ConceptRef
from socratic_ai_tutor.progress.application.audit import audit_outbox, audit_reports
from socratic_ai_tutor.progress.application.ports import Handled
from socratic_ai_tutor.progress.application.queries import ProgressQueries
from socratic_ai_tutor.progress.application.reports import ReportService
from socratic_ai_tutor.progress.contracts import DatedConcept, ReportPeriodView
from socratic_ai_tutor.progress.domain.concept import Articulation, ConceptState, confidence
from socratic_ai_tutor.progress.domain.evidence import Outcome
from socratic_ai_tutor.progress.domain.report import ReportPeriod
from socratic_ai_tutor.shared.clock import ManualClock
from socratic_ai_tutor.shared.learnerdata import Nickname
from socratic_ai_tutor.shared.scope import GuardianScope, LearnerScope
from tests.integration.progress.harness import FakeLabels, World, closed_row, event_row, evidence_row, run
from tests.property.progress import oracles
from tests.property.progress.strategies import (
    BASE,
    LEARNER,
    event_records,
    explained,
    independent,
    session_fact,
    supported,
    unverified,
)

LABELS = {"c-modus-ponens": "modus ponens", "c-valid-argument": "valid argument", "c-fallacy": "fallacy", "c-sound-argument": "sound argument"}
WEEK = ReportPeriodView(date(2027, 1, 18), date(2027, 1, 24))

MONDAY = [independent("e01", 0.3, claim="claim-1"), explained("e02", 0.4, concept="c-valid-argument", claim="claim-2"),
          unverified("e03", 0.5, concept="c-fallacy", claim="claim-3"),
          event_records("e04", Outcome.SUPPORTED, ("c-modus-ponens", "c-sound-argument"), hours=0.6, claim="claim-4"),
          session_fact("l1", hours=0.7, seconds=600)]
TUESDAY = [independent("e05", 24.2, session="sess-2", claim="claim-1"),
           supported("e06", 24.3, session="sess-2", concept="c-valid-argument", claim="claim-2"),
           independent("e07", 24.4, session="sess-2", concept="c-fallacy", claim="claim-3"),
           session_fact("l2", hours=24.6, session="sess-2", seconds=540)]
WEDNESDAY = [independent("e08", 48.2, session="sess-3", concept="c-valid-argument", claim="claim-2"),
             session_fact("l3", hours=48.4, session="sess-3", completed=False, seconds=125)]
WEEK_OF_ROWS = MONDAY + TUESDAY + WEDNESDAY


def row_of(record):
    if isinstance(record, tuple):
        return event_row(list(record))
    return closed_row(record) if hasattr(record, "closed_at") else evidence_row(record)


async def deliver(world: World, records) -> list:
    return [await world.consumer.handle(row_of(r)) for r in records]


def clock_at(hours: float) -> ManualClock:
    clock = ManualClock(BASE)
    clock.advance(hours * 3600)
    return clock


@pytest.mark.invariant("LRN-I4", "integration")
@pytest.mark.invariant("LRN-I1", "integration")
def test_a_week_of_sessions_out_of_order_and_twice_gives_the_state_and_the_report_the_evidence_shows() -> None:
    async def scenario() -> None:
        world = World()
        arrivals = list(reversed(TUESDAY)) + WEDNESDAY + MONDAY + TUESDAY[:2]  # Tuesday first and backwards, two rows twice
        results = await deliver(world, arrivals)
        assert [r.handled for r in results].count(Handled.DUPLICATE) == 2

        state = await world.progress()
        assert oracles.j1(state) and state.version == 9 + 3  # nine records (e04 credits two concepts) and three session facts
        modus, valid, fallacy, sound = (state.concept(c) for c in ("c-modus-ponens", "c-valid-argument", "c-fallacy", "c-sound-argument"))
        assert modus.state is ConceptState.UNDERSTOOD and modus.box == 3  # two sessions on two days (GS-LEARN-03)
        assert confidence(modus).value == "high"
        assert fallacy.state is ConceptState.PRACTICING and fallacy.box == 2  # the hedged articulation did not count (GS-ASR-04)
        assert fallacy.indep_sessions == {"sess-2"}
        assert valid.state is ConceptState.PRACTICING and valid.box == 2  # explained and supported first; then once in its own words
        assert sound.state is ConceptState.MET and sound.last_articulation is Articulation.SUPPORTED and sound.box == 1

        learner, parent = LearnerScope(LEARNER), GuardianScope("guardian-synthetic-1", frozenset({LEARNER}))
        reports = ReportService(world.uow, FakeLabels(LABELS))
        view = await reports.view(parent, LEARNER, WEEK)
        jan18, jan19, jan20 = date(2027, 1, 18), date(2027, 1, 19), date(2027, 1, 20)
        assert view.met == tuple(DatedConcept(c, jan18) for c in ("c-fallacy", "c-modus-ponens", "c-sound-argument", "c-valid-argument"))
        assert view.articulated == (DatedConcept("c-modus-ponens", jan18), DatedConcept("c-fallacy", jan19), DatedConcept("c-valid-argument", jan20))
        assert view.understood == ("c-modus-ponens",) and (view.sessions_completed, view.active_minutes) == (2, 21)  # (GS-LEARN-04)

        text = await reports.text(learner, LEARNER, "learner", WEEK)
        assert text.splitlines()[:7] == ["Your progress", "Period: 2027-01-18 to 2027-01-24", "Concepts met: 4", "- fallacy (2027-01-18)",
                                         "- modus ponens (2027-01-18)", "- sound argument (2027-01-18)", "- valid argument (2027-01-18)"]
        assert "Concepts you put into your own words: 3" in text and "Concepts understood: 1" in text
        guardian_text = await reports.text(parent, LEARNER, "guardian", WEEK, Nickname("Mina"))
        assert guardian_text.splitlines()[0] == "Mina's progress" and "Concepts Mina put into their own words: 3" in guardian_text
        assert "Sessions completed: 2" in guardian_text and "Active minutes: 21" in guardian_text

        stored = await reports.render(LEARNER, WEEK)
        assert stored == view.__class__(**{**vars(view), "cut_off": state.version})
        assert (await audit_reports(world.uow)).ok
        published = [r[0].event_id if isinstance(r, tuple) else r.event_id for r in WEEK_OF_ROWS]
        assert audit_outbox(published, await world.store.processed_records()).ok

    run(scenario())


@pytest.mark.invariant("LRN-I3", "integration")
def test_the_next_session_asks_for_the_concepts_due_most_overdue_first_two_at_most() -> None:
    async def scenario() -> None:
        world = World()
        await deliver(world, WEEK_OF_ROWS)
        # Wednesday 09:00 in the test zone, 72 hours in: the concept explained at its first meeting is due first, then the one whose
        # hedged and independent articulations were scheduled a day after Tuesday
        assert await ProgressQueries(world.uow, clock_at(72)).due_reviews(LEARNER) == [ConceptRef("c-sound-argument"), ConceptRef("c-fallacy")]
        # Thursday 02:00, 74 hours in: modus ponens (box 3 after Tuesday) and valid argument (box 2 after Wednesday) fall due at the very same time
        # and are told apart by their ids
        assert [r.concept_id for r in await ProgressQueries(world.uow, clock_at(74)).due_reviews(LEARNER, 5)] == [
            "c-sound-argument", "c-fallacy", "c-modus-ponens", "c-valid-argument"]
        assert await ProgressQueries(world.uow, clock_at(74)).due_reviews(LEARNER) == [ConceptRef("c-sound-argument"), ConceptRef("c-fallacy")]
        assert await ProgressQueries(world.uow, clock_at(1)).due_reviews(LEARNER, 5) == [ConceptRef("c-sound-argument")]  # the rest are scheduled later

    run(scenario())


@pytest.mark.invariant("LRN-I3", "integration")
def test_the_progress_view_names_the_concepts_met_and_the_claims_resolved_for_the_next_inquiry() -> None:
    async def scenario() -> None:
        world = World()
        await deliver(world, WEEK_OF_ROWS)
        view = await ProgressQueries(world.uow, clock_at(74)).progress_view(LEARNER)
        assert view.met() == {"c-modus-ponens", "c-valid-argument", "c-fallacy", "c-sound-argument"} and view.understood() == {"c-modus-ponens"}
        assert dict(view.resolved_claims) == {"inq-logic": ("claim-1", "claim-2", "claim-3", "claim-4")}
        curriculum = view.for_curriculum()
        assert curriculum.met_concepts == view.met()
        assert {inquiry: set(claims) for inquiry, claims in curriculum.resolved_claims.items()} == {"inq-logic": {"claim-1", "claim-2", "claim-3", "claim-4"}}

    run(scenario())


def test_the_week_of_the_scenario_is_the_monday_to_sunday_week_of_its_days() -> None:
    assert ReportPeriod.week_of(date(2027, 1, 20)) == ReportPeriod(WEEK.start, WEEK.end)
