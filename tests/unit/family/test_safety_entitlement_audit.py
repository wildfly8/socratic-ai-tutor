"""Safety acknowledgements, entitlement records and the nightly audits."""

from __future__ import annotations

from datetime import date

from socratic_ai_tutor.family.application.audit import (
    GateCommit,
    LearnerWrite,
    RegistryFinding,
    Violation,
    audit_cutoff,
    audit_registry,
)
from socratic_ai_tutor.family.application.refusal import Refused
from socratic_ai_tutor.family.application.safety_ack import Acknowledged
from socratic_ai_tutor.family.contracts import TOPIC_SAFETY_ACK, Entitlement, RegistryRow, SafetyAcknowledgement
from socratic_ai_tutor.family.domain.band import AgeBand, PartyKind
from socratic_ai_tutor.family.domain.learner_gate import AcquireLease, Consent, GrantConsent, LearnerGate, RequestDeletion, SetSafetyBlock
from socratic_ai_tutor.shared.scope import GuardianScope, LearnerScope
from tests.fixtures.family.world import LEARNER, MODEL, SHOWN, SPEECH, SPEECH_MOVED, VISION, World

OWN = GuardianScope("guardian-synthetic-1", frozenset({LEARNER}))


# --- the safety acknowledgement ----------------------------------------------------------------------------------------


def test_a_guardian_acknowledges_one_block_and_the_start_gate_opens_when_none_is_left() -> None:
    world = World()
    world.granted_learner()
    world.command(LEARNER, SetSafetyBlock("event-synthetic-1"))
    world.command(LEARNER, SetSafetyBlock("event-synthetic-2"))
    assert world.safety_ack.acknowledge(OWN, LEARNER, "event-synthetic-1") == Acknowledged(LEARNER, "event-synthetic-1", 1)
    assert world.safety_ack.acknowledge(OWN, LEARNER, "event-synthetic-2") == Acknowledged(LEARNER, "event-synthetic-2", 0)
    assert world.gate().blocks == frozenset()
    assert world.command(LEARNER, AcquireLease("session-synthetic-1", 720, date(2027, 1, 18))).lease is not None


def test_the_acknowledgement_is_announced_to_safety_with_the_guardians_id() -> None:
    world = World()
    world.granted_learner()
    world.command(LEARNER, SetSafetyBlock("event-synthetic-1"))
    world.safety_ack.acknowledge(OWN, LEARNER, "event-synthetic-1")
    assert [(r.topic, r.payload) for r in world.outbox.pending()][-1] == (
        TOPIC_SAFETY_ACK, SafetyAcknowledgement(LEARNER, "guardian-synthetic-1", "event-synthetic-1", "guardian"))


def test_an_acknowledgement_is_refused_for_a_stranger_an_unknown_cause_and_an_unknown_learner() -> None:
    world = World()
    world.granted_learner()
    world.command(LEARNER, SetSafetyBlock("event-synthetic-1"))
    stranger = GuardianScope("guardian-synthetic-2", frozenset({"learner-synthetic-2"}))
    assert world.safety_ack.acknowledge(stranger, LEARNER, "event-synthetic-1") == Refused("not-a-guardian-of-this-learner")
    assert world.safety_ack.acknowledge(OWN, LEARNER, "event-synthetic-9") == Refused("no-such-block")
    nobody = GuardianScope("guardian-synthetic-1", frozenset({"learner-synthetic-9"}))
    assert world.safety_ack.acknowledge(nobody, "learner-synthetic-9", "e") == Refused("unknown-learner")
    assert world.gate().blocks == frozenset({"event-synthetic-1"})


def test_an_adult_acknowledges_their_own_block_and_the_announcement_names_them_as_the_party() -> None:
    world = World()
    me = world.adult()
    world.command(me.learner_id, GrantConsent(frozenset({"core"}), "vpc-self-synthetic-1", SHOWN, frozenset()))
    world.command(me.learner_id, SetSafetyBlock("event-synthetic-1"))
    assert world.safety_ack.acknowledge(me, me.learner_id, "event-synthetic-1") == Acknowledged(me.learner_id, "event-synthetic-1", 0)
    assert [(r.topic, r.payload) for r in world.outbox.pending()][-1] == (
        TOPIC_SAFETY_ACK, SafetyAcknowledgement(me.learner_id, me.learner_id, "event-synthetic-1", "self"))
    assert world.command(me.learner_id, AcquireLease("session-synthetic-1", 720, date(2027, 1, 18))).lease is not None


def test_a_minors_own_acknowledgement_and_a_guardians_acknowledgement_for_an_adult_are_refused() -> None:
    world = World()
    world.granted_learner()
    world.command(LEARNER, SetSafetyBlock("event-synthetic-1"))
    assert world.safety_ack.acknowledge(LearnerScope(LEARNER), LEARNER, "event-synthetic-1") == Refused("party-not-allowed")
    assert world.gate().blocks == frozenset({"event-synthetic-1"})
    me = world.adult()
    world.command(me.learner_id, SetSafetyBlock("event-synthetic-2"))
    guardian = GuardianScope("guardian-synthetic-1", frozenset({me.learner_id}))  # no household has one; the rule is the gate's
    assert world.safety_ack.acknowledge(guardian, me.learner_id, "event-synthetic-2") == Refused("party-not-allowed")
    assert world.safety_ack.acknowledge(LearnerScope(LEARNER), me.learner_id, "event-synthetic-2") == Refused("not-your-learner")
    assert world.gate(me.learner_id).blocks == frozenset({"event-synthetic-2"})
    assert not [r for r in world.outbox.pending() if r.topic == TOPIC_SAFETY_ACK]  # nothing is announced for a refusal


# --- entitlement -------------------------------------------------------------------------------------------------------


def test_an_entitlement_is_recorded_with_its_kind_and_time_and_a_repeat_changes_nothing() -> None:
    world = World()
    world.granted_learner()
    first = world.entitlements.record(LEARNER, "pilot")
    assert first == Entitlement(LEARNER, "pilot", world.clock.now())
    world.clock.advance(60)
    assert world.entitlements.record(LEARNER, "pilot") == first  # a redelivered message
    assert world.entitlements.entitlement_of(LEARNER) == first


def test_a_paid_continuation_replaces_the_pilot_entitlement() -> None:
    world = World()
    world.granted_learner()
    world.entitlements.record(LEARNER, "pilot")
    world.clock.advance(60)
    paid = world.entitlements.record(LEARNER, "paid")
    assert paid == Entitlement(LEARNER, "paid", world.clock.now()) and world.entitlements.entitlement_of(LEARNER) == paid


def test_an_entitlement_is_refused_for_an_unknown_kind_an_unknown_or_a_deleted_learner() -> None:
    world = World()
    world.granted_learner()
    assert world.entitlements.record(LEARNER, "gold") == Refused("unknown-kind")
    assert world.entitlements.record("learner-synthetic-9", "pilot") == Refused("unknown-learner")
    world.command(LEARNER, RequestDeletion())
    assert world.entitlements.record(LEARNER, "pilot") == Refused("consent-deleted")
    assert world.entitlements.entitlement_of(LEARNER) is None


def test_the_product_holds_no_billing_data() -> None:
    fields = set(Entitlement.__dataclass_fields__)
    assert fields == {"learner_id", "kind", "since"}


# --- the nightly audit of the cut-off (SC-FAM-1) -----------------------------------------------------------------------


def commit(seq: int, consent: str = "granted", epoch: int = 1, scopes=frozenset({"core"}), learner: str = LEARNER) -> GateCommit:
    return GateCommit(learner, seq, consent, epoch, scopes)


def test_writes_while_consent_was_granted_are_clean() -> None:
    history = [commit(1), commit(5, "revoked", 2, frozenset())]
    writes = [LearnerWrite(LEARNER, 3, "core", 1), LearnerWrite(LEARNER, 4, "core")]
    assert audit_cutoff(history, writes) == ()


def test_a_write_after_a_revocation_or_before_any_consent_is_a_violation() -> None:
    history = [commit(2), commit(5, "revoked", 2, frozenset())]
    writes = [LearnerWrite(LEARNER, 1, "core"), LearnerWrite(LEARNER, 4, "core"), LearnerWrite(LEARNER, 6, "core")]
    assert audit_cutoff(history, writes) == (Violation(LEARNER, 1, "no-consent"), Violation(LEARNER, 6, "no-consent"))


def test_a_write_and_a_gate_change_never_share_a_commit_and_the_change_is_taken_to_come_after_it() -> None:
    history = [commit(1), commit(5, "revoked", 2, frozenset())]
    assert audit_cutoff(history, [LearnerWrite(LEARNER, 5, "core")]) == ()


def test_a_write_needing_a_scope_that_was_not_granted_or_an_epoch_that_moved_is_a_violation() -> None:
    history = [commit(1, scopes=frozenset({"core"})), commit(4, epoch=2, scopes=frozenset({"core", "audio"}))]
    writes = [LearnerWrite(LEARNER, 2, "audio"), LearnerWrite(LEARNER, 3, "core", 1), LearnerWrite(LEARNER, 5, "core", 1),
              LearnerWrite(LEARNER, 6, "audio", 2)]
    assert audit_cutoff(history, writes) == (Violation(LEARNER, 2, "scope-missing"), Violation(LEARNER, 5, "epoch-changed"))


def test_the_closing_of_an_open_lesson_and_the_purge_are_exempt_and_each_learner_is_judged_by_its_own_gate() -> None:
    history = [commit(1), commit(2, "revoked", 2, frozenset()), commit(3, learner="learner-synthetic-2")]
    writes = [LearnerWrite(LEARNER, 4, "core", 1, exempt=True), LearnerWrite("learner-synthetic-2", 4, "core"),
              LearnerWrite("learner-synthetic-3", 4, "core")]
    assert audit_cutoff(history, writes) == (Violation("learner-synthetic-3", 4, "no-consent"),)


# --- the audit of the processor registry against the disclosures (FAM-P2) ---------------------------------------------------


CORE = frozenset({"core"})
ROWS = (RegistryRow(SPEECH, CORE), RegistryRow(MODEL, CORE), RegistryRow(VISION, frozenset({"vision"})))


def consented(learner: str, disclosure: set, scopes=CORE) -> LearnerGate:
    return LearnerGate(learner, AgeBand.MINOR, Consent.GRANTED, frozenset(scopes), "vpc-synthetic-1", frozenset(disclosure), 1,
                     basis=PartyKind.GUARDIAN)


def test_a_registry_whose_disclosures_cover_it_has_no_findings() -> None:
    gates = [consented("learner-synthetic-1", {SPEECH.hash, MODEL.hash}),
             consented("learner-synthetic-2", {SPEECH.hash, MODEL.hash, VISION.hash}, {"core", "vision"})]
    assert audit_registry(ROWS, gates) == ()


def test_a_vendor_that_moved_leaves_the_guardians_uncovered_until_they_re_consent() -> None:
    rows = (RegistryRow(SPEECH, CORE, active=False), RegistryRow(MODEL, CORE), RegistryRow(SPEECH_MOVED, CORE))
    gates = [consented("learner-synthetic-2", {SPEECH.hash, MODEL.hash}), consented("learner-synthetic-1", {SPEECH_MOVED.hash, MODEL.hash})]
    assert audit_registry(rows, gates) == (RegistryFinding("uncovered", "learner-synthetic-2", SPEECH_MOVED.hash),)


def test_a_disclosure_that_names_an_entry_the_registry_does_not_have_is_found() -> None:
    gates = [consented("learner-synthetic-1", {SPEECH.hash, MODEL.hash, "0" * 64})]
    assert audit_registry(ROWS, gates) == (RegistryFinding("unknown-entry", "learner-synthetic-1", "0" * 64),)


def test_a_registry_in_which_two_contents_share_a_hash_is_found() -> None:
    from dataclasses import replace

    rows = (RegistryRow(SPEECH, CORE), RegistryRow(replace(SPEECH, region="region-b"), CORE))
    assert audit_registry(rows, []) == ()  # the real identity tells them apart
    import socratic_ai_tutor.family.application.audit as audit_module

    original = audit_module.entry_hash
    audit_module.entry_hash = lambda entry: entry.processor  # an identity that ignores the region (what FAM-P2/mu-1 breaks)
    try:
        assert audit_registry(rows, []) == (RegistryFinding("hash-collision", "Speech platform (open)"),)
    finally:
        audit_module.entry_hash = original


def test_only_consented_learners_are_audited_and_a_scope_nobody_has_asks_for_nothing() -> None:
    revoked = LearnerGate("learner-synthetic-1", AgeBand.MINOR, Consent.REVOKED, CORE, None, frozenset(), 2)
    audio_only = consented("learner-synthetic-2", {SPEECH.hash, MODEL.hash}, {"core", "audio"})  # no entry needs `audio`
    assert audit_registry(ROWS, [revoked, audio_only]) == ()
    assert audit_registry([], [consented("learner-synthetic-3", set())]) == ()


def test_a_learner_without_consent_does_not_hide_the_findings_of_the_learners_after_it_or_before_it() -> None:
    revoked = LearnerGate("learner-synthetic-1", AgeBand.MINOR, Consent.REVOKED, CORE, None, frozenset(), 2)
    behind = consented("learner-synthetic-2", {SPEECH.hash, MODEL.hash, "0" * 64})  # an entry the registry lacks
    uncovered = consented("learner-synthetic-3", {SPEECH.hash})  # leaves `MODEL` out
    assert audit_registry(ROWS, [revoked, behind, uncovered]) == (
        RegistryFinding("unknown-entry", "learner-synthetic-2", "0" * 64),
        RegistryFinding("uncovered", "learner-synthetic-3", MODEL.hash))


def test_the_findings_of_every_kind_and_every_learner_are_all_reported_in_learner_order() -> None:
    first = consented("learner-synthetic-1", {SPEECH.hash, "1" * 64})
    second = consented("learner-synthetic-2", {MODEL.hash, "2" * 64})
    assert audit_registry(ROWS, [second, first]) == (
        RegistryFinding("unknown-entry", "learner-synthetic-1", "1" * 64),
        RegistryFinding("uncovered", "learner-synthetic-1", MODEL.hash),
        RegistryFinding("unknown-entry", "learner-synthetic-2", "2" * 64),
        RegistryFinding("uncovered", "learner-synthetic-2", SPEECH.hash))
