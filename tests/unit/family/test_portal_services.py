"""What the parent portal asks of the family services and does not get from them yet (specs/004-family FAM-D23): a guardian's read of one
child's gate and the daily limit, over the public parts of the context; the plain states that a refusal becomes; the deletion's challenge
and the typed confirmation."""

from __future__ import annotations

import string
from dataclasses import replace
from datetime import UTC, date, datetime

import pytest
from hypothesis import given
from hypothesis import strategies as st

from arkacademy.family.adapters.http_portal_routes import challenge_valid, deletion_challenge, refusal_error, typed_matches
from arkacademy.family.adapters.http_portal_security import PortalError
from arkacademy.family.adapters.http_portal_services import (
    INVALID_STATES,
    NOT_FOUND_CODES,
    PLAIN_STATES,
    UNAVAILABLE,
    ChildState,
    GuardianGateAccess,
    LimitSet,
    plain_state,
)
from arkacademy.family.application.refusal import Refused
from arkacademy.family.contracts import RegistryRow
from arkacademy.family.domain.child_gate import (
    AcquireLease,
    ChildGate,
    Consent,
    LedgerDay,
    ReleaseLease,
    RequestDeletion,
    RevokeConsent,
    SetSafetyBlock,
)
from arkacademy.shared.scope import GuardianScope, LearnerScope
from tests.fixtures.family.world import AZURE, AZURE_MOVED, SHOWN, START, World
from tests.unit.family.portal_support import SKIP_IN_MUTATION_RUNS

pytestmark = SKIP_IN_MUTATION_RUNS


def access(world: World) -> GuardianGateAccess:
    return GuardianGateAccess(world.db, world.gate_rows, world.gates, world.registry, world.clock)


@pytest.fixture()
def world() -> World:
    return World()


@pytest.fixture()
def guardian(world: World) -> tuple[GuardianScope, str]:
    scope, children = world.family(children=1)
    return scope, children[0]


# --- the guardian's read of a gate ----------------------------------------------------------------------------------------------------


def test_a_child_with_no_consent_has_the_defaults_of_a_new_gate(world: World, guardian: tuple[GuardianScope, str]) -> None:
    scope, cid = guardian
    assert access(world).state_of(scope, cid) == ChildState(cid, "none", (), 0, 0, 1200, 1200, 0, 1200, None, (), 3600, 3600, 0, 3600, False)


def test_the_state_shows_consent_scopes_and_the_epoch(world: World, guardian: tuple[GuardianScope, str]) -> None:
    scope, cid = guardian
    world.granted_child(cid, frozenset({"core", "audio"}))
    state = access(world).state_of(scope, cid)
    assert isinstance(state, ChildState) and (state.consent, state.scopes, state.epoch) == ("granted", ("audio", "core"), 1)
    world.command(cid, RequestDeletion())
    state = access(world).state_of(scope, cid)
    assert isinstance(state, ChildState) and (state.consent, state.scopes, state.epoch) == ("deleted", (), 2)


def test_the_state_counts_what_a_disclosure_that_changed_leaves_unaccepted_and_only_while_consent_is_granted(world: World, guardian: tuple[GuardianScope, str]) -> None:
    scope, cid = guardian
    assert access(world).state_of(scope, cid).reconsent_missing == 0  # type: ignore[union-attr]
    world.granted_child(cid)
    world.registry.register(RegistryRow(AZURE_MOVED, frozenset({"core"})))
    world.registry.retire(AZURE.hash)
    assert access(world).state_of(scope, cid).reconsent_missing == 1  # type: ignore[union-attr]
    world.command(cid, RevokeConsent())
    assert access(world).state_of(scope, cid).reconsent_missing == 0  # type: ignore[union-attr]  # nothing is asked of a guardian who gave none


class RowsThatKeepScopes:
    """A source of gate rows whose gate names a scope although consent is not granted. The domain never does this (it clears the scopes on
    a revocation and on a deletion, `child_gate.py`), so the rule below, which is the portal's own, is shown without that help."""

    def __init__(self, rows: object) -> None:
        self._rows = rows

    def peek(self, tx: object, child_id: str) -> ChildGate | None:
        gate = self._rows.peek(tx, child_id)  # type: ignore[attr-defined]
        return None if gate is None else replace(gate, scopes=frozenset({"core"}))


@pytest.mark.parametrize("revoked", [False, True])
def test_nothing_is_asked_of_a_guardian_who_gave_no_consent_whatever_the_row_still_names(world: World, guardian: tuple[GuardianScope, str], revoked: bool) -> None:
    scope, cid = guardian
    if revoked:
        world.granted_child(cid)
        world.command(cid, RevokeConsent())
    odd = GuardianGateAccess(world.db, RowsThatKeepScopes(world.gate_rows), world.gates, world.registry, world.clock)  # type: ignore[arg-type]
    state = odd.state_of(scope, cid)
    assert isinstance(state, ChildState) and state.consent in ("none", "revoked") and state.reconsent_missing == 0


def test_the_state_shows_the_lease_the_reserved_minutes_and_what_was_used(world: World, guardian: tuple[GuardianScope, str]) -> None:
    scope, cid = guardian
    world.granted_child(cid)
    day = date(2027, 1, 18)  # the local day at 09:00 in Korea
    world.command(cid, AcquireLease("lesson-1", 720, day))
    held = access(world).state_of(scope, cid)
    assert isinstance(held, ChildState) and held.lesson_session == "lesson-1" and (held.used_s, held.remaining_s, held.today_limit_s) == (0, 480, 1200)
    world.command(cid, ReleaseLease("lesson-1", 300))
    after = access(world).state_of(scope, cid)
    assert isinstance(after, ChildState) and after.lesson_session is None and (after.used_s, after.remaining_s) == (300, 900)


def test_the_remaining_time_is_never_shown_as_negative(world: World, guardian: tuple[GuardianScope, str]) -> None:
    scope, cid = guardian
    day = date(2027, 1, 18)
    world.put(ChildGate(cid, consent=Consent.GRANTED, scopes=frozenset({"core"}), epoch=1, ledger=(LedgerDay(day, 1200, 1500),)))  # a state that FAM-I2 forbids
    state = access(world).state_of(scope, cid)
    assert isinstance(state, ChildState) and state.used_s == 1500 and state.remaining_s == 0


def test_the_state_lists_the_safety_notices_that_wait_in_order(world: World, guardian: tuple[GuardianScope, str]) -> None:
    scope, cid = guardian
    world.granted_child(cid)
    for cause in ("event-b", "event-a"):
        world.command(cid, SetSafetyBlock(cause))
    state = access(world).state_of(scope, cid)
    assert isinstance(state, ChildState) and state.safety_causes == ("event-a", "event-b")


def test_a_guardian_reads_the_gate_of_their_own_child_and_of_no_other(world: World, guardian: tuple[GuardianScope, str]) -> None:
    scope, cid = guardian
    other_scope, other_children = world.family(children=1)
    assert access(world).state_of(scope, other_children[0]) == Refused("not-your-child")
    assert access(world).state_of(other_scope, cid) == Refused("not-your-child")
    assert access(world).state_of(scope, "nobody") == Refused("not-your-child")


def test_a_child_whose_gate_row_is_gone_is_unknown(world: World) -> None:
    scope = GuardianScope("guardian-x", frozenset({"child-x"}))  # covered by the scope, with no gate behind it
    assert access(world).state_of(scope, "child-x") == Refused("unknown-child")


def test_the_gate_is_read_in_the_scope_of_the_child_without_a_lock_and_the_display_never_waits_for_a_lesson(world: World, guardian: tuple[GuardianScope, str]) -> None:
    scope, cid = guardian
    world.granted_child(cid)
    before = len(world.db.identities)
    holder = world.db.begin(0, scope=LearnerScope(cid))  # a lesson's co-transaction holds the gate FOR UPDATE
    world.gate_rows.read_exclusive(holder, cid)
    try:
        state = access(world).state_of(scope, cid)  # a display: it must not wait for the lock, or it would hang a guardian's screen
    finally:
        holder.rollback()
    assert isinstance(state, ChildState)
    identities = world.db.identities[before:]
    assert identities[1:] == [(LearnerScope(cid), "arkacademy_app")]  # the holder is the first; the read is the child's own scope, as the application


# --- the daily limit --------------------------------------------------------------------------------------------------------------------


def test_a_limit_is_set_in_seconds_and_applies_from_the_next_local_day(world: World, guardian: tuple[GuardianScope, str]) -> None:
    scope, cid = guardian
    assert access(world).set_daily_limit(scope, cid, 900) == LimitSet(900, date(2027, 1, 19))
    state = access(world).state_of(scope, cid)
    assert isinstance(state, ChildState) and (state.limit_setting_s, state.today_limit_s) == (900, 1200)  # today keeps what it had


@pytest.mark.parametrize(("at", "applies"), [
    (datetime(2027, 1, 18, 0, 0, 0, tzinfo=UTC), date(2027, 1, 19)),    # 09:00 in Korea on the 18th
    (datetime(2027, 1, 18, 14, 59, 59, tzinfo=UTC), date(2027, 1, 19)),  # 23:59:59 in Korea on the 18th
    (datetime(2027, 1, 18, 15, 0, 0, tzinfo=UTC), date(2027, 1, 20)),   # 00:00:00 on the 19th
])
def test_the_next_local_day_is_the_next_day_in_korea_not_in_utc(at: datetime, applies: date) -> None:
    world = World(start=at)
    scope, children = world.family(children=1)
    assert access(world).set_daily_limit(scope, children[0], 900) == LimitSet(900, applies)


@pytest.mark.parametrize("seconds", [599, 3601, 0, -1, 10**9, 10**30])
def test_a_limit_out_of_range_is_refused_and_nothing_changes(world: World, guardian: tuple[GuardianScope, str], seconds: int) -> None:
    scope, cid = guardian
    assert access(world).set_daily_limit(scope, cid, seconds) == Refused("limit-out-of-range")
    assert world.gate(cid).limit_setting_s == 1200


@pytest.mark.parametrize("seconds", [600, 3600])
def test_the_edges_of_the_range_are_in_it(world: World, guardian: tuple[GuardianScope, str], seconds: int) -> None:
    scope, cid = guardian
    assert access(world).set_daily_limit(scope, cid, seconds) == LimitSet(seconds, date(2027, 1, 19))


@pytest.mark.parametrize("seconds", [True, "900", 900.0, None])
def test_a_limit_that_is_not_a_whole_number_is_an_invalid_request(world: World, guardian: tuple[GuardianScope, str], seconds: object) -> None:
    scope, cid = guardian
    assert access(world).set_daily_limit(scope, cid, seconds) == Refused("invalid-request")  # type: ignore[arg-type]


def test_a_limit_is_set_for_a_guardians_own_child_only_and_not_for_a_deleted_one(world: World, guardian: tuple[GuardianScope, str]) -> None:
    scope, cid = guardian
    _, other = world.family(children=1)
    assert access(world).set_daily_limit(scope, other[0], 900) == Refused("not-your-child")
    assert world.gate(other[0]).limit_setting_s == 1200
    world.command(cid, RequestDeletion())
    assert world.gate(cid).consent is Consent.DELETED
    assert access(world).set_daily_limit(scope, cid, 900) == Refused("consent-deleted")


def test_a_limit_is_set_in_the_scope_of_the_child_the_guardian_acts_for(world: World, guardian: tuple[GuardianScope, str]) -> None:
    scope, cid = guardian
    before = len(world.db.identities)
    access(world).set_daily_limit(scope, cid, 900)
    assert world.db.identities[before:] == [(LearnerScope(cid), "arkacademy_app")]  # a guardian's own scope sees no gate row (FAM-D18)


def test_a_limit_for_a_child_with_no_gate_is_unknown(world: World) -> None:
    scope = GuardianScope("guardian-x", frozenset({"child-x"}))
    assert access(world).set_daily_limit(scope, "child-x", 900) == Refused("unknown-child")


# --- plain states -----------------------------------------------------------------------------------------------------------------------


GATE_CODES = ("consent-not-granted", "core-scope-missing", "safety-block", "lease-held", "no-minutes-left", "not-lease-holder",
              "group-scope-missing", "no-class-minutes-left")
FLOW_CODES = ("scope-not-offered", "ai-notice-not-shown", "research-assent-required", "not-verified", "consent-deleted",
              "consent-already-granted", "core-scope-required", "disclosure-incomplete")
PROFILE_CODES = ("age-band-not-supported", "interest-not-offered", "limit-out-of-range", "no-such-block", "invalid-request")


def test_every_refusal_that_can_reach_a_guardian_has_a_plain_state_and_none_is_an_internal_code() -> None:
    codes = GATE_CODES + FLOW_CODES + PROFILE_CODES
    assert set(PLAIN_STATES) == set(codes)
    for code in codes:
        state = plain_state(code)
        assert state != UNAVAILABLE and state == state.lower() and "-" not in state and state not in codes, code
    assert plain_state("something-the-gate-learns-later") == UNAVAILABLE == "unavailable"
    assert plain_state("") == UNAVAILABLE


def test_the_plain_states_that_mean_the_request_was_wrong_are_the_ones_a_screen_prevents_and_the_rest_are_the_worlds() -> None:
    assert {"invalid_request", "age_band_not_supported", "interest_not_offered", "limit_out_of_range", "scope_not_offered"} == INVALID_STATES
    assert set(PLAIN_STATES.values()) >= INVALID_STATES


def test_a_child_that_is_not_the_guardians_an_unknown_child_and_a_guardian_the_context_lost_are_all_not_found() -> None:
    assert {"not-your-child", "unknown-child", "not-a-guardian-of-this-child", "unknown-guardian"} == NOT_FOUND_CODES
    for code in NOT_FOUND_CODES:
        error = refusal_error(code)
        assert (error.status, error.code, error.detail) == (404, "not_found", None)


@pytest.mark.parametrize(("code", "status", "state"), [
    ("limit-out-of-range", 422, "limit_out_of_range"), ("invalid-request", 422, "invalid_request"), ("scope-not-offered", 422, "scope_not_offered"),
    ("consent-not-granted", 409, "consent_needed"), ("safety-block", 409, "safety_notice_pending"), ("lease-held", 409, "lesson_running"),
    ("no-minutes-left", 409, "daily_limit_reached"), ("brand-new-code", 409, "unavailable"),
])
def test_a_refusal_is_a_422_when_the_request_was_wrong_and_a_409_when_the_world_says_no(code: str, status: int, state: str) -> None:
    error = refusal_error(code)
    assert (error.status, error.code, error.detail) == (status, "invalid_request" if status == 422 else "refused", state)
    assert refusal_error(code, error="lesson_not_started").code == ("invalid_request" if status == 422 else "lesson_not_started")


# --- the deletion's challenge and the typed confirmation ----------------------------------------------------------------------------------


KEY = b"k" * 32
NOW = 1_800_000_000


def test_a_challenge_fits_its_guardian_its_child_and_its_time_only() -> None:
    challenge = deletion_challenge(KEY, "guardian-1", "child-1", NOW + 600)
    assert challenge_valid(KEY, challenge, "guardian-1", "child-1", NOW)
    assert challenge_valid(KEY, challenge, "guardian-1", "child-1", NOW + 599)
    assert not challenge_valid(KEY, challenge, "guardian-1", "child-1", NOW + 600)  # it ends at its time
    assert not challenge_valid(KEY, challenge, "guardian-1", "child-1", NOW + 10**6)
    assert not challenge_valid(KEY, challenge, "guardian-2", "child-1", NOW)
    assert not challenge_valid(KEY, challenge, "guardian-1", "child-2", NOW)
    assert not challenge_valid(b"x" * 32, challenge, "guardian-1", "child-1", NOW)  # another key, another run of the server


def test_a_challenge_is_not_a_csrf_token_nor_the_other_way_round() -> None:
    from arkacademy.family.adapters.http_portal_security import csrf_token_for

    challenge = deletion_challenge(KEY, "guardian-1", "child-1", NOW + 600)
    assert not challenge_valid(KEY, csrf_token_for(KEY, "session"), "guardian-1", "child-1", NOW)
    assert csrf_token_for(KEY, challenge) != challenge


@given(st.integers(min_value=0, max_value=200), st.sampled_from(string.ascii_letters + string.digits + "-_."))
def test_a_challenge_that_was_changed_in_one_place_is_not_valid(position: int, character: str) -> None:
    challenge = deletion_challenge(KEY, "guardian-1", "child-1", NOW + 600)
    index = position % len(challenge)
    changed = challenge[:index] + character + challenge[index + 1:]
    assert challenge_valid(KEY, changed, "guardian-1", "child-1", NOW) == (changed == challenge)


@given(st.text(max_size=400))
def test_whatever_text_is_given_for_a_challenge_is_judged_and_never_raises(text: str) -> None:
    assert challenge_valid(KEY, text, "guardian-1", "child-1", NOW) is False


@pytest.mark.parametrize(("typed", "nickname", "expected"), [
    ("Bori", "Bori", True), ("bori", "Bori", True), (" Bori ", "Bori", True), ("BORI", "bori", True), ("\tBori\n", "Bori", True),
    ("Bor", "Bori", False), ("Boriii", "Bori", False), ("", "Bori", False), ("   ", "Bori", False), ("B ori", "Bori", False),
    ("Bori", "", False), ("", "", False), ("보리", "보리", True),
])
def test_the_typed_name_is_the_nickname_in_any_case_with_any_margins(typed: str, nickname: str, expected: bool) -> None:
    assert typed_matches(typed, nickname) is expected


def test_the_typed_name_matches_across_unicode_forms() -> None:
    import unicodedata

    for name in ("보리", "Zoë", "é"):
        assert typed_matches(unicodedata.normalize("NFD", name), unicodedata.normalize("NFC", name))
        assert typed_matches(unicodedata.normalize("NFC", name), unicodedata.normalize("NFD", name))
    assert not typed_matches("​" + "Bori", "Bori")  # an invisible character is a different name


@given(st.text(min_size=1, max_size=40).filter(lambda s: s.strip() != ""))
def test_any_nickname_typed_back_exactly_matches(name: str) -> None:
    assert typed_matches(name, name)
    assert typed_matches(name.upper(), name) == (name.upper().strip().casefold() == name.strip().casefold())


def test_the_portal_error_carries_a_status_a_code_and_a_detail_and_nothing_else() -> None:
    error = PortalError(409, "refused", "consent_needed")
    assert (error.status, error.code, error.detail, str(error)) == (409, "refused", "consent_needed", "refused")
    assert PortalError(404, "not_found").detail is None


def test_the_world_the_tests_start_from_is_nine_in_the_morning_in_korea() -> None:
    assert datetime(2027, 1, 18, 0, 0, tzinfo=UTC) == START and SHOWN
