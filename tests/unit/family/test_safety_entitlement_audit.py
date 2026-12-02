"""Safety acknowledgements, entitlement records and the nightly audits."""

from __future__ import annotations

from datetime import date

from arkacademy.family.application.audit import (
    ChildWrite,
    GateCommit,
    RegistryFinding,
    Violation,
    audit_cutoff,
    audit_registry,
)
from arkacademy.family.application.refusal import Refused
from arkacademy.family.application.safety_ack import Acknowledged
from arkacademy.family.contracts import TOPIC_SAFETY_ACK, Entitlement, RegistryRow, SafetyAcknowledgement
from arkacademy.family.domain.child_gate import AcquireLease, RequestDeletion, SetSafetyBlock
from arkacademy.shared.scope import GuardianScope
from arkacademy.family.domain.child_gate import ChildGate, Consent
from tests.fixtures.family.world import AZURE, AZURE_MOVED, CHILD, CLAUDE, VISION, World

OWN = GuardianScope("guardian-synthetic-1", frozenset({CHILD}))


# --- the safety acknowledgement ----------------------------------------------------------------------------------------


def test_a_guardian_acknowledges_one_block_and_the_start_gate_opens_when_none_is_left() -> None:
    world = World()
    world.granted_child()
    world.command(CHILD, SetSafetyBlock("event-synthetic-1"))
    world.command(CHILD, SetSafetyBlock("event-synthetic-2"))
    assert world.safety_ack.acknowledge(OWN, CHILD, "event-synthetic-1") == Acknowledged(CHILD, "event-synthetic-1", 1)
    assert world.safety_ack.acknowledge(OWN, CHILD, "event-synthetic-2") == Acknowledged(CHILD, "event-synthetic-2", 0)
    assert world.gate().blocks == frozenset()
    assert world.command(CHILD, AcquireLease("session-synthetic-1", 720, date(2027, 1, 18))).lease is not None


def test_the_acknowledgement_is_announced_to_safety_with_the_guardians_id() -> None:
    world = World()
    world.granted_child()
    world.command(CHILD, SetSafetyBlock("event-synthetic-1"))
    world.safety_ack.acknowledge(OWN, CHILD, "event-synthetic-1")
    assert [(r.topic, r.payload) for r in world.outbox.pending()][-1] == (
        TOPIC_SAFETY_ACK, SafetyAcknowledgement(CHILD, "guardian-synthetic-1", "event-synthetic-1"))


def test_an_acknowledgement_is_refused_for_a_stranger_an_unknown_cause_and_an_unknown_child() -> None:
    world = World()
    world.granted_child()
    world.command(CHILD, SetSafetyBlock("event-synthetic-1"))
    stranger = GuardianScope("guardian-synthetic-2", frozenset({"child-synthetic-2"}))
    assert world.safety_ack.acknowledge(stranger, CHILD, "event-synthetic-1") == Refused("not-a-guardian-of-this-child")
    assert world.safety_ack.acknowledge(OWN, CHILD, "event-synthetic-9") == Refused("no-such-block")
    nobody = GuardianScope("guardian-synthetic-1", frozenset({"child-synthetic-9"}))
    assert world.safety_ack.acknowledge(nobody, "child-synthetic-9", "e") == Refused("unknown-child")
    assert world.gate().blocks == frozenset({"event-synthetic-1"})


# --- entitlement -------------------------------------------------------------------------------------------------------


def test_an_entitlement_is_recorded_with_its_kind_and_time_and_a_repeat_changes_nothing() -> None:
    world = World()
    world.granted_child()
    first = world.entitlements.record(CHILD, "pilot")
    assert first == Entitlement(CHILD, "pilot", world.clock.now())
    world.clock.advance(60)
    assert world.entitlements.record(CHILD, "pilot") == first  # a redelivered message
    assert world.entitlements.entitlement_of(CHILD) == first


def test_a_paid_continuation_replaces_the_pilot_entitlement() -> None:
    world = World()
    world.granted_child()
    world.entitlements.record(CHILD, "pilot")
    world.clock.advance(60)
    paid = world.entitlements.record(CHILD, "paid")
    assert paid == Entitlement(CHILD, "paid", world.clock.now()) and world.entitlements.entitlement_of(CHILD) == paid


def test_an_entitlement_is_refused_for_an_unknown_kind_an_unknown_or_a_deleted_child() -> None:
    world = World()
    world.granted_child()
    assert world.entitlements.record(CHILD, "gold") == Refused("unknown-kind")
    assert world.entitlements.record("child-synthetic-9", "pilot") == Refused("unknown-child")
    world.command(CHILD, RequestDeletion())
    assert world.entitlements.record(CHILD, "pilot") == Refused("consent-deleted")
    assert world.entitlements.entitlement_of(CHILD) is None


def test_the_product_holds_no_billing_data() -> None:
    fields = set(Entitlement.__dataclass_fields__)
    assert fields == {"child_id", "kind", "since"}


# --- the nightly audit of the cut-off (SC-FAM-1) -----------------------------------------------------------------------


def commit(seq: int, consent: str = "granted", epoch: int = 1, scopes=frozenset({"core"}), child: str = CHILD) -> GateCommit:
    return GateCommit(child, seq, consent, epoch, scopes)


def test_writes_while_consent_was_granted_are_clean() -> None:
    history = [commit(1), commit(5, "revoked", 2, frozenset())]
    writes = [ChildWrite(CHILD, 3, "core", 1), ChildWrite(CHILD, 4, "core")]
    assert audit_cutoff(history, writes) == ()


def test_a_write_after_a_revocation_or_before_any_consent_is_a_violation() -> None:
    history = [commit(2), commit(5, "revoked", 2, frozenset())]
    writes = [ChildWrite(CHILD, 1, "core"), ChildWrite(CHILD, 4, "core"), ChildWrite(CHILD, 6, "core")]
    assert audit_cutoff(history, writes) == (Violation(CHILD, 1, "no-consent"), Violation(CHILD, 6, "no-consent"))


def test_a_write_and_a_gate_change_never_share_a_commit_and_the_change_is_taken_to_come_after_it() -> None:
    history = [commit(1), commit(5, "revoked", 2, frozenset())]
    assert audit_cutoff(history, [ChildWrite(CHILD, 5, "core")]) == ()


def test_a_write_needing_a_scope_that_was_not_granted_or_an_epoch_that_moved_is_a_violation() -> None:
    history = [commit(1, scopes=frozenset({"core"})), commit(4, epoch=2, scopes=frozenset({"core", "audio"}))]
    writes = [ChildWrite(CHILD, 2, "audio"), ChildWrite(CHILD, 3, "core", 1), ChildWrite(CHILD, 5, "core", 1),
              ChildWrite(CHILD, 6, "audio", 2)]
    assert audit_cutoff(history, writes) == (Violation(CHILD, 2, "scope-missing"), Violation(CHILD, 5, "epoch-changed"))


def test_the_closing_of_an_open_lesson_and_the_purge_are_exempt_and_each_child_is_judged_by_its_own_gate() -> None:
    history = [commit(1), commit(2, "revoked", 2, frozenset()), commit(3, child="child-synthetic-2")]
    writes = [ChildWrite(CHILD, 4, "core", 1, exempt=True), ChildWrite("child-synthetic-2", 4, "core"),
              ChildWrite("child-synthetic-3", 4, "core")]
    assert audit_cutoff(history, writes) == (Violation("child-synthetic-3", 4, "no-consent"),)


# --- the audit of the processor registry against the disclosures (FAM-P2) ---------------------------------------------------


CORE = frozenset({"core"})
ROWS = (RegistryRow(AZURE, CORE), RegistryRow(CLAUDE, CORE), RegistryRow(VISION, frozenset({"vision"})))


def consented(child: str, disclosure: set, scopes=CORE) -> ChildGate:
    return ChildGate(child, Consent.GRANTED, frozenset(scopes), "vpc-synthetic-1", frozenset(disclosure), 1)


def test_a_registry_whose_disclosures_cover_it_has_no_findings() -> None:
    gates = [consented("child-synthetic-1", {AZURE.hash, CLAUDE.hash}),
             consented("child-synthetic-2", {AZURE.hash, CLAUDE.hash, VISION.hash}, {"core", "vision"})]
    assert audit_registry(ROWS, gates) == ()


def test_a_vendor_that_moved_leaves_the_guardians_uncovered_until_they_re_consent() -> None:
    rows = (RegistryRow(AZURE, CORE, active=False), RegistryRow(CLAUDE, CORE), RegistryRow(AZURE_MOVED, CORE))
    gates = [consented("child-synthetic-2", {AZURE.hash, CLAUDE.hash}), consented("child-synthetic-1", {AZURE_MOVED.hash, CLAUDE.hash})]
    assert audit_registry(rows, gates) == (RegistryFinding("uncovered", "child-synthetic-2", AZURE_MOVED.hash),)


def test_a_disclosure_that_names_an_entry_the_registry_does_not_have_is_found() -> None:
    gates = [consented("child-synthetic-1", {AZURE.hash, CLAUDE.hash, "0" * 64})]
    assert audit_registry(ROWS, gates) == (RegistryFinding("unknown-entry", "child-synthetic-1", "0" * 64),)


def test_a_registry_in_which_two_contents_share_a_hash_is_found() -> None:
    from dataclasses import replace

    rows = (RegistryRow(AZURE, CORE), RegistryRow(replace(AZURE, region="japaneast"), CORE))
    assert audit_registry(rows, []) == ()  # the real identity tells them apart
    import arkacademy.family.application.audit as audit_module

    original = audit_module.entry_hash
    audit_module.entry_hash = lambda entry: entry.processor  # an identity that ignores the region (what FAM-P2/mu-1 breaks)
    try:
        assert audit_registry(rows, []) == (RegistryFinding("hash-collision", "Azure AI Speech"),)
    finally:
        audit_module.entry_hash = original


def test_only_consented_children_are_audited_and_a_scope_nobody_has_asks_for_nothing() -> None:
    revoked = ChildGate("child-synthetic-1", Consent.REVOKED, CORE, None, frozenset(), 2)
    audio_only = consented("child-synthetic-2", {AZURE.hash, CLAUDE.hash}, {"core", "audio"})  # no entry needs `audio`
    assert audit_registry(ROWS, [revoked, audio_only]) == ()
    assert audit_registry([], [consented("child-synthetic-3", set())]) == ()


def test_a_child_without_consent_does_not_hide_the_findings_of_the_children_after_it_or_before_it() -> None:
    revoked = ChildGate("child-synthetic-1", Consent.REVOKED, CORE, None, frozenset(), 2)
    behind = consented("child-synthetic-2", {AZURE.hash, CLAUDE.hash, "0" * 64})  # an entry the registry lacks
    uncovered = consented("child-synthetic-3", {AZURE.hash})  # leaves `CLAUDE` out
    assert audit_registry(ROWS, [revoked, behind, uncovered]) == (
        RegistryFinding("unknown-entry", "child-synthetic-2", "0" * 64),
        RegistryFinding("uncovered", "child-synthetic-3", CLAUDE.hash))


def test_the_findings_of_every_kind_and_every_child_are_all_reported_in_child_order() -> None:
    first = consented("child-synthetic-1", {AZURE.hash, "1" * 64})
    second = consented("child-synthetic-2", {CLAUDE.hash, "2" * 64})
    assert audit_registry(ROWS, [second, first]) == (
        RegistryFinding("unknown-entry", "child-synthetic-1", "1" * 64),
        RegistryFinding("uncovered", "child-synthetic-1", CLAUDE.hash),
        RegistryFinding("unknown-entry", "child-synthetic-2", "2" * 64),
        RegistryFinding("uncovered", "child-synthetic-2", AZURE.hash))


# --- the audits of the class extension (FAM-2026-12-02: SC-FAM-4, SC-FAM-5; T108) ----------------------------------------------------


def test_the_class_store_audit_flags_a_row_naming_a_child_after_group_session_was_removed_and_spares_the_removal() -> None:
    from arkacademy.family.application.audit import ClassRow, audit_class_cutoff, class_writes

    history = [GateCommit("child-a", 0, "granted", 1, frozenset({"core", "group_session"})),
               GateCommit("child-b", 0, "granted", 1, frozenset({"core", "group_session"})),
               GateCommit("child-a", 10, "granted", 2, frozenset({"core"}))]  # child-a's guardian turned the class off
    rows = [ClassRow(("child-a", "child-b"), 5, (1, 1)),  # before the removal: fine
            ClassRow(("child-a",), 11, (1,), removal=True),  # the removal itself: exempt
            ClassRow(("child-b",), 12, (1,)),  # the class goes on for the other child
            ClassRow(("child-a", "child-b"), 13, (1, 1))]  # a row that still names child-a after the removal
    assert audit_class_cutoff(history, rows) == (Violation("child-a", 13, "scope-missing"),)
    assert [(w.child_id, w.scope, w.exempt) for w in class_writes(rows[:2])] == [
        ("child-a", "group_session", False), ("child-b", "group_session", False), ("child-a", "group_session", True)]


def test_the_class_store_audit_judges_the_epoch_a_child_joined_under_and_a_revocation_and_a_deletion() -> None:
    from arkacademy.family.application.audit import ClassRow, audit_class_cutoff

    history = [GateCommit("child-a", 0, "granted", 2, frozenset({"core", "group_session"})),
               GateCommit("child-b", 0, "granted", 1, frozenset({"core", "group_session"})),
               GateCommit("child-b", 5, "revoked", 2, frozenset()),
               GateCommit("child-c", 0, "granted", 1, frozenset({"core", "group_session"})),
               GateCommit("child-c", 6, "deleted", 2, frozenset())]
    rows = [ClassRow(("child-a",), 3, (1,)),  # joined under another epoch than the gate's: a stale token
            ClassRow(("child-b",), 7, (1,)),
            ClassRow(("child-c",), 8, (1,)),
            ClassRow(("child-a",), 9, (2,))]
    assert audit_class_cutoff(history, rows) == (Violation("child-a", 3, "epoch-changed"), Violation("child-b", 7, "no-consent"),
                                                 Violation("child-c", 8, "no-consent"))


def test_an_active_class_entry_that_the_owner_has_not_published_is_a_finding() -> None:
    from arkacademy.family.application.audit import audit_class_entries
    from arkacademy.family.contracts import ProcessorEntry

    conference = ProcessorEntry("Conference platform", "Synthetic Ltd", "kr", ("room.synthetic.example",), "carrying a class", ("class audio",))
    rows = [RegistryRow(conference, frozenset({"group_session"})), *ROWS]
    assert audit_class_entries(rows) == (RegistryFinding("class-entry-unpublished", conference.hash),)
    assert audit_class_entries(rows, {conference.hash}) == ()  # the owner published it
    assert audit_class_entries([RegistryRow(conference, frozenset({"group_session"}), active=False)]) == ()  # retired
    assert audit_class_entries(list(ROWS)) == ()  # a lesson's entries are not class entries
