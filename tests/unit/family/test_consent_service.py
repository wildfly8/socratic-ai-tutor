"""The consent flow: what is offered, and the grant, update, revocation and deletion (FR-FAM-2, FR-FAM-8, FR-FAM-9)."""

from __future__ import annotations

import pytest

from arkacademy.family.application.consent import ConsentDone, ConsentOffer, ConsentPolicy, ConsentRequest, DisclosureItem
from arkacademy.family.application.ports import ConsentRecord, ReconsentRequest, VerificationRequest
from arkacademy.family.application.refusal import Refused
from arkacademy.family.contracts import TOPIC_CONSENT, TOPIC_DELETION, ChildDeleted, ConsentChanged, RegistryRow
from arkacademy.family.domain.child_gate import Consent, SetSafetyBlock
from arkacademy.shared.scope import GuardianScope
from tests.fixtures.family.world import AZURE, AZURE_MOVED, CHILD, CLAUDE, SHOWN, VISION, World

CORE = frozenset({"core"})


def ready(world: World | None = None) -> tuple[World, GuardianScope]:
    world = world or World()
    world.new_child()
    return world, GuardianScope("guardian-synthetic-1", frozenset({CHILD}))


# --- the offer ---------------------------------------------------------------------------------------------------------


def test_the_offer_lists_every_processor_the_scopes_need_and_the_notice_version() -> None:
    world = World()
    offer = world.consent.offer(CORE)
    assert offer.ai_notice_version == "ai-notice-v1" and offer.required == SHOWN
    assert {item.entry_hash for item in offer.items} == SHOWN and len(offer.items) == 2
    azure = next(item for item in offer.items if item.processor == "Azure AI Speech")
    assert azure == DisclosureItem(AZURE.hash, "Azure AI Speech", "Microsoft", "koreacentral", AZURE.purpose,
                                   AZURE.data_categories, frozenset({"core"}))


def test_the_offer_for_other_scopes_lists_their_processors_only() -> None:
    world = World()
    assert world.consent.offer(frozenset({"audio"})) == ConsentOffer("ai-notice-v1", frozenset(), ())
    offer = world.consent.offer(frozenset({"core", "vision"}))
    assert offer.required == SHOWN | {VISION.hash} and len(offer.items) == 3


def test_the_offer_leaves_out_a_processor_that_is_retired() -> None:
    world = World()
    world.registry.retire(AZURE.hash)
    offer = world.consent.offer(CORE)
    assert offer.required == {CLAUDE.hash} and [i.processor for i in offer.items] == ["Claude API"]


# --- the grant ---------------------------------------------------------------------------------------------------------


def test_a_verified_guardian_grants_consent_with_the_disclosure_they_accepted() -> None:
    world, scope = ready()
    outcome = world.consent.grant(scope, CHILD, world.request(frozenset({"core", "audio"})))
    assert outcome == ConsentDone(CHILD, 1, "granted")
    gate = world.gate()
    assert (gate.consent, gate.scopes, gate.vpc_ref, gate.disclosure, gate.epoch) == (
        Consent.GRANTED, frozenset({"core", "audio"}), "vpc-synthetic-1", SHOWN, 1)
    assert world.verifier.requests == [VerificationRequest("guardian-synthetic-1", CHILD, "form-synthetic-1",
                                                           frozenset({"core", "audio"}))]
    (record,) = world.records(CHILD)
    assert record == ConsentRecord(CHILD, 1, "granted", "guardian-synthetic-1", world.clock.now(), frozenset({"core", "audio"}),
                                   SHOWN, "vpc-synthetic-1", "ai-notice-v1", False)
    assert [(row.topic, row.payload) for row in world.outbox.pending()] == [(TOPIC_CONSENT, ConsentChanged(CHILD, 1, "granted"))]


def test_the_research_scope_needs_the_childs_assent_and_it_is_recorded() -> None:
    world, scope = ready()
    assert world.consent.grant(scope, CHILD, world.request(frozenset({"core", "research"}))) == Refused("research-assent-required")
    assert world.gate().consent is Consent.NONE and world.verifier.requests == []
    outcome = world.consent.grant(scope, CHILD, world.request(frozenset({"core", "research"}), research_assent=True))
    assert outcome == ConsentDone(CHILD, 1, "granted")
    assert world.records(CHILD)[0].research_assent is True


def test_a_guardian_who_was_not_shown_the_current_notice_cannot_consent() -> None:
    world, scope = ready()
    stale = ConsentRequest(CORE, SHOWN, "ai-notice-v0", "form-synthetic-1")
    assert world.consent.grant(scope, CHILD, stale) == Refused("ai-notice-not-shown")
    assert world.verifier.requests == [] and world.gate().consent is Consent.NONE
    world.notices.version = "ai-notice-v2"
    assert world.consent.grant(scope, CHILD, world.request()) == ConsentDone(CHILD, 1, "granted")


def test_a_guardian_cannot_consent_for_another_familys_child() -> None:
    world, _ = ready()
    stranger = GuardianScope("guardian-synthetic-2", frozenset({"child-synthetic-2"}))
    assert world.consent.grant(stranger, CHILD, world.request()) == Refused("not-your-child")
    assert world.verifier.requests == [] and world.gate().consent is Consent.NONE


def test_vision_is_not_offered_until_the_deployments_gate_is_open() -> None:
    world, scope = ready()
    request = world.request(frozenset({"core", "vision"}), disclosure=SHOWN | {VISION.hash})
    assert world.consent.grant(scope, CHILD, request) == Refused("scope-not-offered")
    assert world.verifier.requests == []
    open_world, scope = ready(World(policy=ConsentPolicy(vision_gate_open=True)))
    assert open_world.consent.grant(scope, CHILD, request) == ConsentDone(CHILD, 1, "granted")
    assert open_world.gate().scopes == frozenset({"core", "vision"})


def test_every_scope_the_pilot_offers_can_be_consented_to_at_once() -> None:
    world, scope = ready()
    everything = world.request(frozenset({"core", "audio", "research"}), research_assent=True)
    assert world.consent.grant(scope, CHILD, everything) == ConsentDone(CHILD, 1, "granted")
    assert world.gate().scopes == frozenset({"core", "audio", "research"})


def test_an_unknown_scope_is_not_offered() -> None:
    world, scope = ready()
    request = ConsentRequest(frozenset({"core", "camera"}), SHOWN, "ai-notice-v1", "form-synthetic-1")
    assert world.consent.grant(scope, CHILD, request) == Refused("scope-not-offered")


def test_a_disclosure_that_is_not_made_of_entry_hashes_is_refused_before_anything_is_verified() -> None:
    world, scope = ready()
    junk = ConsentRequest(CORE, frozenset({"has space"}), "ai-notice-v1", "form-synthetic-1")
    assert world.consent.grant(scope, CHILD, junk) == Refused("invalid-request")
    assert world.verifier.requests == [] and world.gate().consent is Consent.NONE
    world.consent.grant(scope, CHILD, world.request())
    assert world.consent.update(scope, CHILD, junk) == Refused("invalid-request") and world.gate().epoch == 1
    assert world.consent.update(scope, CHILD, ConsentRequest(CORE, frozenset({""}), "ai-notice-v1")) == Refused("invalid-request")


def test_a_verification_that_answers_with_no_usable_reference_gives_no_consent() -> None:
    from arkacademy.family.application.ports import Verified

    world, scope = ready()
    world.consent._verifier = type("Odd", (), {"verify": lambda self, request: Verified("has space", "signed-form")})()
    assert world.consent.grant(scope, CHILD, world.request()) == Refused("not-verified", "invalid-reference")
    assert world.gate().consent is Consent.NONE and world.records(CHILD) == ()


def test_the_prechecks_are_made_in_order() -> None:
    world, scope = ready()
    stranger = GuardianScope("guardian-synthetic-2", frozenset())
    everything = ConsentRequest(frozenset({"core", "vision", "research"}), SHOWN, "old", "form-synthetic-1")
    assert world.consent.grant(stranger, CHILD, everything) == Refused("not-your-child")
    assert world.consent.grant(scope, CHILD, everything) == Refused("scope-not-offered")
    no_vision = ConsentRequest(frozenset({"core", "research"}), SHOWN, "old", "form-synthetic-1")
    assert world.consent.grant(scope, CHILD, no_vision) == Refused("ai-notice-not-shown")
    assert world.consent.grant(scope, CHILD, ConsentRequest(frozenset({"core", "research"}), SHOWN, "ai-notice-v1",
                                                            "form-synthetic-1")) == Refused("research-assent-required")


def test_a_form_that_cannot_be_verified_gives_no_consent() -> None:
    world, scope = ready()
    outcome = world.consent.grant(scope, CHILD, world.request(evidence="form-synthetic-9"))
    assert outcome == Refused("not-verified", "unknown-form")
    assert world.gate().consent is Consent.NONE and world.records(CHILD) == ()
    assert world.outbox.pending() == ()


def test_the_verification_is_made_before_any_lock_is_taken() -> None:
    world, scope = ready()
    seen = []

    class Probe(type(world.verifier)):
        def verify(self, request):
            with world.db.begin(0) as tx:  # a transaction that holds the gate row would make this wait
                world.gate_rows.read_exclusive(tx, CHILD)
                seen.append("free")
            return super().verify(request)

    world.consent._verifier = Probe()
    assert world.consent.grant(scope, CHILD, world.request()) == ConsentDone(CHILD, 1, "granted")
    assert seen == ["free"]


@pytest.mark.parametrize(
    ("request_args", "code"),
    [
        (dict(scopes=frozenset({"audio"})), "core-scope-required"),
        (dict(disclosure=frozenset({AZURE.hash})), "disclosure-incomplete"),
        (dict(disclosure=frozenset()), "disclosure-incomplete"),
    ],
)
def test_the_gates_own_rules_refuse_what_the_flow_let_through(request_args, code) -> None:
    world, scope = ready()
    scopes = request_args.get("scopes", CORE)
    request = world.request(scopes, disclosure=request_args.get("disclosure"))
    assert world.consent.grant(scope, CHILD, request) == Refused(code)
    assert world.gate().consent is Consent.NONE and world.records(CHILD) == ()


def test_a_second_grant_is_refused_and_a_child_without_a_gate_is_unknown() -> None:
    world, scope = ready()
    assert isinstance(world.consent.grant(scope, CHILD, world.request()), ConsentDone)
    assert world.consent.grant(scope, CHILD, world.request()) == Refused("consent-already-granted")
    assert len(world.records(CHILD)) == 1
    nobody = GuardianScope("guardian-synthetic-1", frozenset({"child-synthetic-9"}))
    assert world.consent.grant(nobody, "child-synthetic-9", world.request()) == Refused("unknown-child")


# --- the update --------------------------------------------------------------------------------------------------------


def test_an_update_changes_the_scopes_and_the_epoch_and_answers_a_reconsent_request() -> None:
    world, scope = ready()
    world.consent.grant(scope, CHILD, world.request())
    with world.db.begin() as tx:
        world.reconsent_rows.put(tx, ReconsentRequest(CHILD, frozenset({"h"}), world.clock.now()))
    outcome = world.consent.update(scope, CHILD, world.request(frozenset({"core", "audio"}), evidence=""))
    assert outcome == ConsentDone(CHILD, 2, "updated")
    assert world.gate().scopes == frozenset({"core", "audio"}) and world.gate().vpc_ref == "vpc-synthetic-1"
    assert world.reconsent_request(CHILD) is None
    assert world.verifier.requests[-1].scopes == CORE  # an update asks the verifier for nothing
    assert len(world.verifier.requests) == 1
    update = world.records(CHILD)[1]
    assert (update.kind, update.epoch, update.notice_version, update.research_assent) == ("updated", 2, "ai-notice-v1", False)
    assert (update.scopes, update.disclosure, update.vpc_ref) == (frozenset({"core", "audio"}), SHOWN, "vpc-synthetic-1")
    world.consent.update(scope, CHILD, world.request(frozenset({"core", "research"}), research_assent=True))
    assert world.records(CHILD)[2].research_assent is True


def test_an_update_is_refused_without_consent_and_with_the_same_prechecks() -> None:
    world, scope = ready()
    assert world.consent.update(scope, CHILD, world.request()) == Refused("consent-not-granted")
    world.consent.grant(scope, CHILD, world.request())
    assert world.consent.update(scope, CHILD, ConsentRequest(CORE, SHOWN, "old")) == Refused("ai-notice-not-shown")
    assert world.consent.update(GuardianScope("g", frozenset()), CHILD, world.request()) == Refused("not-your-child")
    assert world.consent.update(scope, CHILD, world.request(frozenset({"core", "vision"}))) == Refused("scope-not-offered")
    assert world.consent.update(scope, CHILD, world.request(frozenset({"audio"}))) == Refused("core-scope-required")
    assert world.consent.update(scope, CHILD, world.request(disclosure=frozenset())) == Refused("disclosure-incomplete")
    assert world.gate().epoch == 1


def test_a_reconsent_to_a_changed_registry_covers_the_new_entry() -> None:
    world, scope = ready()
    world.consent.grant(scope, CHILD, world.request())
    world.registry.register(RegistryRow(AZURE_MOVED, CORE))
    world.registry.retire(AZURE.hash)
    refused = world.consent.update(scope, CHILD, world.request())  # the old screen: the new entry is not in it
    assert refused == Refused("disclosure-incomplete")
    offer = world.consent.offer(CORE)
    assert world.consent.update(scope, CHILD, world.request(disclosure=offer.required)) == ConsentDone(CHILD, 2, "updated")
    assert world.gate().disclosure == offer.required


# --- revocation and deletion -------------------------------------------------------------------------------------------


def test_a_revocation_moves_the_epoch_and_is_announced() -> None:
    world, scope = ready()
    world.consent.grant(scope, CHILD, world.request())
    assert world.consent.revoke(scope, CHILD) == ConsentDone(CHILD, 2, "revoked")
    assert world.gate().consent is Consent.REVOKED
    record = world.records(CHILD)[1]
    assert record == ConsentRecord(CHILD, 2, "revoked", "guardian-synthetic-1", world.clock.now(), frozenset(), frozenset(),
                                   None, None, False)
    assert world.outbox.pending()[-1].payload == ConsentChanged(CHILD, 2, "revoked")


def test_a_revocation_is_refused_for_a_stranger_for_no_consent_and_for_no_child() -> None:
    world, scope = ready()
    assert world.consent.revoke(scope, CHILD) == Refused("consent-not-granted")
    assert world.consent.revoke(GuardianScope("g", frozenset()), CHILD) == Refused("not-your-child")
    nobody = GuardianScope("guardian-synthetic-1", frozenset({"child-synthetic-9"}))
    assert world.consent.revoke(nobody, "child-synthetic-9") == Refused("unknown-child")


def test_a_revoked_consent_can_be_granted_again_with_a_fresh_verification() -> None:
    world, scope = ready()
    world.consent.grant(scope, CHILD, world.request())
    world.consent.revoke(scope, CHILD)
    assert world.consent.grant(scope, CHILD, world.request(evidence="form-synthetic-2")) == ConsentDone(CHILD, 3, "granted")
    assert world.gate().vpc_ref == "vpc-synthetic-2"


def test_a_deletion_closes_the_gate_and_announces_it_to_every_context() -> None:
    world, scope = ready()
    world.consent.grant(scope, CHILD, world.request())
    assert world.consent.delete(scope, CHILD) == ConsentDone(CHILD, 2, "deleted")
    assert world.gate().consent is Consent.DELETED
    assert [(r.topic, r.payload) for r in world.outbox.pending()][1:] == [
        (TOPIC_CONSENT, ConsentChanged(CHILD, 2, "deleted")), (TOPIC_DELETION, ChildDeleted(CHILD, 2))]
    assert world.records(CHILD)[1].kind == "deleted"
    assert world.consent.delete(scope, CHILD) == Refused("consent-deleted")
    assert world.consent.grant(scope, CHILD, world.request()) == Refused("consent-deleted")


def test_a_deletion_is_possible_without_ever_having_consented_and_is_refused_for_a_stranger() -> None:
    world, scope = ready()
    assert world.consent.delete(GuardianScope("g", frozenset()), CHILD) == Refused("not-your-child")
    assert world.consent.delete(scope, CHILD) == ConsentDone(CHILD, 1, "deleted")


def test_a_pending_safety_block_does_not_change_what_consent_does() -> None:
    world, scope = ready()
    world.command(CHILD, SetSafetyBlock("cause-synthetic-1"))
    assert world.consent.grant(scope, CHILD, world.request()) == ConsentDone(CHILD, 1, "granted")
    assert world.gate().blocks == frozenset({"cause-synthetic-1"})


def test_the_policy_allows_the_pilot_scopes_and_vision_only_when_its_gate_is_open() -> None:
    assert ConsentPolicy().allowed_scopes == frozenset({"core", "audio", "research", "group_session"})
    assert ConsentPolicy(group_session_offered=False).allowed_scopes == frozenset({"core", "audio", "research"})
    assert ConsentPolicy(vision_gate_open=True).allowed_scopes == frozenset({"core", "audio", "research", "vision", "group_session"})
    assert ConsentPolicy(vision_gate_open=True, group_session_offered=False).allowed_scopes == frozenset(
        {"core", "audio", "research", "vision"})
