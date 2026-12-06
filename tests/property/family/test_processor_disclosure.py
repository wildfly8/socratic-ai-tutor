"""FAM-P2: a learner's data reaches only the processors the account holder was shown (004-family invariants.md).

The model is `protocol.ProcessorWorld`: the real gate service and registry, adapters that are each built for one registry
entry (`ProcessorGuard`) and a recording processor behind each that asserts, at the moment it receives data, that the
consent in force at that moment permits exactly this entry for this purpose, and that the entry is the one that was accepted
under its hash and the data goes where it names. The gate is a minor's or an adult's: the account holder who accepts is a
guardian or the learner. J = P ∧ S1 ∧ S2 ∧ S3 ∧ S4 ∧ S5 is `protocol.check_p2`.
"""

from __future__ import annotations

import pytest
from hypothesis import given
from hypothesis import strategies as st
from hypothesis.stateful import RuleBasedStateMachine, invariant, rule

from socratic_ai_tutor.family.contracts import AUDIO_REVIEW, LESSON, RESEARCH, SAFETY_NOTICE, VISION
from socratic_ai_tutor.family.domain.band import AgeBand
from socratic_ai_tutor.family.domain.learner_gate import Consent
from tests.property.family.protocol import VENDOR_REGIONS, ProcessorWorld, check_p2
from tests.property.family.strategies import admin_changes, bands, p2_gates, processor_operations, slots, writer_kinds

# --- pt-init ---------------------------------------------------------------------------------------------------------


@pytest.mark.invariant("FAM-P2", "pt-init")
@given(bands)
def test_the_initial_world_has_made_no_transfer_and_every_adapter_is_built_for_its_entry(band: AgeBand) -> None:
    pw = ProcessorWorld(band=band)
    assert pw.transfers == 0 and all(not a.processor.deliveries for a in pw.adapters.values())
    assert set(pw.adapters) == {"speech", "model", "transport", "notice", "vision"}  # the processors of the redefined product
    check_p2(pw)


# --- pt-step ---------------------------------------------------------------------------------------------------------


@st.composite
def _moves(draw) -> list[tuple]:
    return [("vendor_moves", region) for region in draw(st.lists(st.sampled_from(VENDOR_REGIONS), max_size=2))]


@pytest.mark.invariant("FAM-P2", "pt-step")
@given(p2_gates(), _moves(), processor_operations)
def test_every_operation_keeps_j_from_any_gate_and_any_adapters(gate, setup, op) -> None:
    pw = ProcessorWorld(gate)
    for step in setup:
        pw.run(step)
    check_p2(pw)
    pw.run(op)
    check_p2(pw)


@pytest.mark.invariant("FAM-P2", "pt-step")
@given(p2_gates(), _moves(), st.lists(processor_operations, min_size=1, max_size=10))
def test_a_burst_of_operations_keeps_j(gate, setup, burst) -> None:
    pw = ProcessorWorld(gate)
    for step in setup:
        pw.run(step)
    for op in burst:
        pw.run(op)
        check_p2(pw)


@pytest.mark.invariant("FAM-P2", "pt-step")
@given(p2_gates(), st.sampled_from(["speech", "model", "transport", "notice", "vision"]), st.sampled_from(
    [LESSON, SAFETY_NOTICE, AUDIO_REVIEW, RESEARCH, VISION, "marketing"]))
def test_a_transfer_is_sent_exactly_when_consent_scope_and_entry_all_agree(gate, name, purpose) -> None:
    pw = ProcessorWorld(gate)
    entry = pw.adapters[name].guard.entry
    scope = {LESSON: "core", SAFETY_NOTICE: "core", AUDIO_REVIEW: "audio", RESEARCH: "research", VISION: "vision"}.get(purpose)
    outcome = pw.transfer(name, purpose)
    allowed = (gate.consent is Consent.GRANTED and scope in gate.scopes and entry.hash in gate.disclosure)
    assert outcome == ("sent" if allowed else "refused")
    check_p2(pw)


@pytest.mark.invariant("FAM-P2", "pt-step")
@given(p2_gates(), st.sampled_from(["revoke", "delete", "update-core"]),
       st.sampled_from(["speech", "model", "transport", "notice", "vision"]))
def test_a_change_of_consent_reaches_the_very_next_transfer(gate, change, name) -> None:
    """Nothing is carried over from the transaction of an earlier transfer: a token read before a re-consent, a revocation or
    a deletion says nothing about the transfer that follows (S4)."""
    pw = ProcessorWorld(gate)
    pw.transfer("model", LESSON)
    pw.transfer(name, LESSON)
    pw.begin_admin(change)
    pw.commit_admin()
    pw.transfer(name, LESSON)
    pw.transfer("model", LESSON)
    check_p2(pw)


@pytest.mark.invariant("FAM-P2", "pt-step")
@given(p2_gates(), st.sampled_from(["speech", "model", "transport", "notice", "vision"]), st.sampled_from([LESSON, VISION]))
def test_an_adapter_configured_for_another_endpoint_than_its_entry_does_not_start_and_sends_nothing(gate, name, purpose) -> None:
    pw = ProcessorWorld(gate)
    assert pw.misconfigured(name) == "stopped"
    assert "rogue" not in pw.adapters
    assert pw.transfer("rogue", purpose) == "none"
    check_p2(pw)


@pytest.mark.invariant("FAM-P2", "pt-step")
@given(p2_gates(), st.sampled_from(VENDOR_REGIONS), st.booleans())
def test_a_vendor_that_moves_is_a_new_entry_that_no_old_disclosure_covers(gate, region, with_audio) -> None:
    pw = ProcessorWorld(gate)
    before = {"speech": pw.adapters["speech"].guard.entry.hash}
    pw.vendor_moves(region)
    moved = pw.adapters[f"speech-{region}"]
    assert (moved.guard.entry.hash == before["speech"]) == (region == "region-a")
    outcome_before = pw.transfer(f"speech-{region}", LESSON)
    if region != "region-a" and moved.guard.entry.hash not in gate.disclosure:
        assert outcome_before in ("refused",)  # until the account holder re-consents
    if pw.reconsent(with_audio) == "ok":
        assert pw.transfer(f"speech-{region}", LESSON) == "sent"
    check_p2(pw)


# --- pt-trace --------------------------------------------------------------------------------------------------------


class ProcessorTrace(RuleBasedStateMachine):
    """Random interleavings from Init, for a minor's gate, with vendors that move, an account holder who re-consents, revokes and
    removes scopes, adapters that are started wrongly, and writers that hold the gate."""

    BAND = AgeBand.MINOR

    def __init__(self) -> None:
        super().__init__()
        self.pw = ProcessorWorld(band=self.BAND)

    @rule(name=st.sampled_from(["speech", "model", "transport", "notice", "vision", "speech-region-b", "speech-region-c", "rogue"]),
          purpose=st.sampled_from([LESSON, SAFETY_NOTICE, AUDIO_REVIEW, RESEARCH, VISION]))
    def a_transfer(self, name, purpose) -> None:
        self.pw.transfer(name, purpose)

    @rule(region=st.sampled_from(VENDOR_REGIONS))
    def the_vendor_moves(self, region) -> None:
        self.pw.vendor_moves(region)

    @rule()
    def the_old_entry_is_retired(self) -> None:
        self.pw.retire_old()

    @rule(with_audio=st.booleans())
    def the_account_holder_accepts_what_is_required(self, with_audio) -> None:
        self.pw.reconsent(with_audio)

    @rule(what=admin_changes)
    def the_account_holder_changes_consent(self, what) -> None:
        self.pw.begin_admin(what)
        self.pw.commit_admin()

    @rule(name=st.sampled_from(["speech", "model", "transport", "notice", "vision"]))
    def an_adapter_is_started_wrongly(self, name) -> None:
        self.pw.misconfigured(name)

    @rule(slot=slots, kind=writer_kinds)
    def a_writer_holds_the_gate(self, slot, kind) -> None:
        self.pw.begin_writer(slot, kind)

    @rule(slot=slots)
    def the_writer_ends(self, slot) -> None:
        self.pw.commit_writer(slot)

    @invariant()
    def j_holds(self) -> None:
        check_p2(self.pw)


class AdultProcessorTrace(ProcessorTrace):
    """The same interleavings for an adult's gate: the learner accepts what they are shown."""

    BAND = AgeBand.ADULT


TestProcessorTrace = ProcessorTrace.TestCase
TestProcessorTrace.pytestmark = [pytest.mark.invariant("FAM-P2", "pt-trace")]
TestAdultProcessorTrace = AdultProcessorTrace.TestCase
TestAdultProcessorTrace.pytestmark = [pytest.mark.invariant("FAM-P2", "pt-trace")]
