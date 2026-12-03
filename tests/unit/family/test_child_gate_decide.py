"""`ChildGate` commands, events and state, one fact at a time: exact rejection codes, exact events, exact effects.

The property tests (`tests/property/family`) check the invariants over every state; these pin the names and the numbers.
"""

from __future__ import annotations

import re
from datetime import date, datetime

import pytest

from socratic_ai_tutor.family.domain.child_gate import (
    DEFAULT_DAILY_LIMIT_S,
    AcknowledgeSafety,
    AcquireLease,
    ChildGate,
    Consent,
    ConsentGranted,
    ConsentRevoked,
    ConsentUpdated,
    DailyLimitSet,
    DeletionRequested,
    GatePurged,
    GrantConsent,
    Lease,
    LeaseAcquired,
    LeaseReleased,
    LedgerDay,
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
from socratic_ai_tutor.shared.scope import GuardianScope

CHILD = "child-synthetic-1"
D0, D1, D2 = date(2027, 1, 18), date(2027, 1, 19), date(2027, 1, 20)
OWN = GuardianScope("guardian-synthetic-1", frozenset({CHILD}))
STRANGER = GuardianScope("guardian-synthetic-2", frozenset({"child-synthetic-2"}))
CORE = frozenset({"core"})


def gate(**fields) -> ChildGate:
    return ChildGate(CHILD, **fields)


def granted(**fields) -> ChildGate:
    base = dict(consent=Consent.GRANTED, scopes=CORE, vpc_ref="form-synthetic-1", disclosure=frozenset({"h1"}), epoch=1)
    return gate(**{**base, **fields})


def reject(g: ChildGate, command) -> str:
    outcome = decide(g, command)
    assert isinstance(outcome, Rejection), outcome
    assert outcome.detail == ""
    return outcome.code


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
        (lambda: UpdateConsent(["core"], frozenset(), frozenset()), "scopes are a frozenset of consent scopes"),
        (lambda: UpdateConsent(CORE, {"h"}, frozenset()), "a disclosure is a frozenset"),
        (lambda: UpdateConsent(CORE, frozenset(), ("h",)), "a requirement is a frozenset"),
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
        (lambda: AcknowledgeSafety("guardian-synthetic-1", "c"), "an acknowledgement carries a guardian scope"),
        (lambda: AcknowledgeSafety(OWN, "c d"), "a cause is a short identifier"),
        (lambda: SetDailyLimit("guardian-synthetic-1", 600, D0), "a limit change carries a guardian scope"),
        (lambda: SetDailyLimit(OWN, 600.5, D0), "a limit is a whole number of seconds"),
        (lambda: SetDailyLimit(OWN, True, D0), "a limit is a whole number of seconds"),
        (lambda: SetDailyLimit(OWN, 600, None), "a day is a calendar date"),
        (lambda: ChildGate("has space"), "a child id is a short identifier"),
    ],
)
def test_a_malformed_command_cannot_be_built(build, message: str) -> None:
    with pytest.raises(ValueError, match=f"^{re.escape(message)}$"):
        build()


def test_well_formed_commands_are_built_as_given() -> None:
    assert AcquireLease("s", 1, D0).requested_s == 1 and ReleaseLease("s", 0).used_s == 0
    assert SetDailyLimit(OWN, 0, D0).limit_s == 0  # a limit out of range is a refusal of `decide`, not a malformed command


def test_an_unknown_command_or_event_is_a_programming_error() -> None:
    with pytest.raises(TypeError, match="^not a gate command$"):
        decide(gate(), object())
    with pytest.raises(TypeError, match="^not a gate event$"):
        evolve(gate(), object())


# --- consent -----------------------------------------------------------------------------------------------------------


def test_a_grant_from_none_or_revoked_is_accepted_and_names_what_was_consented() -> None:
    command = GrantConsent(frozenset({"core", "audio"}), "form-synthetic-1", frozenset({"h1", "h2"}), frozenset({"h1"}))
    expected = (ConsentGranted(frozenset({"core", "audio"}), "form-synthetic-1", frozenset({"h1", "h2"})),)
    assert decide(gate(), command) == expected
    assert decide(gate(consent=Consent.REVOKED), command) == expected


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
def test_a_grant_is_refused_with_the_first_guard_that_fails(state, scopes, disclosure, required, code) -> None:
    assert reject(gate(consent=state), GrantConsent(scopes, "form-synthetic-1", disclosure, required)) == code


def test_the_grant_guards_are_checked_in_order() -> None:
    both = GrantConsent(frozenset({"audio"}), "form-synthetic-1", frozenset(), frozenset({"h1"}))
    assert reject(gate(), both) == "core-scope-required"
    assert reject(gate(consent=Consent.DELETED), both) == "consent-deleted"
    assert reject(gate(consent=Consent.GRANTED), both) == "consent-already-granted"


def test_an_update_replaces_the_scopes_and_the_disclosure() -> None:
    command = UpdateConsent(frozenset({"core", "research"}), frozenset({"h2"}), frozenset({"h2"}))
    assert decide(granted(), command) == (ConsentUpdated(frozenset({"core", "research"}), frozenset({"h2"})),)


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
    assert reject(gate(consent=state), UpdateConsent(scopes, disclosure, required)) == code


def test_a_revocation_needs_granted_consent() -> None:
    assert decide(granted(), RevokeConsent()) == (ConsentRevoked(),)
    for state in (Consent.NONE, Consent.REVOKED, Consent.DELETED):
        assert reject(gate(consent=state), RevokeConsent()) == "consent-not-granted"


def test_a_deletion_is_accepted_from_every_state_but_deleted() -> None:
    for state in (Consent.NONE, Consent.GRANTED, Consent.REVOKED):
        assert decide(gate(consent=state), RequestDeletion()) == (DeletionRequested(),)
    assert reject(gate(consent=Consent.DELETED), RequestDeletion()) == "consent-deleted"


def test_the_purge_needs_a_deleted_child() -> None:
    assert decide(gate(consent=Consent.DELETED), PurgeGate()) == (GatePurged(),)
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


def test_a_deleted_child_takes_no_block() -> None:
    assert reject(gate(consent=Consent.DELETED), SetSafetyBlock("cause-synthetic-1")) == "consent-deleted"


def test_an_acknowledgement_names_the_guardian_and_the_cause() -> None:
    g = granted(blocks=frozenset({"c1", "c2"}))
    assert decide(g, AcknowledgeSafety(OWN, "c1")) == (SafetyAcknowledged("guardian-synthetic-1", "c1"),)


def test_an_acknowledgement_needs_a_guardian_of_this_child_and_a_cause_that_is_blocked() -> None:
    g = granted(blocks=frozenset({"c1"}))
    assert reject(g, AcknowledgeSafety(STRANGER, "c1")) == "not-a-guardian-of-this-child"
    assert reject(g, AcknowledgeSafety(OWN, "c2")) == "no-such-block"
    assert reject(g, AcknowledgeSafety(STRANGER, "c2")) == "not-a-guardian-of-this-child"


def test_a_new_limit_captures_todays_own_limit_first_and_changes_the_setting_for_the_next_day() -> None:
    assert decide(granted(), SetDailyLimit(OWN, 1800, D0)) == (DailyLimitSet(1800, D0, 1200),)
    g = granted(ledger=(LedgerDay(D0, 600, 0),))
    assert decide(g, SetDailyLimit(OWN, 1800, D0)) == (DailyLimitSet(1800, D0, None),)
    assert decide(g, SetDailyLimit(OWN, 1800, D1)) == (DailyLimitSet(1800, D1, 1200),)


@pytest.mark.parametrize(("seconds", "accepted"), [(599, False), (600, True), (3600, True), (3601, False), (0, False), (-5, False)])
def test_the_limit_runs_from_ten_to_sixty_minutes(seconds: int, accepted: bool) -> None:
    outcome = decide(granted(), SetDailyLimit(OWN, seconds, D0))
    assert (outcome == (DailyLimitSet(seconds, D0, 1200),)) if accepted else outcome == Rejection("limit-out-of-range")


def test_a_limit_needs_a_guardian_of_this_child_and_a_child_that_is_not_deleted() -> None:
    assert reject(granted(), SetDailyLimit(STRANGER, 900, D0)) == "not-a-guardian-of-this-child"
    assert reject(gate(consent=Consent.DELETED), SetDailyLimit(OWN, 900, D0)) == "consent-deleted"
    assert reject(gate(consent=Consent.DELETED), SetDailyLimit(STRANGER, 99999, D0)) == "not-a-guardian-of-this-child"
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
def test_a_commit_after_a_revocation_and_a_new_grant_is_refused_because_the_epoch_moved() -> None:
    g = granted()
    started = handle(g, AcquireLease("session-synthetic-1", 600, D0))[0]
    assert check_for_commit(started, "session-synthetic-1", 1) is None
    revoked = handle(started, RevokeConsent())[0]
    again = handle(revoked, GrantConsent(CORE, "form-synthetic-2", frozenset(), frozenset()))[0]
    assert again.epoch == 3 and again.lease == started.lease
    assert check_for_commit(again, "session-synthetic-1", 1) == Rejection("epoch-changed")


# --- evolve ----------------------------------------------------------------------------------------------------------------


def test_events_fold_into_the_fields_and_the_log() -> None:
    g = evolve(gate(), ConsentGranted(frozenset({"core", "audio"}), "form-synthetic-1", frozenset({"h1"})))
    assert (g.consent, g.scopes, g.vpc_ref, g.disclosure, g.epoch) == (
        Consent.GRANTED, frozenset({"core", "audio"}), "form-synthetic-1", frozenset({"h1"}), 1)
    g = evolve(g, ConsentUpdated(CORE, frozenset({"h1", "h2"})))
    assert (g.consent, g.scopes, g.vpc_ref, g.disclosure, g.epoch) == (
        Consent.GRANTED, CORE, "form-synthetic-1", frozenset({"h1", "h2"}), 2)
    g = evolve(g, ConsentRevoked())
    assert (g.consent, g.scopes, g.vpc_ref, g.disclosure, g.epoch) == (Consent.REVOKED, frozenset(), None, frozenset(), 3)
    g = evolve(evolve(g, ConsentGranted(CORE, "form-synthetic-2", frozenset())), DeletionRequested())
    assert (g.consent, g.scopes, g.vpc_ref, g.disclosure, g.epoch) == (Consent.DELETED, frozenset(), None, frozenset(), 5)
    assert [type(e).__name__ for e in g.log] == ["ConsentGranted", "ConsentUpdated", "ConsentRevoked", "ConsentGranted",
                                                  "DeletionRequested"]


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
    assert evolve(g, SafetyAcknowledged("guardian-synthetic-1", "c1")).blocks == frozenset({"c2"})


def test_a_limit_event_changes_the_setting_and_captures_the_day_it_names_when_asked() -> None:
    g = evolve(granted(), DailyLimitSet(1800, D0, 1200))
    assert g.limit_setting_s == 1800 and g.ledger == (LedgerDay(D0, 1200, 0),)
    g = evolve(granted(ledger=(LedgerDay(D0, 600, 50),)), DailyLimitSet(900, D0, None))
    assert g.limit_setting_s == 900 and g.ledger == (LedgerDay(D0, 600, 50),)
    assert evolve(granted(), DailyLimitSet(900, D0, None)).ledger == ()  # nothing was captured, so no day is opened


def test_the_purge_leaves_the_tombstone_and_nothing_else() -> None:
    g = ChildGate(CHILD, Consent.DELETED, frozenset(), None, frozenset(), 5, frozenset({"c1"}), Lease("s", D0, 600),
                  (LedgerDay(D0, 1200, 600),), 3000, ())
    purged = evolve(g, GatePurged())
    assert (purged.consent, purged.epoch, purged.child_id) == (Consent.DELETED, 5, CHILD)
    assert (purged.blocks, purged.lease, purged.ledger, purged.limit_setting_s) == (
        frozenset(), None, (), DEFAULT_DAILY_LIMIT_S)
    assert purged.log == (GatePurged(),)


def test_handle_returns_the_new_state_and_its_events_or_the_rejection() -> None:
    state, events = handle(gate(), GrantConsent(CORE, "form-synthetic-1", frozenset(), frozenset()))
    assert events == (ConsentGranted(CORE, "form-synthetic-1", frozenset()),) and state.log == events and state.epoch == 1
    assert handle(state, RequestDeletion())[0].consent is Consent.DELETED
    assert handle(state, PurgeGate()) == Rejection("consent-not-deleted")
    same, nothing = handle(state, SetSafetyBlock("c1"))
    assert nothing == (SafetyBlockSet("c1"),) and same.blocks == frozenset({"c1"})
    unchanged, none = handle(same, SetSafetyBlock("c1"))
    assert none == () and unchanged == same


def test_replaying_the_log_gives_back_the_state() -> None:
    g = gate()
    for command in (GrantConsent(CORE, "form-synthetic-1", frozenset(), frozenset()), AcquireLease("s", 600, D0),
                    ReleaseLease("s", 300), SetSafetyBlock("c1"), SetDailyLimit(OWN, 1800, D1), RevokeConsent()):
        g = handle(g, command)[0]
    assert replay(CHILD, g.log) == g
    assert replay(CHILD, ()) == gate()


def test_a_gate_shows_counts_and_never_its_log_in_its_repr() -> None:
    g = granted(blocks=frozenset({"c1"}), lease=Lease("s", D0, 600), ledger=(LedgerDay(D0, 1200, 0),),
                log=(ConsentGranted(CORE, "form-synthetic-1", frozenset()),))
    assert repr(g) == "ChildGate('child-synthetic-1', granted, epoch=1, lease=True, blocks=1, days=1, log=1)"
    assert repr(gate()) == "ChildGate('child-synthetic-1', none, epoch=0, lease=False, blocks=0, days=0, log=0)"


def test_the_initial_gate_is_empty() -> None:
    g = gate()
    assert (g.consent, g.scopes, g.vpc_ref, g.disclosure, g.epoch, g.blocks, g.lease, g.ledger, g.limit_setting_s, g.log) == (
        Consent.NONE, frozenset(), None, frozenset(), 0, frozenset(), None, (), 1200, ())
