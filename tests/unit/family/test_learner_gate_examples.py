"""The concrete examples that specs/004-family/invariants.md names for FAM-I1, FAM-I2 and FAM-I3 (unit evidence), for a minor and for an
adult: the account holder is the party that consents, sets the limit and acknowledges a safety block (FAM-D35)."""

from __future__ import annotations

from dataclasses import replace
from datetime import date, timedelta

import pytest

from socratic_ai_tutor.family.domain.band import AgeBand, PartyKind
from socratic_ai_tutor.family.domain.learner_gate import (
    AcknowledgeSafety,
    AcquireLease,
    Consent,
    GrantConsent,
    LearnerGate,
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
from socratic_ai_tutor.shared.scope import GuardianScope, LearnerScope

DAY = date(2027, 1, 18)
GUARDIAN = GuardianScope("guardian-synthetic-1", frozenset({"learner-synthetic-1"}))
SELF = LearnerScope("learner-synthetic-1")
BANDS = [(AgeBand.MINOR, GUARDIAN), (AgeBand.ADULT, SELF)]  # each band with its account holder


def granted(scopes=frozenset({"core"}), band: AgeBand = AgeBand.MINOR, by=GUARDIAN) -> LearnerGate:
    outcome = handle(LearnerGate.new("learner-synthetic-1", band), GrantConsent(scopes, "form-synthetic-1", frozenset(), frozenset(), by))
    assert not isinstance(outcome, Rejection)
    return outcome[0]


def run(gate: LearnerGate, command) -> LearnerGate:
    outcome = handle(gate, command)
    assert not isinstance(outcome, Rejection), outcome
    return outcome[0]


@pytest.mark.invariant("FAM-I1", "unit")
@pytest.mark.parametrize(("band", "holder"), BANDS)
def test_reconsent_after_a_revocation_raises_the_epoch_twice_in_total(band, holder) -> None:
    gate = granted(band=band, by=holder)
    assert gate.epoch == 1
    gate = run(gate, RevokeConsent())
    gate = run(gate, GrantConsent(frozenset({"core"}), "form-synthetic-2", frozenset(), frozenset(), holder))
    assert (gate.consent, gate.epoch) == (Consent.GRANTED, 3)  # grant, revoke, grant: the epoch counts the changes
    assert sum(1 for e in gate.log if type(e).__name__.startswith("Consent")) == 3


@pytest.mark.invariant("FAM-I1", "unit")
@pytest.mark.parametrize(("band", "holder"), BANDS)
def test_deletion_is_final(band, holder) -> None:
    gate = run(granted(band=band, by=holder), RequestDeletion())
    assert gate.consent is Consent.DELETED
    again = GrantConsent(frozenset({"core"}), "form-synthetic-3", frozenset(), frozenset(), holder)
    assert handle(gate, again) == Rejection("consent-deleted")
    assert handle(gate, RevokeConsent()) == Rejection("consent-not-granted")
    assert handle(gate, RequestDeletion()) == Rejection("consent-deleted")


@pytest.mark.invariant("FAM-I1", "unit")
def test_a_minors_gate_refuses_the_learners_own_consent_and_an_adults_gate_a_guardians() -> None:
    wrong = {AgeBand.MINOR: SELF, AgeBand.ADULT: GUARDIAN}
    for band, by in wrong.items():
        refused = handle(LearnerGate.new("learner-synthetic-1", band), GrantConsent(frozenset({"core"}), "form-synthetic-1", frozenset(),
                                                                                  frozenset(), by))
        assert refused == Rejection("party-not-allowed")
    minor, adult = granted(), granted(band=AgeBand.ADULT, by=SELF)
    assert (minor.basis, adult.basis) == (PartyKind.GUARDIAN, PartyKind.SELF)  # the consent in force is the holder's (FAM-I1 (b))


@pytest.mark.invariant("FAM-I1", "unit")
def test_the_band_is_fixed_and_no_command_changes_it() -> None:
    for band, holder in BANDS:
        gate = granted(band=band, by=holder)
        for command in (RevokeConsent(), RequestDeletion(), SetSafetyBlock("event-synthetic-1"), AcquireLease("s", 600, DAY)):
            outcome = handle(gate, command)
            if not isinstance(outcome, Rejection):
                assert outcome[0].band is band


@pytest.mark.invariant("FAM-I2", "unit")
@pytest.mark.parametrize(("band", "holder"), BANDS)
def test_fifteen_of_twenty_minutes_used_gives_a_five_minute_budget(band, holder) -> None:
    gate = replace(granted(band=band, by=holder), limit_setting_s=20 * 60)  # the minor's default limit, set for the adult too
    gate = run(gate, AcquireLease("session-synthetic-1", 15 * 60, DAY))
    gate = run(gate, ReleaseLease("session-synthetic-1", 15 * 60))
    gate = run(gate, AcquireLease("session-synthetic-2", 12 * 60, DAY))  # the plan's budget, capped by the day's remainder
    assert gate.lease is not None and gate.lease.reserved_s == 5 * 60


@pytest.mark.invariant("FAM-I2", "unit")
@pytest.mark.parametrize(("band", "holder"), BANDS)
def test_two_minutes_left_refuses_the_start(band, holder) -> None:
    gate = replace(granted(band=band, by=holder), limit_setting_s=20 * 60)
    gate = run(gate, AcquireLease("session-synthetic-1", 18 * 60, DAY))
    gate = run(gate, ReleaseLease("session-synthetic-1", 18 * 60))
    assert handle(gate, AcquireLease("session-synthetic-2", 12 * 60, DAY)) == Rejection("no-minutes-left")


@pytest.mark.invariant("FAM-I2", "unit")
def test_a_limit_outside_the_bands_bounds_or_by_a_party_that_is_not_the_account_holder_changes_nothing() -> None:
    minor, adult = granted(), granted(band=AgeBand.ADULT, by=SELF)
    for gate, holder, other, too_small, too_big in ((minor, GUARDIAN, SELF, 9 * 60, 61 * 60), (adult, SELF, GUARDIAN, 9 * 60, 241 * 60)):
        assert handle(gate, SetDailyLimit(holder, too_small, DAY)) == Rejection("limit-out-of-range")
        assert handle(gate, SetDailyLimit(holder, too_big, DAY)) == Rejection("limit-out-of-range")
        assert handle(gate, SetDailyLimit(other, 30 * 60, DAY)) == Rejection("party-not-allowed")
        assert run(gate, SetDailyLimit(holder, 30 * 60, DAY)).limit_setting_s == 30 * 60


@pytest.mark.invariant("FAM-I3", "unit")
def test_a_second_start_is_refused_while_a_lesson_is_paused() -> None:
    gate = run(granted(), AcquireLease("session-synthetic-1", 12 * 60, DAY))  # a paused lesson keeps its lease
    assert handle(gate, AcquireLease("session-synthetic-2", 12 * 60, DAY)) == Rejection("lease-held")


@pytest.mark.invariant("FAM-I3", "unit")
@pytest.mark.parametrize(("band", "holder"), BANDS)
def test_acknowledging_one_of_two_blocks_still_refuses_a_start(band, holder) -> None:
    gate = run(run(granted(band=band, by=holder), SetSafetyBlock("event-synthetic-1")), SetSafetyBlock("event-synthetic-2"))
    gate = run(gate, AcknowledgeSafety(holder, "event-synthetic-1"))
    assert gate.blocks == frozenset({"event-synthetic-2"})
    assert handle(gate, AcquireLease("session-synthetic-1", 12 * 60, DAY)) == Rejection("safety-block")
    gate = run(gate, AcknowledgeSafety(holder, "event-synthetic-2"))
    assert isinstance(handle(gate, AcquireLease("session-synthetic-1", 12 * 60, DAY)), tuple)


@pytest.mark.invariant("FAM-I3", "unit")
def test_a_minors_own_acknowledgement_and_a_guardians_acknowledgement_of_an_adults_block_are_refused() -> None:
    minor = run(granted(), SetSafetyBlock("event-synthetic-1"))
    adult = run(granted(band=AgeBand.ADULT, by=SELF), SetSafetyBlock("event-synthetic-1"))
    assert handle(minor, AcknowledgeSafety(SELF, "event-synthetic-1")) == Rejection("party-not-allowed")
    assert handle(adult, AcknowledgeSafety(GUARDIAN, "event-synthetic-1")) == Rejection("party-not-allowed")
    for gate in (minor, adult):  # the block stays and a start is still refused
        assert gate.blocks == frozenset({"event-synthetic-1"})
        assert handle(gate, AcquireLease("session-synthetic-1", 12 * 60, DAY)) == Rejection("safety-block")


@pytest.mark.invariant("FAM-I2", "unit")
def test_p_alone_is_not_inductive_so_j_adds_s1_a_lease_on_a_day_without_a_captured_limit() -> None:
    """The counterexample to induction that a Hypothesis search over P-only states found (invariants.md, FAM-I2)."""
    uncaptured = LearnerGate("learner-synthetic-1", AgeBand.MINOR, Consent.GRANTED, frozenset({"core"}), "form-synthetic-1", frozenset(), 1,
                           lease=Lease("session-synthetic-1", DAY, 601, 1), limit_setting_s=1200, basis=PartyKind.GUARDIAN)
    assert uncaptured.entry(DAY) is None and uncaptured.limit_s(DAY) == 1200  # P holds: 601 <= 1200 (S1 does not)
    broken = run(uncaptured, SetDailyLimit(GUARDIAN, 600, DAY + timedelta(days=1)))
    assert broken.limit_s(DAY) == 600 and broken.lease.reserved_s == 601  # used + reserved > dayLimit: P fails after one step
    captured = replace(uncaptured, ledger=(LedgerDay(DAY, 1200, 0),))  # a J2 state: the lease's day has its limit captured
    kept = run(captured, SetDailyLimit(GUARDIAN, 600, DAY + timedelta(days=1)))
    assert kept.limit_s(DAY) == 1200 and kept.used_s(DAY) + kept.lease.reserved_s <= kept.limit_s(DAY)
