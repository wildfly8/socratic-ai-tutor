"""`GateService`: the co-transactions, the tokens and the one place a gate row changes (FAM-D3, FAM-D9)."""

from __future__ import annotations

from datetime import UTC, date, datetime

import pytest

from socratic_ai_tutor.family.adapters.locks import LockTimeout
from socratic_ai_tutor.family.application.gate_service import BoundGate, local_day
from socratic_ai_tutor.family.application.ports import UnknownChild
from socratic_ai_tutor.family.contracts import (
    TOPIC_CONSENT,
    TOPIC_DELETION,
    TOPIC_SAFETY_ACK,
    ChildDeleted,
    ConsentChanged,
    GateGrant,
    GateRefusal,
    GateToken,
    SafetyAcknowledgement,
)
from socratic_ai_tutor.family.domain.band import AgeBand
from socratic_ai_tutor.family.domain.child_gate import (
    AcknowledgeSafety,
    ChildGate,
    Consent,
    GrantConsent,
    Lease,
    LedgerDay,
    RequestDeletion,
    RevokeConsent,
    SetSafetyBlock,
    UpdateConsent,
)
from socratic_ai_tutor.shared.result import Rejection
from socratic_ai_tutor.shared.scope import GuardianScope, LearnerScope
from tests.fixtures.family.world import CHILD, OTHER_CHILD, SHOWN, World

D0 = date(2027, 1, 18)
OWN = GuardianScope("guardian-synthetic-1", frozenset({CHILD}))


def test_the_local_day_is_the_calendar_day_in_the_learners_declared_zone_and_the_utc_day_without_one() -> None:
    assert local_day(datetime(2027, 1, 18, 7, 59, 59, tzinfo=UTC), "America/Los_Angeles") == date(2027, 1, 17)  # 23:59:59 on the 17th
    assert local_day(datetime(2027, 1, 18, 8, 0, 0, tzinfo=UTC), "America/Los_Angeles") == date(2027, 1, 18)  # midnight
    assert local_day(datetime(2027, 1, 18, 10, 59, 59, tzinfo=UTC), "Pacific/Auckland") == date(2027, 1, 18)  # UTC+13 in January
    assert local_day(datetime(2027, 1, 18, 11, 0, 0, tzinfo=UTC), "Pacific/Auckland") == date(2027, 1, 19)
    assert local_day(datetime(2027, 1, 18, 23, 59, 59, tzinfo=UTC), None) == date(2027, 1, 18)
    assert local_day(datetime(2027, 1, 19, 0, 0, 0, tzinfo=UTC), "UTC") == date(2027, 1, 19)


def test_a_zone_that_the_host_does_not_know_is_read_as_utc_and_a_clock_without_a_zone_is_refused() -> None:
    assert local_day(datetime(2027, 1, 18, 23, 59, 59, tzinfo=UTC), "Not/A_Zone") == date(2027, 1, 18)
    assert local_day(datetime(2027, 1, 18, 23, 59, 59, tzinfo=UTC), "../../etc/passwd") == date(2027, 1, 18)
    with pytest.raises(ValueError, match="^a clock reads a time with its zone$"):
        local_day(datetime(2027, 1, 18, 12, 0), "UTC")


# --- acquire_for_start -----------------------------------------------------------------------------------------------


def test_a_start_returns_the_grant_and_writes_the_lease_with_the_transaction() -> None:
    world = World()
    world.granted_child()
    with world.db.begin(0) as tx:
        grant = world.gates.acquire_for_start(tx, CHILD, "session-synthetic-1", 720)
        assert isinstance(grant, GateGrant)
        assert (grant.session_id, grant.day, grant.budget_s, grant.consent_epoch) == ("session-synthetic-1", D0, 720, 1)
        assert grant.token.consent_granted and grant.token.child_id == CHILD and grant.token.tx is tx
        assert world.gate().lease is None  # not committed yet: other transactions do not see it
    assert world.gate().lease == Lease("session-synthetic-1", D0, 720, 1)
    assert world.gate().ledger == (LedgerDay(D0, 1200, 0),)


def test_a_start_that_is_rolled_back_leaves_no_lease() -> None:
    world = World()
    world.granted_child()
    with pytest.raises(RuntimeError, match="^the lesson's own commit failed$"), world.db.begin(0) as tx:
        assert isinstance(world.gates.acquire_for_start(tx, CHILD, "session-synthetic-1", 720), GateGrant)
        raise RuntimeError("the lesson's own commit failed")
    assert world.gate().lease is None and world.gate().ledger == ()


def test_a_start_charges_the_learners_local_day() -> None:
    world = World(start=datetime(2027, 1, 18, 15, 30, tzinfo=UTC))  # the 18th in UTC; 00:30 on the 19th in Tokyo; 07:30 on the 18th in Los Angeles
    _, (tokyo,) = world.family(time_zone="Asia/Tokyo")
    _, (los_angeles,) = world.family(time_zone="America/Los_Angeles")
    plain = world.granted_child()  # no profile: the UTC day
    for child in (tokyo, los_angeles):
        assert not isinstance(world.command(child, GrantConsent(frozenset({"core"}), "vpc-synthetic-1", SHOWN, frozenset())), Rejection)
    days = {}
    for name, child in (("tokyo", tokyo), ("los angeles", los_angeles), ("plain", plain)):
        with world.begin(0, child) as tx:
            grant = world.gates.acquire_for_start(tx, child, "session-synthetic-1", 720)
            assert isinstance(grant, GateGrant)
            days[name] = grant.day
    assert days == {"tokyo": date(2027, 1, 19), "los angeles": date(2027, 1, 18), "plain": date(2027, 1, 18)}


def test_the_start_gate_reads_the_zone_from_the_learners_own_profile_and_an_adults_zone_counts_as_much() -> None:
    world = World(start=datetime(2027, 1, 18, 15, 30, tzinfo=UTC))
    me = world.adult(time_zone="Asia/Tokyo")
    world.command(me.child_id, GrantConsent(frozenset({"core"}), "vpc-self-synthetic-1", SHOWN, frozenset()))
    with world.begin(0, me.child_id) as tx:
        assert world.gates.local_day(tx, me.child_id) == date(2027, 1, 19)
        grant = world.gates.acquire_for_start(tx, me.child_id, "session-synthetic-1", 720)
        assert isinstance(grant, GateGrant) and (grant.day, grant.band) == (date(2027, 1, 19), "adult")


def test_a_start_is_refused_with_the_gate_s_own_reason() -> None:
    world = World()
    world.new_child()
    with world.db.begin(0) as tx:
        assert world.gates.acquire_for_start(tx, CHILD, "session-synthetic-1", 720) == GateRefusal("consent-not-granted")
    world.granted_child(OTHER_CHILD)
    world.command(OTHER_CHILD, SetSafetyBlock("cause-synthetic-1"))
    with world.db.begin(0) as tx:
        assert world.gates.acquire_for_start(tx, OTHER_CHILD, "session-synthetic-1", 720) == GateRefusal("safety-block")
    assert world.gate(OTHER_CHILD).lease is None


def test_a_start_for_a_child_without_a_gate_is_refused() -> None:
    world = World()
    with world.db.begin(0) as tx:
        assert world.gates.acquire_for_start(tx, "child-synthetic-9", "s", 720) == GateRefusal("unknown-child")


def test_two_starts_in_two_transactions_give_one_lease() -> None:
    world = World()
    world.granted_child()
    first = world.db.begin(0)
    assert isinstance(world.gates.acquire_for_start(first, CHILD, "session-synthetic-1", 720), GateGrant)
    second = world.db.begin(0)
    with pytest.raises(LockTimeout):  # the second device waits for the first transaction (FOR UPDATE)
        world.gates.acquire_for_start(second, CHILD, "session-synthetic-2", 720)
    second.rollback()
    first.commit()
    with world.db.begin(0) as tx:
        assert world.gates.acquire_for_start(tx, CHILD, "session-synthetic-2", 720) == GateRefusal("lease-held")
    assert world.gate().lease.session_id == "session-synthetic-1"


# --- check_for_commit --------------------------------------------------------------------------------------------------


def started(world: World, session: str = "session-synthetic-1") -> GateGrant:
    world.granted_child()
    with world.db.begin(0) as tx:
        grant = world.gates.acquire_for_start(tx, CHILD, session, 720)
    assert isinstance(grant, GateGrant)
    return grant


def test_a_commit_check_gives_a_token_bound_to_the_transaction() -> None:
    world = World()
    grant = started(world)
    with world.db.begin(0) as tx:
        token = world.gates.check_for_commit(tx, CHILD, "session-synthetic-1", grant.consent_epoch)
        assert isinstance(token, GateToken) and token.consent_granted and token.scopes == frozenset({"core"})
        assert (token.child_id, token.consent_epoch, token.tx) == (CHILD, 1, tx)
        assert token.disclosure == SHOWN
    assert not token.current  # the transaction ended


@pytest.mark.invariant("FAM-P1", "unit")
def test_a_commit_check_refuses_after_a_revocation_and_after_a_revocation_and_a_new_grant() -> None:
    world = World()
    grant = started(world)
    world.command(CHILD, RevokeConsent())
    with world.db.begin(0) as tx:
        assert world.gates.check_for_commit(tx, CHILD, "session-synthetic-1", 1) == GateRefusal("consent-not-granted")
    world.command(CHILD, GrantConsent(frozenset({"core"}), "form-synthetic-2", frozenset(), frozenset()))  # the account holder again
    with world.db.begin(0) as tx:
        assert world.gates.check_for_commit(tx, CHILD, "session-synthetic-1", grant.consent_epoch) == GateRefusal("epoch-changed")


def test_a_commit_check_for_a_child_without_a_gate_or_another_session_is_refused() -> None:
    world = World()
    started(world)
    with world.db.begin(0) as tx:
        assert world.gates.check_for_commit(tx, "child-synthetic-9", "s", 1) == GateRefusal("unknown-child")
        assert world.gates.check_for_commit(tx, CHILD, "session-synthetic-2", 1) == GateRefusal("not-lease-holder")


@pytest.mark.invariant("FAM-P1", "unit")
def test_a_commit_check_takes_the_share_lock_and_a_revocation_waits_for_it() -> None:
    world = World()
    started(world)
    reader = world.db.begin(0)
    assert isinstance(world.gates.check_for_commit(reader, CHILD, "session-synthetic-1", 1), GateToken)
    writer = world.db.begin(0)
    with pytest.raises(LockTimeout):
        world.gates.apply(writer, CHILD, RevokeConsent())
    writer.rollback()
    other_reader = world.db.begin(0)
    assert isinstance(world.gates.check_for_commit(other_reader, CHILD, "session-synthetic-1", 1), GateToken)
    reader.rollback()
    other_reader.rollback()


# --- set_safety_block and release ----------------------------------------------------------------------------------------


def test_an_unsafe_response_sets_the_block_in_the_callers_transaction() -> None:
    world = World()
    world.granted_child()
    with world.db.begin(0) as tx:
        assert world.gates.set_safety_block(tx, CHILD, "event-synthetic-1") is None
        assert world.gate().blocks == frozenset()
    assert world.gate().blocks == frozenset({"event-synthetic-1"})
    with world.db.begin(0) as tx:
        assert world.gates.set_safety_block(tx, CHILD, "event-synthetic-1") is None  # a second delivery changes nothing
    assert world.gate().blocks == frozenset({"event-synthetic-1"})


def test_an_unsafe_response_for_a_deleted_child_is_accepted_and_changes_nothing() -> None:
    world = World()
    world.granted_child()
    world.command(CHILD, RequestDeletion())
    with world.db.begin(0) as tx:
        assert world.gates.set_safety_block(tx, CHILD, "event-synthetic-1") is None
    assert world.gate().blocks == frozenset()


def test_an_unsafe_response_for_a_child_without_a_gate_is_refused() -> None:
    world = World()
    with world.db.begin(0) as tx:
        assert world.gates.set_safety_block(tx, "child-synthetic-9", "e") == GateRefusal("unknown-child")


def test_a_close_releases_the_lease_and_charges_the_day() -> None:
    world = World()
    started(world)
    with world.db.begin(0) as tx:
        assert world.gates.release(tx, CHILD, "session-synthetic-1", 500) is None
    gate = world.gate()
    assert gate.lease is None and gate.ledger == (LedgerDay(D0, 1200, 500),)


def test_a_close_after_a_revocation_still_releases_the_lease() -> None:
    world = World()
    started(world)
    world.command(CHILD, RevokeConsent())
    with world.db.begin(0) as tx:
        assert world.gates.release(tx, CHILD, "session-synthetic-1", 100) is None
    assert world.gate().lease is None and world.gate().ledger == (LedgerDay(D0, 1200, 100),)


def test_a_close_by_another_session_or_for_another_child_is_refused() -> None:
    world = World()
    started(world)
    with world.db.begin(0) as tx:
        assert world.gates.release(tx, CHILD, "session-synthetic-2", 100) == GateRefusal("not-lease-holder")
        assert world.gates.release(tx, "child-synthetic-9", "s", 100) == GateRefusal("unknown-child")
    assert world.gate().lease is not None


# --- tokens ----------------------------------------------------------------------------------------------------------------


def test_a_token_carries_what_the_account_holder_consented_to_and_the_learners_band() -> None:
    world = World()
    world.granted_child(scopes=frozenset({"core", "audio"}), disclosure=frozenset({"h1"}))
    with world.db.begin(0) as tx:
        token = world.gates.token(tx, CHILD)
        assert token == GateToken(True, frozenset({"core", "audio"}), 1, frozenset({"h1"}), CHILD, consent_status="granted", band="minor")
        assert token.tx is tx and token.bound and token.current
    assert not token.current


def test_a_token_of_a_child_without_consent_permits_nothing_even_if_the_row_has_leftovers() -> None:
    world = World()
    world.new_child()
    leftovers = ChildGate(CHILD, AgeBand.MINOR, Consent.REVOKED, frozenset({"core", "audio"}), None, frozenset({"h1"}), 2)
    world.put(leftovers)
    with world.db.begin(0) as tx:
        token = world.gates.token(tx, CHILD)
    assert token == GateToken(False, frozenset(), 2, frozenset(), CHILD, consent_status="revoked", band="minor")


def test_a_token_for_an_unknown_child_permits_nothing() -> None:
    world = World()
    with world.db.begin(0) as tx:
        token = world.gates.token(tx, "child-synthetic-9")
        assert token.tx is tx and token.bound
    assert token == GateToken(False, frozenset(), 0, frozenset(), "child-synthetic-9", consent_status="none")


@pytest.mark.invariant("FAM-P1", "unit")
def test_nothing_is_cached_between_transactions() -> None:
    world = World()
    world.granted_child()
    with world.db.begin(0) as tx:
        before = world.gates.token(tx, CHILD)
    world.command(CHILD, RevokeConsent())
    with world.db.begin(0) as tx:
        after = world.gates.token(tx, CHILD)
    assert before.consent_granted and not after.consent_granted
    assert (before.consent_epoch, after.consent_epoch) == (1, 2)
    assert before.refusal() == GateRefusal("token-expired")


@pytest.mark.invariant("FAM-P1", "unit")
def test_a_token_taken_in_a_transaction_blocks_a_revocation_until_the_transaction_ends() -> None:
    world = World()
    world.granted_child()
    writer = world.db.begin(0)
    assert world.gates.token(writer, CHILD).consent_granted
    revoker = world.db.begin(0)
    with pytest.raises(LockTimeout):
        world.gates.apply(revoker, CHILD, RevokeConsent())
    revoker.rollback()
    writer.commit()
    assert world.command(CHILD, RevokeConsent()).consent is Consent.REVOKED


def test_the_gate_s_own_transaction_yields_a_token_that_ends_with_the_block() -> None:
    world = World()
    world.granted_child(scopes=frozenset({"core", "audio"}))
    with world.gates.transaction(CHILD) as token:
        assert token.consent_granted and "audio" in token.scopes and token.current
        assert token.tx.is_open
    assert not token.current


def test_the_gate_s_own_transaction_waits_for_a_revocation_and_then_sees_it() -> None:
    world = World()
    world.granted_child()
    revoker = world.db.begin(0)
    world.gates.apply(revoker, CHILD, RevokeConsent())
    with pytest.raises(LockTimeout), world.gates.transaction(CHILD, lock_timeout_s=0):
        pass
    revoker.commit()
    with world.gates.transaction(CHILD, lock_timeout_s=0) as token:
        assert not token.consent_granted


def test_an_audio_gate_is_bound_to_its_child() -> None:
    world = World()
    world.granted_child(scopes=frozenset({"core", "audio"}))
    world.granted_child(OTHER_CHILD)
    gate = world.gates.audio_gate(CHILD)
    assert isinstance(gate, BoundGate)
    with gate.transaction() as token:
        assert token.child_id == CHILD and "audio" in token.scopes
    with world.gates.audio_gate(OTHER_CHILD).transaction() as token:
        assert token.child_id == OTHER_CHILD and "audio" not in token.scopes


# --- apply -----------------------------------------------------------------------------------------------------------------


def test_apply_for_a_child_without_a_gate_is_a_defect() -> None:
    world = World()
    with world.db.begin(0) as tx, pytest.raises(UnknownChild, match="^the child has no gate$"):
        world.gates.apply(tx, "child-synthetic-9", RevokeConsent())


def test_apply_returns_the_rejection_and_writes_nothing_but_keeps_the_lock() -> None:
    world = World()
    world.granted_child()
    tx = world.db.begin(0)
    outcome = world.gates.apply(tx, CHILD, GrantConsent(frozenset({"core"}), "f", frozenset(), frozenset(), OWN))
    assert outcome == Rejection("consent-already-granted")
    other = world.db.begin(0)
    with pytest.raises(LockTimeout):
        world.gates.apply(other, CHILD, RevokeConsent())
    other.rollback()
    tx.rollback()
    assert world.outbox.pending()[0].topic == TOPIC_CONSENT  # only the grant's row


def topics(world: World) -> list[tuple[str, object]]:
    return [(row.topic, row.payload) for row in world.outbox.pending()]


def test_every_consent_change_is_announced_in_the_transaction_that_makes_it() -> None:
    world = World()
    world.granted_child()
    with world.db.begin(0) as tx:
        world.gates.apply(tx, CHILD, UpdateConsent(frozenset({"core", "audio"}), frozenset(), frozenset(), OWN))
        assert len(world.outbox.pending()) == 1  # the grant's row; this transaction's row is not committed yet
    world.command(CHILD, RevokeConsent())
    world.command(CHILD, GrantConsent(frozenset({"core"}), "form-synthetic-2", frozenset(), frozenset()))
    world.command(CHILD, RequestDeletion())
    assert topics(world) == [
        (TOPIC_CONSENT, ConsentChanged(CHILD, 1, "granted")),
        (TOPIC_CONSENT, ConsentChanged(CHILD, 2, "updated")),
        (TOPIC_CONSENT, ConsentChanged(CHILD, 3, "revoked")),
        (TOPIC_CONSENT, ConsentChanged(CHILD, 4, "granted")),
        (TOPIC_CONSENT, ConsentChanged(CHILD, 5, "deleted")),
        (TOPIC_DELETION, ChildDeleted(CHILD, 5)),
    ]


def test_an_acknowledgement_is_announced_to_safety_and_a_rolled_back_change_is_not() -> None:
    world = World()
    world.granted_child()
    world.command(CHILD, SetSafetyBlock("cause-synthetic-1"))
    with world.db.begin(0) as tx:
        world.gates.apply(tx, CHILD, AcknowledgeSafety(OWN, "cause-synthetic-1"))
        tx.rollback()
    assert [t for t, _ in topics(world)] == [TOPIC_CONSENT]
    world.command(CHILD, AcknowledgeSafety(OWN, "cause-synthetic-1"))
    assert topics(world)[-1] == (TOPIC_SAFETY_ACK, SafetyAcknowledgement(CHILD, "guardian-synthetic-1", "cause-synthetic-1", "guardian"))


def test_lease_and_block_changes_are_not_announced() -> None:
    world = World()
    world.granted_child()
    with world.db.begin(0) as tx:
        world.gates.acquire_for_start(tx, CHILD, "session-synthetic-1", 720)
        world.gates.set_safety_block(tx, CHILD, "event-synthetic-1")
    with world.db.begin(0) as tx:
        world.gates.release(tx, CHILD, "session-synthetic-1", 10)
    assert [t for t, _ in topics(world)] == [TOPIC_CONSENT]


def test_a_command_that_changes_nothing_writes_no_row_and_no_event() -> None:
    world = World()
    world.granted_child()
    world.command(CHILD, SetSafetyBlock("cause-synthetic-1"))
    with world.db.begin(0) as tx:
        assert world.gates.apply(tx, CHILD, SetSafetyBlock("cause-synthetic-1")).blocks == frozenset({"cause-synthetic-1"})
    assert [type(e).__name__ for e in world.gate().log] == ["ConsentGranted", "SafetyBlockSet"]


@pytest.mark.parametrize("bad", [0, -1, True, 1.5, None])
def test_a_start_with_a_malformed_budget_is_answered_not_raised(bad) -> None:
    world = World()
    world.granted_child()
    with world.db.begin(0) as tx:
        assert world.gates.acquire_for_start(tx, CHILD, "session-synthetic-1", bad) == GateRefusal("invalid-request")
        assert world.gates.acquire_for_start(tx, CHILD, "has space", 720) == GateRefusal("invalid-request")
    assert world.gate().lease is None


def test_a_close_or_a_block_with_a_malformed_argument_is_answered_not_raised() -> None:
    world = World()
    started(world)
    with world.db.begin(0) as tx:
        assert world.gates.release(tx, CHILD, "session-synthetic-1", -1) == GateRefusal("invalid-request")
        assert world.gates.release(tx, CHILD, "", 10) == GateRefusal("invalid-request")
        assert world.gates.set_safety_block(tx, CHILD, "") == GateRefusal("invalid-request")
        assert world.gates.set_safety_block(tx, CHILD, "has space") == GateRefusal("invalid-request")
    assert world.gate().lease is not None and world.gate().blocks == frozenset()


@pytest.mark.parametrize("which", ["none", "granted", "revoked", "deleted"])
def test_the_token_says_which_consent_status_it_was_read_in_and_consent_granted_agrees(which: str) -> None:
    world = World()
    world.granted_child()
    if which == "none":
        world.new_child(OTHER_CHILD)
    elif which == "revoked":
        world.command(CHILD, RevokeConsent())
    elif which == "deleted":
        world.command(CHILD, RequestDeletion())
    with world.db.begin(0) as tx:
        token = world.gates.token(tx, OTHER_CHILD if which == "none" else CHILD)
    assert token.consent_status == which and token.consent_granted == (which == "granted")


# --- the band and the party (FAM-D35, FAM-D36) -------------------------------------------------------------------------------


@pytest.mark.parametrize(("band", "word"), [(AgeBand.MINOR, "minor"), (AgeBand.ADULT, "adult")])
def test_the_grant_and_the_token_carry_the_learners_band(band: AgeBand, word: str) -> None:
    world = World()
    world.granted_child(band=band)
    with world.db.begin(0) as tx:
        grant = world.gates.acquire_for_start(tx, CHILD, "session-synthetic-1", 720)
        assert isinstance(grant, GateGrant) and grant.band == word and grant.token.band == word
    with world.db.begin(0) as tx:
        assert world.gates.token(tx, CHILD).band == word
        checked = world.gates.check_for_commit(tx, CHILD, "session-synthetic-1", 1)
        assert isinstance(checked, GateToken) and checked.band == word


def test_the_token_of_a_learner_without_a_gate_has_no_band() -> None:
    world = World()
    with world.db.begin(0) as tx:
        assert world.gates.token(tx, "child-synthetic-9").band == ""  # a consumer treats a band that is not known as a minor's


def test_the_gate_decides_who_may_consent_and_a_command_with_no_party_changes_nothing() -> None:
    world = World()
    world.new_child()
    guardian_for_a_minor = GrantConsent(frozenset({"core"}), "vpc-synthetic-1", SHOWN, frozenset(), OWN)
    anonymous = GrantConsent(frozenset({"core"}), "vpc-synthetic-1", SHOWN, frozenset())
    learner_for_a_minor = GrantConsent(frozenset({"core"}), "vpc-synthetic-1", SHOWN, frozenset(), LearnerScope(CHILD))
    with world.db.begin(0) as tx:
        assert world.gates.apply(tx, CHILD, anonymous) == Rejection("party-not-allowed")
        assert world.gates.apply(tx, CHILD, learner_for_a_minor) == Rejection("party-not-allowed")
    assert world.gate().consent is Consent.NONE and world.outbox.pending() == ()
    with world.db.begin(0) as tx:
        assert world.gates.apply(tx, CHILD, guardian_for_a_minor).basis.value == "guardian"
    adult = world.adult()
    with world.db.begin(0) as tx:
        assert world.gates.apply(tx, adult.child_id, GrantConsent(
            frozenset({"core"}), "vpc-self-synthetic-1", SHOWN, frozenset(), GuardianScope("g", frozenset({adult.child_id})))
        ) == Rejection("party-not-allowed")
        assert world.gates.apply(tx, adult.child_id, GrantConsent(
            frozenset({"core"}), "vpc-self-synthetic-1", SHOWN, frozenset(), adult)).basis.value == "self"


def test_the_account_holder_sets_the_daily_limit_within_the_bands_bounds_and_it_is_applied_from_the_next_day() -> None:
    world = World()
    world.granted_child()
    with world.db.begin(0) as tx:
        assert world.gates.set_daily_limit(tx, CHILD, OWN, 599) == Rejection("limit-out-of-range")
        assert world.gates.set_daily_limit(tx, CHILD, OWN, 3601) == Rejection("limit-out-of-range")  # a minor's room ends at 60 minutes
        assert world.gates.set_daily_limit(tx, CHILD, LearnerScope(CHILD), 1800) == Rejection("party-not-allowed")
        assert world.gates.set_daily_limit(tx, CHILD, OWN, 1800).limit_setting_s == 1800
    assert world.gate().ledger == (LedgerDay(D0, 1200, 0),)  # today's own limit was captured before the setting changed
    adult = world.adult()
    with world.db.begin(0) as tx:
        assert world.gates.set_daily_limit(tx, adult.child_id, adult, 14401) == Rejection("limit-out-of-range")
        assert world.gates.set_daily_limit(tx, adult.child_id, adult, 14400).limit_setting_s == 14400
        guardian = GuardianScope("guardian-synthetic-1", frozenset({adult.child_id}))  # no household has one; the rule is the gate's
        assert world.gates.set_daily_limit(tx, adult.child_id, guardian, 1800) == Rejection("party-not-allowed")
        assert world.gates.set_daily_limit(tx, adult.child_id, OWN, 1800) == Rejection("not-a-guardian-of-this-child")


def test_a_learner_without_a_gate_has_no_limit_to_set() -> None:
    world = World()
    with world.db.begin(0) as tx, pytest.raises(UnknownChild):
        world.gates.set_daily_limit(tx, "child-synthetic-9", OWN, 1200)
