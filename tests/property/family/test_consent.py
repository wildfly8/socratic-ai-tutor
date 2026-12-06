"""FAM-I1: the consent lifecycle and its epoch (004-family invariants.md). Property evidence for `LearnerGate`.

pt-init: the initial state of either band satisfies J. pt-step: from every state satisfying J (a legal consent history in
either band, with the account holder's kind as the basis while granted, everything else arbitrary), every command, with a party
of either kind or none, leads to a state satisfying J, with the guards the model section states, the party's rule among them
(`kind(by) = holder(band)`). pt-trace: random runs from Init, once for a minor's gate and once for an adult's, against a ghost
record of the consent status, the basis and the epoch, kept outside the implementation.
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
    Consent,
    GrantConsent,
    LearnerGate,
    PurgeGate,
    ReleaseLease,
    RequestDeletion,
    RevokeConsent,
    SetDailyLimit,
    SetSafetyBlock,
    UpdateConsent,
    replay,
)
from tests.property.family.oracles import HOLDER, acceptance, check_i1_step, j1
from tests.property.family.strategies import (
    CAUSES,
    DAYS,
    FOREIGN_GUARDIAN,
    HOLDER_PARTY,
    LEARNER,
    LIMITS_IN_RANGE,
    OTHER_LEARNER,
    REFS,
    SESSIONS,
    WRONG_KIND_PARTY,
    apply,
    bands,
    commands_for,
    hash_sets,
    j1_gates,
    maybe_parties,
    scope_sets,
    scope_sets_with_core,
    startable_gates,
    with_commands,
)

# --- pt-init ---------------------------------------------------------------------------------------------------------


@pytest.mark.invariant("FAM-I1", "pt-init")
@given(st.sampled_from([LEARNER, "learner-synthetic-9", "x"]), bands)
def test_the_initial_state_satisfies_j1_in_both_bands(learner_id: str, band: AgeBand) -> None:
    gate = LearnerGate.new(learner_id, band)
    assert j1(gate)
    assert (gate.band, gate.consent, gate.scopes, gate.vpc_ref, gate.disclosure, gate.basis, gate.epoch, gate.log) == (
        band, Consent.NONE, frozenset(), None, frozenset(), None, 0, ())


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
def test_a_burst_of_commands_preserves_j1(gate: LearnerGate, data) -> None:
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
    st.sampled_from(["holder", "wrong kind", "foreign guardian", "other learner", "nobody"]),
)
def test_the_four_consent_commands_follow_the_transition_table_and_their_own_guards_from_every_state(
    gate, which, scopes, disclosure, required, who
) -> None:
    needs = {"nothing": frozenset(), "all": disclosure, "one more": disclosure | {"entry-hash-9"}}[required]
    party = {"holder": HOLDER_PARTY[gate.band], "wrong kind": WRONG_KIND_PARTY[gate.band], "foreign guardian": FOREIGN_GUARDIAN,
             "other learner": OTHER_LEARNER, "nobody": None}[who]
    command = {
        "grant": GrantConsent(scopes, REFS[0], disclosure, needs, party),
        "update": UpdateConsent(scopes, disclosure, needs, party),
        "revoke": RevokeConsent(),
        "delete": RequestDeletion(),
    }[which]
    new, events, rejection = apply(gate, command)
    check_i1_step(gate, new, events, command, rejection)
    allowed = {"grant": ("none", "revoked"), "update": ("granted",), "revoke": ("granted",),
               "delete": ("none", "granted", "revoked")}[which]
    guards = which not in ("grant", "update") or ("core" in scopes and needs <= disclosure and who == "holder")
    assert (rejection is None) == (gate.consent.value in allowed and guards)  # the spec's text, read again
    assert len(events) == (0 if rejection else 1) and new.epoch == gate.epoch + len(events)


@pytest.mark.invariant("FAM-I1", "pt-step")
@given(j1_gates(), st.data())
def test_replaying_the_log_of_any_run_gives_the_same_j_state(gate: LearnerGate, data) -> None:
    """O4 (rehydration): the state is the fold of `evolve` over the log, and the fold of a J-state's log is a J-state."""
    for _ in range(data.draw(st.integers(1, 6))):
        gate, _, _ = apply(gate, data.draw(commands_for(gate)))
    rebuilt = replay(gate.learner_id, gate.band, gate.log)
    assert j1(rebuilt)
    assert (rebuilt.band, rebuilt.consent, rebuilt.basis, rebuilt.epoch, rebuilt.log) == (
        gate.band, gate.consent, gate.basis, gate.epoch, gate.log)
    if gate.consent is Consent.GRANTED:
        assert (rebuilt.scopes, rebuilt.disclosure, rebuilt.vpc_ref) == (gate.scopes, gate.disclosure, gate.vpc_ref)


@pytest.mark.invariant("FAM-I1", "pt-step")
@given(j1_gates() | startable_gates(), scope_sets_with_core, hash_sets, maybe_parties)
def test_a_consent_is_in_force_for_the_party_that_gave_it_and_only_the_account_holder_can_give_it(
    gate: LearnerGate, scopes, disclosure, party
) -> None:
    """(b): after any accepted grant the basis is the account holder's kind, and a party of the other kind, a stranger or nobody
    leaves the gate exactly as it was."""
    if gate.consent is Consent.GRANTED:
        gate, _, _ = apply(gate, RevokeConsent())  # a grant is accepted from none or revoked
    command = GrantConsent(scopes, REFS[0], disclosure, disclosure, party)
    new, events, rejection = apply(gate, command)
    check_i1_step(gate, new, events, command, rejection)
    if party == HOLDER_PARTY[gate.band] and gate.consent is not Consent.DELETED:
        assert rejection is None and new.basis is not None and new.basis.value == HOLDER[gate.band.value]
    else:
        assert rejection is not None and new == gate


# --- pt-trace --------------------------------------------------------------------------------------------------------


class ConsentTrace(RuleBasedStateMachine):
    """Random runs from Init, for a minor's gate. The ghost record is the consent status, the epoch and the basis the spec's
    text says there should be."""

    BAND = AgeBand.MINOR

    def __init__(self) -> None:
        super().__init__()
        self.gate = LearnerGate.new(LEARNER, self.BAND)
        self.holder = HOLDER_PARTY[self.BAND]
        self.wrong_kind = WRONG_KIND_PARTY[self.BAND]
        self.ghost_status = "none"
        self.ghost_epoch = 0
        self.ghost_scopes: frozenset[str] = frozenset()
        self.ghost_disclosure: frozenset[str] = frozenset()
        self.counter = 0

    def _run(self, command) -> None:
        old = self.gate
        wanted = acceptance(old, command)
        self.gate, events, rejection = apply(old, command)
        check_i1_step(old, self.gate, events, command, rejection)
        assert (rejection is None) == wanted
        if rejection is not None:
            return
        if isinstance(command, (GrantConsent, UpdateConsent)):
            self.ghost_status, self.ghost_scopes, self.ghost_disclosure = "granted", command.scopes, command.disclosure
            self.ghost_epoch += 1
        elif isinstance(command, RevokeConsent):
            self.ghost_status, self.ghost_scopes, self.ghost_disclosure = "revoked", frozenset(), frozenset()
            self.ghost_epoch += 1
        elif isinstance(command, RequestDeletion):
            self.ghost_status, self.ghost_scopes, self.ghost_disclosure = "deleted", frozenset(), frozenset()
            self.ghost_epoch += 1

    @rule(scopes=scope_sets | scope_sets_with_core, disclosure=hash_sets, required=hash_sets, ref=st.sampled_from(REFS))
    def grant(self, scopes, disclosure, required, ref) -> None:
        self._run(GrantConsent(scopes, ref, disclosure, required, self.holder))

    @rule(scopes=scope_sets_with_core, disclosure=hash_sets)
    def grant_with_everything_shown(self, scopes, disclosure) -> None:
        self._run(GrantConsent(scopes, REFS[0], disclosure, disclosure, self.holder))

    @rule(scopes=scope_sets_with_core, disclosure=hash_sets, party=maybe_parties)
    def grant_by_anybody(self, scopes, disclosure, party) -> None:
        self._run(GrantConsent(scopes, REFS[0], disclosure, disclosure, party))

    @rule(scopes=scope_sets_with_core, disclosure=hash_sets)
    def grant_by_the_other_kind_of_party(self, scopes, disclosure) -> None:
        self._run(GrantConsent(scopes, REFS[0], disclosure, disclosure, self.wrong_kind))

    @rule(scopes=scope_sets | scope_sets_with_core, disclosure=hash_sets, required=hash_sets)
    def update(self, scopes, disclosure, required) -> None:
        self._run(UpdateConsent(scopes, disclosure, required, self.holder))

    @rule(scopes=scope_sets_with_core, disclosure=hash_sets)
    def update_with_everything_shown(self, scopes, disclosure) -> None:
        self._run(UpdateConsent(scopes, disclosure, disclosure, self.holder))

    @rule(scopes=scope_sets_with_core, disclosure=hash_sets, party=maybe_parties)
    def update_by_anybody(self, scopes, disclosure, party) -> None:
        self._run(UpdateConsent(scopes, disclosure, disclosure, party))

    @rule()
    def revoke(self) -> None:
        self._run(RevokeConsent())

    @rule()
    def delete(self) -> None:
        self._run(RequestDeletion())

    @rule()
    def purge(self) -> None:
        self._run(PurgeGate())

    @rule(session=st.sampled_from(SESSIONS), day=st.sampled_from(DAYS), seconds=st.sampled_from([180, 720, 4000]))
    def start(self, session, day, seconds) -> None:
        self._run(AcquireLease(session, seconds, day))

    @rule(session=st.sampled_from(SESSIONS), used=st.sampled_from([0, 100, 900]))
    def close(self, session, used) -> None:
        self._run(ReleaseLease(session, used))

    @rule(cause=st.sampled_from(CAUSES))
    def unsafe_response(self, cause) -> None:
        self._run(SetSafetyBlock(cause))

    @rule(cause=st.sampled_from(CAUSES))
    def acknowledge(self, cause) -> None:
        self._run(AcknowledgeSafety(self.holder, cause))

    @rule(day=st.sampled_from(DAYS), seconds=st.sampled_from([600, 1200, 3600]))
    def limit(self, day, seconds) -> None:
        self._run(SetDailyLimit(self.holder, seconds, day))

    @invariant()
    def j1_holds(self) -> None:
        assert j1(self.gate)
        assert self.gate.band is self.BAND, "the band never changes"

    @invariant()
    def the_ghost_agrees(self) -> None:
        assert self.gate.consent.value == self.ghost_status
        assert self.gate.epoch == self.ghost_epoch
        if self.ghost_status == "granted":
            assert (self.gate.scopes, self.gate.disclosure) == (self.ghost_scopes, self.ghost_disclosure)
            assert self.gate.basis is not None and self.gate.basis.value == HOLDER[self.BAND.value]
        else:
            assert (self.gate.scopes, self.gate.disclosure, self.gate.vpc_ref, self.gate.basis) == (
                frozenset(), frozenset(), None, None)

    @invariant()
    def deleted_is_final(self) -> None:
        if self.ghost_status == "deleted":
            assert self.gate.consent is Consent.DELETED

    @invariant()
    def the_log_rebuilds_the_state(self) -> None:
        assert replay(LEARNER, self.BAND, self.gate.log) == self.gate


class AdultConsentTrace(ConsentTrace):
    """The same runs for an adult's gate: the learner is the account holder, a guardian's consent is refused."""

    BAND = AgeBand.ADULT

    @rule(day=st.sampled_from(DAYS), seconds=st.sampled_from(LIMITS_IN_RANGE[AgeBand.ADULT]))
    def limit_in_the_adults_room(self, day, seconds) -> None:
        self._run(SetDailyLimit(self.holder, seconds, day))


TestConsentTrace = ConsentTrace.TestCase
TestConsentTrace.pytestmark = [pytest.mark.invariant("FAM-I1", "pt-trace")]
TestAdultConsentTrace = AdultConsentTrace.TestCase
TestAdultConsentTrace.pytestmark = [pytest.mark.invariant("FAM-I1", "pt-trace")]
