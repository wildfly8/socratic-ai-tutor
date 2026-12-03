"""The concrete examples that specs/004-family/invariants.md names for FAM-I1, FAM-I2 and FAM-I3 (unit evidence)."""

from __future__ import annotations

from dataclasses import replace
from datetime import date, timedelta

import pytest

from socratic_ai_tutor.family.domain.child_gate import (
    AcknowledgeSafety,
    AcquireLease,
    ChildGate,
    Consent,
    GrantConsent,
    Lease,
    LedgerDay,
    ReleaseLease,
    RequestDeletion,
    RevokeConsent,
    SetDailyLimit,
    SetSafetyBlock,
    handle,
)
from socratic_ai_tutor.shared.result import Rejection
from socratic_ai_tutor.shared.scope import GuardianScope

DAY = date(2027, 1, 18)
GUARDIAN = GuardianScope("guardian-synthetic-1", frozenset({"child-synthetic-1"}))


def granted(scopes=frozenset({"core"})) -> ChildGate:
    outcome = handle(ChildGate("child-synthetic-1"), GrantConsent(scopes, "form-synthetic-1", frozenset(), frozenset()))
    assert not isinstance(outcome, Rejection)
    return outcome[0]


def run(gate: ChildGate, command) -> ChildGate:
    outcome = handle(gate, command)
    assert not isinstance(outcome, Rejection), outcome
    return outcome[0]


@pytest.mark.invariant("FAM-I1", "unit")
def test_reconsent_after_a_revocation_raises_the_epoch_twice_in_total() -> None:
    gate = granted()
    assert gate.epoch == 1
    gate = run(gate, RevokeConsent())
    gate = run(gate, GrantConsent(frozenset({"core"}), "form-synthetic-2", frozenset(), frozenset()))
    assert (gate.consent, gate.epoch) == (Consent.GRANTED, 3)  # grant, revoke, grant: the epoch counts the changes
    assert sum(1 for e in gate.log if type(e).__name__.startswith("Consent")) == 3


@pytest.mark.invariant("FAM-I1", "unit")
def test_deletion_is_final() -> None:
    gate = run(granted(), RequestDeletion())
    assert gate.consent is Consent.DELETED
    again = GrantConsent(frozenset({"core"}), "form-synthetic-3", frozenset(), frozenset())
    assert handle(gate, again) == Rejection("consent-deleted")
    assert handle(gate, RevokeConsent()) == Rejection("consent-not-granted")
    assert handle(gate, RequestDeletion()) == Rejection("consent-deleted")


@pytest.mark.invariant("FAM-I2", "unit")
def test_fifteen_of_twenty_minutes_used_gives_a_five_minute_budget() -> None:
    gate = run(granted(), AcquireLease("session-synthetic-1", 15 * 60, DAY))
    gate = run(gate, ReleaseLease("session-synthetic-1", 15 * 60))
    gate = run(gate, AcquireLease("session-synthetic-2", 12 * 60, DAY))  # the plan's budget, capped by the day's remainder
    assert gate.lease is not None and gate.lease.reserved_s == 5 * 60


@pytest.mark.invariant("FAM-I2", "unit")
def test_two_minutes_left_refuses_the_start() -> None:
    gate = run(granted(), AcquireLease("session-synthetic-1", 18 * 60, DAY))
    gate = run(gate, ReleaseLease("session-synthetic-1", 18 * 60))
    assert handle(gate, AcquireLease("session-synthetic-2", 12 * 60, DAY)) == Rejection("no-minutes-left")


@pytest.mark.invariant("FAM-I3", "unit")
def test_a_second_start_is_refused_while_a_lesson_is_paused() -> None:
    gate = run(granted(), AcquireLease("session-synthetic-1", 12 * 60, DAY))  # a paused lesson keeps its lease
    assert handle(gate, AcquireLease("session-synthetic-2", 12 * 60, DAY)) == Rejection("lease-held")


@pytest.mark.invariant("FAM-I3", "unit")
def test_acknowledging_one_of_two_blocks_still_refuses_a_start() -> None:
    gate = run(run(granted(), SetSafetyBlock("event-synthetic-1")), SetSafetyBlock("event-synthetic-2"))
    gate = run(gate, AcknowledgeSafety(GUARDIAN, "event-synthetic-1"))
    assert gate.blocks == frozenset({"event-synthetic-2"})
    assert handle(gate, AcquireLease("session-synthetic-1", 12 * 60, DAY)) == Rejection("safety-block")
    gate = run(gate, AcknowledgeSafety(GUARDIAN, "event-synthetic-2"))
    assert isinstance(handle(gate, AcquireLease("session-synthetic-1", 12 * 60, DAY)), tuple)


@pytest.mark.invariant("FAM-I2", "unit")
def test_p_alone_is_not_inductive_so_j_adds_s1_a_lease_on_a_day_without_a_captured_limit() -> None:
    """The counterexample to induction that a Hypothesis search over P-only states found (invariants.md, FAM-I2)."""
    uncaptured = ChildGate("child-synthetic-1", Consent.GRANTED, frozenset({"core"}), "form-synthetic-1", frozenset(), 1,
                           lease=Lease("session-synthetic-1", DAY, 601, 1), limit_setting_s=1200)
    assert uncaptured.entry(DAY) is None and uncaptured.limit_s(DAY) == 1200  # P holds: 601 <= 1200 (S1 does not)
    broken = run(uncaptured, SetDailyLimit(GUARDIAN, 600, DAY + timedelta(days=1)))
    assert broken.limit_s(DAY) == 600 and broken.lease.reserved_s == 601  # used + reserved > dayLimit: P fails after one step
    captured = replace(uncaptured, ledger=(LedgerDay(DAY, 1200, 0),))  # a J2 state: the lease's day has its limit captured
    kept = run(captured, SetDailyLimit(GUARDIAN, 600, DAY + timedelta(days=1)))
    assert kept.limit_s(DAY) == 1200 and kept.used_s(DAY) + kept.lease.reserved_s <= kept.limit_s(DAY)
