"""The offer's and the survey's services, and the outcomes-owned rows of the snapshot (specs/008-outcomes FR-OUT-6, FR-OUT-8, FR-OUT-12, OUT-D12). Nothing
here makes, sends or charges an offer: the service keeps the records of what was done on the owner's word, and since 2026-12-03 no endpoint reads them
(the offer is dormant: SC-OUT-11 is withdrawn) and no survey asks about a price."""

from __future__ import annotations

import dataclasses
import json
from datetime import timedelta
from fractions import Fraction

from socratic_ai_tutor.outcomes.domain import assessment as A
from socratic_ai_tutor.outcomes.domain import offer as O
from socratic_ai_tutor.outcomes.domain import survey as S
from socratic_ai_tutor.outcomes.domain.canonical import to_jsonable
from socratic_ai_tutor.outcomes.domain.owner import OwnerAction
from socratic_ai_tutor.outcomes.domain.rows import SurveyRow
from socratic_ai_tutor.outcomes.domain.schedule import AssessmentKind
from socratic_ai_tutor.outcomes.domain.snapshot import Snapshot
from socratic_ai_tutor.shared.result import Rejection
from tests.integration.outcomes.harness import DELAYED_DAY, PRE_DAY, World, delayed_ready, person, ready, run, sit
from tests.property.outcomes.strategies import owner

OFFER, IMPORT = owner(OwnerAction.RECORD_OFFER, "owner-msg-5"), owner(OwnerAction.IMPORT_ACCEPTANCE, "owner-msg-6")
END = {"satisfaction": 5, "would_continue": True, "recommend": 10, "outside_exposure": False, "open_feedback": "a private remark"}


async def completed_learner(world: World) -> None:
    """Learner 1 completes the pilot (the delay window opens and the enrollment completes with the delayed test); learner 2 does not."""
    session = await delayed_ready(world)
    for _ in session.items:
        world.clock.advance(10)
        await world.assessment.prompt(person(1), session.session_id)
        await world.assessment.respond(person(1), session.session_id, outcome=A.Outcome.NO_RESPONSE)
    await world.assessment.end(person(1), session.session_id)


def test_an_offer_is_recorded_only_for_a_completing_learner_and_only_on_the_owners_word() -> None:
    async def scenario() -> None:
        world = World()
        await completed_learner(world)
        refusal = Rejection("not_a_completing_learner", "the offer goes to a learner that completed the pilot")
        assert await world.offers.record_offer(person(2), "terms-1", OFFER) == refusal  # still in the pilot
        assert await world.offers.record_offer("learner-stranger", "terms-1", OFFER) == refusal
        assert await world.offers.record_offer(person(1), "terms-1", None) == Rejection(
            "owner_word_required", "an offer to a learner runs only on the owner's word")
        assert await world.offers.record_offer("not an id", "terms-1", OFFER) == Rejection("invalid_request", "the request is malformed")
        assert await world.offers.record_offer(person(1), "terms 1", OFFER) == Rejection("invalid_request", "the request is malformed")
        assert await world.offers.offer_of(person(1)) is None  # nothing was recorded by a refusal
        offer = await world.offers.record_offer(person(1), "terms-1", OFFER)
        assert isinstance(offer, O.Offer) and offer.made_at == world.clock.now() and offer.closes_at == offer.made_at + timedelta(days=7)
        assert offer.terms_ref == "terms-1" and offer.owner_ref == "owner-msg-5"  # the wording and the price are the owner's, kept by reference
        assert await world.offers.record_offer(person(1), "terms-1", OFFER) == offer  # a repeat

    run(scenario())


def test_the_acceptance_import_counts_inside_the_window_and_the_service_expires_the_rest() -> None:
    async def scenario() -> None:
        world = World()
        await completed_learner(world)
        await world.offers.record_offer(person(1), "terms-1", OFFER)
        made = world.clock.now()
        late = await world.offers.import_acceptance(person(1), "billing-9", made + timedelta(days=8), IMPORT)
        assert late == Rejection("window_closed", "the offer's seven days are over")
        assert await world.offers.import_acceptance(person(1), "billing-9", made + timedelta(days=2), None) == Rejection(
            "owner_word_required", "importing what the billing recorded runs only on the owner's word")
        assert await world.offers.import_acceptance(person(1), "billing 9", made, IMPORT) == Rejection("invalid_request", "the request is malformed")
        assert await world.offers.import_acceptance(person(2), "billing-9", made, IMPORT) == Rejection("no_offer", "no offer was made to this learner")
        assert await world.offers.expire_due() == ()  # the window is still open
        world.clock.advance(7 * 86400 + 1)
        assert await world.offers.expire_due() == (person(1),)
        assert (await world.offers.offer_of(person(1))).status is O.OfferStatus.EXPIRED
        assert await world.offers.expire_due() == ()  # nothing to close twice
        assert await world.offers.import_acceptance(person(1), "billing-9", made + timedelta(days=2), IMPORT) == Rejection(
            "already_resolved", "the offer is resolved")

    run(scenario())


def test_an_acceptance_and_a_decline_are_kept_and_reach_the_snapshot_as_rows_of_the_participant() -> None:
    async def scenario() -> None:
        world = World()
        await completed_learner(world)
        await world.offers.record_offer(person(1), "terms-1", OFFER)
        accepted = await world.offers.import_acceptance(person(1), "billing-1", world.clock.now() + timedelta(days=1), IMPORT)
        assert accepted.status is O.OfferStatus.ACCEPTED and accepted.billing_ref == "billing-1"
        snapshot = await world.exporter.export()
        assert [(o.outcome, o.accepted_within_window) for o in snapshot.tables.offers] == [("accepted", True)]
        assert snapshot.tables.offers[0].participant_key == (await world.register()).of(person(1)).participant_key
        assert await world.offers.import_decline(person(1), world.clock.now(), IMPORT) == Rejection("already_resolved", "the offer is resolved")

    run(scenario())


def test_an_import_for_a_malformed_learner_or_without_the_owners_word_is_refused_and_writes_nothing() -> None:
    async def scenario() -> None:
        world = World()
        await completed_learner(world)
        await world.offers.record_offer(person(1), "terms-1", OFFER)
        invalid = Rejection("invalid_request", "the request is malformed")
        assert await world.offers.import_acceptance("not an id", "billing-1", world.clock.now(), IMPORT) == invalid
        assert await world.offers.import_decline("not an id", world.clock.now(), IMPORT) == invalid
        assert await world.offers.import_decline(person(1), world.clock.now(), None) == Rejection(
            "owner_word_required", "importing what the billing recorded runs only on the owner's word")
        assert await world.offers.import_decline(person(2), world.clock.now(), IMPORT) == Rejection("no_offer", "no offer was made to this learner")
        assert (await world.offers.offer_of(person(1))).status is O.OfferStatus.OPEN  # nothing was imported

    run(scenario())


def test_the_pilot_as_it_runs_makes_no_offer_and_the_snapshot_has_no_offer_row() -> None:
    """The offer is dormant (OUT-D12): a learner who completes the pilot is offered nothing, and no service of the pilot calls the offer's."""
    async def scenario() -> None:
        world = World()
        await completed_learner(world)
        assert await world.offers.offer_of(person(1)) is None and await world.offers.expire_due() == ()
        snapshot = await world.exporter.export()
        assert snapshot.tables.offers == () and not [name for name in world.store.logs if name.startswith("offer:")]

    run(scenario())


def test_a_survey_is_taken_from_a_learner_of_the_pilot_with_research_consent_once() -> None:
    async def scenario() -> None:
        world = World()
        await ready(world)
        first = await world.surveys.submit(person(1), "end", END)
        assert isinstance(first, S.SurveySubmitted) and first.instrument_id == "end" and dict(first.answers)["satisfaction"] == 5
        assert await world.surveys.submit(person(1), "end", END) == first  # a double click
        assert (await world.surveys.submit(person(1), "end", {**END, "satisfaction": 4})).code == "already_submitted"
        assert (await world.surveys.submit(person(1), "midway", END)).code == "unknown_instrument"
        assert (await world.surveys.submit(person(2), "end", {"satisfaction": 9})).code == "answers_invalid"
        assert await world.surveys.submit("learner-stranger", "end", END) == Rejection(
            "not_enrolled", "only a learner of the pilot answers its surveys")
        assert (await world.surveys.submit("not an id", "end", END)).code == "invalid_request"
        world.gate.set(person(2), scopes=frozenset({"core"}))
        assert await world.surveys.submit(person(2), "end", END) == Rejection(
            "research_consent_missing", "consent with the core and research scopes is required")
        world.gate.set(person(2))
        await world.enrollment.withdraw(person(2), "learner_stopped")
        assert await world.surveys.submit(person(2), "end", END) == Rejection(
            "not_enrolled", "only a learner of the pilot answers its surveys")  # a learner who left answers nothing more

    run(scenario())


def test_no_survey_asks_about_a_price_and_an_answer_to_one_is_refused() -> None:
    async def scenario() -> None:
        world = World()
        await ready(world)
        for question in ("price_too_cheap", "price_cheap", "price_expensive", "price_too_expensive", "willingness_to_pay"):
            refused = await world.surveys.submit(person(1), "end", {**END, question: 5000})
            assert refused == Rejection("answers_invalid", "unknown_question"), question
        assert await world.surveys.submit(person(1), "week1", {"satisfaction": 4, "would_continue": False, "price_cheap": 5000}) == Rejection(
            "answers_invalid", "unknown_question")
        assert not [name for name in world.store.logs if name.startswith("survey:")]  # a refusal writes nothing
        assert not any("price" in q.qid or "pay" in q.qid for instrument in S.INSTRUMENTS.values() for q in instrument.questions)

    run(scenario())


def test_the_snapshot_holds_the_scored_rows_of_each_participant_with_the_condition_each_claim_was_in() -> None:
    async def scenario() -> None:
        world = World()
        await ready(world)  # learner 1 is taught A, learner 2 is taught B
        world.go_to(PRE_DAY)
        await sit(world, person(1), AssessmentKind.PRE, answers=lambda item: "right")
        await sit(world, person(2), AssessmentKind.PRE, answers=lambda item: "wrong")
        await world.surveys.submit(person(1), "end", END)
        world.go_to(DELAYED_DAY)
        snapshot = await world.exporter.export()
        assert isinstance(snapshot, Snapshot) and snapshot.verify()
        participants = {e.learner_id: e.participant_key for e in (await world.register()).enrollments}
        rows = snapshot.tables.assessments
        assert len(rows) == 2 * 18 and {r.participant_key for r in rows} == set(participants.values()) and {r.test for r in rows} == {"pre"}
        mine = [r for r in rows if r.participant_key == participants[person(1)]]
        taught = {claim.key.label for claim in world.content.item_sets.a}  # learner 1 is taught set A
        assert all(r.condition == ("taught" if r.claim in taught else "held_out") for r in mine)
        assert [r.score for r in mine] == [Fraction(1)] * 18 and not any(r.score for r in rows if r.participant_key == participants[person(2)])
        assert sorted(r.item_index for r in mine) == list(range(18)) and {r.format for r in mine} == {"choice", "explain"}
        assert {r.claim for r in mine} == {claim.key.label for claim in (*world.content.item_sets.a, *world.content.item_sets.b)}
        assert [(s.participant_key, s.instrument_id, s.satisfaction, s.outside_exposure) for s in snapshot.tables.surveys] == [
            (participants[person(1)], "end", 5, False)]
        assert {f.name for f in dataclasses.fields(SurveyRow)} == {
            "participant_key", "instrument_id", "satisfaction", "would_continue", "recommend", "outside_exposure"}  # no price, no open answer
        assert "a private remark" not in json.dumps(to_jsonable(snapshot.tables))
        assert [(e.arm, e.status) for e in snapshot.tables.enrollments] == [("A", "active"), ("B", "active")]
        assert (await world.exporter.export()).hash == snapshot.hash  # the same data, the same name

    run(scenario())
