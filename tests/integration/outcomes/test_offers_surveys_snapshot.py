"""The offer's and the survey's services, and the outcomes-owned rows of the snapshot (specs/008-outcomes FR-OUT-6, FR-OUT-8, FR-OUT-12, OUT-D12). Nothing
here makes, sends or charges an offer: the service keeps the records of what was done on the owner's word."""

from __future__ import annotations

from datetime import timedelta

from socratic_ai_tutor.outcomes.domain import assessment as A
from socratic_ai_tutor.outcomes.domain import offer as O
from socratic_ai_tutor.outcomes.domain import survey as S
from socratic_ai_tutor.outcomes.domain.owner import OwnerAction
from socratic_ai_tutor.outcomes.domain.schedule import AssessmentKind
from socratic_ai_tutor.outcomes.domain.snapshot import Snapshot
from socratic_ai_tutor.shared.result import Rejection
from tests.integration.outcomes.harness import DELAYED_DAY, PRE_DAY, World, child, delayed_ready, ready, run, sit
from tests.property.outcomes.strategies import owner

OFFER, IMPORT = owner(OwnerAction.RECORD_OFFER, "owner-msg-5"), owner(OwnerAction.IMPORT_ACCEPTANCE, "owner-msg-6")
END = {"satisfaction": 5, "would_continue": True, "recommend": 10, "price_too_cheap": 2000, "price_cheap": 5000, "price_expensive": 15000,
       "price_too_expensive": 30000, "outside_exposure": False, "open_feedback": "a private remark"}


async def completed_family(world: World) -> None:
    """Child 1 completes the pilot (the delay window opens and the enrollment completes with the delayed test); child 2 does not."""
    session = await delayed_ready(world)
    for _ in session.items:
        world.clock.advance(10)
        await world.assessment.prompt(child(1), session.session_id)
        await world.assessment.respond(child(1), session.session_id, outcome=A.Outcome.NO_RESPONSE)
    await world.assessment.end(child(1), session.session_id)


def test_an_offer_is_recorded_only_for_a_completing_family_and_only_on_the_owners_word() -> None:
    async def scenario() -> None:
        world = World()
        await completed_family(world)
        refusal = Rejection("not_a_completing_family", "the offer goes to a family that completed the pilot")
        assert await world.offers.record_offer(child(2), "terms-1", OFFER) == refusal  # still in the pilot
        assert await world.offers.record_offer("child-stranger", "terms-1", OFFER) == refusal
        assert await world.offers.record_offer(child(1), "terms-1", None) == Rejection(
            "owner_word_required", "an offer to families runs only on the owner's word")
        assert await world.offers.record_offer("not an id", "terms-1", OFFER) == Rejection("invalid_request", "the request is malformed")
        assert await world.offers.record_offer(child(1), "terms 1", OFFER) == Rejection("invalid_request", "the request is malformed")
        assert await world.offers.offer_of(child(1)) is None  # nothing was recorded by a refusal
        offer = await world.offers.record_offer(child(1), "terms-1", OFFER)
        assert isinstance(offer, O.Offer) and offer.made_at == world.clock.now() and offer.closes_at == offer.made_at + timedelta(days=7)
        assert offer.terms_ref == "terms-1" and offer.owner_ref == "owner-msg-5"  # the wording and the price are the owner's, kept by reference
        assert await world.offers.record_offer(child(1), "terms-1", OFFER) == offer  # a repeat

    run(scenario())


def test_the_acceptance_import_counts_inside_the_window_and_the_service_expires_the_rest() -> None:
    async def scenario() -> None:
        world = World()
        await completed_family(world)
        await world.offers.record_offer(child(1), "terms-1", OFFER)
        made = world.clock.now()
        late = await world.offers.import_acceptance(child(1), "billing-9", made + timedelta(days=8), IMPORT)
        assert late == Rejection("window_closed", "the offer's seven days are over")
        assert await world.offers.import_acceptance(child(1), "billing-9", made + timedelta(days=2), None) == Rejection(
            "owner_word_required", "importing what the billing recorded runs only on the owner's word")
        assert await world.offers.import_acceptance(child(1), "billing 9", made, IMPORT) == Rejection("invalid_request", "the request is malformed")
        assert await world.offers.import_acceptance(child(2), "billing-9", made, IMPORT) == Rejection("no_offer", "no offer was made to this child")
        assert await world.offers.expire_due() == ()  # the window is still open
        world.clock.advance(7 * 86400 + 1)
        assert await world.offers.expire_due() == (child(1),)
        assert (await world.offers.offer_of(child(1))).status is O.OfferStatus.EXPIRED
        assert await world.offers.expire_due() == ()  # nothing to close twice
        assert await world.offers.import_acceptance(child(1), "billing-9", made + timedelta(days=2), IMPORT) == Rejection(
            "already_resolved", "the offer is resolved")

    run(scenario())


def test_an_acceptance_and_a_decline_are_kept_and_reach_the_snapshot_as_rows_of_the_participant() -> None:
    async def scenario() -> None:
        world = World()
        await completed_family(world)
        await world.offers.record_offer(child(1), "terms-1", OFFER)
        accepted = await world.offers.import_acceptance(child(1), "billing-1", world.clock.now() + timedelta(days=1), IMPORT)
        assert accepted.status is O.OfferStatus.ACCEPTED and accepted.billing_ref == "billing-1"
        snapshot = await world.exporter.export()
        assert [(o.outcome, o.accepted_within_window) for o in snapshot.tables.offers] == [("accepted", True)]
        assert snapshot.tables.offers[0].participant_key == (await world.register()).of(child(1)).participant_key
        assert await world.offers.import_decline(child(1), world.clock.now(), IMPORT) == Rejection("already_resolved", "the offer is resolved")

    run(scenario())


def test_an_import_for_a_malformed_child_or_without_the_owners_word_is_refused_and_writes_nothing() -> None:
    async def scenario() -> None:
        world = World()
        await completed_family(world)
        await world.offers.record_offer(child(1), "terms-1", OFFER)
        invalid = Rejection("invalid_request", "the request is malformed")
        assert await world.offers.import_acceptance("not an id", "billing-1", world.clock.now(), IMPORT) == invalid
        assert await world.offers.import_decline("not an id", world.clock.now(), IMPORT) == invalid
        assert await world.offers.import_decline(child(1), world.clock.now(), None) == Rejection(
            "owner_word_required", "importing what the billing recorded runs only on the owner's word")
        assert await world.offers.import_decline(child(2), world.clock.now(), IMPORT) == Rejection("no_offer", "no offer was made to this child")
        assert (await world.offers.offer_of(child(1))).status is O.OfferStatus.OPEN  # nothing was imported

    run(scenario())


def test_a_survey_is_taken_from_a_family_of_the_pilot_with_research_consent_once() -> None:
    async def scenario() -> None:
        world = World()
        await ready(world)
        first = await world.surveys.submit(child(1), "end", END)
        assert isinstance(first, S.SurveySubmitted) and first.instrument_id == "end" and dict(first.answers)["satisfaction"] == 5
        assert await world.surveys.submit(child(1), "end", END) == first  # a double click
        assert (await world.surveys.submit(child(1), "end", {**END, "satisfaction": 4})).code == "already_submitted"
        assert (await world.surveys.submit(child(1), "midway", END)).code == "unknown_instrument"
        assert (await world.surveys.submit(child(2), "end", {"satisfaction": 9})).code == "answers_invalid"
        assert await world.surveys.submit("child-stranger", "end", END) == Rejection(
            "not_enrolled", "only a family of the pilot answers its surveys")
        assert (await world.surveys.submit("not an id", "end", END)).code == "invalid_request"
        world.gate.set(child(2), scopes=frozenset({"core"}))
        assert await world.surveys.submit(child(2), "end", END) == Rejection(
            "research_consent_missing", "consent with the core and research scopes is required")
        world.gate.set(child(2))
        await world.enrollment.withdraw(child(2), "guardian")
        assert await world.surveys.submit(child(2), "end", END) == Rejection(
            "not_enrolled", "only a family of the pilot answers its surveys")  # a family that left answers nothing more

    run(scenario())


def test_the_snapshot_holds_the_scored_rows_of_each_participant_with_the_condition_each_word_was_in() -> None:
    async def scenario() -> None:
        world = World()
        await ready(world)  # child 1 is taught A, child 2 is taught B
        world.go_to(PRE_DAY)
        await sit(world, child(1), AssessmentKind.PRE, answers=lambda item: "right")
        await sit(world, child(2), AssessmentKind.PRE, answers=lambda item: "wrong")
        await world.surveys.submit(child(1), "end", END)
        world.go_to(DELAYED_DAY)
        snapshot = await world.exporter.export()
        assert isinstance(snapshot, Snapshot) and snapshot.verify()
        keys = {e.child_id: e.participant_key for e in (await world.register()).enrollments}
        rows = snapshot.tables.assessments
        assert len(rows) == 2 * 18 and {r.participant_key for r in rows} == set(keys.values()) and {r.test for r in rows} == {"pre"}
        mine = [r for r in rows if r.participant_key == keys[child(1)]]
        taught = {w.item_id for w in world.content.word_sets.a}  # child 1 is taught set A
        assert all(r.condition == ("taught" if r.word in taught else "held_out") for r in mine)
        assert [r.correct for r in mine] == [True] * 18 and not any(r.correct for r in rows if r.participant_key == keys[child(2)])
        assert sorted(r.item_index for r in mine) == list(range(18)) and {r.item_type for r in mine} == {"receptive", "expressive"}
        assert [(s.participant_key, s.instrument_id, s.satisfaction, s.outside_exposure) for s in snapshot.tables.surveys] == [(keys[child(1)], "end", 5, False)]
        assert snapshot.tables.surveys[0].prices == (2000, 5000, 15000, 30000)
        assert [(e.arm, e.status) for e in snapshot.tables.enrollments] == [("A", "active"), ("B", "active")]
        assert (await world.exporter.export()).hash == snapshot.hash  # the same data, the same name

    run(scenario())
