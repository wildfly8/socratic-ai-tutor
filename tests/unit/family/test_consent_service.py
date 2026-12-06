"""The consent flow: what is offered, and the grant, update, revocation and deletion (FR-FAM-2, FR-FAM-8, FR-FAM-9)."""

from __future__ import annotations

from dataclasses import replace

import pytest

from socratic_ai_tutor.family.application.consent import (
    BandRules,
    ConsentDone,
    ConsentOffer,
    ConsentPolicy,
    ConsentRequest,
    DisclosureItem,
)
from socratic_ai_tutor.family.application.ports import ConsentRecord, ReconsentRequest, SelfConsentRequest, VerificationRequest
from socratic_ai_tutor.family.application.refusal import Refused
from socratic_ai_tutor.family.contracts import TOPIC_CONSENT, TOPIC_DELETION, ConsentChanged, LearnerDeleted, RegistryRow
from socratic_ai_tutor.family.domain.band import AgeBand, PartyKind
from socratic_ai_tutor.family.domain.learner_gate import Consent, SetSafetyBlock
from socratic_ai_tutor.shared.scope import GuardianScope, LearnerScope
from tests.fixtures.family.world import CORE_ENTRIES, LEARNER, SHOWN, SPEECH, SPEECH_MOVED, VISION, World

CORE = frozenset({"core"})


def ready(world: World | None = None) -> tuple[World, GuardianScope]:
    world = world or World()
    world.new_learner()
    return world, GuardianScope("guardian-synthetic-1", frozenset({LEARNER}))


# --- the offer ---------------------------------------------------------------------------------------------------------


def test_the_offer_lists_every_processor_the_scopes_need_and_the_notice_version() -> None:
    world = World()
    offer = world.consent.offer(CORE)
    assert offer.ai_notice_version == "ai-notice-v1" and offer.required == SHOWN
    assert {item.entry_hash for item in offer.items} == SHOWN and len(offer.items) == 4  # the model, the audio platform, the speech and the notification provider
    speech = next(item for item in offer.items if item.processor == "Speech platform (open)")
    assert speech == DisclosureItem(SPEECH.hash, "Speech platform (open)", "Vendor Inc.", "region-a", SPEECH.purpose,
                                   SPEECH.data_categories, frozenset({"core"}), SPEECH.retention)
    assert speech.retention.startswith("draft:")  # the retention is on the screen with the rest (FR-FAM-8)
    assert all(item.retention for item in offer.items)


def test_the_offer_for_other_scopes_lists_their_processors_only() -> None:
    world = World()
    assert world.consent.offer(frozenset({"audio"})) == ConsentOffer("ai-notice-v1", frozenset(), ())
    offer = world.consent.offer(frozenset({"core", "vision"}))
    assert offer.required == SHOWN | {VISION.hash} and len(offer.items) == 5


def test_the_offer_leaves_out_a_processor_that_is_retired() -> None:
    world = World()
    world.registry.retire(SPEECH.hash)
    offer = world.consent.offer(CORE)
    assert offer.required == SHOWN - {SPEECH.hash} and SPEECH.processor not in [i.processor for i in offer.items]
    assert sorted(i.processor for i in offer.items) == sorted(e.processor for e in CORE_ENTRIES if e is not SPEECH)


# --- the grant ---------------------------------------------------------------------------------------------------------


def test_a_verified_guardian_grants_consent_with_the_disclosure_they_accepted() -> None:
    world, scope = ready()
    outcome = world.consent.grant(scope, LEARNER, world.request(frozenset({"core", "audio"})))
    assert outcome == ConsentDone(LEARNER, 1, "granted")
    gate = world.gate()
    assert (gate.consent, gate.scopes, gate.vpc_ref, gate.disclosure, gate.epoch) == (
        Consent.GRANTED, frozenset({"core", "audio"}), "vpc-synthetic-1", SHOWN, 1)
    assert world.verifier.requests == [VerificationRequest("guardian-synthetic-1", LEARNER, "form-synthetic-1",
                                                           frozenset({"core", "audio"}))]
    (record,) = world.records(LEARNER)
    assert record == ConsentRecord(LEARNER, 1, "granted", "guardian", "guardian-synthetic-1", world.clock.now(),
                                   frozenset({"core", "audio"}), SHOWN, "vpc-synthetic-1", "ai-notice-v1", False)
    assert [(row.topic, row.payload) for row in world.outbox.pending()] == [(TOPIC_CONSENT, ConsentChanged(LEARNER, 1, "granted"))]


def test_the_research_scope_needs_the_learners_assent_and_it_is_recorded() -> None:
    world, scope = ready()
    assert world.consent.grant(scope, LEARNER, world.request(frozenset({"core", "research"}))) == Refused("research-assent-required")
    assert world.gate().consent is Consent.NONE and world.verifier.requests == []
    outcome = world.consent.grant(scope, LEARNER, world.request(frozenset({"core", "research"}), research_assent=True))
    assert outcome == ConsentDone(LEARNER, 1, "granted")
    assert world.records(LEARNER)[0].research_assent is True


def test_a_guardian_who_was_not_shown_the_current_notice_cannot_consent() -> None:
    world, scope = ready()
    stale = ConsentRequest(CORE, SHOWN, "ai-notice-v0", "form-synthetic-1")
    assert world.consent.grant(scope, LEARNER, stale) == Refused("ai-notice-not-shown")
    assert world.verifier.requests == [] and world.gate().consent is Consent.NONE
    world.notices.version = "ai-notice-v2"
    assert world.consent.grant(scope, LEARNER, world.request()) == ConsentDone(LEARNER, 1, "granted")


def test_a_guardian_cannot_consent_for_another_familys_learner() -> None:
    world, _ = ready()
    stranger = GuardianScope("guardian-synthetic-2", frozenset({"learner-synthetic-2"}))
    assert world.consent.grant(stranger, LEARNER, world.request()) == Refused("not-your-learner")
    assert world.verifier.requests == [] and world.gate().consent is Consent.NONE


def test_vision_is_not_offered_until_the_deployments_gate_is_open() -> None:
    world, scope = ready()
    request = world.request(frozenset({"core", "vision"}), disclosure=SHOWN | {VISION.hash})
    assert world.consent.grant(scope, LEARNER, request) == Refused("scope-not-offered")
    assert world.verifier.requests == []
    open_world, scope = ready(World(policy=ConsentPolicy(vision_gate_open=True)))
    assert open_world.consent.grant(scope, LEARNER, request) == ConsentDone(LEARNER, 1, "granted")
    assert open_world.gate().scopes == frozenset({"core", "vision"})


def test_every_scope_the_pilot_offers_can_be_consented_to_at_once() -> None:
    world, scope = ready()
    everything = world.request(frozenset({"core", "audio", "research"}), research_assent=True)
    assert world.consent.grant(scope, LEARNER, everything) == ConsentDone(LEARNER, 1, "granted")
    assert world.gate().scopes == frozenset({"core", "audio", "research"})


def test_an_unknown_scope_is_not_offered() -> None:
    world, scope = ready()
    request = ConsentRequest(frozenset({"core", "camera"}), SHOWN, "ai-notice-v1", "form-synthetic-1")
    assert world.consent.grant(scope, LEARNER, request) == Refused("scope-not-offered")


def test_a_disclosure_that_is_not_made_of_entry_hashes_is_refused_before_anything_is_verified() -> None:
    world, scope = ready()
    junk = ConsentRequest(CORE, frozenset({"has space"}), "ai-notice-v1", "form-synthetic-1")
    assert world.consent.grant(scope, LEARNER, junk) == Refused("invalid-request")
    assert world.verifier.requests == [] and world.gate().consent is Consent.NONE
    world.consent.grant(scope, LEARNER, world.request())
    assert world.consent.update(scope, LEARNER, junk) == Refused("invalid-request") and world.gate().epoch == 1
    assert world.consent.update(scope, LEARNER, ConsentRequest(CORE, frozenset({""}), "ai-notice-v1")) == Refused("invalid-request")


def test_a_verification_that_answers_with_no_usable_reference_gives_no_consent() -> None:
    from socratic_ai_tutor.family.application.ports import Verified

    world, scope = ready()
    world.consent._verifier = type("Odd", (), {"verify": lambda self, request: Verified("has space", "signed-form")})()
    assert world.consent.grant(scope, LEARNER, world.request()) == Refused("not-verified", "invalid-reference")
    assert world.gate().consent is Consent.NONE and world.records(LEARNER) == ()


def test_the_prechecks_are_made_in_order() -> None:
    world, scope = ready()
    stranger = GuardianScope("guardian-synthetic-2", frozenset())
    everything = ConsentRequest(frozenset({"core", "vision", "research"}), SHOWN, "old", "form-synthetic-1")
    assert world.consent.grant(stranger, LEARNER, everything) == Refused("not-your-learner")
    assert world.consent.grant(scope, LEARNER, everything) == Refused("scope-not-offered")
    no_vision = ConsentRequest(frozenset({"core", "research"}), SHOWN, "old", "form-synthetic-1")
    assert world.consent.grant(scope, LEARNER, no_vision) == Refused("ai-notice-not-shown")
    assert world.consent.grant(scope, LEARNER, ConsentRequest(frozenset({"core", "research"}), SHOWN, "ai-notice-v1",
                                                            "form-synthetic-1")) == Refused("research-assent-required")


def test_a_form_that_cannot_be_verified_gives_no_consent() -> None:
    world, scope = ready()
    outcome = world.consent.grant(scope, LEARNER, world.request(evidence="form-synthetic-9"))
    assert outcome == Refused("not-verified", "unknown-form")
    assert world.gate().consent is Consent.NONE and world.records(LEARNER) == ()
    assert world.outbox.pending() == ()


def test_the_verification_is_made_before_any_lock_is_taken() -> None:
    world, scope = ready()
    seen = []

    class Probe(type(world.verifier)):
        def verify(self, request):
            with world.db.begin(0) as tx:  # a transaction that holds the gate row would make this wait
                world.gate_rows.read_exclusive(tx, LEARNER)
                seen.append("free")
            return super().verify(request)

    world.consent._verifier = Probe()
    assert world.consent.grant(scope, LEARNER, world.request()) == ConsentDone(LEARNER, 1, "granted")
    assert seen == ["free"]


@pytest.mark.parametrize(
    ("request_args", "code"),
    [
        (dict(scopes=frozenset({"audio"})), "core-scope-required"),
        (dict(disclosure=frozenset({SPEECH.hash})), "disclosure-incomplete"),
        (dict(disclosure=frozenset()), "disclosure-incomplete"),
    ],
)
def test_the_gates_own_rules_refuse_what_the_flow_let_through(request_args, code) -> None:
    world, scope = ready()
    scopes = request_args.get("scopes", CORE)
    request = world.request(scopes, disclosure=request_args.get("disclosure"))
    assert world.consent.grant(scope, LEARNER, request) == Refused(code)
    assert world.gate().consent is Consent.NONE and world.records(LEARNER) == ()


def test_a_second_grant_is_refused_and_a_learner_without_a_gate_is_unknown() -> None:
    world, scope = ready()
    assert isinstance(world.consent.grant(scope, LEARNER, world.request()), ConsentDone)
    assert world.consent.grant(scope, LEARNER, world.request()) == Refused("consent-already-granted")
    assert len(world.records(LEARNER)) == 1
    nobody = GuardianScope("guardian-synthetic-1", frozenset({"learner-synthetic-9"}))
    assert world.consent.grant(nobody, "learner-synthetic-9", world.request()) == Refused("unknown-learner")


# --- the update --------------------------------------------------------------------------------------------------------


def test_an_update_changes_the_scopes_and_the_epoch_and_answers_a_reconsent_request() -> None:
    world, scope = ready()
    world.consent.grant(scope, LEARNER, world.request())
    with world.db.begin() as tx:
        world.reconsent_rows.put(tx, ReconsentRequest(LEARNER, frozenset({"h"}), world.clock.now()))
    outcome = world.consent.update(scope, LEARNER, world.request(frozenset({"core", "audio"}), evidence=""))
    assert outcome == ConsentDone(LEARNER, 2, "updated")
    assert world.gate().scopes == frozenset({"core", "audio"}) and world.gate().vpc_ref == "vpc-synthetic-1"
    assert world.reconsent_request(LEARNER) is None
    assert world.verifier.requests[-1].scopes == CORE  # an update asks the verifier for nothing
    assert len(world.verifier.requests) == 1
    update = world.records(LEARNER)[1]
    assert (update.kind, update.epoch, update.notice_version, update.research_assent) == ("updated", 2, "ai-notice-v1", False)
    assert (update.scopes, update.disclosure, update.vpc_ref) == (frozenset({"core", "audio"}), SHOWN, "vpc-synthetic-1")
    world.consent.update(scope, LEARNER, world.request(frozenset({"core", "research"}), research_assent=True))
    assert world.records(LEARNER)[2].research_assent is True


def test_an_update_is_refused_without_consent_and_with_the_same_prechecks() -> None:
    world, scope = ready()
    assert world.consent.update(scope, LEARNER, world.request()) == Refused("consent-not-granted")
    world.consent.grant(scope, LEARNER, world.request())
    assert world.consent.update(scope, LEARNER, ConsentRequest(CORE, SHOWN, "old")) == Refused("ai-notice-not-shown")
    assert world.consent.update(GuardianScope("g", frozenset()), LEARNER, world.request()) == Refused("not-your-learner")
    assert world.consent.update(scope, LEARNER, world.request(frozenset({"core", "vision"}))) == Refused("scope-not-offered")
    assert world.consent.update(scope, LEARNER, world.request(frozenset({"audio"}))) == Refused("core-scope-required")
    assert world.consent.update(scope, LEARNER, world.request(disclosure=frozenset())) == Refused("disclosure-incomplete")
    assert world.gate().epoch == 1


def test_a_reconsent_to_a_changed_registry_covers_the_new_entry() -> None:
    world, scope = ready()
    world.consent.grant(scope, LEARNER, world.request())
    world.registry.register(RegistryRow(SPEECH_MOVED, CORE))
    world.registry.retire(SPEECH.hash)
    refused = world.consent.update(scope, LEARNER, world.request())  # the old screen: the new entry is not in it
    assert refused == Refused("disclosure-incomplete")
    offer = world.consent.offer(CORE)
    assert world.consent.update(scope, LEARNER, world.request(disclosure=offer.required)) == ConsentDone(LEARNER, 2, "updated")
    assert world.gate().disclosure == offer.required


# --- revocation and deletion -------------------------------------------------------------------------------------------


def test_a_revocation_moves_the_epoch_and_is_announced() -> None:
    world, scope = ready()
    world.consent.grant(scope, LEARNER, world.request())
    assert world.consent.revoke(scope, LEARNER) == ConsentDone(LEARNER, 2, "revoked")
    assert world.gate().consent is Consent.REVOKED
    record = world.records(LEARNER)[1]
    assert record == ConsentRecord(LEARNER, 2, "revoked", "guardian", "guardian-synthetic-1", world.clock.now(), frozenset(),
                                   frozenset(), None, None, False)
    assert world.outbox.pending()[-1].payload == ConsentChanged(LEARNER, 2, "revoked")


def test_a_revocation_is_refused_for_a_stranger_for_no_consent_and_for_no_learner() -> None:
    world, scope = ready()
    assert world.consent.revoke(scope, LEARNER) == Refused("consent-not-granted")
    assert world.consent.revoke(GuardianScope("g", frozenset()), LEARNER) == Refused("not-your-learner")
    nobody = GuardianScope("guardian-synthetic-1", frozenset({"learner-synthetic-9"}))
    assert world.consent.revoke(nobody, "learner-synthetic-9") == Refused("unknown-learner")


def test_a_revoked_consent_can_be_granted_again_with_a_fresh_verification() -> None:
    world, scope = ready()
    world.consent.grant(scope, LEARNER, world.request())
    world.consent.revoke(scope, LEARNER)
    assert world.consent.grant(scope, LEARNER, world.request(evidence="form-synthetic-2")) == ConsentDone(LEARNER, 3, "granted")
    assert world.gate().vpc_ref == "vpc-synthetic-2"


def test_a_deletion_closes_the_gate_and_announces_it_to_every_context() -> None:
    world, scope = ready()
    world.consent.grant(scope, LEARNER, world.request())
    assert world.consent.delete(scope, LEARNER) == ConsentDone(LEARNER, 2, "deleted")
    assert world.gate().consent is Consent.DELETED
    assert [(r.topic, r.payload) for r in world.outbox.pending()][1:] == [
        (TOPIC_CONSENT, ConsentChanged(LEARNER, 2, "deleted")), (TOPIC_DELETION, LearnerDeleted(LEARNER, 2))]
    assert world.records(LEARNER)[1].kind == "deleted"
    assert world.consent.delete(scope, LEARNER) == Refused("consent-deleted")
    assert world.consent.grant(scope, LEARNER, world.request()) == Refused("consent-deleted")


def test_a_deletion_is_possible_without_ever_having_consented_and_is_refused_for_a_stranger() -> None:
    world, scope = ready()
    assert world.consent.delete(GuardianScope("g", frozenset()), LEARNER) == Refused("not-your-learner")
    assert world.consent.delete(scope, LEARNER) == ConsentDone(LEARNER, 1, "deleted")


def test_a_pending_safety_block_does_not_change_what_consent_does() -> None:
    world, scope = ready()
    world.command(LEARNER, SetSafetyBlock("cause-synthetic-1"))
    assert world.consent.grant(scope, LEARNER, world.request()) == ConsentDone(LEARNER, 1, "granted")
    assert world.gate().blocks == frozenset({"cause-synthetic-1"})


def test_the_policy_allows_the_pilot_scopes_and_vision_only_when_its_gate_is_open() -> None:
    assert ConsentPolicy().allowed_scopes == frozenset({"core", "audio", "research"})
    assert ConsentPolicy(vision_gate_open=True).allowed_scopes == frozenset({"core", "audio", "research", "vision"})


def test_the_policy_has_rules_per_band_and_the_minors_assent_is_the_difference_that_FAM_D2_states() -> None:
    minor, adult = ConsentPolicy().rules_for(AgeBand.MINOR), ConsentPolicy().rules_for(AgeBand.ADULT)
    assert minor == BandRules(frozenset({"core", "audio", "research"}), research_needs_assent=True)
    assert adult == BandRules(frozenset({"core", "audio", "research"}), research_needs_assent=False)  # an adult's consent is their own
    open_gate = ConsentPolicy(vision_gate_open=True)
    assert "vision" in open_gate.rules_for(AgeBand.MINOR).scopes and "vision" in open_gate.rules_for(AgeBand.ADULT).scopes
    assert "vision" not in minor.scopes and "vision" not in adult.scopes  # closed by default, for both bands


def test_a_band_that_the_policy_does_not_offer_a_scope_is_refused_it_whoever_asks() -> None:
    """The rules of a band decide what is offered to it: a policy that takes `audio` from minors refuses a guardian's request for it
    and still lets an adult have it."""

    class NoAudioForMinors(ConsentPolicy):
        def rules_for(self, band: AgeBand) -> BandRules:
            rules = super().rules_for(band)
            return replace(rules, scopes=rules.scopes - {"audio"}) if band is AgeBand.MINOR else rules

    world = World(policy=NoAudioForMinors())
    scope, (minor,) = world.family()
    assert world.consent.grant(scope, minor, world.request(frozenset({"core", "audio"}))) == Refused("scope-not-offered")
    me = world.adult()
    session = world.self_verifier.open_session(me.learner_id)
    assert world.consent.grant(me, me.learner_id, world.request(frozenset({"core", "audio"}), evidence=session)).kind == "granted"


def test_the_research_scope_needs_a_minors_assent_and_an_adults_own_consent_is_the_assent() -> None:
    world = World()
    scope, (minor,) = world.family()
    research = frozenset({"core", "research"})
    assert world.consent.grant(scope, minor, world.request(research)) == Refused("research-assent-required")
    assert world.consent.grant(scope, minor, world.request(research, research_assent=True)) == ConsentDone(minor, 1, "granted")
    assert world.records(minor)[-1].research_assent is True
    me = world.adult()
    session = world.self_verifier.open_session(me.learner_id)
    assert world.consent.grant(me, me.learner_id, world.request(research, evidence=session)) == ConsentDone(me.learner_id, 1, "granted")
    assert world.records(me.learner_id)[-1].research_assent is True  # recorded as given: the adult consented to it themselves
    assert world.records(me.learner_id)[-1].party_kind == "self" and world.records(minor)[-1].party_kind == "guardian"


def test_a_grant_without_research_records_no_assent_for_either_band() -> None:
    world = World()
    scope, (minor,) = world.family()
    me = world.adult()
    world.consent.grant(scope, minor, world.request(frozenset({"core"}), research_assent=False))
    world.consent.grant(me, me.learner_id, world.request(frozenset({"core"}), evidence=world.self_verifier.open_session(me.learner_id)))
    assert world.records(minor)[-1].research_assent is False and world.records(me.learner_id)[-1].research_assent is False


# --- an adult's own consent (FAM-D5, FAM-D35; FAM-I1 (b)) ---------------------------------------------------------------------


def ready_adult(world: World | None = None) -> tuple[World, LearnerScope]:
    world = world or World()
    return world, world.adult()  # opened through the household service: the adult alone, no guardian


def test_an_adult_consents_for_themself_in_an_authenticated_session_and_the_record_says_so() -> None:
    world, me = ready_adult()
    session = world.self_verifier.open_session(me.learner_id)
    outcome = world.consent.grant(me, me.learner_id, world.request(frozenset({"core", "audio"}), evidence=session))
    assert outcome == ConsentDone(me.learner_id, 1, "granted")
    gate = world.gate(me.learner_id)
    assert (gate.consent, gate.basis, gate.band, gate.vpc_ref) == (Consent.GRANTED, PartyKind.SELF, AgeBand.ADULT, "vpc-self-synthetic-1")
    assert world.self_verifier.requests == [SelfConsentRequest(me.learner_id, session, frozenset({"core", "audio"}))]
    assert world.verifier.requests == []  # no guardian verification is asked of an adult
    (record,) = world.records(me.learner_id)
    assert (record.party_kind, record.party_id, record.research_assent) == ("self", me.learner_id, False)
    assert [(row.topic, row.payload) for row in world.outbox.pending()][-1] == (TOPIC_CONSENT, ConsentChanged(me.learner_id, 1, "granted"))


def test_an_adults_consent_to_research_is_their_own_assent_and_is_recorded_as_such() -> None:
    world, me = ready_adult()
    session = world.self_verifier.open_session(me.learner_id)
    request = world.request(frozenset({"core", "research"}), evidence=session)  # no separate assent: the consent is the adult's own
    assert world.consent.grant(me, me.learner_id, request) == ConsentDone(me.learner_id, 1, "granted")
    assert world.records(me.learner_id)[0].research_assent is True


def test_an_adult_updates_revokes_grants_again_and_deletes_their_own_consent() -> None:
    world, me = ready_adult()
    learner = me.learner_id
    assert world.consent.grant(me, learner, world.request(evidence=world.self_verifier.open_session(learner))) == ConsentDone(learner, 1, "granted")
    assert world.consent.update(me, learner, world.request(frozenset({"core", "audio"}), evidence="")) == ConsentDone(learner, 2, "updated")
    assert world.gate(learner).basis is PartyKind.SELF and world.gate(learner).scopes == frozenset({"core", "audio"})
    assert world.consent.revoke(me, learner) == ConsentDone(learner, 3, "revoked")
    assert world.gate(learner).basis is None
    again = world.request(evidence=world.self_verifier.open_session(learner))
    assert world.consent.grant(me, learner, again) == ConsentDone(learner, 4, "granted")
    assert world.consent.delete(me, learner) == ConsentDone(learner, 5, "deleted")
    assert [(r.kind, r.party_kind, r.party_id) for r in world.records(learner)] == [
        ("granted", "self", learner), ("updated", "self", learner), ("revoked", "self", learner), ("granted", "self", learner),
        ("deleted", "self", learner)]


def test_a_session_that_is_not_the_learners_gives_no_consent() -> None:
    world, me = ready_adult()
    someone = world.adult()
    their_session = world.self_verifier.open_session(someone.learner_id)
    assert world.consent.grant(me, me.learner_id, world.request(evidence=their_session)) == Refused("not-verified", "unknown-session")
    assert world.consent.grant(me, me.learner_id, world.request(evidence="session-never-opened")) == Refused("not-verified", "unknown-session")
    assert world.gate(me.learner_id).consent is Consent.NONE and world.records(me.learner_id) == ()
    assert world.outbox.pending() == ()


def test_an_adults_consent_is_refused_while_no_verification_of_sessions_is_configured() -> None:
    world, me = ready_adult()
    world.consent._self_verifier = None  # fail closed: a deployment that has none gives an adult no way to consent
    outcome = world.consent.grant(me, me.learner_id, world.request(evidence="session-synthetic-1"))
    assert outcome == Refused("not-verified", "no-self-verification") and world.gate(me.learner_id).consent is Consent.NONE


def test_the_adults_prechecks_are_the_minors_too() -> None:
    world, me = ready_adult()
    session = world.self_verifier.open_session(me.learner_id)
    stale = ConsentRequest(CORE, SHOWN, "ai-notice-v0", session)
    assert world.consent.grant(me, me.learner_id, stale) == Refused("ai-notice-not-shown")
    assert world.consent.grant(me, me.learner_id, world.request(frozenset({"core", "vision"}), evidence=session)) == Refused("scope-not-offered")
    assert world.consent.grant(me, me.learner_id, world.request(frozenset({"audio"}), evidence=session)) == Refused("core-scope-required")
    assert world.self_verifier.requests == [SelfConsentRequest(me.learner_id, session, frozenset({"audio"}))]  # only the gate's own rule was left
    assert world.gate(me.learner_id).consent is Consent.NONE


def test_a_guardian_cannot_consent_for_an_adult_and_a_minor_cannot_consent_for_themself() -> None:
    world, me = ready_adult()
    guardian = GuardianScope("guardian-synthetic-1", frozenset({me.learner_id}))  # no household has one; the rule is the gate's
    assert world.consent.grant(guardian, me.learner_id, world.request()) == Refused("party-not-allowed")
    assert world.verifier.requests == [] and world.gate(me.learner_id).consent is Consent.NONE
    minor_world, _ = ready()
    own = LearnerScope(LEARNER)
    session = minor_world.self_verifier.open_session(LEARNER)
    assert minor_world.consent.grant(own, LEARNER, minor_world.request(evidence=session)) == Refused("party-not-allowed")
    assert minor_world.self_verifier.requests == [] and minor_world.gate().consent is Consent.NONE
    assert minor_world.records(LEARNER) == () and minor_world.outbox.pending() == ()


def test_only_the_account_holder_updates_revokes_or_deletes_and_a_minor_cannot_withdraw_their_own_consent() -> None:
    world, scope = ready()
    world.consent.grant(scope, LEARNER, world.request())
    own = LearnerScope(LEARNER)
    assert world.consent.update(own, LEARNER, world.request(frozenset({"core", "audio"}))) == Refused("party-not-allowed")
    assert world.consent.revoke(own, LEARNER) == Refused("party-not-allowed")  # FAM-Q16: a minor cannot revoke or delete
    assert world.consent.delete(own, LEARNER) == Refused("party-not-allowed")
    assert world.gate().consent is Consent.GRANTED and world.gate().epoch == 1 and len(world.records(LEARNER)) == 1
    adult_world, me = ready_adult()
    adult_world.consent.grant(me, me.learner_id, adult_world.request(evidence=adult_world.self_verifier.open_session(me.learner_id)))
    guardian = GuardianScope("guardian-synthetic-1", frozenset({me.learner_id}))
    assert adult_world.consent.revoke(guardian, me.learner_id) == Refused("party-not-allowed")
    assert adult_world.consent.delete(guardian, me.learner_id) == Refused("party-not-allowed")
    assert adult_world.gate(me.learner_id).consent is Consent.GRANTED


def test_another_learners_scope_is_not_a_party_to_this_learners_consent() -> None:
    world, me = ready_adult()
    other = world.adult()
    assert world.consent.grant(other, me.learner_id, world.request()) == Refused("not-your-learner")
    assert world.consent.revoke(other, me.learner_id) == Refused("not-your-learner")
    assert world.consent.delete(other, me.learner_id) == Refused("not-your-learner")
    assert world.gate(me.learner_id).consent is Consent.NONE
