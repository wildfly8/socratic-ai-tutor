"""`LearnerGate` commands, events and state, one fact at a time: exact rejection codes, exact events, exact effects.

The property tests (`tests/property/family`) check the invariants over every state; these pin the names and the numbers. The gate
has the learner's band and the commands that depend on who asks carry the party that acts (FAM-D35): a guardian of the learner or
the learner's own scope, of which only the account holder's kind is accepted, a guardian for a minor and the learner for an adult.
"""

from __future__ import annotations

import re
from datetime import date, datetime

import pytest

from socratic_ai_tutor.family.domain.band import AgeBand, PartyKind, holder_of
from socratic_ai_tutor.family.domain.learner_gate import (
    DEFAULT_DAILY_LIMIT_S,
    DEFAULT_LIMITS,
    AcknowledgeSafety,
    AcquireLease,
    Consent,
    ConsentGranted,
    ConsentRevoked,
    ConsentUpdated,
    DailyLimitSet,
    DeletionRequested,
    GatePurged,
    GrantConsent,
    LearnerGate,
    Lease,
    LeaseAcquired,
    LeaseReleased,
    LedgerDay,
    LimitBounds,
    LimitPolicy,
    PurgeGate,
    ReleaseLease,
    RequestDeletion,
    RevokeConsent,
    SafetyAcknowledged,
    SafetyBlockSet,
    SetDailyLimit,
    SetSafetyBlock,
    UpdateConsent,
    check_for_commit,
    decide,
    evolve,
    handle,
    replay,
)
from socratic_ai_tutor.shared.result import Rejection
from socratic_ai_tutor.shared.scope import GuardianScope, LearnerScope

LEARNER = "learner-synthetic-1"
D0, D1, D2 = date(2027, 1, 18), date(2027, 1, 19), date(2027, 1, 20)
OWN = GuardianScope("guardian-synthetic-1", frozenset({LEARNER}))  # a guardian of this learner
STRANGER = GuardianScope("guardian-synthetic-2", frozenset({"learner-synthetic-2"}))  # a guardian of another learner
SELF = LearnerScope(LEARNER)  # the learner's own scope
OTHER_LEARNER = LearnerScope("learner-synthetic-2")
CORE = frozenset({"core"})
MINOR, ADULT = AgeBand.MINOR, AgeBand.ADULT


def holder(band: AgeBand):
    """The party that is the account holder of a gate of this band: a guardian for a minor, the learner for an adult."""
    return OWN if band is MINOR else SELF


def gate(band: AgeBand = MINOR, **fields) -> LearnerGate:
    return LearnerGate(LEARNER, band, **fields)


def granted(band: AgeBand = MINOR, **fields) -> LearnerGate:
    base = dict(consent=Consent.GRANTED, scopes=CORE, vpc_ref="form-synthetic-1", disclosure=frozenset({"h1"}), epoch=1,
                basis=holder_of(band))
    return gate(band, **{**base, **fields})


def reject(g: LearnerGate, command) -> str:
    outcome = decide(g, command)
    assert isinstance(outcome, Rejection), outcome
    assert outcome.detail == ""
    return outcome.code


def grant(scopes=CORE, by=OWN, vpc_ref="form-synthetic-1", disclosure=frozenset(), required=frozenset()) -> GrantConsent:
    return GrantConsent(scopes, vpc_ref, disclosure, required, by)


# --- malformed commands cannot be built --------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("build", "message"),
    [
        (lambda: GrantConsent({"core"}, "f", frozenset(), frozenset()), "scopes are a frozenset of consent scopes"),
        (lambda: GrantConsent(frozenset({"core", "camera"}), "f", frozenset(), frozenset()),
         "scopes are a frozenset of consent scopes"),
        (lambda: GrantConsent(CORE, "has space", frozenset(), frozenset()), "a verification reference is a short identifier"),
        (lambda: GrantConsent(CORE, "f", {"h"}, frozenset()), "a disclosure is a frozenset"),
        (lambda: GrantConsent(CORE, "f", frozenset({""}), frozenset()), "a disclosure is a short identifier"),
        (lambda: GrantConsent(CORE, "f", frozenset(), ["h"]), "a requirement is a frozenset"),
        (lambda: GrantConsent(CORE, "f", frozenset(), frozenset({"a b"})), "a requirement is a short identifier"),
        (lambda: GrantConsent(CORE, "f", frozenset(), frozenset(), "guardian-synthetic-1"),
         "a party is a guardian scope or a learner scope"),
        (lambda: UpdateConsent(["core"], frozenset(), frozenset()), "scopes are a frozenset of consent scopes"),
        (lambda: UpdateConsent(CORE, {"h"}, frozenset()), "a disclosure is a frozenset"),
        (lambda: UpdateConsent(CORE, frozenset(), ("h",)), "a requirement is a frozenset"),
        (lambda: UpdateConsent(CORE, frozenset(), frozenset(), object()), "a party is a guardian scope or a learner scope"),
        (lambda: AcquireLease("", 600, D0), "a session id is a short identifier"),
        (lambda: AcquireLease("s", 0, D0), "the requested budget is a whole number of seconds, at least 1"),
        (lambda: AcquireLease("s", True, D0), "the requested budget is a whole number of seconds, at least 1"),
        (lambda: AcquireLease("s", 60.0, D0), "the requested budget is a whole number of seconds, at least 1"),
        (lambda: AcquireLease("s", 600, datetime(2027, 1, 18, 9, 0)), "a day is a calendar date"),
        (lambda: AcquireLease("s", 600, "2027-01-18"), "a day is a calendar date"),
        (lambda: ReleaseLease("a b", 0), "a session id is a short identifier"),
        (lambda: ReleaseLease("s", -1), "the time used is a whole number of seconds, at least 0"),
        (lambda: ReleaseLease("s", None), "the time used is a whole number of seconds, at least 0"),
        (lambda: SetSafetyBlock(""), "a cause is a short identifier"),
        (lambda: AcknowledgeSafety("guardian-synthetic-1", "c"), "an acknowledgement carries a party"),
        (lambda: AcknowledgeSafety(None, "c"), "an acknowledgement carries a party"),
        (lambda: AcknowledgeSafety(OWN, "c d"), "a cause is a short identifier"),
        (lambda: SetDailyLimit("guardian-synthetic-1", 600, D0), "a limit change carries a party"),
        (lambda: SetDailyLimit(OWN, 600.5, D0), "a limit is a whole number of seconds"),
        (lambda: SetDailyLimit(OWN, True, D0), "a limit is a whole number of seconds"),
        (lambda: SetDailyLimit(OWN, 600, None), "a day is a calendar date"),
        (lambda: SetDailyLimit(OWN, 600, D0, "ten minutes"), "a limit change is given a limit policy"),
        (lambda: PurgeGate("ten minutes"), "a purge is given a limit policy"),
        (lambda: LearnerGate("has space", MINOR), "a learner id is a short identifier"),
        (lambda: LearnerGate(LEARNER, "minor"), "a gate has an age band"),
        (lambda: LearnerGate(LEARNER, None), "a gate has an age band"),
        (lambda: LearnerGate(LEARNER, MINOR, basis="guardian"), "a basis is a kind of party or none"),
        (lambda: LimitBounds(0, 600, 3600), "a limit is a whole number of seconds, at least 1"),
        (lambda: LimitBounds(600, True, 3600), "a limit is a whole number of seconds, at least 1"),
        (lambda: LimitBounds(600, 1200.0, 3600), "a limit is a whole number of seconds, at least 1"),
        (lambda: LimitBounds(600, 300, 3600), "a limit's default lies between its bounds"),
        (lambda: LimitBounds(600, 4000, 3600), "a limit's default lies between its bounds"),
    ],
)
def test_a_malformed_command_cannot_be_built(build, message: str) -> None:
    with pytest.raises(ValueError, match=f"^{re.escape(message)}$"):
        build()


def test_well_formed_commands_are_built_as_given() -> None:
    assert AcquireLease("s", 1, D0).requested_s == 1 and ReleaseLease("s", 0).used_s == 0
    assert SetDailyLimit(OWN, 0, D0).limit_s == 0  # a limit out of range is a refusal of `decide`, not a malformed command
    assert GrantConsent(CORE, "f", frozenset(), frozenset()).by is None  # no party is a refusal of `decide`, so it can be built
    assert UpdateConsent(CORE, frozenset(), frozenset()).by is None
    assert LimitBounds(600, 600, 600).default_s == 600  # the bounds and the default may coincide


def test_an_unknown_command_or_event_is_a_programming_error() -> None:
    with pytest.raises(TypeError, match="^not a gate command$"):
        decide(gate(), object())
    with pytest.raises(TypeError, match="^not a gate event$"):
        evolve(gate(), object())


# --- the band, the limits by band, the initial gate ------------------------------------------------------------------------


def test_the_limits_by_band_are_the_provisional_ones_of_fam_d6() -> None:
    assert LimitPolicy() == DEFAULT_LIMITS
    assert (DEFAULT_LIMITS.minor.minimum_s, DEFAULT_LIMITS.minor.default_s, DEFAULT_LIMITS.minor.maximum_s) == (600, 1200, 3600)
    assert (DEFAULT_LIMITS.adult.minimum_s, DEFAULT_LIMITS.adult.default_s, DEFAULT_LIMITS.adult.maximum_s) == (600, 3600, 14400)
    assert DEFAULT_LIMITS.of(MINOR) is DEFAULT_LIMITS.minor and DEFAULT_LIMITS.of(ADULT) is DEFAULT_LIMITS.adult
    assert DEFAULT_DAILY_LIMIT_S == 1200


@pytest.mark.invariant("FAM-I1", "unit")
def test_a_new_gate_has_the_band_it_was_created_with_no_consent_and_the_limit_of_its_band() -> None:
    minor, adult = LearnerGate.new(LEARNER, MINOR), LearnerGate.new(LEARNER, ADULT)
    assert (minor.band, minor.consent, minor.basis, minor.epoch, minor.log, minor.limit_setting_s) == (
        MINOR, Consent.NONE, None, 0, (), 1200)
    assert (adult.band, adult.consent, adult.basis, adult.epoch, adult.log, adult.limit_setting_s) == (
        ADULT, Consent.NONE, None, 0, (), 3600)
    configured = LimitPolicy(minor=LimitBounds(300, 900, 1800), adult=LimitBounds(300, 2400, 7200))
    assert LearnerGate.new(LEARNER, MINOR, configured).limit_setting_s == 900
    assert LearnerGate.new(LEARNER, ADULT, configured).limit_setting_s == 2400


# --- who acts: the party and the account holder --------------------------------------------------------------------------------


@pytest.mark.invariant("FAM-I1", "unit")
@pytest.mark.parametrize("band", [MINOR, ADULT])
def test_a_grant_by_the_account_holder_is_accepted_and_records_the_kind_of_party(band: AgeBand) -> None:
    command = grant(frozenset({"core", "audio"}), holder(band), "form-synthetic-1", frozenset({"h1", "h2"}), frozenset({"h1"}))
    expected = (ConsentGranted(frozenset({"core", "audio"}), "form-synthetic-1", frozenset({"h1", "h2"}), holder_of(band)),)
    assert decide(gate(band), command) == expected
    assert decide(gate(band, consent=Consent.REVOKED), command) == expected
    state = handle(gate(band), command)[0]
    assert state.basis is holder_of(band) and state.consent is Consent.GRANTED


@pytest.mark.invariant("FAM-I1", "unit")
@pytest.mark.parametrize(("band", "wrong"), [(MINOR, SELF), (ADULT, OWN)])
def test_a_grant_by_the_other_kind_of_party_is_refused_and_changes_nothing(band: AgeBand, wrong) -> None:
    g = gate(band)
    assert reject(g, grant(by=wrong)) == "party-not-allowed"
    assert handle(g, grant(by=wrong)) == Rejection("party-not-allowed")


@pytest.mark.invariant("FAM-I1", "unit")
@pytest.mark.parametrize("band", [MINOR, ADULT])
def test_a_command_with_no_party_or_a_party_with_no_relation_to_the_learner_is_refused(band: AgeBand) -> None:
    g = gate(band)
    assert reject(g, GrantConsent(CORE, "f", frozenset(), frozenset())) == "party-not-allowed"
    assert reject(granted(band), UpdateConsent(CORE, frozenset(), frozenset())) == "party-not-allowed"
    assert reject(g, grant(by=STRANGER)) == "not-a-guardian-of-this-learner"  # a guardian that does not cover this learner
    assert reject(g, grant(by=OTHER_LEARNER)) == "wrong-learner"  # another learner's own scope
    assert reject(granted(band), UpdateConsent(CORE, frozenset(), frozenset(), STRANGER)) == "not-a-guardian-of-this-learner"
    assert reject(granted(band), UpdateConsent(CORE, frozenset(), frozenset(), OTHER_LEARNER)) == "wrong-learner"


@pytest.mark.invariant("FAM-I1", "unit")
def test_the_party_is_checked_before_the_state_so_that_a_stranger_learns_nothing_of_it() -> None:
    for state in (Consent.NONE, Consent.GRANTED, Consent.REVOKED, Consent.DELETED):
        assert reject(gate(MINOR, consent=state), grant(by=SELF)) == "party-not-allowed"
        assert reject(gate(ADULT, consent=state), grant(by=STRANGER)) == "not-a-guardian-of-this-learner"
        assert reject(gate(MINOR, consent=state), UpdateConsent(CORE, frozenset(), frozenset(), SELF)) == "party-not-allowed"


@pytest.mark.parametrize(
    ("state", "scopes", "disclosure", "required", "code"),
    [
        (Consent.DELETED, CORE, frozenset(), frozenset(), "consent-deleted"),
        (Consent.GRANTED, CORE, frozenset(), frozenset(), "consent-already-granted"),
        (Consent.NONE, frozenset({"audio"}), frozenset(), frozenset(), "core-scope-required"),
        (Consent.REVOKED, frozenset(), frozenset(), frozenset(), "core-scope-required"),
        (Consent.NONE, CORE, frozenset({"h1"}), frozenset({"h1", "h2"}), "disclosure-incomplete"),
        (Consent.NONE, CORE, frozenset(), frozenset({"h1"}), "disclosure-incomplete"),
    ],
)
@pytest.mark.parametrize("band", [MINOR, ADULT])
def test_a_grant_is_refused_with_the_first_guard_that_fails(band, state, scopes, disclosure, required, code) -> None:
    assert reject(gate(band, consent=state), grant(scopes, holder(band), "form-synthetic-1", disclosure, required)) == code


def test_the_grant_guards_are_checked_in_order() -> None:
    both = grant(frozenset({"audio"}), OWN, "form-synthetic-1", frozenset(), frozenset({"h1"}))
    assert reject(gate(), both) == "core-scope-required"
    assert reject(gate(consent=Consent.DELETED), both) == "consent-deleted"
    assert reject(gate(consent=Consent.GRANTED), both) == "consent-already-granted"


@pytest.mark.parametrize("band", [MINOR, ADULT])
def test_an_update_replaces_the_scopes_and_the_disclosure_and_keeps_the_basis(band: AgeBand) -> None:
    command = UpdateConsent(frozenset({"core", "research"}), frozenset({"h2"}), frozenset({"h2"}), holder(band))
    assert decide(granted(band), command) == (ConsentUpdated(frozenset({"core", "research"}), frozenset({"h2"}), holder_of(band)),)
    assert handle(granted(band), command)[0].basis is holder_of(band)


@pytest.mark.parametrize(
    ("state", "scopes", "disclosure", "required", "code"),
    [
        (Consent.NONE, CORE, frozenset(), frozenset(), "consent-not-granted"),
        (Consent.REVOKED, CORE, frozenset(), frozenset(), "consent-not-granted"),
        (Consent.DELETED, CORE, frozenset(), frozenset(), "consent-not-granted"),
        (Consent.GRANTED, frozenset({"audio"}), frozenset(), frozenset(), "core-scope-required"),
        (Consent.GRANTED, CORE, frozenset({"h1"}), frozenset({"h2"}), "disclosure-incomplete"),
    ],
)
def test_an_update_is_refused_with_the_first_guard_that_fails(state, scopes, disclosure, required, code) -> None:
    assert reject(gate(consent=state), UpdateConsent(scopes, disclosure, required, OWN)) == code


@pytest.mark.invariant("FAM-I1", "unit")
@pytest.mark.parametrize("band", [MINOR, ADULT])
def test_a_revocation_needs_granted_consent_and_clears_the_basis(band: AgeBand) -> None:
    assert decide(granted(band), RevokeConsent()) == (ConsentRevoked(),)
    assert handle(granted(band), RevokeConsent())[0].basis is None
    for state in (Consent.NONE, Consent.REVOKED, Consent.DELETED):
        assert reject(gate(band, consent=state), RevokeConsent()) == "consent-not-granted"


@pytest.mark.invariant("FAM-I1", "unit")
@pytest.mark.parametrize("band", [MINOR, ADULT])
def test_a_deletion_is_accepted_from_every_state_but_deleted_and_clears_the_basis(band: AgeBand) -> None:
    for state in (Consent.NONE, Consent.GRANTED, Consent.REVOKED):
        assert decide(gate(band, consent=state), RequestDeletion()) == (DeletionRequested(),)
    assert reject(gate(band, consent=Consent.DELETED), RequestDeletion()) == "consent-deleted"
    assert handle(granted(band), RequestDeletion())[0].basis is None


def test_the_purge_needs_a_deleted_learner_and_names_the_limit_its_band_goes_back_to() -> None:
    assert decide(gate(MINOR, consent=Consent.DELETED), PurgeGate()) == (GatePurged(1200),)
    assert decide(gate(ADULT, consent=Consent.DELETED), PurgeGate()) == (GatePurged(3600),)
    configured = LimitPolicy(minor=LimitBounds(300, 900, 1800), adult=LimitBounds(300, 2400, 7200))
    assert decide(gate(MINOR, consent=Consent.DELETED), PurgeGate(configured)) == (GatePurged(900),)
    assert decide(gate(ADULT, consent=Consent.DELETED), PurgeGate(configured)) == (GatePurged(2400),)
    for state in (Consent.NONE, Consent.GRANTED, Consent.REVOKED):
        assert reject(gate(consent=state), PurgeGate()) == "consent-not-deleted"


# --- the start gate and the ledger ---------------------------------------------------------------------------------------


def test_a_start_reserves_the_request_when_the_day_has_room() -> None:
    assert decide(granted(), AcquireLease("session-synthetic-1", 720, D0)) == (
        LeaseAcquired("session-synthetic-1", D0, 720, 1200, 1),)


def test_a_start_is_capped_at_what_is_left_and_carries_the_epoch_it_started_under() -> None:
    g = granted(epoch=4, ledger=(LedgerDay(D0, 1200, 900),))
    assert decide(g, AcquireLease("session-synthetic-1", 720, D0)) == (LeaseAcquired("session-synthetic-1", D0, 300, 1200, 4),)


def test_a_start_on_a_new_day_uses_the_setting_in_force() -> None:
    g = granted(ledger=(LedgerDay(D0, 600, 0),), limit_setting_s=3000)
    assert decide(g, AcquireLease("s", 4000, D1)) == (LeaseAcquired("s", D1, 3000, 3000, 1),)
    assert decide(g, AcquireLease("s", 4000, D0)) == (LeaseAcquired("s", D0, 600, 600, 1),)  # the captured limit, not the setting


@pytest.mark.parametrize("band", [MINOR, ADULT])
def test_the_start_gate_is_the_same_for_both_bands(band: AgeBand) -> None:
    g = granted(band, limit_setting_s=LearnerGate.new(LEARNER, band).limit_setting_s)
    assert decide(g, AcquireLease("s", 100000, D0)) == (LeaseAcquired("s", D0, g.limit_setting_s, g.limit_setting_s, 1),)


def test_three_minutes_left_are_enough_and_one_second_less_is_not() -> None:
    assert decide(granted(ledger=(LedgerDay(D0, 1200, 1020),)), AcquireLease("s", 600, D0)) == (
        LeaseAcquired("s", D0, 180, 1200, 1),)
    assert reject(granted(ledger=(LedgerDay(D0, 1200, 1021),)), AcquireLease("s", 600, D0)) == "no-minutes-left"


@pytest.mark.parametrize(
    ("fields", "code"),
    [
        (dict(consent=Consent.NONE), "consent-not-granted"),
        (dict(consent=Consent.REVOKED), "consent-not-granted"),
        (dict(consent=Consent.DELETED), "consent-not-granted"),
        (dict(scopes=frozenset({"audio"})), "core-scope-missing"),
        (dict(scopes=frozenset()), "core-scope-missing"),
        (dict(blocks=frozenset({"cause-synthetic-1"})), "safety-block"),
        (dict(lease=Lease("session-synthetic-9", D0, 600), ledger=(LedgerDay(D0, 1200, 0),)), "lease-held"),
        (dict(ledger=(LedgerDay(D0, 1200, 1200),)), "no-minutes-left"),
        (dict(limit_setting_s=100), "no-minutes-left"),
    ],
)
def test_a_start_is_refused_with_the_first_guard_that_fails(fields, code) -> None:
    assert reject(granted(**fields), AcquireLease("session-synthetic-1", 720, D0)) == code


def test_the_start_guards_are_checked_in_order() -> None:
    everything_wrong = dict(consent=Consent.REVOKED, scopes=frozenset(), blocks=frozenset({"c"}),
                            lease=Lease("s9", D0, 1), ledger=(LedgerDay(D0, 100, 100),))
    assert reject(granted(**everything_wrong), AcquireLease("s", 600, D0)) == "consent-not-granted"
    everything_wrong["consent"] = Consent.GRANTED
    assert reject(granted(**everything_wrong), AcquireLease("s", 600, D0)) == "core-scope-missing"
    everything_wrong["scopes"] = CORE
    assert reject(granted(**everything_wrong), AcquireLease("s", 600, D0)) == "safety-block"
    everything_wrong["blocks"] = frozenset()
    assert reject(granted(**everything_wrong), AcquireLease("s", 600, D0)) == "lease-held"


def test_a_release_charges_the_smaller_of_the_time_used_and_the_reservation_to_the_day_it_started() -> None:
    g = granted(lease=Lease("session-synthetic-1", D0, 600), ledger=(LedgerDay(D0, 1200, 100),))
    assert decide(g, ReleaseLease("session-synthetic-1", 450)) == (LeaseReleased("session-synthetic-1", D0, 450),)
    assert decide(g, ReleaseLease("session-synthetic-1", 5000)) == (LeaseReleased("session-synthetic-1", D0, 600),)
    assert decide(g, ReleaseLease("session-synthetic-1", 0)) == (LeaseReleased("session-synthetic-1", D0, 0),)


def test_a_release_by_another_session_or_without_a_lease_is_refused() -> None:
    held = granted(lease=Lease("session-synthetic-1", D0, 600), ledger=(LedgerDay(D0, 1200, 0),))
    assert reject(held, ReleaseLease("session-synthetic-2", 10)) == "not-lease-holder"
    assert reject(granted(), ReleaseLease("session-synthetic-1", 10)) == "not-lease-holder"


def test_a_release_is_accepted_whatever_the_consent_so_that_a_revoked_lesson_can_close() -> None:
    for state in (Consent.REVOKED, Consent.DELETED):
        g = gate(consent=state, lease=Lease("s", D0, 600), ledger=(LedgerDay(D0, 1200, 0),))
        assert decide(g, ReleaseLease("s", 100)) == (LeaseReleased("s", D0, 100),)


def test_the_remaining_time_is_the_limit_less_the_used_time_less_the_reservation_of_that_day_only() -> None:
    g = granted(ledger=(LedgerDay(D0, 1200, 300), LedgerDay(D1, 900, 100)), lease=Lease("s", D0, 400), limit_setting_s=2000)
    assert (g.limit_s(D0), g.used_s(D0), g.remaining_s(D0)) == (1200, 300, 500)
    assert (g.limit_s(D1), g.used_s(D1), g.remaining_s(D1)) == (900, 100, 800)
    assert (g.limit_s(D2), g.used_s(D2), g.remaining_s(D2)) == (2000, 0, 2000)
    assert g.entry(D1) == LedgerDay(D1, 900, 100) and g.entry(D2) is None


# --- safety blocks and limits --------------------------------------------------------------------------------------------


def test_a_block_is_added_once_and_a_known_cause_is_a_no_op() -> None:
    assert decide(granted(), SetSafetyBlock("cause-synthetic-1")) == (SafetyBlockSet("cause-synthetic-1"),)
    assert decide(granted(blocks=frozenset({"cause-synthetic-1"})), SetSafetyBlock("cause-synthetic-1")) == ()
    for state in (Consent.NONE, Consent.REVOKED):
        assert decide(gate(consent=state), SetSafetyBlock("c")) == (SafetyBlockSet("c"),)


def test_a_deleted_learner_takes_no_block() -> None:
    assert reject(gate(consent=Consent.DELETED), SetSafetyBlock("cause-synthetic-1")) == "consent-deleted"


@pytest.mark.invariant("FAM-I3", "unit")
def test_a_guardians_acknowledgement_of_a_minors_block_names_the_guardian_and_the_cause() -> None:
    g = granted(MINOR, blocks=frozenset({"c1", "c2"}))
    assert decide(g, AcknowledgeSafety(OWN, "c1")) == (SafetyAcknowledged(PartyKind.GUARDIAN, "guardian-synthetic-1", "c1"),)
    assert handle(g, AcknowledgeSafety(OWN, "c1"))[0].blocks == frozenset({"c2"})


@pytest.mark.invariant("FAM-I3", "unit")
def test_an_adults_own_acknowledgement_names_the_learner_and_the_cause() -> None:
    g = granted(ADULT, blocks=frozenset({"c1", "c2"}))
    assert decide(g, AcknowledgeSafety(SELF, "c1")) == (SafetyAcknowledged(PartyKind.SELF, LEARNER, "c1"),)
    assert handle(g, AcknowledgeSafety(SELF, "c1"))[0].blocks == frozenset({"c2"})


@pytest.mark.invariant("FAM-I3", "unit")
def test_a_minor_cannot_clear_their_own_block_and_a_guardian_cannot_clear_an_adults() -> None:
    minor, adult = granted(MINOR, blocks=frozenset({"c1"})), granted(ADULT, blocks=frozenset({"c1"}))
    assert reject(minor, AcknowledgeSafety(SELF, "c1")) == "party-not-allowed"
    assert reject(adult, AcknowledgeSafety(OWN, "c1")) == "party-not-allowed"
    assert handle(minor, AcknowledgeSafety(SELF, "c1")) == Rejection("party-not-allowed")  # nothing is cleared
    assert reject(minor, AcknowledgeSafety(SELF, "c2")) == "party-not-allowed"  # the party is checked before the cause


def test_an_acknowledgement_needs_a_party_with_a_relation_to_the_learner_and_a_cause_that_is_blocked() -> None:
    g = granted(blocks=frozenset({"c1"}))
    assert reject(g, AcknowledgeSafety(STRANGER, "c1")) == "not-a-guardian-of-this-learner"
    assert reject(granted(ADULT, blocks=frozenset({"c1"})), AcknowledgeSafety(OTHER_LEARNER, "c1")) == "wrong-learner"
    assert reject(g, AcknowledgeSafety(OWN, "c2")) == "no-such-block"
    assert reject(g, AcknowledgeSafety(STRANGER, "c2")) == "not-a-guardian-of-this-learner"
    assert reject(granted(ADULT, blocks=frozenset({"c1"})), AcknowledgeSafety(SELF, "c2")) == "no-such-block"


@pytest.mark.invariant("FAM-I2", "unit")
@pytest.mark.parametrize("band", [MINOR, ADULT])
def test_a_new_limit_captures_todays_own_limit_first_and_changes_the_setting_for_the_next_day(band: AgeBand) -> None:
    by, party = holder(band), holder_of(band)
    setting = LearnerGate.new(LEARNER, band).limit_setting_s
    assert decide(granted(band, limit_setting_s=setting), SetDailyLimit(by, 1800, D0)) == (DailyLimitSet(party, 1800, D0, setting),)
    g = granted(band, ledger=(LedgerDay(D0, 600, 0),))
    assert decide(g, SetDailyLimit(by, 1800, D0)) == (DailyLimitSet(party, 1800, D0, None),)
    assert decide(g, SetDailyLimit(by, 1800, D1)) == (DailyLimitSet(party, 1800, D1, 1200),)


@pytest.mark.invariant("FAM-I2", "unit")
@pytest.mark.parametrize(("seconds", "accepted"), [(599, False), (600, True), (3600, True), (3601, False), (0, False), (-5, False)])
def test_a_minors_limit_runs_from_ten_to_sixty_minutes(seconds: int, accepted: bool) -> None:
    outcome = decide(granted(MINOR), SetDailyLimit(OWN, seconds, D0))
    assert (outcome == (DailyLimitSet(PartyKind.GUARDIAN, seconds, D0, 1200),)) if accepted else outcome == Rejection("limit-out-of-range")


@pytest.mark.invariant("FAM-I2", "unit")
@pytest.mark.parametrize(("seconds", "accepted"), [(599, False), (600, True), (3601, True), (14400, True), (14401, False), (0, False)])
def test_an_adults_limit_runs_from_ten_minutes_to_four_hours(seconds: int, accepted: bool) -> None:
    outcome = decide(granted(ADULT, limit_setting_s=3600), SetDailyLimit(SELF, seconds, D0))
    assert (outcome == (DailyLimitSet(PartyKind.SELF, seconds, D0, 3600),)) if accepted else outcome == Rejection("limit-out-of-range")


def test_the_bounds_are_the_ones_of_the_policy_the_command_carries_and_of_the_gates_own_band() -> None:
    narrow = LimitPolicy(minor=LimitBounds(900, 900, 1200), adult=LimitBounds(300, 300, 7200))
    assert decide(granted(MINOR), SetDailyLimit(OWN, 1200, D0, narrow)) == (DailyLimitSet(PartyKind.GUARDIAN, 1200, D0, 1200),)
    assert reject(granted(MINOR), SetDailyLimit(OWN, 1201, D0, narrow)) == "limit-out-of-range"
    assert reject(granted(MINOR), SetDailyLimit(OWN, 899, D0, narrow)) == "limit-out-of-range"
    assert decide(granted(ADULT), SetDailyLimit(SELF, 7200, D0, narrow)) == (DailyLimitSet(PartyKind.SELF, 7200, D0, 1200),)
    assert reject(granted(ADULT), SetDailyLimit(SELF, 7201, D0, narrow)) == "limit-out-of-range"
    assert reject(granted(ADULT), SetDailyLimit(SELF, 299, D0, narrow)) == "limit-out-of-range"


@pytest.mark.invariant("FAM-I2", "unit")
def test_a_limit_needs_the_account_holder_a_party_with_a_relation_and_a_learner_that_is_not_deleted() -> None:
    assert reject(granted(MINOR), SetDailyLimit(SELF, 900, D0)) == "party-not-allowed"  # a minor does not set their own limit
    assert reject(granted(ADULT), SetDailyLimit(OWN, 900, D0)) == "party-not-allowed"  # a guardian does not set an adult's
    assert reject(granted(), SetDailyLimit(STRANGER, 900, D0)) == "not-a-guardian-of-this-learner"
    assert reject(granted(ADULT), SetDailyLimit(OTHER_LEARNER, 900, D0)) == "wrong-learner"
    assert reject(gate(consent=Consent.DELETED), SetDailyLimit(OWN, 900, D0)) == "consent-deleted"
    assert reject(gate(consent=Consent.DELETED), SetDailyLimit(STRANGER, 99999, D0)) == "not-a-guardian-of-this-learner"
    assert reject(gate(consent=Consent.DELETED), SetDailyLimit(SELF, 99999, D0)) == "party-not-allowed"
    assert reject(granted(), SetDailyLimit(OWN, 99999, D0)) == "limit-out-of-range"


# --- the commit check ----------------------------------------------------------------------------------------------------


def test_a_lesson_commit_passes_with_consent_core_its_own_lease_and_its_epoch() -> None:
    g = granted(epoch=3, lease=Lease("session-synthetic-1", D0, 600))
    assert check_for_commit(g, "session-synthetic-1", 3) is None


@pytest.mark.invariant("FAM-P1", "unit")
@pytest.mark.parametrize(
    ("fields", "session", "epoch", "code"),
    [
        (dict(consent=Consent.REVOKED), "s", 3, "consent-not-granted"),
        (dict(consent=Consent.NONE), "s", 3, "consent-not-granted"),
        (dict(consent=Consent.DELETED), "s", 3, "consent-not-granted"),
        (dict(scopes=frozenset({"audio"})), "s", 3, "core-scope-missing"),
        (dict(lease=None), "s", 3, "not-lease-holder"),
        (dict(), "other", 3, "not-lease-holder"),
        (dict(), "s", 2, "epoch-changed"),
        (dict(), "s", 4, "epoch-changed"),
    ],
)
def test_a_lesson_commit_is_refused_with_the_first_check_that_fails(fields, session, epoch, code) -> None:
    g = granted(**{"epoch": 3, "lease": Lease("s", D0, 600), **fields})
    assert check_for_commit(g, session, epoch) == Rejection(code)


@pytest.mark.invariant("FAM-P1", "unit")
@pytest.mark.parametrize("band", [MINOR, ADULT])
def test_a_commit_after_a_revocation_and_a_new_grant_is_refused_because_the_epoch_moved(band: AgeBand) -> None:
    g = granted(band)
    started = handle(g, AcquireLease("session-synthetic-1", 600, D0))[0]
    assert check_for_commit(started, "session-synthetic-1", 1) is None
    revoked = handle(started, RevokeConsent())[0]
    again = handle(revoked, grant(CORE, holder(band), "form-synthetic-2"))[0]
    assert again.epoch == 3 and again.lease == started.lease
    assert check_for_commit(again, "session-synthetic-1", 1) == Rejection("epoch-changed")


# --- evolve ----------------------------------------------------------------------------------------------------------------


def test_events_fold_into_the_fields_and_the_log() -> None:
    g = evolve(gate(), ConsentGranted(frozenset({"core", "audio"}), "form-synthetic-1", frozenset({"h1"}), PartyKind.GUARDIAN))
    assert (g.consent, g.scopes, g.vpc_ref, g.disclosure, g.epoch, g.basis) == (
        Consent.GRANTED, frozenset({"core", "audio"}), "form-synthetic-1", frozenset({"h1"}), 1, PartyKind.GUARDIAN)
    g = evolve(g, ConsentUpdated(CORE, frozenset({"h1", "h2"}), PartyKind.GUARDIAN))
    assert (g.consent, g.scopes, g.vpc_ref, g.disclosure, g.epoch, g.basis) == (
        Consent.GRANTED, CORE, "form-synthetic-1", frozenset({"h1", "h2"}), 2, PartyKind.GUARDIAN)
    g = evolve(g, ConsentRevoked())
    assert (g.consent, g.scopes, g.vpc_ref, g.disclosure, g.epoch, g.basis) == (
        Consent.REVOKED, frozenset(), None, frozenset(), 3, None)
    g = evolve(evolve(g, ConsentGranted(CORE, "form-synthetic-2", frozenset(), PartyKind.GUARDIAN)), DeletionRequested())
    assert (g.consent, g.scopes, g.vpc_ref, g.disclosure, g.epoch, g.basis) == (
        Consent.DELETED, frozenset(), None, frozenset(), 5, None)
    assert [type(e).__name__ for e in g.log] == ["ConsentGranted", "ConsentUpdated", "ConsentRevoked", "ConsentGranted",
                                                  "DeletionRequested"]


def test_a_grant_event_sets_the_basis_it_names_and_an_update_event_leaves_it() -> None:
    adult = evolve(gate(ADULT), ConsentGranted(CORE, "form-synthetic-1", frozenset(), PartyKind.SELF))
    assert adult.basis is PartyKind.SELF
    assert evolve(adult, ConsentUpdated(CORE, frozenset({"h1"}), PartyKind.SELF)).basis is PartyKind.SELF


def test_a_lease_event_opens_the_slot_and_the_day_in_the_ledger_in_date_order() -> None:
    g = granted(ledger=(LedgerDay(D2, 900, 100),))
    g = evolve(g, LeaseAcquired("session-synthetic-1", D1, 600, 1200, 4))
    assert g.lease == Lease("session-synthetic-1", D1, 600, 4) and g.lease.consent_epoch == 4
    assert g.ledger == (LedgerDay(D1, 1200, 0), LedgerDay(D2, 900, 100))
    again = evolve(granted(ledger=(LedgerDay(D1, 700, 50),)), LeaseAcquired("s", D1, 600, 1200, 1))
    assert again.ledger == (LedgerDay(D1, 700, 50),)  # the captured limit stays


def test_a_release_event_charges_only_the_day_it_names() -> None:
    g = granted(lease=Lease("s", D1, 600), ledger=(LedgerDay(D0, 1200, 100), LedgerDay(D1, 1200, 200)))
    g = evolve(g, LeaseReleased("s", D1, 450))
    assert g.lease is None and g.ledger == (LedgerDay(D0, 1200, 100), LedgerDay(D1, 1200, 650))


def test_block_and_acknowledgement_events_change_the_set_by_one_cause() -> None:
    g = evolve(evolve(granted(), SafetyBlockSet("c1")), SafetyBlockSet("c2"))
    assert g.blocks == frozenset({"c1", "c2"})
    assert evolve(g, SafetyAcknowledged(PartyKind.GUARDIAN, "guardian-synthetic-1", "c1")).blocks == frozenset({"c2"})
    assert evolve(g, SafetyAcknowledged(PartyKind.SELF, LEARNER, "c2")).blocks == frozenset({"c1"})


def test_a_limit_event_changes_the_setting_and_captures_the_day_it_names_when_asked() -> None:
    g = evolve(granted(), DailyLimitSet(PartyKind.GUARDIAN, 1800, D0, 1200))
    assert g.limit_setting_s == 1800 and g.ledger == (LedgerDay(D0, 1200, 0),)
    g = evolve(granted(ledger=(LedgerDay(D0, 600, 50),)), DailyLimitSet(PartyKind.GUARDIAN, 900, D0, None))
    assert g.limit_setting_s == 900 and g.ledger == (LedgerDay(D0, 600, 50),)
    assert evolve(granted(), DailyLimitSet(PartyKind.SELF, 900, D0, None)).ledger == ()  # nothing was captured, so no day is opened


@pytest.mark.parametrize(("band", "back_to"), [(MINOR, 1200), (ADULT, 3600)])
def test_the_purge_leaves_the_tombstone_the_band_and_nothing_else(band: AgeBand, back_to: int) -> None:
    g = LearnerGate(LEARNER, band, Consent.DELETED, frozenset(), None, frozenset(), 5, frozenset({"c1"}), Lease("s", D0, 600),
                  (LedgerDay(D0, 1200, 600),), 3000, None, ())
    purged = evolve(g, GatePurged(back_to))
    assert (purged.consent, purged.epoch, purged.learner_id, purged.band) == (Consent.DELETED, 5, LEARNER, band)
    assert (purged.blocks, purged.lease, purged.ledger, purged.limit_setting_s) == (frozenset(), None, (), back_to)
    assert purged.log == (GatePurged(back_to),)


def test_handle_returns_the_new_state_and_its_events_or_the_rejection() -> None:
    state, events = handle(gate(), grant(CORE, OWN, "form-synthetic-1"))
    assert events == (ConsentGranted(CORE, "form-synthetic-1", frozenset(), PartyKind.GUARDIAN),)
    assert state.log == events and state.epoch == 1
    assert handle(state, RequestDeletion())[0].consent is Consent.DELETED
    assert handle(state, PurgeGate()) == Rejection("consent-not-deleted")
    same, nothing = handle(state, SetSafetyBlock("c1"))
    assert nothing == (SafetyBlockSet("c1"),) and same.blocks == frozenset({"c1"})
    unchanged, none = handle(same, SetSafetyBlock("c1"))
    assert none == () and unchanged == same


@pytest.mark.parametrize("band", [MINOR, ADULT])
def test_replaying_the_log_gives_back_the_state(band: AgeBand) -> None:
    g = LearnerGate.new(LEARNER, band)
    for command in (grant(CORE, holder(band), "form-synthetic-1"), AcquireLease("s", 600, D0), ReleaseLease("s", 300),
                    SetSafetyBlock("c1"), AcknowledgeSafety(holder(band), "c1"), SetDailyLimit(holder(band), 1800, D1),
                    RevokeConsent(), RequestDeletion(), PurgeGate()):
        g = handle(g, command)[0]
    assert replay(LEARNER, band, g.log) == g
    assert replay(LEARNER, band, ()) == LearnerGate.new(LEARNER, band)


def test_a_replay_starts_from_the_limit_of_the_policy_it_is_given() -> None:
    configured = LimitPolicy(minor=LimitBounds(300, 900, 1800), adult=LimitBounds(300, 2400, 7200))
    assert replay(LEARNER, MINOR, (), configured).limit_setting_s == 900
    assert replay(LEARNER, ADULT, (), configured).limit_setting_s == 2400


def test_a_gate_shows_counts_and_never_its_log_in_its_repr() -> None:
    g = granted(blocks=frozenset({"c1"}), lease=Lease("s", D0, 600), ledger=(LedgerDay(D0, 1200, 0),),
                log=(ConsentGranted(CORE, "form-synthetic-1", frozenset(), PartyKind.GUARDIAN),))
    assert repr(g) == "LearnerGate('learner-synthetic-1', minor, granted, epoch=1, lease=True, blocks=1, days=1, log=1)"
    assert repr(gate(ADULT)) == "LearnerGate('learner-synthetic-1', adult, none, epoch=0, lease=False, blocks=0, days=0, log=0)"


def test_the_initial_gate_is_empty() -> None:
    g = gate()
    assert (g.band, g.consent, g.scopes, g.vpc_ref, g.disclosure, g.epoch, g.blocks, g.lease, g.ledger, g.limit_setting_s,
            g.basis, g.log) == (MINOR, Consent.NONE, frozenset(), None, frozenset(), 0, frozenset(), None, (), 1200, None, ())
