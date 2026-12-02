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

from arkacademy.family.domain.child_gate import (
    AcquireLease,
    ChildGate,
    GrantConsent,
    LeaseKind,
    ReleaseLease,
    RevokeConsent,
    SetClassLimit,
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
    """Random days, lessons, classes and limit changes. The ghost keeps, per kind of lease and per day, the limit captured
    and the seconds used, and the one lease, by the spec's text: a reservation is the request capped at what is left in the
    pair of its kind, a release charges the smaller of the time used and the reservation to the day and the pair of the
    lease, and a new limit (of either pair) never touches a captured day nor the other pair."""

    def __init__(self) -> None:
        super().__init__()
        self.gate = ChildGate(CHILD)
        self.status = "none"
        self.limits: dict = {LeaseKind.LESSON: {}, LeaseKind.CLASS: {}}
        self.used: dict = {LeaseKind.LESSON: {}, LeaseKind.CLASS: {}}
        self.lease: tuple | None = None  # (session, day, reserved, kind)
        self.setting = {LeaseKind.LESSON: 1200, LeaseKind.CLASS: 3600}

    def _left(self, day, kind) -> int:
        reserved = self.lease[2] if self.lease and self.lease[1] == day and self.lease[3] is kind else 0
        return self.limits[kind].get(day, self.setting[kind]) - self.used[kind].get(day, 0) - reserved

    def _run(self, command) -> None:
        old = self.gate
        self.gate, events, rejection = apply(old, command)
        check_i2_step(old, self.gate, events, command, rejection)

    @rule()
    def guardian_consents(self) -> None:
        self._run(GrantConsent(frozenset({"core", "group_session"}), "form-synthetic-1", frozenset(), frozenset()))
        if self.gate.consent.value == "granted":
            self.status = "granted"

    @rule()
    def guardian_revokes(self) -> None:
        self._run(RevokeConsent())
        if self.gate.consent.value == "revoked":
            self.status = "revoked"

    @rule(session=st.sampled_from(SESSIONS), day=st.sampled_from(DAYS), seconds=st.sampled_from([1, 180, 720, 1200, 4000]),
          kind=st.sampled_from(list(LeaseKind)))
    def start(self, session, day, seconds, kind) -> None:
        expected = self.status == "granted" and self.lease is None and self._left(day, kind) >= 180
        left, before = self._left(day, kind), self.gate.lease
        self._run(AcquireLease(session, seconds, day, kind))
        if expected:
            self.limits[kind].setdefault(day, self.setting[kind])
            self.lease = (session, day, min(seconds, left), kind)
            lease = self.gate.lease
            assert (lease.session_id, lease.day, lease.reserved_s, lease.kind) == (session, day, min(seconds, left), kind)
        else:
            assert self.gate.lease == before

    @rule(session=st.sampled_from(SESSIONS), used=st.sampled_from([0, 90, 600, 1500, 5000]))
    def close(self, session, used) -> None:
        self._run(ReleaseLease(session, used))
        if self.lease is not None and self.lease[0] == session:
            kind = self.lease[3]
            self.used[kind][self.lease[1]] = self.used[kind].get(self.lease[1], 0) + min(used, self.lease[2])
            self.lease = None

    @rule(day=st.sampled_from(DAYS), seconds=st.sampled_from([599, 600, 900, 1200, 3600, 3601]))
    def guardian_sets_the_limit(self, day, seconds) -> None:
        self._run(SetDailyLimit(OWN_GUARDIAN, seconds, day))
        if 600 <= seconds <= 3600:
            self.limits[LeaseKind.LESSON].setdefault(day, self.setting[LeaseKind.LESSON])  # today's own limit is captured first
            self.setting[LeaseKind.LESSON] = seconds

    @rule(day=st.sampled_from(DAYS), seconds=st.sampled_from([899, 900, 1800, 3600, 7200, 7201]))
    def guardian_sets_the_class_limit(self, day, seconds) -> None:
        self._run(SetClassLimit(OWN_GUARDIAN, seconds, day))
        if 900 <= seconds <= 7200:
            self.limits[LeaseKind.CLASS].setdefault(day, self.setting[LeaseKind.CLASS])
            self.setting[LeaseKind.CLASS] = seconds

    @invariant()
    def the_ledger_agrees_with_the_ghost(self) -> None:
        for kind in LeaseKind:
            pair = (lambda e: (e.limit_s, e.used_s)) if kind is LeaseKind.LESSON else (lambda e: (e.class_limit_s, e.class_used_s))
            assert {e.day: pair(e) for e in self.gate.ledger if pair(e)[0] is not None} == {
                d: (self.limits[kind][d], self.used[kind].get(d, 0)) for d in self.limits[kind]}, kind
        assert self.gate.limit_setting_s == self.setting[LeaseKind.LESSON]
        assert self.gate.class_limit_setting_s == self.setting[LeaseKind.CLASS]
        actual = None if self.gate.lease is None else (
            self.gate.lease.session_id, self.gate.lease.day, self.gate.lease.reserved_s, self.gate.lease.kind)
        assert actual == self.lease

    @invariant()
    def j2_and_the_property_itself_hold(self) -> None:
        assert j2(self.gate)
        for kind in LeaseKind:  # P, from the ghost's own numbers: a class never charges a lesson's minutes, nor the reverse
            for day, limit in self.limits[kind].items():
                held = self.lease[2] if self.lease and self.lease[1] == day and self.lease[3] is kind else 0
                assert self.used[kind].get(day, 0) + held <= limit


TestLedgerTrace = LedgerTrace.TestCase
TestLedgerTrace.pytestmark = [pytest.mark.invariant("FAM-I2", "pt-trace")]
