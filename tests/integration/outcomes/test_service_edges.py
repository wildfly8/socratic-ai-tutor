"""The edges of the application services that the scenario tests pass over: the exact refusal of a call that comes too late, what a service returns when a
command repeats, which facts an export holds, what a result carries, and what a consumer counts. Each case was found by mutation testing the application layer
(plan.md, "As built and measurements"). In-memory store and the fakes of the neighbours; synthetic data only."""

from __future__ import annotations

import dataclasses
from datetime import date, timedelta

from socratic_ai_tutor.outcomes.application.exposure import DeliveryResult, Handled, LifecycleDelivery
from socratic_ai_tutor.outcomes.application.window_job import WindowResult, WindowStatus
from socratic_ai_tutor.outcomes.domain import assessment as A
from socratic_ai_tutor.outcomes.domain import decision as D
from socratic_ai_tutor.outcomes.domain import metrics as M
from socratic_ai_tutor.outcomes.domain import protocol as P
from socratic_ai_tutor.outcomes.domain import survey as S
from socratic_ai_tutor.outcomes.domain.owner import OwnerAction
from socratic_ai_tutor.outcomes.domain.rows import CostRow, IncidentRow, ReviewRow
from socratic_ai_tutor.outcomes.domain.schedule import AssessmentKind
from socratic_ai_tutor.shared.result import Rejection
from tests.integration.outcomes.fakes import lesson_fact
from tests.integration.outcomes.harness import DELAYED_DAY, PRE_DAY, World, delayed_ready, person, ready, run, sit
from tests.integration.outcomes.pilot import WINDOW_DAY, run_pilot
from tests.integration.outcomes.test_exposure_consumer import C1
from tests.integration.outcomes.test_exposure_consumer import closed as lifecycle_closed
from tests.integration.outcomes.test_exposure_consumer import started as lifecycle_started
from tests.property.outcomes.strategies import at, owner

NO_OPEN_PROMPT = Rejection("no_open_prompt", "a response answers the item being asked")


# --- the assessment ------------------------------------------------------------------------------------------------------------


def test_a_response_after_the_last_item_or_to_a_session_that_is_over_is_refused_with_the_one_message_of_a_response_with_nothing_to_answer() -> None:
    async def scenario() -> None:
        world = World()
        await ready(world, 2)
        world.go_to(PRE_DAY)
        session = await world.assessment.begin(person(1), AssessmentKind.PRE)
        for _ in session.items:  # every item is answered and the last acknowledged, and the session is not ended yet
            world.clock.advance(10)
            await world.assessment.prompt(person(1), session.session_id)
            assert isinstance(await world.assessment.respond(person(1), session.session_id, outcome=A.Outcome.NO_RESPONSE), A.Acknowledged)
        assert await world.assessment.respond(person(1), session.session_id, outcome=A.Outcome.NO_RESPONSE) == NO_OPEN_PROMPT  # the cursor is past the last item
        ended = await world.assessment.end(person(1), session.session_id)
        assert ended.status is A.Status.ENDED
        assert await world.assessment.respond(person(1), session.session_id, outcome=A.Outcome.NO_RESPONSE) == NO_OPEN_PROMPT  # a session that has ended
        other = await world.assessment.begin(person(2), AssessmentKind.PRE)
        await world.assessment.withdraw(person(2), other.session_id)
        assert await world.assessment.respond(person(2), other.session_id, outcome=A.Outcome.NO_RESPONSE) == NO_OPEN_PROMPT  # one that was withdrawn

    run(scenario())


def test_a_learner_who_stops_withdraws_for_the_reason_learner_stopped_unless_the_screen_says_another_and_a_finished_test_cannot_be_withdrawn() -> None:
    async def scenario() -> None:
        world = World()
        await ready(world, 2)
        world.go_to(PRE_DAY)
        first = await world.assessment.begin(person(1), AssessmentKind.PRE)
        stopped = await world.assessment.withdraw(person(1), first.session_id)
        assert stopped.status is A.Status.WITHDRAWN
        log = world.store.peek(f"assessment:{person(1)}:{first.session_id}")
        assert log[-1] == A.Withdrawn("learner_stopped", world.clock.now())  # the default says why
        second = await world.assessment.begin(person(1), AssessmentKind.PRE)
        await world.assessment.withdraw(person(1), second.session_id, "consent_revoked")
        assert world.store.peek(f"assessment:{person(1)}:{second.session_id}")[-1] == A.Withdrawn("consent_revoked", world.clock.now())
        written = len(world.store.peek(f"assessment:{person(1)}:{second.session_id}"))
        repeated = await world.assessment.withdraw(person(1), second.session_id, "consent_revoked")  # a second tap on the same stop
        assert repeated.status is A.Status.WITHDRAWN and len(world.store.peek(f"assessment:{person(1)}:{second.session_id}")) == written
        done = await sit(world, person(2), AssessmentKind.PRE)
        assert await world.assessment.withdraw(person(2), done.session_id) == Rejection("session_over", "the assessment has ended")  # a refusal, not a state

    run(scenario())


def test_a_lesson_that_only_the_ledger_knows_postpones_a_delayed_item_as_one_that_only_the_session_index_knows_does() -> None:
    """`001`'s index is asked for the last seven days and the ledger for everything that was delivered: a lesson the ledger heard of and the index did not
    (here one that never closed, so that it would be open now) still counts, because the two are merged."""
    async def scenario() -> None:
        world = World()
        session = await delayed_ready(world)
        claim = session.items[0].claim_key
        opening = lifecycle_started("evt-1", person(1), "lesson-ledger", when=DELAYED_DAY - timedelta(days=10), claims=(claim,), steps=(claim, None), held=())
        assert (await world.consumer.handle(opening)).handled is Handled.APPLIED
        assert world.tutoring.lessons == {}  # the index of `001` has never heard of it
        refusal = await world.assessment.prompt(person(1), session.session_id)
        assert refusal == Rejection("delayed_item_too_soon", "the claim was exposed less than seven days ago")
        closing = lifecycle_closed("evt-2", person(1), "lesson-ledger", when=DELAYED_DAY - timedelta(days=9))
        assert (await world.consumer.handle(closing)).handled is Handled.APPLIED
        assert isinstance(await world.assessment.prompt(person(1), session.session_id), A.Prompted)  # closed nine days ago: due

    run(scenario())


# --- the exposure consumer -----------------------------------------------------------------------------------------------------


def delivery(who: str = person(1), session: str = "lesson-1", schema: str = "SessionStarted@v2") -> LifecycleDelivery:
    return lifecycle_started("evt-1", who, session, when=at(days=3), claims=(C1,), steps=(C1, None), held=(), schema=schema)


def test_a_delivery_with_a_learner_id_or_a_session_id_that_is_no_id_is_dropped_as_malformed_whichever_of_the_two_it_is() -> None:
    async def scenario() -> None:
        world = World()
        await ready(world, 1)
        for who, session in (("not an id", "lesson-1"), (person(1), "not an id"), ("not an id", "not an id")):
            assert await world.consumer.handle(delivery(who, session)) == DeliveryResult(Handled.DROPPED, "malformed")
        assert await world.consumer.handle(delivery()) == DeliveryResult(Handled.APPLIED)
        async with world.store.begin() as tx:
            assert [s.session_id for s in (await tx.ledger(person(1))).sessions] == ["lesson-1"]

    run(scenario())


def test_the_consumer_counts_each_way_a_delivery_ended_and_each_reason_again_for_every_delivery() -> None:
    async def scenario() -> None:
        world = World()
        await ready(world, 1)
        for number in (1, 2, 3):
            await world.consumer.handle(delivery("learner-stranger", f"lesson-{number}"))  # nobody of the pilot
        await world.consumer.handle(delivery(person(1), "lesson-1"))
        await world.consumer.handle(delivery(person(1), "lesson-1"))  # the same fact again
        await world.consumer.handle(delivery(person(1), "lesson-1", "SessionPaused@v2"))
        assert world.consumer.counts == {"dropped": 3, "dropped:not_enrolled": 3, "applied": 1, "duplicate": 1, "ignored": 1}

    run(scenario())


# --- the protocol ----------------------------------------------------------------------------------------------------------------


def test_a_draft_is_edited_through_the_service_and_the_edit_is_what_is_kept_and_an_amendment_keeps_its_day_and_its_reason() -> None:
    async def scenario() -> None:
        world = World()
        drafted = await world.protocol.draft(world.content)
        changed = dataclasses.replace(world.content, version=2)
        edited = await world.protocol.edit(changed)
        assert isinstance(edited, P.ProtocolState) and edited.content == changed and edited.version == 2
        assert (await world.protocol.current()).content == changed and drafted.content == world.content
        assert await world.protocol.edit(changed) == edited  # the same edit again changes nothing
        assert await world.protocol.lock(owner(OwnerAction.LOCK_PROTOCOL)) is not None
        amended = await world.protocol.amend(date(2027, 1, 20), "the enrollment window moved a day")
        assert amended.amendments == (P.Amendment(date(2027, 1, 20), "the enrollment window moved a day", False),)

    run(scenario())


# --- the snapshot ---------------------------------------------------------------------------------------------------------------------


def test_a_snapshot_taken_before_anyone_enrolled_is_empty_and_says_when_it_was_taken_and_so_is_the_dashboard() -> None:
    async def scenario() -> None:
        world = World()
        await world.protocol.draft(world.content)
        await world.protocol.lock(owner(OwnerAction.LOCK_PROTOCOL))  # no register is open
        snapshot = await world.exporter.export()
        assert snapshot.tables == type(snapshot.tables)() and snapshot.taken_at == world.clock.now() and snapshot.verify()
        assert await world.exporter.dashboard() == M.Dashboard(0, None, None, None, None, None, None, 0, None, None)

    run(scenario())


def test_an_export_holds_every_fact_of_the_neighbours_and_the_stratum_of_each_learner_by_participant_key() -> None:
    async def scenario() -> None:
        world = World()
        await world.lock()
        await world.enrollment.enroll(person(1), placement_ok=True, stratum="typical", assent_at=None, word=owner(OwnerAction.ENROLL))
        await world.enrollment.enroll(person(2), placement_ok=True, stratum="speech_language_difference", assent_at=None, word=owner(OwnerAction.ENROLL))
        keys = {e.learner_id: e.participant_key for e in (await world.register()).enrollments}
        world.facts.lesson_facts[person(1)] = [lesson_fact("completed", started_at=at(days=8)), lesson_fact("learner_stopped", started_at=at(days=9))]
        world.facts.latency_samples[person(2)] = [700, 900]
        world.facts.incident_rows[person(2)] = [IncidentRow(True)]
        world.facts.review_rows = [ReviewRow(24, 21, 1, 2)]
        world.costs.rows = [CostRow("lesson", "model-vendor", "model", 3_000_000, date(2027, 1, 20)), CostRow("lesson", "x", "marketing", 1, date(2027, 1, 21))]
        world.go_to(DELAYED_DAY)
        snapshot = await world.exporter.export()
        rows = snapshot.tables
        assert [(e.participant_key, e.arm, e.stratum, e.status) for e in rows.enrollments] == sorted(
            [(keys[person(1)], "A", "typical", "active"), (keys[person(2)], "B", "speech_language_difference", "active")], key=lambda r: str(r))
        assert sorted(r.end_kind.value for r in rows.lessons) == ["completed", "learner_stopped"] and {r.participant_key for r in rows.lessons} == {keys[person(1)]}
        assert sorted(r.day for r in rows.lessons) == [8, 9]  # the days of the learner's own schedule, counted from the enrollment day: never dates
        assert rows.latencies_ms == (700, 900) and rows.incidents == (IncidentRow(True),) and rows.reviews == (ReviewRow(24, 21, 1, 2),)
        assert sorted(c.amount_micro_usd for c in rows.costs) == [1, 3_000_000] and snapshot.taken_at == world.clock.now()
        assert person(1) not in repr(rows) and person(2) not in repr(rows)  # a participant key, never the learner's id

    run(scenario())


# --- the surveys -----------------------------------------------------------------------------------------------------------------------


def test_a_survey_records_when_it_was_answered() -> None:
    async def scenario() -> None:
        world = World()
        await ready(world, 1)
        world.go_to(at(days=22))
        answers = {"satisfaction": 4, "would_continue": True}
        submitted = await world.surveys.submit(person(1), "week1", answers)
        assert isinstance(submitted, S.SurveySubmitted) and submitted.at == world.clock.now() and submitted.instrument_id == "week1"
        world.clock.advance(3600)
        assert await world.surveys.submit(person(1), "week1", answers) == submitted  # a repeat gives the first, with its own time

    run(scenario())


# --- the delay-window job ---------------------------------------------------------------------------------------------------------------


def test_every_result_of_the_window_job_names_the_learner_it_is_about() -> None:
    async def scenario() -> None:
        world = World()
        await world.protocol.draft(world.content)
        await world.protocol.lock(owner(OwnerAction.LOCK_PROTOCOL))
        assert await world.window.run_for(person(1)) == WindowResult(person(1), WindowStatus.SKIPPED)  # a register was never opened: nobody is enrolled
        await world.enrollment.open_register()
        await world.enroll(1)
        assert await world.window.run_for(person(1)) == WindowResult(person(1), WindowStatus.SKIPPED)  # the window's day has not come
        assert await world.window.run_for("learner-stranger") == WindowResult("learner-stranger", WindowStatus.SKIPPED)

    run(scenario())


def test_a_blocked_window_names_the_learner_the_lessons_it_ended_and_the_ones_that_keep_it_shut() -> None:
    async def scenario() -> None:
        from tests.integration.outcomes.pilot import teach

        world = World()
        await world.lock()
        await world.enroll_cohort(1)
        ended, stuck = await teach(world, person(1)), await teach(world, person(1))
        world.go_to(WINDOW_DAY)
        world.tutoring.fail_ending.add(stuck.fact.session_id)
        result = await world.window.run_for(person(1))
        assert result == WindowResult(person(1), WindowStatus.BLOCKED, (ended.fact.session_id,), (stuck.fact.session_id,))
        world.tutoring.fail_ending.clear()
        assert await world.window.run_for(person(1)) == WindowResult(person(1), WindowStatus.OPENED, (stuck.fact.session_id,))

    run(scenario())


def test_the_index_is_asked_for_the_open_lessons_of_the_learner_in_the_jobs_own_transaction_and_for_nothing_older_than_now() -> None:
    async def scenario() -> None:
        world = World()
        await world.lock()
        await world.enroll_cohort(1)
        world.go_to(WINDOW_DAY)
        asked = []
        original = world.tutoring.sessions

        async def watching(tx, learner_id, since):
            asked.append((hasattr(tx, "read"), learner_id, since))
            return await original(tx, learner_id, since)

        world.tutoring.sessions = watching
        await world.window.run_for(person(1))
        assert [(first, who) for first, who, _ in asked] == [(True, person(1))] * 2  # once to end, once to confirm: both in the transaction that holds the lock
        assert asked[0][2] == WINDOW_DAY and asked[1][2] == WINDOW_DAY  # `since` is the time the job read: it asks for the lessons that are open

    run(scenario())


# --- the decision ---------------------------------------------------------------------------------------------------------------------


def test_issuing_the_same_decision_again_gives_the_decision_that_stands_and_a_decision_whose_snapshot_is_gone_does_not_verify() -> None:
    async def scenario() -> None:
        world = World()
        await run_pilot(world)
        snapshot = await world.decisions.freeze()
        word = owner(OwnerAction.ISSUE_DECISION, "owner-msg-9")
        first = await world.decisions.issue(snapshot.hash, word)
        assert isinstance(first, D.Decision) and first.snapshot_hash == snapshot.hash
        again = await world.decisions.issue(snapshot.hash, word)
        assert again == first and isinstance(again, D.Decision)  # a repeat is the decision that stands, not nothing
        assert await world.decisions.verify() is True
        world.store.snapshots.clear()  # the snapshot that the decision names can no longer be read
        assert await world.decisions.verify() is False  # recomputation needs it: false, and not an error
        assert await world.decisions.issue(snapshot.hash, word) == Rejection("unknown_snapshot", "no snapshot has this name")

    run(scenario())
