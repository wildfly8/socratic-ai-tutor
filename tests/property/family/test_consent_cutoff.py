"""FAM-P1: nothing about a learner is written after the revocation or deletion commits (004-family invariants.md).

The model is `protocol.ProtocolWorld`: the real gate service, in-memory transactions with row locks that report "blocked"
instead of waiting, a writer that reads its token in its own transaction, the real revocation handler through the real
outbox, in either band (the account holder who changes the consent is a guardian for a minor and the learner for an adult).
J = P ∧ S1 ∧ S2 ∧ S3 ∧ S4 is `protocol.check_p1`, read from the ghost record of commits and from the locks.

pt-step: from any gate row and any writers that hold tokens read from it (or one change that holds the gate exclusively),
every operation keeps J. pt-trace: random interleavings of the writers of every context with revocations, deletions,
grants, crashes, stale tokens and the relay; at the end, with everything in flight over, no lesson of a consent that ended
is open (liveness (b), weak fairness of the relay).
"""

from __future__ import annotations

import pytest
from hypothesis import given
from hypothesis import strategies as st
from hypothesis.stateful import RuleBasedStateMachine, invariant, precondition, rule

from socratic_ai_tutor.family.domain.band import AgeBand
from socratic_ai_tutor.family.domain.learner_gate import Consent
from tests.property.family.protocol import ProtocolWorld, check_p1, check_p1_liveness
from tests.property.family.strategies import (
    SESSIONS,
    admin_changes,
    bands,
    begin_writer_ops,
    cutoff_operations,
    cutoff_ops_for,
    p1_gates,
    slots,
    stale_kinds,
    writer_kinds,
)

# --- pt-init ---------------------------------------------------------------------------------------------------------


@pytest.mark.invariant("FAM-P1", "pt-init")
@given(bands)
def test_the_initial_world_has_written_nothing_and_satisfies_j(band: AgeBand) -> None:
    pw = ProtocolWorld(band=band)
    assert pw.committed().band is band
    assert pw.store.writes == [] and pw.writers == {} and pw.admin is None and pw.ended == []
    assert [(c.seq, c.kind, c.consent, c.epoch) for c in pw.changes] == [(0, "initial", "none", 0)]
    check_p1(pw)
    check_p1_liveness(pw)


# --- pt-step ---------------------------------------------------------------------------------------------------------


@st.composite
def _setups(draw) -> list[tuple]:
    """Writers that have read their tokens (distinct slots), or one change that holds the gate exclusively: the lock
    compatibility of S3 means the two never coexist."""
    if draw(st.booleans()):
        return [("begin_admin", draw(admin_changes))]
    ops = draw(st.lists(begin_writer_ops, max_size=3))
    return [("begin_writer", slot, kind) for slot, (_, _, kind) in enumerate(ops)]


@pytest.mark.invariant("FAM-P1", "pt-step")
@given(p1_gates(), _setups(), cutoff_operations)
def test_every_operation_keeps_j_from_any_gate_and_any_writers_holding_tokens(gate, setup, op) -> None:
    pw = ProtocolWorld(gate)
    for step in setup:
        pw.run(step)
    check_p1(pw)  # the setup is a J state: its tokens were read from the gate row, under the locks
    pw.run(op)
    check_p1(pw)


@pytest.mark.invariant("FAM-P1", "pt-step")
@given(p1_gates(), _setups(), st.data())
def test_a_burst_of_operations_keeps_j(gate, setup, data) -> None:
    pw = ProtocolWorld(gate)
    for step in setup:
        pw.run(step)
    for _ in range(data.draw(st.integers(1, 10))):
        pw.run(data.draw(cutoff_ops_for(pw)))
        check_p1(pw)


@pytest.mark.invariant("FAM-P1", "pt-step")
@given(p1_gates())
def test_a_lesson_commits_only_under_the_epoch_it_started_in(gate) -> None:
    pw = ProtocolWorld(gate)
    if pw.begin_writer(0, "lesson") == "ok":
        pw.write(0)
        pw.commit_writer(0)
    check_p1(pw)
    assert (len(pw.store.writes) == 1) == (gate.consent is Consent.GRANTED and gate.lease is not None
                                           and gate.lease.consent_epoch == gate.epoch and "core" in gate.scopes)


@pytest.mark.invariant("FAM-P1", "pt-step")
@given(p1_gates(), _setups(), stale_kinds)
def test_a_token_kept_from_an_earlier_transaction_is_refused_whatever_the_gate_says(gate, setup, kind) -> None:
    pw = ProtocolWorld(gate)
    for step in setup:
        pw.run(step)
    for slot in list(pw.writers):
        pw.commit_writer(slot)  # the writers' tokens are now tokens of ended transactions
    pw.commit_admin()
    outcome = pw.stale_write(kind)
    assert outcome in ("none", "refused")
    check_p1(pw)


@pytest.mark.invariant("FAM-P1", "pt-step")
@given(p1_gates(), _setups(), st.data())
def test_when_everything_in_flight_has_ended_no_lesson_of_a_consent_that_ended_stays_open(gate, setup, data) -> None:
    pw = ProtocolWorld(gate)
    for step in setup:
        pw.run(step)
    for _ in range(data.draw(st.integers(0, 8))):
        pw.run(data.draw(cutoff_ops_for(pw)))
    check_p1(pw)
    check_p1_liveness(pw)
    pw.settle()
    check_p1(pw)


# --- pt-trace --------------------------------------------------------------------------------------------------------


class CutoffTrace(RuleBasedStateMachine):
    """Random interleavings from Init, for a minor's gate."""

    BAND = AgeBand.MINOR

    def __init__(self) -> None:
        super().__init__()
        self.pw = ProtocolWorld(band=self.BAND)

    @rule(slot=slots, kind=writer_kinds)
    def a_writer_reads_its_token(self, slot, kind) -> None:
        self.pw.begin_writer(slot, kind)

    @precondition(lambda self: self.pw.writers)
    @rule(data=st.data())
    def a_writer_writes(self, data) -> None:
        self.pw.write(data.draw(st.sampled_from(sorted(self.pw.writers))))

    @precondition(lambda self: self.pw.writers)
    @rule(data=st.data())
    def a_writer_commits(self, data) -> None:
        self.pw.commit_writer(data.draw(st.sampled_from(sorted(self.pw.writers))))

    @precondition(lambda self: self.pw.writers)
    @rule(data=st.data())
    def a_writer_crashes(self, data) -> None:
        self.pw.crash_writer(data.draw(st.sampled_from(sorted(self.pw.writers))))

    @precondition(lambda self: self.pw.ended)
    @rule(kind=stale_kinds)
    def a_writer_reuses_an_old_token(self, kind) -> None:
        self.pw.stale_write(kind)

    @precondition(lambda self: self.pw.admin is None)
    @rule(what=admin_changes)
    def the_account_holder_changes_consent(self, what) -> None:
        self.pw.begin_admin(what)

    @precondition(lambda self: self.pw.admin is not None)
    @rule()
    def the_change_commits(self) -> None:
        self.pw.commit_admin()

    @precondition(lambda self: self.pw.admin is not None)
    @rule()
    def the_change_is_abandoned(self) -> None:
        self.pw.rollback_admin()

    @rule(session=st.sampled_from(SESSIONS))
    def a_lesson_starts(self, session) -> None:
        self.pw.start_lesson(session)

    @rule()
    def the_relay_runs(self) -> None:
        self.pw.pump()

    @invariant()
    def j_holds(self) -> None:
        check_p1(self.pw)

    def teardown(self) -> None:
        check_p1_liveness(self.pw)
        assert self.pw.committed().lease is None or self.pw.committed().consent is Consent.GRANTED


class AdultCutoffTrace(CutoffTrace):
    """The same interleavings for an adult's gate: the learner changes their own consent."""

    BAND = AgeBand.ADULT


TestCutoffTrace = CutoffTrace.TestCase
TestCutoffTrace.pytestmark = [pytest.mark.invariant("FAM-P1", "pt-trace")]
TestAdultCutoffTrace = AdultCutoffTrace.TestCase
TestAdultCutoffTrace.pytestmark = [pytest.mark.invariant("FAM-P1", "pt-trace")]
