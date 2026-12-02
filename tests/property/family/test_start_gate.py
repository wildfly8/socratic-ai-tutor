"""FAM-I3: the start gate, the single lease and the safety blocks (004-family invariants.md).

P is about transitions (a lease is granted only through the start gate, ends only by its own session's release or the
purge, a block leaves only through an acknowledgement that names it), so J = P has no field to generate beyond "any
gate"; pt-step draws gates with and without leases and blocks and checks every command from them, acknowledgements of
unknown causes and by foreign guardians included. pt-trace runs from Init against a ghost lease slot and a ghost set of
blocks.
"""

from __future__ import annotations

import pytest
from hypothesis import given
from hypothesis import strategies as st
from hypothesis.stateful import RuleBasedStateMachine, invariant, rule

from arkacademy.family.domain.child_gate import (
    AcknowledgeSafety,
    AcquireLease,
    ChildGate,
    GrantConsent,
    LeaseKind,
    PurgeGate,
    ReleaseLease,
    RequestDeletion,
    RevokeConsent,
    SetClassLimit,
    SetDailyLimit,
    SetSafetyBlock,
)
from arkacademy.shared.scope import ClassScope, OperatorScope
from tests.property.family.oracles import check_i3_step
from tests.property.family.strategies import (
    CAUSES,
    CHILD,
    DAYS,
    FOREIGN_GUARDIAN,
    OWN_GUARDIAN,
    SESSIONS,
    apply,
    commands_for,
    j3_gates,
    near_start_attempts,
    startable_gates,
    with_commands,
)

# --- pt-init ---------------------------------------------------------------------------------------------------------


@pytest.mark.invariant("FAM-I3", "pt-init")
@given(st.sampled_from([CHILD, "child-synthetic-9"]))
def test_the_initial_state_has_no_lease_and_no_blocks(child_id: str) -> None:
    gate = ChildGate(child_id)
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
def test_a_burst_of_commands_preserves_the_start_gate(gate: ChildGate, data) -> None:
    for _ in range(data.draw(st.integers(1, 8))):
        command, old = data.draw(commands_for(gate)), gate
        gate, events, rejection = apply(gate, command)
        check_i3_step(old, gate, events, command, rejection)


@pytest.mark.invariant("FAM-I3", "pt-step")
@given(j3_gates() | startable_gates(), st.sampled_from(SESSIONS))
def test_a_second_start_is_refused_whoever_holds_the_lease(gate: ChildGate, session: str) -> None:
    first, _, _ = apply(gate, AcquireLease(session, 720, DAYS[0]))
    if first.lease is None:
        return  # the first start was refused: consent, a block or too few minutes
    second, events, rejection = apply(first, AcquireLease("session-synthetic-9", 720, DAYS[0]))
    assert rejection is not None and second == first and events == ()


@pytest.mark.invariant("FAM-I3", "pt-step")
@given(j3_gates() | startable_gates(), st.sampled_from(CAUSES))
def test_an_acknowledgement_clears_only_its_cause_and_only_for_a_guardian_of_the_child(gate, cause) -> None:
    blocked, _, refused = apply(gate, SetSafetyBlock(cause))
    if refused is not None:
        return  # the child was deleted: nothing is blocked any more
    stranger, _, rejection = apply(blocked, AcknowledgeSafety(FOREIGN_GUARDIAN, cause))
    assert rejection is not None and stranger == blocked
    freed, _, rejection = apply(blocked, AcknowledgeSafety(OWN_GUARDIAN, cause))
    assert rejection is None and freed.blocks == blocked.blocks - {cause}


@pytest.mark.invariant("FAM-I3", "pt-step")
@given(j3_gates() | startable_gates(), st.sampled_from(CAUSES), st.sampled_from(["operator", "class"]),
       st.sampled_from(["operator-synthetic-1", "operator-synthetic-2"]))
def test_no_command_that_changes_a_block_or_a_limit_accepts_a_teachers_scope(gate, cause, kind, operator_id) -> None:
    """FAM-D31: a teacher is a class operator and never a guardian. Whatever the state, a block set or a limit that a guardian
    could change cannot even be asked for under an operator's or a class's scope, so the acknowledgement of a block stays the
    guardian's alone."""
    scope = OperatorScope(operator_id) if kind == "operator" else ClassScope("class-synthetic-1", operator_id)
    blocked, _, _ = apply(gate, SetSafetyBlock(cause))
    for build in (lambda: AcknowledgeSafety(scope, cause), lambda: SetDailyLimit(scope, 1200, DAYS[0]),
                  lambda: SetClassLimit(scope, 1800, DAYS[0])):
        with pytest.raises(ValueError, match="guardian scope"):
            build()  # type: ignore[arg-type]
    assert blocked.blocks >= gate.blocks  # nothing a teacher could do removed a block


# --- pt-trace --------------------------------------------------------------------------------------------------------


class StartGateTrace(RuleBasedStateMachine):
    """Random runs from Init. The ghost keeps the one lease slot and the set of blocks by the spec's text."""

    def __init__(self) -> None:
        super().__init__()
        self.gate = ChildGate(CHILD)
        self.status = "none"
        self.holder: str | None = None
        self.holder_kind: LeaseKind | None = None
        self.group = False  # whether the guardian chose `group_session`
        self.blocks: set[str] = set()

    def _run(self, command) -> None:
        old = self.gate
        self.gate, events, rejection = apply(old, command)
        check_i3_step(old, self.gate, events, command, rejection)
        if rejection is not None:
            return
        if isinstance(command, GrantConsent):
            self.status, self.group = "granted", "group_session" in command.scopes
        elif isinstance(command, RevokeConsent):
            self.status, self.group = "revoked", False
        elif isinstance(command, RequestDeletion):
            self.status, self.group = "deleted", False
        elif isinstance(command, PurgeGate):
            self.holder, self.holder_kind, self.blocks = None, None, set()
        elif isinstance(command, SetSafetyBlock):
            self.blocks.add(command.cause)
        elif isinstance(command, AcknowledgeSafety):
            self.blocks.discard(command.cause)
        elif isinstance(command, AcquireLease):
            assert self.status == "granted" and not self.blocks and self.holder is None, "a start passed a closed gate"
            assert command.kind is LeaseKind.LESSON or self.group, "a class start passed without the guardian's group_session"
            self.holder, self.holder_kind = command.session_id, command.kind
        elif isinstance(command, ReleaseLease):
            self.holder, self.holder_kind = None, None

    @rule()
    def guardian_consents(self) -> None:
        self._run(GrantConsent(frozenset({"core"}), "form-synthetic-1", frozenset(), frozenset()))

    @rule()
    def guardian_consents_to_classes_too(self) -> None:
        self._run(GrantConsent(frozenset({"core", "group_session"}), "form-synthetic-1", frozenset(), frozenset()))

    @rule()
    def guardian_revokes(self) -> None:
        self._run(RevokeConsent())

    @rule()
    def guardian_deletes(self) -> None:
        self._run(RequestDeletion())

    @rule()
    def purge(self) -> None:
        self._run(PurgeGate())

    @rule(session=st.sampled_from(SESSIONS), day=st.sampled_from(DAYS), kind=st.sampled_from(list(LeaseKind)))
    def a_device_starts(self, session, day, kind) -> None:
        self._run(AcquireLease(session, 600, day, kind))

    @rule(session=st.sampled_from(SESSIONS), used=st.sampled_from([0, 100, 5000]))
    def a_lesson_closes(self, session, used) -> None:
        self._run(ReleaseLease(session, used))

    @rule(cause=st.sampled_from(CAUSES))
    def the_child_says_something_unsafe(self, cause) -> None:
        self._run(SetSafetyBlock(cause))

    @rule(cause=st.sampled_from(CAUSES))
    def a_guardian_acknowledges(self, cause) -> None:
        self._run(AcknowledgeSafety(OWN_GUARDIAN, cause))

    @rule(cause=st.sampled_from(CAUSES))
    def a_stranger_tries_to_acknowledge(self, cause) -> None:
        self._run(AcknowledgeSafety(FOREIGN_GUARDIAN, cause))

    @invariant()
    def the_ghost_agrees(self) -> None:
        assert self.gate.blocks == self.blocks
        assert (None if self.gate.lease is None else self.gate.lease.session_id) == self.holder
        assert (None if self.gate.lease is None else self.gate.lease.kind) == self.holder_kind


TestStartGateTrace = StartGateTrace.TestCase
TestStartGateTrace.pytestmark = [pytest.mark.invariant("FAM-I3", "pt-trace")]
