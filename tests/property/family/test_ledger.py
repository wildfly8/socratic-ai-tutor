"""FAM-I2: the daily minutes ledger (004-family invariants.md). Property evidence for `ChildGate`.

J = P ∧ S1: for every day `used + reserved ≤ limit`, and every day with a ledger entry or the lease has its limit
captured. pt-step draws J states (ledgers near the limit, open leases) with everything else arbitrary; pt-trace runs from
Init against a ghost ledger kept in plain dictionaries, outside the implementation.
"""

from __future__ import annotations

import pytest
from hypothesis import given
from hypothesis import strategies as st
from hypothesis.stateful import RuleBasedStateMachine, invariant, rule

from socratic_ai_tutor.family.domain.child_gate import (
    AcquireLease,
    ChildGate,
    GrantConsent,
    ReleaseLease,
    RevokeConsent,
    SetDailyLimit,
)
from tests.property.family.oracles import check_i2_step, j2, reserved_on
from tests.property.family.strategies import (
    CHILD,
    DAYS,
    OWN_GUARDIAN,
    SESSIONS,
    apply,
    commands_for,
    j2_boundary_gates,
    j2_gates,
    near_start_attempts,
    startable_gates,
    with_commands,
)

ledger_states = j2_gates() | j2_boundary_gates() | startable_gates()

# --- pt-init ---------------------------------------------------------------------------------------------------------


@pytest.mark.invariant("FAM-I2", "pt-init")
@given(st.sampled_from([CHILD, "child-synthetic-9"]))
def test_the_initial_state_satisfies_j2(child_id: str) -> None:
    gate = ChildGate(child_id)
    assert j2(gate)
    assert gate.ledger == () and gate.lease is None and gate.limit_setting_s == 1200


# --- pt-step ---------------------------------------------------------------------------------------------------------


@pytest.mark.invariant("FAM-I2", "pt-step")
@given(with_commands(ledger_states))
def test_every_command_preserves_j2(pair: tuple) -> None:
    gate, command = pair
    assert j2(gate)
    new, events, rejection = apply(gate, command)
    check_i2_step(gate, new, events, command, rejection)


@pytest.mark.invariant("FAM-I2", "pt-step")
@given(near_start_attempts())
def test_a_start_at_the_edge_of_three_minutes_and_a_start_that_fails_one_guard(pair: tuple) -> None:
    gate, command = pair
    assert j2(gate)
    new, events, rejection = apply(gate, command)
    check_i2_step(gate, new, events, command, rejection)


@pytest.mark.invariant("FAM-I2", "pt-step")
@given(ledger_states, st.data())
def test_a_burst_of_commands_preserves_j2(gate: ChildGate, data) -> None:
    for _ in range(data.draw(st.integers(1, 8))):
        command, old = data.draw(commands_for(gate)), gate
        gate, events, rejection = apply(gate, command)
        check_i2_step(old, gate, events, command, rejection)


@pytest.mark.invariant("FAM-I2", "pt-step")
@given(ledger_states, st.sampled_from(DAYS), st.sampled_from([600, 1200, 3600]), st.sampled_from([0, 60, 600, 5000]))
def test_a_release_never_charges_more_than_was_reserved_and_a_new_limit_never_reaches_a_captured_day(
    gate: ChildGate, day, limit: int, used: int
) -> None:
    new, _, _ = apply(gate, SetDailyLimit(OWN_GUARDIAN, limit, day))
    assert j2(new)  # whatever the new setting is, no captured day moved
    if new.lease is not None:
        after, _, rejection = apply(new, ReleaseLease(new.lease.session_id, used))
        assert rejection is None and j2(after)
        assert after.lease is None and reserved_on(after, new.lease.day) == 0


# --- pt-trace --------------------------------------------------------------------------------------------------------


class LedgerTrace(RuleBasedStateMachine):
    """Random days, lessons and limit changes. The ghost keeps, per day, the limit captured and the seconds used, and the
    one lease, by the spec's text: a reservation is the request capped at what is left, a release charges the smaller of
    the time used and the reservation to the day the lesson started on, and a new limit never touches a captured day."""

    def __init__(self) -> None:
        super().__init__()
        self.gate = ChildGate(CHILD)
        self.status = "none"
        self.limits: dict = {}
        self.used: dict = {}
        self.lease: tuple | None = None
        self.setting = 1200

    def _left(self, day) -> int:
        return self.limits.get(day, self.setting) - self.used.get(day, 0) - (
            self.lease[2] if self.lease and self.lease[1] == day else 0)

    def _run(self, command) -> None:
        old = self.gate
        self.gate, events, rejection = apply(old, command)
        check_i2_step(old, self.gate, events, command, rejection)

    @rule()
    def guardian_consents(self) -> None:
        self._run(GrantConsent(frozenset({"core"}), "form-synthetic-1", frozenset(), frozenset()))
        if self.gate.consent.value == "granted":
            self.status = "granted"

    @rule()
    def guardian_revokes(self) -> None:
        self._run(RevokeConsent())
        if self.gate.consent.value == "revoked":
            self.status = "revoked"

    @rule(session=st.sampled_from(SESSIONS), day=st.sampled_from(DAYS), seconds=st.sampled_from([1, 180, 720, 1200, 4000]))
    def start(self, session, day, seconds) -> None:
        expected = self.status == "granted" and self.lease is None and self._left(day) >= 180
        left, before = self._left(day), self.gate.lease
        self._run(AcquireLease(session, seconds, day))
        if expected:
            self.limits.setdefault(day, self.setting)
            self.lease = (session, day, min(seconds, left))
            assert (self.gate.lease.session_id, self.gate.lease.day, self.gate.lease.reserved_s) == (session, day, min(seconds, left))
        else:
            assert self.gate.lease == before

    @rule(session=st.sampled_from(SESSIONS), used=st.sampled_from([0, 90, 600, 1500, 5000]))
    def close(self, session, used) -> None:
        self._run(ReleaseLease(session, used))
        if self.lease is not None and self.lease[0] == session:
            self.used[self.lease[1]] = self.used.get(self.lease[1], 0) + min(used, self.lease[2])
            self.lease = None

    @rule(day=st.sampled_from(DAYS), seconds=st.sampled_from([599, 600, 900, 1200, 3600, 3601]))
    def guardian_sets_the_limit(self, day, seconds) -> None:
        self._run(SetDailyLimit(OWN_GUARDIAN, seconds, day))
        if 600 <= seconds <= 3600:
            self.limits.setdefault(day, self.setting)  # today's own limit is captured before the setting changes
            self.setting = seconds

    @invariant()
    def the_ledger_agrees_with_the_ghost(self) -> None:
        assert {e.day: (e.limit_s, e.used_s) for e in self.gate.ledger} == {
            d: (self.limits[d], self.used.get(d, 0)) for d in self.limits}
        assert self.gate.limit_setting_s == self.setting
        expected = None if self.lease is None else (self.lease[0], self.lease[1], self.lease[2])
        actual = None if self.gate.lease is None else (
            self.gate.lease.session_id, self.gate.lease.day, self.gate.lease.reserved_s)
        assert actual == expected

    @invariant()
    def j2_and_the_property_itself_hold(self) -> None:
        assert j2(self.gate)
        for day, limit in self.limits.items():  # P, from the ghost's own numbers
            assert self.used.get(day, 0) + (self.lease[2] if self.lease and self.lease[1] == day else 0) <= limit


TestLedgerTrace = LedgerTrace.TestCase
TestLedgerTrace.pytestmark = [pytest.mark.invariant("FAM-I2", "pt-trace")]
