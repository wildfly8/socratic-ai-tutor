"""FAM-I1: the consent lifecycle and its epoch (004-family invariants.md). Property evidence for `ChildGate`.

pt-init: the initial state satisfies J. pt-step: from every state satisfying J (a legal consent history, everything else
arbitrary), every command leads to a state satisfying J, with the guards the model section states. pt-trace: random runs
from Init against a ghost record of the consent status and the epoch, kept outside the implementation.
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
    Consent,
    GrantConsent,
    LeaseKind,
    PurgeGate,
    ReleaseLease,
    RequestDeletion,
    RevokeConsent,
    SetDailyLimit,
    SetSafetyBlock,
    UpdateConsent,
    replay,
)
from tests.property.family.oracles import acceptance, check_i1_step, j1
from tests.property.family.strategies import (
    CAUSES,
    CHILD,
    DAYS,
    OWN_GUARDIAN,
    REFS,
    SESSIONS,
    apply,
    commands_for,
    hash_sets,
    j1_gates,
    scope_sets,
    scope_sets_with_core,
    startable_gates,
    with_commands,
)

# --- pt-init ---------------------------------------------------------------------------------------------------------


@pytest.mark.invariant("FAM-I1", "pt-init")
@given(st.sampled_from([CHILD, "child-synthetic-9", "x"]))
def test_the_initial_state_satisfies_j1(child_id: str) -> None:
    gate = ChildGate(child_id)
    assert j1(gate)
    assert (gate.consent, gate.scopes, gate.vpc_ref, gate.disclosure, gate.epoch, gate.log) == (
        Consent.NONE, frozenset(), None, frozenset(), 0, ())


# --- pt-step ---------------------------------------------------------------------------------------------------------


@pytest.mark.invariant("FAM-I1", "pt-step")
@given(with_commands(j1_gates() | startable_gates()))
def test_every_command_preserves_j1(pair: tuple) -> None:
    gate, command = pair
    assert j1(gate)  # the generator draws only J states
    new, events, rejection = apply(gate, command)
    check_i1_step(gate, new, events, command, rejection)


@pytest.mark.invariant("FAM-I1", "pt-step")
@given(j1_gates() | startable_gates(), st.data())
def test_a_burst_of_commands_preserves_j1(gate: ChildGate, data) -> None:
    for _ in range(data.draw(st.integers(1, 6))):
        command, old = data.draw(commands_for(gate)), gate
        gate, events, rejection = apply(gate, command)
        check_i1_step(old, gate, events, command, rejection)


@pytest.mark.invariant("FAM-I1", "pt-step")
@given(
    j1_gates() | startable_gates(),
    st.sampled_from(["grant", "update", "revoke", "delete"]),
    scope_sets,
    hash_sets,
    st.sampled_from(["nothing", "all", "one more"]),
)
def test_the_four_consent_commands_follow_the_transition_table_and_their_own_guards_from_every_state(
    gate, which, scopes, disclosure, required
) -> None:
    needs = {"nothing": frozenset(), "all": disclosure, "one more": disclosure | {"entry-hash-9"}}[required]
    command = {
        "grant": GrantConsent(scopes, REFS[0], disclosure, needs),
        "update": UpdateConsent(scopes, disclosure, needs),
        "revoke": RevokeConsent(),
        "delete": RequestDeletion(),
    }[which]
    new, events, rejection = apply(gate, command)
    check_i1_step(gate, new, events, command, rejection)
    allowed = {"grant": ("none", "revoked"), "update": ("granted",), "revoke": ("granted",),
               "delete": ("none", "granted", "revoked")}[which]
    guards = which not in ("grant", "update") or ("core" in scopes and needs <= disclosure)
    assert (rejection is None) == (gate.consent.value in allowed and guards)  # the spec's text, read again
    assert len(events) == (0 if rejection else 1) and new.epoch == gate.epoch + len(events)


@pytest.mark.invariant("FAM-I1", "pt-step")
@given(j1_gates(), st.data())
def test_replaying_the_log_of_any_run_gives_the_same_j_state(gate: ChildGate, data) -> None:
    """O4 (rehydration): the state is the fold of `evolve` over the log, and the fold of a J-state's log is a J-state."""
    for _ in range(data.draw(st.integers(1, 6))):
        gate, _, _ = apply(gate, data.draw(commands_for(gate)))
    rebuilt = replay(gate.child_id, gate.log)
    assert j1(rebuilt)
    assert (rebuilt.consent, rebuilt.epoch, rebuilt.log) == (gate.consent, gate.epoch, gate.log)


# --- pt-trace --------------------------------------------------------------------------------------------------------


class ConsentTrace(RuleBasedStateMachine):
    """Random runs from Init. The ghost record is the consent status and epoch the spec's text says there should be."""

    def __init__(self) -> None:
        super().__init__()
        self.gate = ChildGate(CHILD)
        self.ghost_status = "none"
        self.ghost_epoch = 0
        self.ghost_scopes: frozenset[str] = frozenset()
        self.ghost_disclosure: frozenset[str] = frozenset()
        self.ghost_group = False  # the guardian's own choice, by the spec's text: only an argument that names it sets it (e)
        self.counter = 0

    def _run(self, command) -> None:
        old = self.gate
        wanted = acceptance(old, command)
        self.gate, events, rejection = apply(old, command)
        check_i1_step(old, self.gate, events, command, rejection)
        assert (rejection is None) == wanted
        if rejection is not None:
            return
        if isinstance(command, AcquireLease) and command.kind is LeaseKind.CLASS:  # (f)
            assert self.ghost_status == "granted" and self.ghost_group, "a class lease without the guardian's group_session"
        if isinstance(command, (GrantConsent, UpdateConsent)):
            self.ghost_status, self.ghost_scopes, self.ghost_disclosure = "granted", command.scopes, command.disclosure
            self.ghost_group = "group_session" in command.scopes
            self.ghost_epoch += 1
        elif isinstance(command, RevokeConsent):
            self.ghost_status, self.ghost_scopes, self.ghost_disclosure = "revoked", frozenset(), frozenset()
            self.ghost_group = False
            self.ghost_epoch += 1
        elif isinstance(command, RequestDeletion):
            self.ghost_status, self.ghost_scopes, self.ghost_disclosure = "deleted", frozenset(), frozenset()
            self.ghost_group = False
            self.ghost_epoch += 1

    @rule(scopes=scope_sets | scope_sets_with_core, disclosure=hash_sets, required=hash_sets, ref=st.sampled_from(REFS))
    def grant(self, scopes, disclosure, required, ref) -> None:
        self._run(GrantConsent(scopes, ref, disclosure, required))

    @rule(scopes=scope_sets_with_core, disclosure=hash_sets)
    def grant_with_everything_shown(self, scopes, disclosure) -> None:
        self._run(GrantConsent(scopes, REFS[0], disclosure, disclosure))

    @rule(scopes=scope_sets | scope_sets_with_core, disclosure=hash_sets, required=hash_sets)
    def update(self, scopes, disclosure, required) -> None:
        self._run(UpdateConsent(scopes, disclosure, required))

    @rule(scopes=scope_sets_with_core, disclosure=hash_sets)
    def update_with_everything_shown(self, scopes, disclosure) -> None:
        self._run(UpdateConsent(scopes, disclosure, disclosure))

    @rule()
    def revoke(self) -> None:
        self._run(RevokeConsent())

    @rule()
    def delete(self) -> None:
        self._run(RequestDeletion())

    @rule()
    def purge(self) -> None:
        self._run(PurgeGate())

    @rule(disclosure=hash_sets)
    def grant_core_alone(self, disclosure) -> None:
        """A grant of `core` alone is never a class consent (FAM-I1 (e): the scope is never implied)."""
        self._run(GrantConsent(frozenset({"core"}), REFS[0], disclosure, disclosure))

    @rule(disclosure=hash_sets)
    def update_to_core_alone(self, disclosure) -> None:
        self._run(UpdateConsent(frozenset({"core"}), disclosure, disclosure))

    @rule(disclosure=hash_sets)
    def grant_with_the_class(self, disclosure) -> None:
        self._run(GrantConsent(frozenset({"core", "group_session"}), REFS[0], disclosure, disclosure))

    @rule(disclosure=hash_sets)
    def update_with_the_class(self, disclosure) -> None:
        self._run(UpdateConsent(frozenset({"core", "group_session"}), disclosure, disclosure))

    @rule(session=st.sampled_from(SESSIONS), day=st.sampled_from(DAYS), seconds=st.sampled_from([180, 720, 4000]),
          kind=st.sampled_from(list(LeaseKind)))
    def start(self, session, day, seconds, kind) -> None:
        self._run(AcquireLease(session, seconds, day, kind))

    @rule(session=st.sampled_from(SESSIONS), used=st.sampled_from([0, 100, 900]))
    def close(self, session, used) -> None:
        self._run(ReleaseLease(session, used))

    @rule(cause=st.sampled_from(CAUSES))
    def unsafe_response(self, cause) -> None:
        self._run(SetSafetyBlock(cause))

    @rule(cause=st.sampled_from(CAUSES))
    def acknowledge(self, cause) -> None:
        self._run(AcknowledgeSafety(OWN_GUARDIAN, cause))

    @rule(day=st.sampled_from(DAYS), seconds=st.sampled_from([600, 1200, 3600]))
    def limit(self, day, seconds) -> None:
        self._run(SetDailyLimit(OWN_GUARDIAN, seconds, day))

    @invariant()
    def j1_holds(self) -> None:
        assert j1(self.gate)

    @invariant()
    def the_ghost_agrees(self) -> None:
        assert self.gate.consent.value == self.ghost_status
        assert self.gate.epoch == self.ghost_epoch
        if self.ghost_status == "granted":
            assert (self.gate.scopes, self.gate.disclosure) == (self.ghost_scopes, self.ghost_disclosure)
        else:
            assert (self.gate.scopes, self.gate.disclosure, self.gate.vpc_ref) == (frozenset(), frozenset(), None)

    @invariant()
    def the_class_scope_is_only_what_the_guardian_chose(self) -> None:
        assert ("group_session" in self.gate.scopes) == self.ghost_group
        if self.ghost_group:
            assert self.ghost_status == "granted" and "core" in self.gate.scopes

    @invariant()
    def deleted_is_final(self) -> None:
        if self.ghost_status == "deleted":
            assert self.gate.consent is Consent.DELETED

    @invariant()
    def the_log_rebuilds_the_state(self) -> None:
        assert replay(CHILD, self.gate.log) == self.gate


TestConsentTrace = ConsentTrace.TestCase
TestConsentTrace.pytestmark = [pytest.mark.invariant("FAM-I1", "pt-trace")]
