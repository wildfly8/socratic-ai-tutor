"""LRN-I4 through the application layer: the report service, its scope, the nightly re-render audit (SC-LRN-4) and the outbox audit
(SC-LRN-2), over the in-memory store. Synthetic data only."""

from __future__ import annotations

import asyncio
import dataclasses
from datetime import date

import pytest

from socratic_ai_tutor.progress.application.audit import audit_outbox, audit_reports
from socratic_ai_tutor.progress.application.ports import Handled, ProcessedRecord
from socratic_ai_tutor.progress.application.reports import ReportService, to_view
from socratic_ai_tutor.progress.contracts import DatedConcept, ReportPeriodView, ReportView
from socratic_ai_tutor.shared.learnerdata import Nickname
from socratic_ai_tutor.shared.scope import GuardianScope, LearnerScope, ScopeError
from tests.integration.progress.fakes import DELETED, NONE, REVOKED
from tests.integration.progress.harness import FakeLabels, World, closed_row, evidence_row, run
from tests.property.progress import oracles
from tests.property.progress.strategies import LEARNER, explained, independent, session_fact, supported, unverified

SIBLING = "learner-synthetic-2"
WEEK = ReportPeriodView(date(2027, 1, 18), date(2027, 1, 24))
MONDAY = date(2027, 1, 18)
TUESDAY = date(2027, 1, 19)
LABELS = {"c-modus-ponens": "modus ponens", "c-valid-argument": "valid argument", "c-fallacy": "fallacy"}


async def seed(world: World, *records, learner: str = LEARNER) -> None:
    for record in records:
        row = closed_row(record, learner=learner) if hasattr(record, "closed_at") else evidence_row(record, learner=learner)
        await world.consumer.handle(row)


def service(world: World, labels: dict[str, str] | None = None) -> ReportService:
    return ReportService(world.uow, FakeLabels(LABELS if labels is None else labels))


def guardian(*learners: str) -> GuardianScope:
    return GuardianScope("guardian-synthetic-1", frozenset(learners))


async def stored_reports(world: World, learner: str = LEARNER):
    return (await world.progress(learner)).reports


async def a_week_of_sessions(world: World) -> None:
    """Monday and Tuesday: a concept put into words in two sessions on two days, one met with support, two closed sessions."""
    await seed(world, independent("evt-1", 1, session="sess-1"), independent("evt-2", 25, session="sess-2"),
               supported("evt-3", 26, session="sess-2", concept="c-valid-argument"),
               session_fact("close-1", hours=2, session="sess-1", seconds=600),
               session_fact("close-2", hours=26, session="sess-2", seconds=660))


WEEK_VIEW = ReportView(LEARNER, 5, WEEK, (DatedConcept("c-modus-ponens", MONDAY), DatedConcept("c-valid-argument", TUESDAY)),
                       (DatedConcept("c-modus-ponens", MONDAY),), ("c-modus-ponens",), 2, 21)


@pytest.mark.invariant("LRN-I4", "integration")
def test_the_weekly_job_stores_the_report_and_returns_what_the_evidence_shows() -> None:
    async def scenario() -> None:
        world = World()
        await a_week_of_sessions(world)
        view = await service(world).render(LEARNER, WEEK)
        assert view == WEEK_VIEW
        (stored,) = await stored_reports(world)
        assert to_view(stored) == view and oracles.j4(await world.progress())

    run(scenario())


@pytest.mark.invariant("LRN-I4", "integration")
def test_rendering_again_at_the_same_cut_off_stores_nothing_new_and_a_later_cut_off_stores_another() -> None:
    async def scenario() -> None:
        world = World()
        await a_week_of_sessions(world)
        first = await service(world).render(LEARNER, WEEK)
        assert await service(world).render(LEARNER, WEEK) == first and len(await stored_reports(world)) == 1
        await seed(world, unverified("evt-5", 50, concept="c-fallacy"))
        later = await service(world).render(LEARNER, WEEK)
        assert later is not None and later.cut_off == 6 and len(await stored_reports(world)) == 2
        assert [d.concept_id for d in later.met] == ["c-modus-ponens", "c-valid-argument", "c-fallacy"] and later.articulated == first.articulated
        assert to_view((await stored_reports(world))[0]) == first  # the earlier report is as it was

    run(scenario())


@pytest.mark.invariant("LRN-I4", "integration")
@pytest.mark.parametrize("status", [REVOKED, DELETED, NONE])
def test_no_report_is_stored_for_a_learner_whose_consent_is_not_active(status: str) -> None:
    async def scenario() -> None:
        world = World()
        await a_week_of_sessions(world)
        await world.gate.change(LEARNER, status=status)
        assert await service(world).render(LEARNER, WEEK) is None
        assert await stored_reports(world) == ()

    run(scenario())


@pytest.mark.invariant("LRN-I4", "integration")
def test_a_report_rendered_while_evidence_is_being_applied_is_one_snapshot_and_audits_clean() -> None:
    async def scenario() -> None:
        world = World()
        reports = service(world)
        records = [independent("evt-00", 0)] + [
            (independent if n % 3 else unverified)(f"evt-{n:02d}", n * 7, session=f"sess-{n % 3 + 1}") for n in range(1, 13)
        ] + [session_fact(f"close-{n}", hours=n * 5, seconds=100 * n) for n in range(4)]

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
        await a_week_of_sessions(world)
        await service(world).render(LEARNER, WEEK)
        await service(world).render(LEARNER, None)
        await seed(world, independent("evt-9", 3, concept="c-fallacy"), learner=SIBLING)
        await service(world).render(SIBLING, None)
        locks = world.gate.share_locks_taken
        clean = await audit_reports(world.uow)
        assert (clean.checked, clean.mismatched) == (3, ()) and clean.ok
        assert world.gate.share_locks_taken == locks  # the audit reads one snapshot per learner and locks nothing

        async with world.store.begin(LEARNER) as tx:  # a report that claims more than the evidence shows
            state = await tx.load()
            forged = dataclasses.replace(state.reports[0], understood=("c-modus-ponens", "c-valid-argument"))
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
def test_the_report_is_served_only_to_the_learner_themself_or_a_minors_guardian() -> None:
    async def scenario() -> None:
        world = World()
        await a_week_of_sessions(world)
        await seed(world, independent("evt-9", 3, concept="c-fallacy"), learner=SIBLING)
        reports = service(world)
        mine = await reports.view(LearnerScope(LEARNER), LEARNER)
        assert {d.concept_id for d in mine.met} == {"c-modus-ponens", "c-valid-argument"} and mine.learner_id == LEARNER
        assert await reports.view(guardian(LEARNER), LEARNER) == mine  # the same snapshot, whoever asks
        for scope in (LearnerScope(LEARNER), guardian(LEARNER)):
            with pytest.raises(ScopeError):
                await reports.view(scope, SIBLING)
            with pytest.raises(ScopeError):
                await reports.text(scope, SIBLING, "learner")
        with pytest.raises(ScopeError, match="^the learner is not in this scope$"):
            await reports.view(LearnerScope(SIBLING), LEARNER)
        both = guardian(LEARNER, SIBLING)  # siblings of one household are different learners (PLT-P2)
        assert {d.concept_id for d in (await reports.view(both, SIBLING)).met} == {"c-fallacy"}
        assert "fallacy" not in await reports.text(both, LEARNER, "guardian") and "valid argument" not in await reports.text(both, SIBLING, "guardian")

    run(scenario())


@pytest.mark.invariant("LRN-I4", "integration")
def test_the_view_is_read_only_and_covers_a_period() -> None:
    async def scenario() -> None:
        world = World()
        await a_week_of_sessions(world)
        locks = world.gate.share_locks_taken
        reports = service(world)
        whole = await reports.view(LearnerScope(LEARNER), LEARNER)
        monday = await reports.view(LearnerScope(LEARNER), LEARNER, ReportPeriodView(MONDAY, MONDAY))
        assert (whole.sessions_completed, whole.active_minutes, whole.period) == (2, 21, None)
        assert (monday.sessions_completed, monday.active_minutes, monday.period) == (1, 10, ReportPeriodView(MONDAY, MONDAY))
        assert monday.met == whole.met and monday.understood == whole.understood  # a period limits the sessions and minutes, not the concepts
        assert world.gate.share_locks_taken == locks and await stored_reports(world) == ()  # nothing stored by looking

    run(scenario())


@pytest.mark.invariant("LRN-I4", "integration")
def test_a_learner_whose_consent_was_withdrawn_or_deleted_is_served_an_empty_report() -> None:
    async def scenario() -> None:
        world = World()
        await a_week_of_sessions(world)
        before = await service(world).view(LearnerScope(LEARNER), LEARNER)
        assert before.cut_off == 5
        await world.gate.change(LEARNER, status=REVOKED)
        empty = await service(world).view(guardian(LEARNER), LEARNER)
        assert (empty.cut_off, empty.met, empty.articulated, empty.understood, empty.sessions_completed) == (0, (), (), (), 0)
        await world.gate.change(LEARNER, status=DELETED)
        await world.consumer.handle_deletion(LEARNER)
        assert await service(world).view(guardian(LEARNER), LEARNER) == empty

    run(scenario())


@pytest.mark.invariant("LRN-I4", "integration")
def test_the_text_comes_from_the_fixed_templates_with_the_labels_of_the_curriculum_for_both_audiences() -> None:
    async def scenario() -> None:
        world = World()
        await a_week_of_sessions(world)
        labels = FakeLabels(LABELS)
        reports = ReportService(world.uow, labels)
        learner = await reports.text(LearnerScope(LEARNER), LEARNER, "learner", WEEK)
        parent = await reports.text(guardian(LEARNER), LEARNER, "guardian", WEEK, Nickname("Mina"))
        assert learner.splitlines()[:5] == ["Your progress", "Period: 2027-01-18 to 2027-01-24", "Concepts met: 2",
                                            "- modus ponens (2027-01-18)", "- valid argument (2027-01-19)"]
        assert parent.splitlines()[:3] == ["Mina's progress", "Period: 2027-01-18 to 2027-01-24", "Concepts met: 2"]
        assert "Concepts you put into your own words: 1" in learner and "Concepts Mina put into their own words: 1" in parent
        assert "Sessions completed: 2" in learner and "Active minutes: 21" in learner
        assert labels.calls == [("c-modus-ponens", "c-valid-argument")] * 2  # the concepts of the report, once per text, sorted
        same_facts = [line for line in learner.splitlines() if line not in ("Your progress", "Concepts you put into your own words: 1")]
        assert same_facts == [line for line in parent.splitlines() if line not in ("Mina's progress", "Concepts Mina put into their own words: 1")]

    run(scenario())


@pytest.mark.invariant("LRN-I4", "integration")
def test_a_concept_the_curriculum_has_no_label_for_is_left_out_of_the_text_and_not_of_the_counts() -> None:
    async def scenario() -> None:
        world = World()
        await a_week_of_sessions(world)
        text = await service(world, {"c-modus-ponens": "modus ponens"}).text(LearnerScope(LEARNER), LEARNER, "learner", WEEK)
        assert "- modus ponens (2027-01-18)" in text and "valid argument" not in text and "c-valid-argument" not in text
        assert "Concepts met: 2" in text  # the count is the report's own

    run(scenario())


@pytest.mark.invariant("LRN-I4", "integration")
def test_a_report_with_no_concepts_asks_the_curriculum_for_none() -> None:
    async def scenario() -> None:
        world = World()
        labels = FakeLabels(LABELS)
        text = await ReportService(world.uow, labels).text(LearnerScope(LEARNER), LEARNER, "learner")
        assert text.splitlines()[1] == "Nothing has been recorded yet." and labels.calls == [()]

    run(scenario())


@pytest.mark.invariant("LRN-I4", "integration")
def test_an_explained_concept_is_met_and_never_listed_as_put_into_the_learners_own_words() -> None:
    async def scenario() -> None:
        world = World()
        await seed(world, explained("evt-1", 1), supported("evt-2", 2, concept="c-valid-argument"), unverified("evt-3", 3, concept="c-fallacy"))
        view = await service(world).view(LearnerScope(LEARNER), LEARNER)
        assert [d.concept_id for d in view.met] == ["c-fallacy", "c-modus-ponens", "c-valid-argument"]  # one day: by concept id
        assert view.articulated == () and view.understood == ()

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
        records = [independent("evt-1", 0), supported("evt-2", 1), independent("evt-3", 2, concept="c-valid-argument")]
        for record in records[:2]:
            await world.consumer.handle(evidence_row(record))
        await world.gate.change(LEARNER, status=REVOKED)
        await world.consumer.handle(evidence_row(records[2]))
        audit = audit_outbox([r.event_id for r in records], await world.store.processed_records())
        assert audit.ok and audit.published == 3

    run(scenario())
