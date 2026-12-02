"""FAM-P1, class extension (004-family invariants.md, FAM-2026-12-02): no row of the class store that names a child is committed
after that child's revocation, deletion or removal of `group_session`, except the removal of the child from the class and its
lease release; every class the child is in removes the child, and the class itself goes on for everyone else (a', b').

The model is `class_protocol.ClassWorld`: the real gate service (the class tokens of every child a row names, the share locks in
ascending child id order), writers of the class store, the real revocation handler through the real outbox with a participation that
removes one child and writes only the removal. J = P ∧ S1 ∧ S2 ∧ S3 ∧ S4 is `class_protocol.check_class_p1`.
"""

from __future__ import annotations

from dataclasses import replace

import pytest
from hypothesis import given
from hypothesis import strategies as st
from hypothesis.stateful import RuleBasedStateMachine, invariant, precondition, rule

from arkacademy.family.domain.child_gate import ChildGate, Consent
from tests.property.family.class_protocol import (
    BOTH,
    CHILDREN,
    CLASS,
    ClassWorld,
    check_class_p1,
    check_class_p1_liveness,
)

changes = st.sampled_from(["revoke", "delete", "regrant", "drop-group", "keep-group"])
kids = st.sampled_from(CHILDREN[:3])
slots = st.integers(0, 2)
subsets = st.lists(kids, min_size=1, max_size=3, unique=True).map(tuple)


@st.composite
def class_gates(draw, child: str) -> ChildGate:
    """Any gate row for a child of the class: in the class under the current epoch, outdated by a change that announced itself
    (a scope dropped, an unrelated scope added, a revocation or a deletion), or not in the class at all."""
    state = draw(st.sampled_from(["joined", "joined", "joined", "outdated-update", "outdated-drop", "revoked", "deleted", "outside",
                                  "no-group"]))
    epoch = draw(st.integers(1, 3))
    fresh = ClassWorld.fresh_gate
    if state == "joined":
        return fresh(child, epoch=epoch)
    if state == "outdated-update":
        return replace(fresh(child, epoch=epoch), epoch=epoch + 1, scopes=BOTH | {"audio"})
    if state == "outdated-drop":
        return replace(fresh(child, epoch=epoch), epoch=epoch + 1, scopes=frozenset({"core"}))
    if state in ("revoked", "deleted"):
        consent = Consent.REVOKED if state == "revoked" else Consent.DELETED
        return replace(fresh(child, epoch=epoch), consent=consent, epoch=epoch + 1, scopes=frozenset(), vpc_ref=None,
                       disclosure=frozenset())
    if state == "outside":
        return fresh(child, epoch=epoch, joined=False)
    return fresh(child, epoch=epoch, joined=False, scopes=frozenset({"core"}))


@st.composite
def class_worlds(draw) -> ClassWorld:
    return ClassWorld({child: draw(class_gates(child)) for child in CHILDREN[:3]})


@st.composite
def _setups(draw) -> list[tuple]:
    """Writers that have read their tokens (distinct slots, every child their row names), or one change that holds one child's
    gate exclusively: the lock compatibility of S3 means the two never coexist on a child."""
    if draw(st.booleans()):
        return [("begin_admin", draw(kids), draw(changes))]
    return [("begin_writer", slot, draw(subsets)) for slot in range(draw(st.integers(0, 3)))]


operations = st.one_of(
    st.tuples(st.just("begin_writer"), slots, subsets),
    st.tuples(st.just("write"), slots),
    st.tuples(st.just("commit_writer"), slots),
    st.tuples(st.just("crash_writer"), slots),
    st.tuples(st.just("stale_write"), kids),
    st.tuples(st.just("begin_admin"), kids, changes),
    st.tuples(st.just("commit_admin")),
    st.tuples(st.just("rollback_admin")),
    st.tuples(st.just("join"), kids),
    st.tuples(st.just("pump")),
)


def operations_for(cw: ClassWorld):
    """An operation that moves something forward (writers read, write, commit; the change in flight commits; the relay runs) or
    any operation at all, so that refusals and idle steps are exercised too."""
    options = [operations, st.tuples(st.just("pump"))]
    free = [slot for slot in range(3) if slot not in cw.writers]
    if free:
        options.append(st.tuples(st.just("begin_writer"), st.sampled_from(free), subsets))
    unwritten = sorted(slot for slot, w in cw.writers.items() if not w.wrote)
    written = sorted(slot for slot, w in cw.writers.items() if w.wrote)
    if unwritten:
        options += [st.tuples(st.just("write"), st.sampled_from(unwritten))] * 3
    if written:
        options += [st.tuples(st.just("commit_writer"), st.sampled_from(written))] * 3
    if cw.admin is None:
        options.append(st.tuples(st.just("begin_admin"), kids, changes))
    else:
        options.append(st.tuples(st.sampled_from(["commit_admin", "rollback_admin"])))
    if cw.ended:
        options.append(st.tuples(st.just("stale_write"), kids))
    return st.one_of(*options)


# --- pt-init ---------------------------------------------------------------------------------------------------------


@pytest.mark.invariant("FAM-P1", "pt-init")
@given(st.just(None))
def test_the_initial_class_has_written_nothing_and_satisfies_j(_) -> None:
    cw = ClassWorld()
    assert cw.store.rows == [] and cw.writers == {} and cw.admin is None and cw.ended == []
    assert {c: [(x.seq, x.kind) for x in v] for c, v in cw.changes.items()} == {"child-a": [(0, "initial")], "child-b": [(0, "initial")]}
    check_class_p1(cw)
    check_class_p1_liveness(cw)


# --- pt-step ---------------------------------------------------------------------------------------------------------


@pytest.mark.invariant("FAM-P1", "pt-step")
@given(class_worlds(), _setups(), operations)
def test_every_class_operation_keeps_j_from_any_gates_and_any_writers_holding_tokens(cw, setup, op) -> None:
    for step in setup:
        cw.run(step)
    check_class_p1(cw)
    cw.run(op)
    check_class_p1(cw)


@pytest.mark.invariant("FAM-P1", "pt-step")
@given(class_worlds(), _setups(), st.data())
def test_a_burst_of_class_operations_keeps_j(cw, setup, data) -> None:
    for step in setup:
        cw.run(step)
    for _ in range(data.draw(st.integers(1, 10))):
        cw.run(data.draw(operations_for(cw)))
        check_class_p1(cw)


@pytest.mark.invariant("FAM-P1", "pt-step")
@given(class_worlds(), subsets)
def test_a_row_naming_several_children_commits_only_if_every_child_is_still_in_the_class_under_the_epoch_they_joined(cw, named) -> None:
    outcome = cw.begin_writer(0, named)
    if outcome == "ok":
        cw.write(0)
        cw.commit_writer(0)
    check_class_p1(cw)
    ready = all(
        (g := cw.committed(c)).consent is Consent.GRANTED and "group_session" in g.scopes and g.lease is not None
        and g.lease.session_id == CLASS and g.lease.consent_epoch == g.epoch
        for c in named if c in cw.changes)
    assert (len(cw.store.rows) == 1) == (ready and any(c in cw.changes for c in named))


@pytest.mark.invariant("FAM-P1", "pt-step")
@given(class_worlds(), _setups(), kids)
def test_a_token_kept_from_an_earlier_transaction_is_refused_whatever_the_gate_says(cw, setup, child) -> None:
    for step in setup:
        cw.run(step)
    for slot in list(cw.writers):
        cw.commit_writer(slot)
    cw.commit_admin()
    assert cw.stale_write(child) in ("none", "refused")
    check_class_p1(cw)


@pytest.mark.invariant("FAM-P1", "pt-step")
@given(class_worlds(), _setups(), st.data())
def test_when_everything_in_flight_has_ended_a_changed_child_is_out_of_the_class_and_the_others_are_not(cw, setup, data) -> None:
    for step in setup:
        cw.run(step)
    for _ in range(data.draw(st.integers(0, 8))):
        cw.run(data.draw(operations_for(cw)))
    check_class_p1(cw)
    check_class_p1_liveness(cw)
    cw.settle()
    check_class_p1(cw)


@pytest.mark.invariant("FAM-P1", "pt-step")
@given(class_worlds(), st.sampled_from(["drop-group", "revoke", "delete", "keep-group"]))
def test_a_removal_writes_only_the_removal_and_the_others_keep_writing(cw, what) -> None:
    cw.begin_admin("child-a", what)
    cw.commit_admin()
    cw.settle()
    before = [r for r in cw.store.rows if r.kind == "removal"]
    assert all(len(r.children) == 1 for r in before)  # a removal names the one child it removes
    stayed = cw.committed("child-b").lease is not None  # child-b's own consent did not change in this test
    if cw.begin_writer(0, ("child-b",)) == "ok":
        cw.write(0)
        cw.commit_writer(0)
        assert stayed, "child-b wrote although it was not in the class"
    check_class_p1(cw)
    check_class_p1_liveness(cw)


# --- pt-trace --------------------------------------------------------------------------------------------------------


class ClassCutoffTrace(RuleBasedStateMachine):
    """Random interleavings from Init: a class of two children, writers naming one or two of them, guardians' changes, a child
    who joins again, and the relay."""

    def __init__(self) -> None:
        super().__init__()
        self.cw = ClassWorld()

    @rule(slot=slots, named=subsets)
    def a_writer_reads_its_tokens(self, slot, named) -> None:
        self.cw.begin_writer(slot, named)

    @precondition(lambda self: self.cw.writers)
    @rule(data=st.data())
    def a_writer_writes(self, data) -> None:
        self.cw.write(data.draw(st.sampled_from(sorted(self.cw.writers))))

    @precondition(lambda self: self.cw.writers)
    @rule(data=st.data())
    def a_writer_commits(self, data) -> None:
        self.cw.commit_writer(data.draw(st.sampled_from(sorted(self.cw.writers))))

    @precondition(lambda self: self.cw.writers)
    @rule(data=st.data())
    def a_writer_crashes(self, data) -> None:
        self.cw.crash_writer(data.draw(st.sampled_from(sorted(self.cw.writers))))

    @precondition(lambda self: self.cw.ended)
    @rule(child=kids)
    def a_writer_reuses_an_old_token(self, child) -> None:
        self.cw.stale_write(child)

    @precondition(lambda self: self.cw.admin is None)
    @rule(child=kids, what=changes)
    def a_guardian_changes_consent(self, child, what) -> None:
        self.cw.begin_admin(child, what)

    @precondition(lambda self: self.cw.admin is not None)
    @rule()
    def the_change_commits(self) -> None:
        self.cw.commit_admin()

    @precondition(lambda self: self.cw.admin is not None)
    @rule()
    def the_change_is_abandoned(self) -> None:
        self.cw.rollback_admin()

    @rule(child=kids)
    def a_child_joins(self, child) -> None:
        self.cw.join(child)

    @rule()
    def the_relay_runs(self) -> None:
        self.cw.pump()

    @invariant()
    def j_holds(self) -> None:
        check_class_p1(self.cw)

    def teardown(self) -> None:
        check_class_p1_liveness(self.cw)


TestClassCutoffTrace = ClassCutoffTrace.TestCase
TestClassCutoffTrace.pytestmark = [pytest.mark.invariant("FAM-P1", "pt-trace")]
