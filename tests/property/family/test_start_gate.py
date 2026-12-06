"""FAM-I3: the start gate, the single lease and the safety blocks (004-family invariants.md).

P is about transitions (a lease is granted only through the start gate, ends only by its own session's release or the
purge, a block leaves only through an acknowledgement that names it and that the account holder makes), so J = P has no
field to generate beyond "any gate"; pt-step draws gates of both bands with and without leases and blocks and checks every
command from them, acknowledgements of unknown causes and by a party that is not the account holder (the other kind, a
stranger) included. pt-trace runs from Init, once for a minor's gate and once for an adult's, against a ghost lease slot and a
ghost set of blocks.
"""

from __future__ import annotations

import pytest
from hypothesis import given
from hypothesis import strategies as st
from hypothesis.stateful import RuleBasedStateMachine, invariant, rule

from socratic_ai_tutor.family.domain.band import AgeBand
from socratic_ai_tutor.family.domain.learner_gate import (
    AcknowledgeSafety,
    AcquireLease,
    GrantConsent,
    LearnerGate,
    PurgeGate,
    ReleaseLease,
    RequestDeletion,
    RevokeConsent,
    SetSafetyBlock,
)
from tests.property.family.oracles import check_i3_step
from tests.property.family.strategies import (
    CAUSES,
    DAYS,
    FOREIGN_GUARDIAN,
    HOLDER_PARTY,
    LEARNER,
    OTHER_LEARNER,
    SESSIONS,
    WRONG_KIND_PARTY,
    apply,
    bands,
    commands_for,
    j3_gates,
    near_start_attempts,
    startable_gates,
    with_commands,
)

# --- pt-init ---------------------------------------------------------------------------------------------------------


@pytest.mark.invariant("FAM-I3", "pt-init")
@given(st.sampled_from([LEARNER, "learner-synthetic-9"]), bands)
def test_the_initial_state_has_no_lease_and_no_blocks(learner_id: str, band: AgeBand) -> None:
    gate = LearnerGate.new(learner_id, band)
    assert gate.lease is None and gate.blocks == frozenset()


# --- pt-step ---------------------------------------------------------------------------------------------------------


@pytest.mark.invariant("FAM-I3", "pt-step")
@given(with_commands(j3_gates() | startable_gates()))
def test_every_command_preserves_the_start_gate(pair: tuple) -> None:
    gate, command = pair
    new, events, rejection = apply(gate, command)
    check_i3_step(gate, new, events, command, rejection)


@pytest.mark.invariant("FAM-I3", "pt-step")
@given(near_start_attempts())
def test_a_start_that_fails_exactly_one_guard_is_refused_and_one_that_fails_none_is_accepted(pair: tuple) -> None:
    gate, command = pair
    new, events, rejection = apply(gate, command)
    check_i3_step(gate, new, events, command, rejection)


@pytest.mark.invariant("FAM-I3", "pt-step")
@given(j3_gates() | startable_gates(), st.data())
def test_a_burst_of_commands_preserves_the_start_gate(gate: LearnerGate, data) -> None:
    for _ in range(data.draw(st.integers(1, 8))):
        command, old = data.draw(commands_for(gate)), gate
        gate, events, rejection = apply(gate, command)
        check_i3_step(old, gate, events, command, rejection)


@pytest.mark.invariant("FAM-I3", "pt-step")
@given(j3_gates() | startable_gates(), st.sampled_from(SESSIONS))
def test_a_second_start_is_refused_whoever_holds_the_lease(gate: LearnerGate, session: str) -> None:
    first, _, _ = apply(gate, AcquireLease(session, 720, DAYS[0]))
    if first.lease is None:
        return  # the first start was refused: consent, a block or too few minutes
    second, events, rejection = apply(first, AcquireLease("session-synthetic-9", 720, DAYS[0]))
    assert rejection is not None and second == first and events == ()


@pytest.mark.invariant("FAM-I3", "pt-step")
@given(j3_gates() | startable_gates(), st.sampled_from(CAUSES))
def test_an_acknowledgement_clears_only_its_cause_and_only_for_the_account_holder(gate, cause) -> None:
    """A guardian of this learner for a minor and the learner themselves for an adult: the other kind of party and a stranger,
    of either kind, clear nothing, whatever else is blocked."""
    blocked, _, refused = apply(gate, SetSafetyBlock(cause))
    if refused is not None:
        return  # the learner was deleted: nothing is blocked any more
    for who in (WRONG_KIND_PARTY[gate.band], FOREIGN_GUARDIAN, OTHER_LEARNER):
        refusal_outcome, events, rejection = apply(blocked, AcknowledgeSafety(who, cause))
        assert rejection is not None and refusal_outcome == blocked and events == ()
    freed, _, rejection = apply(blocked, AcknowledgeSafety(HOLDER_PARTY[gate.band], cause))
    assert rejection is None and freed.blocks == blocked.blocks - {cause}


# --- pt-trace --------------------------------------------------------------------------------------------------------


class StartGateTrace(RuleBasedStateMachine):
    """Random runs from Init, for a minor's gate. The ghost keeps the one lease slot and the set of blocks by the spec's text."""

    BAND = AgeBand.MINOR

    def __init__(self) -> None:
        super().__init__()
        self.gate = LearnerGate.new(LEARNER, self.BAND)
        self.account_holder = HOLDER_PARTY[self.BAND]
        self.status = "none"
        self.lease_holder: str | None = None
        self.blocks: set[str] = set()

    def _run(self, command) -> None:
        old = self.gate
        self.gate, events, rejection = apply(old, command)
        check_i3_step(old, self.gate, events, command, rejection)
        if rejection is not None:
            return
        if isinstance(command, GrantConsent):
            self.status = "granted"
        elif isinstance(command, RevokeConsent):
            self.status = "revoked"
        elif isinstance(command, RequestDeletion):
            self.status = "deleted"
        elif isinstance(command, PurgeGate):
            self.lease_holder, self.blocks = None, set()
        elif isinstance(command, SetSafetyBlock):
            self.blocks.add(command.cause)
        elif isinstance(command, AcknowledgeSafety):
            self.blocks.discard(command.cause)
        elif isinstance(command, AcquireLease):
            assert self.status == "granted" and not self.blocks and self.lease_holder is None, "a start passed a closed gate"
            self.lease_holder = command.session_id
        elif isinstance(command, ReleaseLease):
            self.lease_holder = None

    @rule()
    def the_account_holder_consents(self) -> None:
        self._run(GrantConsent(frozenset({"core"}), "form-synthetic-1", frozenset(), frozenset(), self.account_holder))

    @rule()
    def the_account_holder_revokes(self) -> None:
        self._run(RevokeConsent())

    @rule()
    def the_account_holder_deletes(self) -> None:
        self._run(RequestDeletion())

    @rule()
    def purge(self) -> None:
        self._run(PurgeGate())

    @rule(session=st.sampled_from(SESSIONS), day=st.sampled_from(DAYS))
    def a_device_starts(self, session, day) -> None:
        self._run(AcquireLease(session, 600, day))

    @rule(session=st.sampled_from(SESSIONS), used=st.sampled_from([0, 100, 5000]))
    def a_lesson_closes(self, session, used) -> None:
        self._run(ReleaseLease(session, used))

    @rule(cause=st.sampled_from(CAUSES))
    def the_learner_says_something_unsafe(self, cause) -> None:
        self._run(SetSafetyBlock(cause))

    @rule(cause=st.sampled_from(CAUSES))
    def the_account_holder_acknowledges(self, cause) -> None:
        self._run(AcknowledgeSafety(self.account_holder, cause))

    @rule(cause=st.sampled_from(CAUSES))
    def the_other_kind_of_party_tries_to_acknowledge(self, cause) -> None:
        self._run(AcknowledgeSafety(WRONG_KIND_PARTY[self.BAND], cause))

    @rule(cause=st.sampled_from(CAUSES), stranger=st.sampled_from([FOREIGN_GUARDIAN, OTHER_LEARNER]))
    def a_stranger_tries_to_acknowledge(self, cause, stranger) -> None:
        self._run(AcknowledgeSafety(stranger, cause))

    @invariant()
    def the_ghost_agrees(self) -> None:
        assert self.gate.blocks == self.blocks
        assert (None if self.gate.lease is None else self.gate.lease.session_id) == self.lease_holder


class AdultStartGateTrace(StartGateTrace):
    """The same runs for an adult's gate: the learner acknowledges their own blocks, and a guardian's acknowledgement is refused."""

    BAND = AgeBand.ADULT


TestStartGateTrace = StartGateTrace.TestCase
TestStartGateTrace.pytestmark = [pytest.mark.invariant("FAM-I3", "pt-trace")]
TestAdultStartGateTrace = AdultStartGateTrace.TestCase
TestAdultStartGateTrace.pytestmark = [pytest.mark.invariant("FAM-I3", "pt-trace")]
