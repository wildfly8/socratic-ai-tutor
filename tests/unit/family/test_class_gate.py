"""The class extension of the child gate (FAM-2026-12-02: FAM-D27 to FAM-D32): the `group_session` scope, the class lease, the class
minutes, the class gate of `011-facilitation`, `permits_all` and the teacher's limits. Unit evidence for FAM-I1, FAM-I2, FAM-I3,
FAM-P1 and FAM-P2, with the exact messages and codes. Synthetic data only."""

from __future__ import annotations

from dataclasses import replace
from datetime import date

import pytest

from arkacademy.family.application.gate_service import BoundHolders
from arkacademy.family.application.revocation import OutboxRelay, RevocationHandler
from arkacademy.family.contracts import (
    CLASS_DIARIZATION,
    CLASS_MODEL,
    CLASS_PURPOSES,
    CLASS_SPEECH,
    CLASS_TRANSPORT,
    LESSON,
    REMOVAL_REASON,
    ClassEligibility,
    ConsentChanged,
    GateGrant,
    GateRefusal,
    GateToken,
    ProcessorEntry,
    ProcessorGuard,
    ProcessorNotPermitted,
    permits_all,
    scope_for,
)
from arkacademy.family.domain.child_gate import (
    AcknowledgeSafety,
    AcquireLease,
    ChildGate,
    ClassLimitSet,
    GrantConsent,
    LeaseKind,
    LedgerDay,
    ReleaseLease,
    RevokeConsent,
    SetClassLimit,
    SetDailyLimit,
    SetSafetyBlock,
    UpdateConsent,
    check_for_class,
    check_for_commit,
    handle,
)
from arkacademy.shared.result import Rejection
from arkacademy.shared.scope import ClassScope, GuardianScope, OperatorScope
from tests.fixtures.family.world import CHILD, OTHER_CHILD, World

DAY = date(2027, 1, 18)
OWN = GuardianScope("guardian-synthetic-1", frozenset({"child-synthetic-1"}))
CLASS_A = "class-session-synthetic-1"
LESSON_S = "session-synthetic-1"
BOTH = frozenset({"core", "group_session"})


def granted(scopes=BOTH) -> ChildGate:
    outcome = handle(ChildGate("child-synthetic-1"), GrantConsent(scopes, "form-synthetic-1", frozenset(), frozenset()))
    assert not isinstance(outcome, Rejection)
    return outcome[0]


def run(gate: ChildGate, command) -> ChildGate:
    outcome = handle(gate, command)
    assert not isinstance(outcome, Rejection), outcome
    return outcome[0]


def class_lease(requested: int = 45 * 60, day: date = DAY) -> AcquireLease:
    return AcquireLease(CLASS_A, requested, day, LeaseKind.CLASS)


# --- FAM-I1: the scope is separate and never implied ------------------------------------------------------------------------


@pytest.mark.invariant("FAM-I1", "unit")
def test_a_grant_of_core_alone_yields_no_group_session_and_no_class_lease() -> None:
    gate = granted(frozenset({"core"}))
    assert gate.scopes == frozenset({"core"})
    assert handle(gate, class_lease()) == Rejection("group-scope-missing")
    assert [type(e).__name__ for e in gate.log] == ["ConsentGranted"]


@pytest.mark.invariant("FAM-I1", "unit")
def test_removing_group_session_by_an_update_raises_the_epoch_and_refuses_the_class_lease() -> None:
    gate = granted()
    assert gate.epoch == 1 and "group_session" in gate.scopes
    gate = run(gate, UpdateConsent(frozenset({"core"}), frozenset(), frozenset()))
    assert (gate.epoch, gate.scopes) == (2, frozenset({"core"}))
    assert handle(gate, class_lease()) == Rejection("group-scope-missing")
    gate = run(gate, UpdateConsent(BOTH, frozenset(), frozenset()))  # and it comes back only when the guardian says so
    assert (gate.epoch, "group_session" in gate.scopes) == (3, True)
    assert not isinstance(handle(gate, class_lease()), Rejection)


@pytest.mark.invariant("FAM-I1", "unit")
def test_group_session_is_a_scope_a_consent_command_may_name_and_it_leaves_with_a_revocation() -> None:
    assert "group_session" in GrantConsent(BOTH, "form-synthetic-1", frozenset(), frozenset()).scopes
    with pytest.raises(ValueError, match="^scopes are a frozenset of consent scopes$"):
        GrantConsent(frozenset({"core", "group-session"}), "form-synthetic-1", frozenset(), frozenset())
    gate = run(granted(), RevokeConsent())
    assert gate.scopes == frozenset()
    assert handle(gate, class_lease()) == Rejection("consent-not-granted")


@pytest.mark.invariant("FAM-I1", "unit")
def test_a_class_lease_is_refused_in_this_order_consent_then_core_then_the_class_scope() -> None:
    assert handle(ChildGate("child-synthetic-1"), class_lease()) == Rejection("consent-not-granted")
    no_core = replace(granted(), scopes=frozenset({"group_session"}))  # no run reaches it: the guard tests the fact itself
    assert handle(no_core, class_lease()) == Rejection("core-scope-missing")
    assert handle(replace(granted(), scopes=frozenset({"core"})), class_lease()) == Rejection("group-scope-missing")


# --- FAM-I2: the class pair of the ledger -----------------------------------------------------------------------------------


@pytest.mark.invariant("FAM-I2", "unit")
def test_a_class_lease_reserves_from_the_class_pair_and_leaves_the_lesson_pair_untouched() -> None:
    gate = run(granted(), class_lease(45 * 60))
    assert gate.lease is not None and (gate.lease.kind, gate.lease.reserved_s, gate.lease.session_id) == (
        LeaseKind.CLASS, 45 * 60, CLASS_A)
    assert gate.ledger == (LedgerDay(DAY, None, 0, 3600, 0),)
    assert (gate.remaining_s(DAY), gate.class_remaining_s(DAY)) == (1200, 15 * 60)
    gate = run(gate, ReleaseLease(CLASS_A, 40 * 60))
    assert gate.ledger == (LedgerDay(DAY, None, 0, 3600, 2400),)
    assert (gate.used_s(DAY), gate.class_used_s(DAY), gate.remaining_s(DAY), gate.class_remaining_s(DAY)) == (0, 2400, 1200, 1200)
    lesson = run(gate, AcquireLease(LESSON_S, 20 * 60, DAY))  # the day's lesson minutes are all there
    assert lesson.lease is not None and lesson.lease.reserved_s == 20 * 60 and lesson.lease.kind is LeaseKind.LESSON
    assert lesson.ledger == (LedgerDay(DAY, 1200, 0, 3600, 2400),)


@pytest.mark.invariant("FAM-I2", "unit")
def test_a_lesson_never_charges_the_class_pair() -> None:
    gate = run(granted(), AcquireLease(LESSON_S, 15 * 60, DAY))
    gate = run(gate, ReleaseLease(LESSON_S, 15 * 60))
    assert gate.ledger == (LedgerDay(DAY, 1200, 900),)
    assert gate.class_remaining_s(DAY) == 3600


@pytest.mark.invariant("FAM-I2", "unit")
def test_two_class_minutes_left_refuse_a_class_lease_and_three_accept_it() -> None:
    gate = run(granted(), class_lease(58 * 60))
    gate = run(gate, ReleaseLease(CLASS_A, 58 * 60))
    assert gate.class_remaining_s(DAY) == 120
    assert handle(gate, class_lease(30 * 60)) == Rejection("no-class-minutes-left")
    three = replace(gate, ledger=(LedgerDay(DAY, None, 0, 3600, 3420),))
    assert run(three, class_lease(30 * 60)).lease.reserved_s == 180  # type: ignore[union-attr]
    two_fifty_nine = replace(gate, ledger=(LedgerDay(DAY, None, 0, 3600, 3421),))
    assert handle(two_fifty_nine, class_lease()) == Rejection("no-class-minutes-left")


@pytest.mark.invariant("FAM-I2", "unit")
def test_the_class_limit_applies_from_the_next_day_and_captures_todays_first() -> None:
    gate = granted()
    gate = run(gate, SetClassLimit(OWN, 30 * 60, DAY))
    assert gate.class_limit_setting_s == 1800 and gate.limit_setting_s == 1200
    assert gate.ledger == (LedgerDay(DAY, None, 0, 3600, 0),)  # today keeps the limit it had
    assert gate.class_remaining_s(DAY) == 3600 and gate.class_remaining_s(date(2027, 1, 19)) == 1800
    assert run(gate, class_lease(2 * 3600)).lease.reserved_s == 3600  # type: ignore[union-attr]
    again = run(gate, SetClassLimit(OWN, 45 * 60, DAY))
    assert again.ledger == gate.ledger and again.class_limit_setting_s == 2700  # a captured limit never changes
    assert isinstance(gate.log[-1], ClassLimitSet) and gate.log[-1].captured_s == 3600 and again.log[-1].captured_s is None


@pytest.mark.invariant("FAM-I2", "unit")
def test_the_class_limit_has_its_own_range_and_guardian_and_the_lesson_limit_does_not_move_it() -> None:
    gate = granted()
    for bad in (899, 7201, 0):
        assert handle(gate, SetClassLimit(OWN, bad, DAY)) == Rejection("limit-out-of-range")
    for good in (900, 7200):
        assert not isinstance(handle(gate, SetClassLimit(OWN, good, DAY)), Rejection)
    stranger = GuardianScope("guardian-synthetic-2", frozenset({"child-synthetic-2"}))
    assert handle(gate, SetClassLimit(stranger, 1800, DAY)) == Rejection("not-a-guardian-of-this-child")
    deleted = run(gate, RevokeConsent())
    assert not isinstance(handle(deleted, SetClassLimit(OWN, 1800, DAY)), Rejection)  # a revoked child's setting is still the guardian's
    from arkacademy.family.domain.child_gate import RequestDeletion

    assert handle(run(gate, RequestDeletion()), SetClassLimit(OWN, 1800, DAY)) == Rejection("consent-deleted")
    changed = run(gate, SetDailyLimit(OWN, 30 * 60, DAY))
    assert changed.class_limit_setting_s == 3600 and changed.limit_setting_s == 1800
    with pytest.raises(ValueError, match="^a class limit change carries a guardian scope$"):
        SetClassLimit(OperatorScope("operator-synthetic-1"), 1800, DAY)  # type: ignore[arg-type]
    with pytest.raises(ValueError, match="^a limit is a whole number of seconds$"):
        SetClassLimit(OWN, True, DAY)  # type: ignore[arg-type]
    with pytest.raises(ValueError, match="^a day is a calendar date$"):
        SetClassLimit(OWN, 1800, "2027-01-18")  # type: ignore[arg-type]


@pytest.mark.invariant("FAM-I2", "unit")
def test_a_class_lease_on_a_day_without_a_captured_class_limit_is_the_cti_and_s1_prime_closes_it() -> None:
    gate = run(granted(), class_lease(3600))
    assert gate.ledger[0].class_limit_s == 3600  # captured with the lease
    after = run(gate, SetClassLimit(OWN, 900, DAY))
    assert after.class_remaining_s(DAY) == 0 and after.ledger == gate.ledger  # 3600 reserved still within 3600, not 900


@pytest.mark.invariant("FAM-I2", "unit")
def test_a_pair_that_was_never_captured_is_filled_in_the_entry_that_the_other_pair_made() -> None:
    gate = run(granted(), AcquireLease(LESSON_S, 600, DAY))
    gate = run(gate, ReleaseLease(LESSON_S, 600))
    gate = run(gate, class_lease(600))
    assert gate.ledger == (LedgerDay(DAY, 1200, 600, 3600, 0),)
    other = run(granted(), class_lease(600))
    other = run(other, ReleaseLease(CLASS_A, 100))
    other = run(other, AcquireLease(LESSON_S, 600, DAY))
    assert other.ledger == (LedgerDay(DAY, 1200, 0, 3600, 100),)


# --- FAM-I3: one slot, two kinds, and no operator ---------------------------------------------------------------------------


@pytest.mark.invariant("FAM-I3", "unit")
def test_a_class_lease_is_refused_while_a_lesson_is_open_and_a_lesson_while_a_class_lease_is_held() -> None:
    lesson = run(granted(), AcquireLease(LESSON_S, 600, DAY))
    assert handle(lesson, class_lease()) == Rejection("lease-held")
    in_class = run(granted(), class_lease())
    assert handle(in_class, AcquireLease(LESSON_S, 600, DAY)) == Rejection("lease-held")
    assert handle(in_class, AcquireLease("class-session-synthetic-2", 600, DAY, LeaseKind.CLASS)) == Rejection("lease-held")


@pytest.mark.invariant("FAM-I3", "unit")
def test_a_class_lease_is_refused_with_a_safety_block_and_released_only_by_its_own_session() -> None:
    blocked = run(granted(), SetSafetyBlock("cause-synthetic-1"))
    assert handle(blocked, class_lease()) == Rejection("safety-block")
    in_class = run(granted(), class_lease())
    assert handle(in_class, ReleaseLease("class-session-synthetic-2", 0)) == Rejection("not-lease-holder")
    assert run(in_class, ReleaseLease(CLASS_A, 0)).lease is None


@pytest.mark.invariant("FAM-I3", "unit")
def test_an_operator_scope_cannot_acknowledge_a_block_nor_change_a_limit() -> None:
    operator = OperatorScope("operator-synthetic-1")
    teacher = ClassScope("class-synthetic-1", "operator-synthetic-1")
    for scope in (operator, teacher):
        with pytest.raises(ValueError, match="^an acknowledgement carries a guardian scope$"):
            AcknowledgeSafety(scope, "cause-synthetic-1")  # type: ignore[arg-type]
        with pytest.raises(ValueError, match="^a limit change carries a guardian scope$"):
            SetDailyLimit(scope, 1200, DAY)  # type: ignore[arg-type]
    blocked = run(granted(), SetSafetyBlock("cause-synthetic-1"))
    assert blocked.blocks == frozenset({"cause-synthetic-1"})
    with pytest.raises(ValueError, match="^a lease is of a kind$"):
        AcquireLease(LESSON_S, 600, DAY, "class")  # type: ignore[arg-type]


# --- FAM-P1: the class gate read -------------------------------------------------------------------------------------------


@pytest.mark.invariant("FAM-P1", "unit")
def test_check_for_class_refuses_after_group_session_is_removed_and_after_any_change_of_epoch() -> None:
    gate = run(granted(), class_lease())
    assert check_for_class(gate, CLASS_A, 1) is None
    assert check_for_class(gate, "class-session-synthetic-2", 1) == Rejection("not-lease-holder")
    removed = run(gate, UpdateConsent(frozenset({"core"}), frozenset(), frozenset()))
    assert check_for_class(removed, CLASS_A, 1) == Rejection("group-scope-missing")
    unrelated = run(gate, UpdateConsent(BOTH | {"audio"}, frozenset(), frozenset()))
    assert check_for_class(unrelated, CLASS_A, 1) == Rejection("epoch-changed")  # conservative, as FAM-D14 is
    revoked = run(gate, RevokeConsent())
    assert check_for_class(revoked, CLASS_A, 1) == Rejection("consent-not-granted")
    again = run(revoked, GrantConsent(BOTH, "form-synthetic-2", frozenset(), frozenset()))
    assert check_for_class(again, CLASS_A, 1) == Rejection("epoch-changed")  # a revoke and re-grant moved the epoch twice
    assert check_for_class(replace(gate, scopes=frozenset({"group_session"})), CLASS_A, 1) == Rejection("core-scope-missing")


@pytest.mark.invariant("FAM-P1", "unit")
def test_a_lesson_lease_is_not_a_class_lease_and_the_reverse() -> None:
    lesson = run(granted(), AcquireLease(LESSON_S, 600, DAY))
    assert check_for_class(lesson, LESSON_S, 1) == Rejection("not-lease-holder")
    in_class = run(granted(), class_lease())
    assert check_for_commit(in_class, CLASS_A, 1) == Rejection("not-lease-holder")
    assert check_for_class(ChildGate("child-synthetic-1"), CLASS_A, 0) == Rejection("consent-not-granted")
    assert check_for_class(granted(), CLASS_A, 1) == Rejection("not-lease-holder")  # no lease at all


# --- FAM-P2: class purposes and permits_all --------------------------------------------------------------------------------


ENTRY = ProcessorEntry("Conference platform", "Synthetic Conferencing Ltd", "kr", ("room.synthetic.example",),
                       "carrying a class's audio", ("class audio",))


def token(scopes: frozenset[str] = BOTH, *, entry: ProcessorEntry = ENTRY, granted_: bool = True, child: str = "c1") -> GateToken:
    return GateToken(granted_, scopes, 1, frozenset({entry.hash}), child)


@pytest.mark.invariant("FAM-P2", "unit")
def test_a_class_purpose_needs_group_session_and_nothing_else_does() -> None:
    assert frozenset({CLASS_TRANSPORT, CLASS_SPEECH, CLASS_DIARIZATION, CLASS_MODEL}) == CLASS_PURPOSES
    assert (CLASS_TRANSPORT, CLASS_SPEECH, CLASS_DIARIZATION, CLASS_MODEL) == (
        "class-transport", "class-speech", "class-diarization", "class-model")
    for purpose in CLASS_PURPOSES:
        assert scope_for(purpose) == "group_session"
        assert token().permits(ENTRY, purpose)
        assert not token(frozenset({"core"})).permits(ENTRY, purpose)  # a lesson's consent does not cover a class
        assert not token(frozenset({"core", "audio", "research"})).permits(ENTRY, purpose)
    assert not token(frozenset({"group_session"})).permits(ENTRY, LESSON)  # and a class scope does not cover a lesson
    assert token(frozenset({"core"})).permits(ENTRY, LESSON)


@pytest.mark.invariant("FAM-P2", "unit")
def test_permits_all_of_an_empty_set_or_with_one_refusing_token_is_false() -> None:
    good, also_good = token(child="c1"), token(child="c2")
    assert GateToken.permits_all(ENTRY, CLASS_SPEECH, [good, also_good]) is True
    assert permits_all(ENTRY, CLASS_SPEECH, (good,)) is True
    assert GateToken.permits_all(ENTRY, CLASS_SPEECH, []) is False  # an unassigned track is not sent
    assert GateToken.permits_all(ENTRY, CLASS_SPEECH, iter(())) is False
    no_group = token(frozenset({"core"}), child="c2")
    revoked = token(granted_=False, child="c2")
    other_entry = token(entry=replace(ENTRY, region="us"), child="c2")
    for refusing in (no_group, revoked, other_entry):
        assert GateToken.permits_all(ENTRY, CLASS_SPEECH, [good, refusing]) is False
        assert GateToken.permits_all(ENTRY, CLASS_SPEECH, [refusing, good]) is False  # the first token is not the only one
    assert GateToken.permits_all(ENTRY, "class-unknown", [good, also_good]) is False


@pytest.mark.invariant("FAM-P2", "unit")
def test_the_guard_sends_a_class_track_only_under_every_holders_token() -> None:
    guard = ProcessorGuard(ENTRY, endpoints=("room.synthetic.example",), region="kr")
    sent: list[str] = []
    good, also_good = token(child="c1"), token(child="c2")
    assert guard.call_all([good, also_good], CLASS_SPEECH, lambda: sent.append("track") or "sent") == "sent"
    for tokens in ([], [good, token(frozenset({"core"}), child="c2")], [token(frozenset({"core"}), child="c1"), also_good]):
        with pytest.raises(ProcessorNotPermitted, match="^the consent in force does not permit this processor for every child of this track$"):
            guard.call_all(tokens, CLASS_SPEECH, lambda: sent.append("leak"))
    assert sent == ["track"]
    with pytest.raises(ProcessorNotPermitted, match="^a class track is sent only for a class purpose$"):
        guard.call_all([good, also_good], LESSON, lambda: sent.append("under a lesson's purpose"))  # the tokens would permit it
    assert sent == ["track"]


# --- the service: the class gate in a transaction -------------------------------------------------------------------------


def class_world(*children: str) -> World:
    world = World()
    for child in children:
        world.granted_child(child, BOTH)
    return world


@pytest.mark.invariant("FAM-I3", "unit")
def test_the_service_grants_a_class_lease_and_refuses_with_the_gates_codes() -> None:
    world = class_world(CHILD)
    with world.begin(0) as tx:
        grant = world.gates.acquire_class_lease(tx, CHILD, CLASS_A, 45 * 60)
        assert isinstance(grant, GateGrant)
        assert (grant.session_id, grant.day, grant.budget_s, grant.consent_epoch) == (CLASS_A, DAY, 45 * 60, 1)
    assert world.gate().lease is not None and world.gate().lease.kind is LeaseKind.CLASS  # type: ignore[union-attr]
    with world.begin(0) as tx:
        assert world.gates.acquire_for_start(tx, CHILD, LESSON_S, 600) == GateRefusal("lease-held")
        assert world.gates.acquire_class_lease(tx, CHILD, "class-session-synthetic-2", 600) == GateRefusal("lease-held")
        assert world.gates.acquire_class_lease(tx, CHILD, "bad id", 600) == GateRefusal("invalid-request")
        assert world.gates.acquire_class_lease(tx, "child-synthetic-9", CLASS_A, 600) == GateRefusal("unknown-child")
    plain = World()
    plain.granted_child(CHILD, frozenset({"core"}))
    with plain.begin(0) as tx:
        assert plain.gates.acquire_class_lease(tx, CHILD, CLASS_A, 600) == GateRefusal("group-scope-missing")


@pytest.mark.invariant("FAM-P1", "unit")
def test_check_for_class_returns_the_childs_token_and_the_refusals_by_code() -> None:
    world = class_world(CHILD)
    with world.begin(0) as tx:
        assert isinstance(world.gates.acquire_class_lease(tx, CHILD, CLASS_A, 600), GateGrant)
    with world.begin(0) as tx:
        got = world.gates.check_for_class(tx, CHILD, CLASS_A, 1)
        assert isinstance(got, GateToken) and got.child_id == CHILD and got.tx is tx and got.consent_epoch == 1
        assert "group_session" in got.scopes
        got.require(tx=tx, child_id=CHILD, scope="group_session", epoch=1)
        assert world.gates.check_for_class(tx, CHILD, CLASS_A, 0) == GateRefusal("epoch-changed")
        assert world.gates.check_for_class(tx, CHILD, "other-class", 1) == GateRefusal("not-lease-holder")
        assert world.gates.check_for_class(tx, "child-synthetic-9", CLASS_A, 1) == GateRefusal("unknown-child")
    assert got.current is False  # a token is no good after its transaction (S2)
    world.command(CHILD, UpdateConsent(frozenset({"core"}), frozenset(), frozenset()))
    with world.begin(0) as tx:
        assert world.gates.check_for_class(tx, CHILD, CLASS_A, 1) == GateRefusal("group-scope-missing")


@pytest.mark.invariant("FAM-P1", "unit")
def test_a_row_naming_several_children_takes_the_locks_in_ascending_child_order_and_the_first_refusal_stops_it() -> None:
    world = class_world("child-b", "child-a", "child-c")
    for child in ("child-a", "child-b", "child-c"):
        with world.begin(0, child_id=child) as tx:
            assert isinstance(world.gates.acquire_class_lease(tx, child, CLASS_A, 600), GateGrant)
    order: list[str] = []
    real = world.gate_rows.read_shared

    def spy(tx, child_id):
        order.append(child_id)
        return real(tx, child_id)

    world.gate_rows.read_shared = spy  # type: ignore[method-assign]
    with world.begin(0, child_id="child-a") as tx:
        tokens = world.gates.class_tokens(tx, CLASS_A, {"child-c": 1, "child-a": 1, "child-b": 1})
        assert [t.child_id for t in tokens] == ["child-a", "child-b", "child-c"]  # type: ignore[union-attr]
        assert all(t.tx is tx and t.consent_epoch == 1 for t in tokens)  # type: ignore[union-attr]
    assert order == ["child-a", "child-b", "child-c"]
    world.command("child-b", UpdateConsent(frozenset({"core"}), frozenset(), frozenset()))
    order.clear()
    with world.begin(0, child_id="child-a") as tx:
        refused = world.gates.class_tokens(tx, CLASS_A, {"child-c": 1, "child-a": 1, "child-b": 1})
    assert refused == GateRefusal("group-scope-missing") and order == ["child-a", "child-b"]  # child-c was never reached
    with world.begin(0) as tx:
        assert world.gates.class_tokens(tx, CLASS_A, {}) == ()


@pytest.mark.invariant("FAM-P1", "unit")
def test_a_transaction_that_can_change_scope_moves_to_each_childs_scope_in_turn() -> None:
    world = class_world("child-a", "child-b")
    for child in ("child-a", "child-b"):
        with world.begin(0, child_id=child) as tx:
            world.gates.acquire_class_lease(tx, child, CLASS_A, 600)
    with world.begin(0, child_id="child-b") as tx:
        world.gates.class_tokens(tx, CLASS_A, {"child-b": 1, "child-a": 1})
        assert [getattr(s, "child_id", None) for s in tx.scopes_used] == ["child-b", "child-a", "child-b"]  # type: ignore[attr-defined]
    with world.begin(0, child_id="child-b") as tx:
        world.gates.holder_tokens(tx, ["child-b", "child-a", "child-b"])
        assert [s.child_id for s in tx.scopes_used[1:]] == ["child-a", "child-b"]  # type: ignore[attr-defined]


@pytest.mark.invariant("FAM-P1", "unit")
def test_one_token_per_holder_in_ascending_order_without_duplicates() -> None:
    world = class_world("child-b", "child-a")
    world.new_child("child-z")  # no consent at all
    with world.begin(0, child_id="child-a") as tx:
        tokens = world.gates.holder_tokens(tx, ["child-z", "child-b", "child-a", "child-b"])
    assert [(t.child_id, t.consent_granted) for t in tokens] == [("child-a", True), ("child-b", True), ("child-z", False)]
    gate = world.gates.holders_gate(["child-b", "child-a", "child-b"])
    assert isinstance(gate, BoundHolders)
    with gate.transaction() as inside:
        assert [t.child_id for t in inside] == ["child-a", "child-b"]
        assert all(t.current for t in inside)
    assert not any(t.current for t in inside)
    with world.gates.holders_gate([]).transaction() as none:
        assert none == ()
    with world.gates.holders_gate(["child-unknown"]).transaction() as unknown:
        assert [t.consent_granted for t in unknown] == [False]


@pytest.mark.invariant("FAM-I3", "unit")
def test_eligibility_says_why_a_child_is_not_offered_a_place_and_changes_nothing() -> None:
    world = class_world(CHILD)
    world.granted_child(OTHER_CHILD, frozenset({"core"}))
    world.new_child("child-new")

    def ask(child: str, class_session: str | None = None, day: date = DAY) -> ClassEligibility:
        with world.begin(0, child_id=child) as tx:
            return world.gates.eligibility(tx, child, day, class_session)

    assert ask(CHILD) == ClassEligibility(True, "eligible")
    assert ask(OTHER_CHILD) == ClassEligibility(False, "group-scope-missing")
    assert ask("child-new") == ClassEligibility(False, "consent-not-granted")
    assert ask("child-unknown") == ClassEligibility(False, "unknown-child")
    world.command(CHILD, SetSafetyBlock("cause-synthetic-1"))
    assert ask(CHILD) == ClassEligibility(False, "safety-block")
    world.command(CHILD, AcknowledgeSafety(GuardianScope("guardian-synthetic-1", frozenset({CHILD})), "cause-synthetic-1"))
    with world.begin(0) as tx:
        world.gates.acquire_for_start(tx, CHILD, LESSON_S, 600)
    assert ask(CHILD) == ClassEligibility(False, "in-a-lesson")
    world.command(CHILD, ReleaseLease(LESSON_S, 0))
    with world.begin(0) as tx:
        world.gates.acquire_class_lease(tx, CHILD, CLASS_A, 600)
    assert ask(CHILD, CLASS_A) == ClassEligibility(True, "eligible")  # their own place in this class
    assert ask(CHILD, "class-session-synthetic-2") == ClassEligibility(False, "in-another-class")
    assert ask(CHILD) == ClassEligibility(False, "in-another-class")
    world.command(CHILD, ReleaseLease(CLASS_A, 600))
    with world.begin(0) as tx:
        world.gates.acquire_class_lease(tx, CHILD, "class-session-synthetic-3", 3600)
    world.command(CHILD, ReleaseLease("class-session-synthetic-3", 3600))
    assert ask(CHILD) == ClassEligibility(False, "no-class-minutes-left")
    assert ask(CHILD, day=date(2027, 1, 19)) == ClassEligibility(True, "eligible")  # the next local day has its own class minutes


# --- the revocation handler removes a child from a class, and the class goes on ---------------------------------------------


@pytest.mark.invariant("FAM-P1", "unit")
def test_a_change_of_consent_removes_the_child_from_the_class_and_leaves_the_lessons_handler_alone() -> None:
    world = class_world(CHILD, OTHER_CHILD)
    for child in (CHILD, OTHER_CHILD):
        with world.begin(0, child_id=child) as tx:
            world.gates.acquire_class_lease(tx, child, CLASS_A, 600)
    world.relay.pump()
    world.command(CHILD, UpdateConsent(frozenset({"core"}), frozenset(), frozenset()))  # the guardian turns the class off
    assert world.relay.pump() == 1
    assert world.participation.calls == [(CHILD, CLASS_A, REMOVAL_REASON)] and REMOVAL_REASON == "ConsentRevoked"
    assert world.closer.calls == []  # no lesson was open
    assert world.gate(CHILD).lease is None and world.gate(OTHER_CHILD).lease is not None  # the class goes on for the others
    assert world.gate(OTHER_CHILD).lease.session_id == CLASS_A  # type: ignore[union-attr]


@pytest.mark.invariant("FAM-P1", "unit")
def test_a_stale_message_does_not_remove_a_child_who_joined_after_it_and_a_missing_port_is_redelivered() -> None:
    world = class_world(CHILD)
    with world.begin(0) as tx:
        world.gates.acquire_class_lease(tx, CHILD, CLASS_A, 600)
    world.relay.pump()
    handler = RevocationHandler(world.db, world.gate_rows, world.closer, world.participation)
    handler.handle(ConsentChanged(CHILD, 1, "granted"))  # the epoch the child joined under: nothing to do
    assert world.participation.calls == []
    unwired = RevocationHandler(world.db, world.gate_rows, world.closer)
    with pytest.raises(LookupError, match="^a child holds a class lease and no class participation is wired$"):
        unwired.handle(ConsentChanged(CHILD, 2, "updated"))
    assert OutboxRelay(world.outbox, {}).pump() == 0
    world.participation.fail_times = 1
    world.command(CHILD, RevokeConsent())
    assert world.relay.pump() == 0 and world.outbox.pending()  # the removal failed: the row stays pending
    assert world.relay.pump() == 1 and world.gate(CHILD).lease is None  # and is redelivered
    assert [c[2] for c in world.participation.calls] == ["ConsentRevoked", "ConsentRevoked"]


@pytest.mark.invariant("FAM-P1", "unit")
def test_a_lesson_is_still_ended_through_the_lessons_closer() -> None:
    world = class_world(CHILD)
    with world.begin(0) as tx:
        world.gates.acquire_for_start(tx, CHILD, LESSON_S, 600)
    world.relay.pump()
    world.command(CHILD, RevokeConsent())
    world.relay.pump()
    assert world.closer.calls == [(CHILD, LESSON_S, "ConsentRevoked")] and world.participation.calls == []


@pytest.mark.invariant("FAM-P1", "unit")
def test_the_class_audio_gate_is_the_multi_child_gate_that_006_voice_takes() -> None:
    world = class_world("child-b", "child-a")
    gate = world.gates.class_audio_gate()
    with gate.transaction(["child-b", "child-a", "child-b"]) as tokens:
        assert [t.child_id for t in tokens] == ["child-a", "child-b"] and all(t.current for t in tokens)
    assert not any(t.current for t in tokens)


@pytest.mark.invariant("FAM-I3", "unit")
def test_eligibility_needs_exactly_three_class_minutes_and_a_purge_restores_the_class_limit_default() -> None:
    world = class_world(CHILD)
    world.command(CHILD, SetClassLimit(OWN, 15 * 60, DAY))
    with world.begin() as tx:
        world.gates.acquire_class_lease(tx, CHILD, CLASS_A, 3600 - 180 - 0)
    with world.begin() as tx:
        world.gates.release(tx, CHILD, CLASS_A, 3600 - 180)
    with world.begin() as tx:
        assert world.gates.eligibility(tx, CHILD, DAY) == ClassEligibility(True, "eligible")  # exactly 180 s left
    gate = replace(world.gate(), ledger=(LedgerDay(DAY, None, 0, 3600, 3600 - 179),))
    assert gate.class_remaining_s(DAY) == 179
    from arkacademy.family.domain.child_gate import PurgeGate, RequestDeletion

    purged = run(replace(granted(), class_limit_setting_s=900), RequestDeletion())

    assert run(purged, PurgeGate()).class_limit_setting_s == 3600


def test_the_class_store_audit_refuses_rows_whose_children_and_epochs_do_not_pair_up() -> None:
    from arkacademy.family.application.audit import ClassRow, class_writes

    with pytest.raises(ValueError):
        class_writes([ClassRow(("child-a", "child-b"), 1, (1,))])
    with pytest.raises(ValueError):
        class_writes([ClassRow(("child-a",), 1, (1, 2))])
