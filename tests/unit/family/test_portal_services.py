"""What the portal asks of the family services and does not get from them yet (specs/004-family FAM-D23, FAM-D35, FAM-D37): an account
holder's read of one learner's gate and the daily limit within the band's bounds, over the public parts of the context; the plain
states that a refusal becomes; the deletion's challenge and the typed confirmation."""

from __future__ import annotations

import string
import unicodedata
from dataclasses import replace
from datetime import UTC, date, datetime

import pytest
from hypothesis import given
from hypothesis import strategies as st

from socratic_ai_tutor.family.adapters.http_portal_routes import challenge_valid, deletion_challenge, refusal_error, typed_matches
from socratic_ai_tutor.family.adapters.http_portal_security import PortalError, csrf_token_for
from socratic_ai_tutor.family.adapters.http_portal_services import (
    FORBIDDEN_STATES,
    INVALID_STATES,
    NOT_FOUND_CODES,
    PLAIN_STATES,
    UNAVAILABLE,
    GateAccess,
    LearnerState,
    LimitSet,
    plain_state,
)
from socratic_ai_tutor.family.application.refusal import Refused
from socratic_ai_tutor.family.contracts import RegistryRow
from socratic_ai_tutor.family.domain.band import AgeBand
from socratic_ai_tutor.family.domain.learner_gate import (
    DEFAULT_LIMITS,
    AcquireLease,
    Consent,
    GrantConsent,
    LearnerGate,
    LedgerDay,
    LimitBounds,
    LimitPolicy,
    ReleaseLease,
    RequestDeletion,
    RevokeConsent,
    SetSafetyBlock,
)
from socratic_ai_tutor.shared.result import Rejection
from socratic_ai_tutor.shared.scope import GuardianScope, LearnerScope
from tests.fixtures.family.world import SHOWN, SPEECH, SPEECH_MOVED, World
from tests.unit.family.portal_support import SKIP_IN_MUTATION_RUNS

pytestmark = SKIP_IN_MUTATION_RUNS


def access(world: World, limits: LimitPolicy = DEFAULT_LIMITS) -> GateAccess:
    return GateAccess(world.db, world.gate_rows, world.gates, world.registry, world.clock, limits)


@pytest.fixture()
def world() -> World:
    return World()


@pytest.fixture()
def guardian(world: World) -> tuple[GuardianScope, str]:
    scope, learners = world.family(learners=1)
    return scope, learners[0]


@pytest.fixture()
def adult(world: World) -> LearnerScope:
    return world.adult()


# --- the account holder's read of a gate -----------------------------------------------------------------------------------------------


def test_a_minor_with_no_consent_has_the_defaults_of_a_new_minors_gate(world: World, guardian: tuple[GuardianScope, str]) -> None:
    scope, cid = guardian
    assert access(world).state_of(scope, cid) == LearnerState(cid, "minor", "none", (), 0, 0, 1200, 1200, 0, 1200, None, ())


def test_an_adult_with_no_consent_has_the_defaults_of_a_new_adults_gate_and_reads_it_as_their_own_party(world: World, adult: LearnerScope) -> None:
    assert access(world).state_of(adult, adult.learner_id) == LearnerState(adult.learner_id, "adult", "none", (), 0, 0, 3600, 3600, 0, 3600, None, ())


def test_the_state_shows_consent_scopes_and_the_epoch(world: World, guardian: tuple[GuardianScope, str]) -> None:
    scope, cid = guardian
    world.granted_learner(cid, frozenset({"core", "audio"}))
    state = access(world).state_of(scope, cid)
    assert isinstance(state, LearnerState) and (state.consent, state.scopes, state.epoch) == ("granted", ("audio", "core"), 1)
    world.command(cid, RequestDeletion())
    state = access(world).state_of(scope, cid)
    assert isinstance(state, LearnerState) and (state.consent, state.scopes, state.epoch) == ("deleted", (), 2)


def test_an_adults_consent_is_read_the_same_way(world: World, adult: LearnerScope) -> None:
    outcome = world.command(adult.learner_id, GrantConsent(frozenset({"core"}), "session-synthetic-1", SHOWN, frozenset()))
    assert not isinstance(outcome, Rejection), outcome
    state = access(world).state_of(adult, adult.learner_id)
    assert isinstance(state, LearnerState) and (state.band, state.consent, state.scopes) == ("adult", "granted", ("core",))


def test_the_state_counts_what_a_disclosure_that_changed_leaves_unaccepted_and_only_while_consent_is_granted(
        world: World, guardian: tuple[GuardianScope, str]) -> None:
    scope, cid = guardian
    assert access(world).state_of(scope, cid).reconsent_missing == 0  # type: ignore[union-attr]
    world.granted_learner(cid)
    world.registry.register(RegistryRow(SPEECH_MOVED, frozenset({"core"})))
    world.registry.retire(SPEECH.hash)
    assert access(world).state_of(scope, cid).reconsent_missing == 1  # type: ignore[union-attr]
    world.command(cid, RevokeConsent())
    assert access(world).state_of(scope, cid).reconsent_missing == 0  # type: ignore[union-attr]  # nothing is asked of one who gave none


class RowsThatKeepScopes:
    """A source of gate rows whose gate names a scope although consent is not granted. The domain never does this (it clears the scopes on
    a revocation and on a deletion, `learner_gate.py`), so the rule below, which is the portal's own, is shown without that help."""

    def __init__(self, rows: object) -> None:
        self._rows = rows

    def peek(self, tx: object, learner_id: str) -> LearnerGate | None:
        gate = self._rows.peek(tx, learner_id)  # type: ignore[attr-defined]
        return None if gate is None else replace(gate, scopes=frozenset({"core"}))


@pytest.mark.parametrize("revoked", [False, True])
def test_nothing_is_asked_of_one_who_gave_no_consent_whatever_the_row_still_names(
        world: World, guardian: tuple[GuardianScope, str], revoked: bool) -> None:
    scope, cid = guardian
    if revoked:
        world.granted_learner(cid)
        world.command(cid, RevokeConsent())
    odd = GateAccess(world.db, RowsThatKeepScopes(world.gate_rows), world.gates, world.registry, world.clock)  # type: ignore[arg-type]
    state = odd.state_of(scope, cid)
    assert isinstance(state, LearnerState) and state.consent in ("none", "revoked") and state.reconsent_missing == 0


def test_the_state_shows_the_lease_the_reserved_minutes_and_what_was_used(world: World, guardian: tuple[GuardianScope, str]) -> None:
    scope, cid = guardian
    world.granted_learner(cid)
    day = date(2027, 1, 18)  # the local day at 00:00 UTC: the learner's zone is UTC
    world.command(cid, AcquireLease("lesson-1", 720, day))
    held = access(world).state_of(scope, cid)
    assert isinstance(held, LearnerState) and held.lesson_session == "lesson-1" and (held.used_s, held.remaining_s, held.today_limit_s) == (0, 480, 1200)
    world.command(cid, ReleaseLease("lesson-1", 300))
    after = access(world).state_of(scope, cid)
    assert isinstance(after, LearnerState) and after.lesson_session is None and (after.used_s, after.remaining_s) == (300, 900)


def test_the_remaining_time_is_never_shown_as_negative(world: World, guardian: tuple[GuardianScope, str]) -> None:
    scope, cid = guardian
    day = date(2027, 1, 18)
    world.put(LearnerGate(cid, AgeBand.MINOR, consent=Consent.GRANTED, scopes=frozenset({"core"}), epoch=1, ledger=(LedgerDay(day, 1200, 1500),)))  # FAM-I2 forbids it
    state = access(world).state_of(scope, cid)
    assert isinstance(state, LearnerState) and state.used_s == 1500 and state.remaining_s == 0


def test_the_state_lists_the_safety_notices_that_wait_in_order(world: World, guardian: tuple[GuardianScope, str]) -> None:
    scope, cid = guardian
    world.granted_learner(cid)
    for cause in ("event-b", "event-a"):
        world.command(cid, SetSafetyBlock(cause))
    state = access(world).state_of(scope, cid)
    assert isinstance(state, LearnerState) and state.safety_causes == ("event-a", "event-b")


def test_the_days_numbers_are_those_of_the_learners_local_day(world: World) -> None:
    scope, learners = world.family(learners=1, time_zone="America/Los_Angeles")  # 16:00 on the 17th: the 17th has its own ledger line
    cid = learners[0]
    world.granted_learner(cid)
    world.command(cid, AcquireLease("lesson-1", 720, date(2027, 1, 17)))
    world.command(cid, ReleaseLease("lesson-1", 300))
    state = access(world).state_of(scope, cid)
    assert isinstance(state, LearnerState) and (state.used_s, state.remaining_s) == (300, 900)
    world.clock.advance(8 * 3600)  # 00:00 on the 18th in Los Angeles: a new local day starts with nothing used
    after = access(world).state_of(scope, cid)
    assert isinstance(after, LearnerState) and (after.used_s, after.remaining_s) == (0, 1200)


# --- whose gate a party may read ----------------------------------------------------------------------------------------------------


def test_a_guardian_reads_the_gate_of_their_own_minor_and_of_no_other(world: World, guardian: tuple[GuardianScope, str]) -> None:
    scope, cid = guardian
    other_scope, other_learners = world.family(learners=1)
    assert access(world).state_of(scope, other_learners[0]) == Refused("not-your-learner")
    assert access(world).state_of(other_scope, cid) == Refused("not-your-learner")
    assert access(world).state_of(scope, "nobody") == Refused("not-your-learner")


def test_a_learner_reads_their_own_gate_and_no_other(world: World, guardian: tuple[GuardianScope, str], adult: LearnerScope) -> None:
    _, cid = guardian
    assert isinstance(access(world).state_of(LearnerScope(cid), cid), LearnerState)  # a minor's own screen may show what is theirs
    assert access(world).state_of(adult, cid) == Refused("not-your-learner")
    assert access(world).state_of(LearnerScope(cid), adult.learner_id) == Refused("not-your-learner")
    assert access(world).state_of(adult, "nobody") == Refused("not-your-learner")


def test_a_guardian_has_no_view_of_an_adults_gate_unless_their_scope_names_it(world: World, adult: LearnerScope) -> None:
    scope, _ = world.family(learners=1)
    assert access(world).state_of(scope, adult.learner_id) == Refused("not-your-learner")


def test_a_learner_whose_gate_row_is_gone_is_unknown(world: World) -> None:
    scope = GuardianScope("guardian-x", frozenset({"learner-x"}))  # covered by the scope, with no gate behind it
    assert access(world).state_of(scope, "learner-x") == Refused("unknown-learner")
    assert access(world).state_of(LearnerScope("learner-x"), "learner-x") == Refused("unknown-learner")


def test_the_gate_is_read_in_the_scope_of_the_learner_without_a_lock_and_the_display_never_waits_for_a_lesson(
        world: World, guardian: tuple[GuardianScope, str]) -> None:
    scope, cid = guardian
    world.granted_learner(cid)
    before = len(world.db.identities)
    holder = world.db.begin(0, scope=LearnerScope(cid))  # a lesson's co-transaction holds the gate FOR UPDATE
    world.gate_rows.read_exclusive(holder, cid)
    try:
        state = access(world).state_of(scope, cid)  # a display: it must not wait for the lock, or it would hang a screen
    finally:
        holder.rollback()
    assert isinstance(state, LearnerState)
    identities = world.db.identities[before:]
    assert identities[1:] == [(LearnerScope(cid), "socratic_ai_tutor_app")]  # the holder is the first; the read is the learner's own scope


# --- the daily limit --------------------------------------------------------------------------------------------------------------------


def test_a_limit_is_set_in_seconds_and_applies_from_the_next_local_day(world: World, guardian: tuple[GuardianScope, str]) -> None:
    scope, cid = guardian
    assert access(world).set_daily_limit(scope, cid, 900) == LimitSet(900, date(2027, 1, 19))
    state = access(world).state_of(scope, cid)
    assert isinstance(state, LearnerState) and (state.limit_setting_s, state.today_limit_s) == (900, 1200)  # today keeps what it had


@pytest.mark.parametrize(("at", "applies"), [
    (datetime(2027, 1, 18, 0, 0, 0, tzinfo=UTC), date(2027, 1, 18)),     # 16:00 on the 17th in Los Angeles: it applies from the 18th
    (datetime(2027, 1, 18, 7, 59, 59, tzinfo=UTC), date(2027, 1, 18)),   # 23:59:59 on the 17th
    (datetime(2027, 1, 18, 8, 0, 0, tzinfo=UTC), date(2027, 1, 19)),     # 00:00:00 on the 18th
])
def test_the_next_local_day_is_the_next_day_where_the_learner_declared_their_zone_not_in_utc(at: datetime, applies: date) -> None:
    world = World(start=at)
    scope, learners = world.family(learners=1, time_zone="America/Los_Angeles")
    assert access(world).set_daily_limit(scope, learners[0], 900) == LimitSet(900, applies)


@pytest.mark.parametrize(("at", "applies"), [
    (datetime(2027, 1, 18, 10, 59, 59, tzinfo=UTC), date(2027, 1, 19)),  # 23:59:59 on the 18th in Auckland
    (datetime(2027, 1, 18, 11, 0, 0, tzinfo=UTC), date(2027, 1, 20)),    # 00:00:00 on the 19th
])
def test_a_zone_ahead_of_utc_reads_its_own_day_too(at: datetime, applies: date) -> None:
    world = World(start=at)
    adult = world.adult(time_zone="Pacific/Auckland")
    assert access(world).set_daily_limit(adult, adult.learner_id, 1800) == LimitSet(1800, applies)


def test_a_learner_with_no_declared_zone_has_the_utc_day(world: World) -> None:
    cid = world.new_learner("learner-no-profile")  # a gate and nothing else: no household, no zone
    guardian = GuardianScope("guardian-x", frozenset({cid}))
    assert access(world).set_daily_limit(guardian, cid, 900) == LimitSet(900, date(2027, 1, 19))


@pytest.mark.parametrize("seconds", [599, 3601, 0, -1, 10**9, 10**30])
def test_a_minors_limit_out_of_range_is_refused_and_nothing_changes(world: World, guardian: tuple[GuardianScope, str], seconds: int) -> None:
    scope, cid = guardian
    assert access(world).set_daily_limit(scope, cid, seconds) == Refused("limit-out-of-range")
    assert world.gate(cid).limit_setting_s == 1200


@pytest.mark.parametrize("seconds", [600, 3600])
def test_the_edges_of_a_minors_range_are_in_it(world: World, guardian: tuple[GuardianScope, str], seconds: int) -> None:
    scope, cid = guardian
    assert access(world).set_daily_limit(scope, cid, seconds) == LimitSet(seconds, date(2027, 1, 19))


@pytest.mark.parametrize("seconds", [599, 14401, 0, -1, 10**30])
def test_an_adults_limit_out_of_range_is_refused_and_nothing_changes(world: World, adult: LearnerScope, seconds: int) -> None:
    assert access(world).set_daily_limit(adult, adult.learner_id, seconds) == Refused("limit-out-of-range")
    assert world.gate(adult.learner_id).limit_setting_s == 3600


@pytest.mark.parametrize("seconds", [600, 3600, 14400])
def test_the_edges_and_the_middle_of_an_adults_range_are_in_it(world: World, adult: LearnerScope, seconds: int) -> None:
    assert access(world).set_daily_limit(adult, adult.learner_id, seconds) == LimitSet(seconds, date(2027, 1, 19))
    assert world.gate(adult.learner_id).limit_setting_s == seconds


def test_a_limit_an_adult_may_set_is_one_a_minor_may_not_have(world: World, guardian: tuple[GuardianScope, str], adult: LearnerScope) -> None:
    scope, cid = guardian
    assert access(world).set_daily_limit(adult, adult.learner_id, 7200) == LimitSet(7200, date(2027, 1, 19))
    assert access(world).set_daily_limit(scope, cid, 7200) == Refused("limit-out-of-range")  # the minor's bounds are the minor's


@pytest.mark.parametrize("seconds", [True, "900", 900.0, None])
def test_a_limit_that_is_not_a_whole_number_is_an_invalid_request(world: World, guardian: tuple[GuardianScope, str], seconds: object) -> None:
    scope, cid = guardian
    assert access(world).set_daily_limit(scope, cid, seconds) == Refused("invalid-request")  # type: ignore[arg-type]


def test_a_limit_is_set_by_the_account_holder_of_the_learner_and_by_no_one_else(world: World, guardian: tuple[GuardianScope, str],
                                                                               adult: LearnerScope) -> None:
    scope, cid = guardian
    _, other = world.family(learners=1)
    assert access(world).set_daily_limit(scope, other[0], 900) == Refused("not-your-learner")
    assert access(world).set_daily_limit(adult, cid, 900) == Refused("not-your-learner")
    assert world.gate(other[0]).limit_setting_s == 1200 and world.gate(cid).limit_setting_s == 1200


def test_a_minor_cannot_set_their_own_limit_and_a_guardian_cannot_set_an_adults(world: World, guardian: tuple[GuardianScope, str],
                                                                               adult: LearnerScope) -> None:
    _, cid = guardian
    assert access(world).set_daily_limit(LearnerScope(cid), cid, 900) == Refused("party-not-allowed")  # FAM-D35: the gate decides who may
    covering = GuardianScope("guardian-x", frozenset({adult.learner_id}))
    assert access(world).set_daily_limit(covering, adult.learner_id, 1800) == Refused("party-not-allowed")
    assert world.gate(cid).limit_setting_s == 1200 and world.gate(adult.learner_id).limit_setting_s == 3600


def test_a_limit_is_not_set_for_a_deleted_learner(world: World, guardian: tuple[GuardianScope, str]) -> None:
    scope, cid = guardian
    world.command(cid, RequestDeletion())
    assert world.gate(cid).consent is Consent.DELETED
    assert access(world).set_daily_limit(scope, cid, 900) == Refused("consent-deleted")


def test_a_limit_is_set_in_the_scope_of_the_learner_the_party_acts_for(world: World, guardian: tuple[GuardianScope, str]) -> None:
    scope, cid = guardian
    before = len(world.db.identities)
    access(world).set_daily_limit(scope, cid, 900)
    assert world.db.identities[before:] == [(LearnerScope(cid), "socratic_ai_tutor_app")]  # a guardian's own scope sees no gate row (FAM-D18)


def test_a_limit_for_a_learner_with_no_gate_is_unknown(world: World) -> None:
    scope = GuardianScope("guardian-x", frozenset({"learner-x"}))
    assert access(world).set_daily_limit(scope, "learner-x", 900) == Refused("unknown-learner")


def test_the_bounds_a_screen_offers_are_the_ones_the_gate_accepts() -> None:
    world = World()
    assert access(world).bounds(AgeBand.MINOR) == LimitBounds(600, 1200, 3600)
    assert access(world).bounds(AgeBand.ADULT) == LimitBounds(600, 3600, 14400)
    custom = LimitPolicy(minor=LimitBounds(300, 900, 1800), adult=LimitBounds(300, 1800, 7200))
    assert access(world, custom).bounds(AgeBand.MINOR) == custom.minor and access(world, custom).bounds(AgeBand.ADULT) == custom.adult


# --- plain states -----------------------------------------------------------------------------------------------------------------------


GATE_CODES = ("consent-not-granted", "core-scope-missing", "safety-block", "lease-held", "no-minutes-left", "not-lease-holder")
FLOW_CODES = ("scope-not-offered", "ai-notice-not-shown", "research-assent-required", "not-verified", "consent-deleted",
              "consent-already-granted", "core-scope-required", "disclosure-incomplete")
PARTY_CODES = ("party-not-allowed",)
ENROLMENT_CODES = ("age-under-13", "age-band-not-supported", "band-not-admitted", "jurisdiction-not-admitted", "jurisdiction-invalid",
                   "time-zone-invalid", "guardian-required", "not-a-minor")
PROFILE_CODES = ("limit-out-of-range", "no-such-block", "invalid-request")
ALL_CODES = GATE_CODES + FLOW_CODES + PARTY_CODES + ENROLMENT_CODES + PROFILE_CODES


def test_every_refusal_that_can_reach_a_person_has_a_plain_state_and_none_is_an_internal_code() -> None:
    assert set(PLAIN_STATES) == set(ALL_CODES)
    for code in ALL_CODES:
        state = plain_state(code)
        assert state != UNAVAILABLE and state == state.lower() and "-" not in state and state not in ALL_CODES, code
    assert plain_state("something-the-gate-learns-later") == UNAVAILABLE == "unavailable"
    assert plain_state("") == UNAVAILABLE


def test_what_a_deployment_has_not_opened_is_one_answer_whether_it_is_the_band_or_the_place() -> None:
    assert plain_state("band-not-admitted") == plain_state("jurisdiction-not-admitted") == "not_open_yet"  # FAM-D34: no probing of what is open


def test_the_plain_states_that_mean_the_request_was_wrong_are_the_ones_a_screen_prevents_and_the_rest_are_the_worlds() -> None:
    assert {"invalid_request", "age_under_13", "age_band_not_supported", "jurisdiction_invalid", "time_zone_invalid", "limit_out_of_range",
            "scope_not_offered", "guardian_required", "not_a_minor"} == INVALID_STATES
    assert {"not_allowed"} == FORBIDDEN_STATES
    assert set(PLAIN_STATES.values()) >= INVALID_STATES | FORBIDDEN_STATES
    assert not INVALID_STATES & FORBIDDEN_STATES


def test_a_learner_that_is_not_the_partys_an_unknown_learner_and_a_guardian_the_context_lost_are_all_not_found() -> None:
    assert {"not-your-learner", "unknown-learner", "not-a-guardian-of-this-learner", "unknown-guardian"} == NOT_FOUND_CODES
    for code in NOT_FOUND_CODES:
        error = refusal_error(code)
        assert (error.status, error.code, error.detail) == (404, "not_found", None)


@pytest.mark.parametrize(("code", "status", "state"), [
    ("limit-out-of-range", 422, "limit_out_of_range"), ("invalid-request", 422, "invalid_request"), ("scope-not-offered", 422, "scope_not_offered"),
    ("age-under-13", 422, "age_under_13"), ("time-zone-invalid", 422, "time_zone_invalid"), ("guardian-required", 422, "guardian_required"),
    ("party-not-allowed", 403, "not_allowed"),
    ("consent-not-granted", 409, "consent_needed"), ("safety-block", 409, "safety_notice_pending"), ("lease-held", 409, "lesson_running"),
    ("no-minutes-left", 409, "daily_limit_reached"), ("band-not-admitted", 409, "not_open_yet"), ("brand-new-code", 409, "unavailable"),
])
def test_a_refusal_is_a_422_when_the_request_was_wrong_a_403_for_a_party_that_may_not_and_a_409_when_the_world_says_no(
        code: str, status: int, state: str) -> None:
    error = refusal_error(code)
    assert (error.status, error.code, error.detail) == (status, "invalid_request" if status == 422 else "refused", state)
    assert refusal_error(code, error="lesson_not_started").code == ("invalid_request" if status == 422 else "lesson_not_started")


# --- the deletion's challenge and the typed confirmation ----------------------------------------------------------------------------------


KEY = b"k" * 32
NOW = 1_800_000_000


def test_a_challenge_fits_its_actor_its_learner_and_its_time_only() -> None:
    challenge = deletion_challenge(KEY, "actor-1", "learner-1", NOW + 600)
    assert challenge_valid(KEY, challenge, "actor-1", "learner-1", NOW)
    assert challenge_valid(KEY, challenge, "actor-1", "learner-1", NOW + 599)
    assert not challenge_valid(KEY, challenge, "actor-1", "learner-1", NOW + 600)  # it ends at its time
    assert not challenge_valid(KEY, challenge, "actor-1", "learner-1", NOW + 10**6)
    assert not challenge_valid(KEY, challenge, "actor-2", "learner-1", NOW)
    assert not challenge_valid(KEY, challenge, "actor-1", "learner-2", NOW)
    assert not challenge_valid(b"x" * 32, challenge, "actor-1", "learner-1", NOW)  # another key, another run of the server


def test_an_adults_challenge_names_the_adult_as_actor_and_as_learner_and_fits_no_guardian() -> None:
    challenge = deletion_challenge(KEY, "learner-9", "learner-9", NOW + 600)
    assert challenge_valid(KEY, challenge, "learner-9", "learner-9", NOW)
    assert not challenge_valid(KEY, challenge, "guardian-9", "learner-9", NOW)


def test_a_challenge_is_not_a_csrf_token_nor_the_other_way_round() -> None:
    challenge = deletion_challenge(KEY, "actor-1", "learner-1", NOW + 600)
    assert not challenge_valid(KEY, csrf_token_for(KEY, "session"), "actor-1", "learner-1", NOW)
    assert csrf_token_for(KEY, challenge) != challenge


@given(st.integers(min_value=0, max_value=200), st.sampled_from(string.ascii_letters + string.digits + "-_."))
def test_a_challenge_that_was_changed_in_one_place_is_not_valid(position: int, character: str) -> None:
    challenge = deletion_challenge(KEY, "actor-1", "learner-1", NOW + 600)
    index = position % len(challenge)
    changed = challenge[:index] + character + challenge[index + 1:]
    assert challenge_valid(KEY, changed, "actor-1", "learner-1", NOW) == (changed == challenge)


@given(st.text(max_size=400))
def test_whatever_text_is_given_for_a_challenge_is_judged_and_never_raises(text: str) -> None:
    assert challenge_valid(KEY, text, "actor-1", "learner-1", NOW) is False


@pytest.mark.parametrize(("typed", "nickname", "expected"), [
    ("Bori", "Bori", True), ("bori", "Bori", True), (" Bori ", "Bori", True), ("BORI", "bori", True), ("\tBori\n", "Bori", True),
    ("Bor", "Bori", False), ("Boriii", "Bori", False), ("", "Bori", False), ("   ", "Bori", False), ("B ori", "Bori", False),
    ("Bori", "", False), ("", "", False), ("Élan", "élan", True),
])
def test_the_typed_name_is_the_nickname_in_any_case_with_any_margins(typed: str, nickname: str, expected: bool) -> None:
    assert typed_matches(typed, nickname) is expected


def test_the_typed_name_matches_across_unicode_forms() -> None:
    for name in ("Zoë", "é", "άβ"):  # composed letters: a keyboard may produce either form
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
