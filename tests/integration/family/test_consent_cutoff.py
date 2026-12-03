"""FAM-P1 against the in-memory database with real threads: the share and exclusive locks decide the order of the commits.

The PostgreSQL variant of these tests (the same file with a PostgreSQL `Database`) comes with the PostgreSQL adapter; the
in-memory implementation is the reference that it must agree with.
"""

from __future__ import annotations

import threading
import time

import pytest

from socratic_ai_tutor.family.application.audit import ChildWrite, GateCommit, audit_cutoff
from socratic_ai_tutor.family.contracts import GateRefused
from socratic_ai_tutor.family.domain.child_gate import Consent, RequestDeletion, RevokeConsent
from tests.fixtures.family.world import CHILD, SHOWN, RecordingTarget, World
from tests.property.family.protocol import ChildDataStore

ROUNDS = 12


class Race:
    """Three writers of three contexts (a lesson's commit, an evidence write, an audio write) in a loop of transactions of
    their own, and one change of consent that races them."""

    def __init__(self, world: World, change) -> None:
        self.world, self.change = world, change
        self.store = ChildDataStore()
        self.revoke_seq: int | None = None
        self.started = threading.Barrier(4)
        self.stop = threading.Event()  # set when the revoker is done, so that no writer can outlive the test
        self.errors: list[BaseException] = []

    def writer(self, kind: str, session: str | None, epoch_at_start: int | None) -> None:
        try:
            self.started.wait(30)
            while not self.stop.is_set():
                with self.world.begin(30) as tx:
                    if kind == "lesson":
                        token = self.world.gates.check_for_commit(tx, CHILD, session, epoch_at_start)
                        if not hasattr(token, "consent_granted"):
                            return  # refused: the lesson ends
                    else:
                        token = self.world.gates.token(tx, CHILD)
                    try:
                        self.store.write(tx, CHILD, kind, token, epoch_at_start=epoch_at_start)
                    except GateRefused:
                        return
        except BaseException as problem:  # noqa: BLE001
            self.errors.append(problem)

    def revoker(self) -> None:
        try:
            self.started.wait(30)
            time.sleep(0.003)  # the writers are in their loops
            with self.world.begin(30) as tx:
                self.world.gates.apply(tx, CHILD, self.change)
                tx.after_commit(lambda seq: setattr(self, "revoke_seq", seq))
        except BaseException as problem:  # noqa: BLE001
            self.errors.append(problem)

    def run(self) -> None:
        with self.world.begin(5) as tx:
            grant = self.world.gates.acquire_for_start(tx, CHILD, "session-synthetic-1", 720)
        epoch = grant.consent_epoch
        writers = [threading.Thread(target=self.writer, args=args, daemon=True) for args in (
            ("lesson", "session-synthetic-1", epoch), ("evidence", None, None), ("audio", None, None))]
        revoker = threading.Thread(target=self.revoker, daemon=True)
        for thread in (*writers, revoker):
            thread.start()
        revoker.join(60)
        self.stop.set()
        for thread in writers:
            thread.join(30)
        assert not any(thread.is_alive() for thread in (*writers, revoker)), "a thread did not finish: a lock was never released"
        assert self.errors == []


@pytest.mark.invariant("FAM-P1", "integration")
@pytest.mark.parametrize("change", [RevokeConsent(), RequestDeletion()], ids=["revocation", "deletion"])
def test_a_change_racing_a_lesson_commit_an_evidence_write_and_an_audio_write_leaves_no_write_after_its_commit(make_world, change) -> None:
    for _ in range(ROUNDS):
        world = make_world()
        world.granted_child(scopes=frozenset({"core", "audio"}))
        race = Race(world, change)
        race.run()
        assert race.revoke_seq is not None
        late = [w for w in race.store.writes if w.seq > race.revoke_seq]
        assert late == [], "child data was committed after the revocation committed"
        assert {w.kind for w in race.store.writes} <= {"lesson", "evidence", "audio"}
        # the nightly audit (SC-FAM-1) agrees with the ghost
        history = [GateCommit(CHILD, 0, "granted", 1, frozenset({"core", "audio"})),
                   GateCommit(CHILD, race.revoke_seq, "revoked" if isinstance(change, RevokeConsent) else "deleted", 2,
                              frozenset())]
        writes = [ChildWrite(CHILD, w.seq, w.scope, w.epoch_at_start) for w in race.store.writes]
        assert audit_cutoff(history, writes) == ()


@pytest.mark.invariant("FAM-P1", "integration")
def test_the_audit_finds_a_write_that_a_gate_without_locks_would_have_let_through() -> None:
    history = [GateCommit(CHILD, 0, "granted", 1, frozenset({"core"})), GateCommit(CHILD, 10, "revoked", 2, frozenset())]
    assert [v.reason for v in audit_cutoff(history, [ChildWrite(CHILD, 11, "core")])] == ["no-consent"]


@pytest.mark.invariant("FAM-P1", "integration")
def test_a_lesson_whose_consent_was_revoked_and_granted_again_before_the_handler_ran_is_refused_and_then_closed(make_world) -> None:
    world = make_world()
    world.granted_child()
    with world.begin() as tx:
        grant = world.gates.acquire_for_start(tx, CHILD, "session-synthetic-1", 720)
    world.relay.pump()
    world.command(CHILD, RevokeConsent())
    from socratic_ai_tutor.family.domain.child_gate import GrantConsent

    world.command(CHILD, GrantConsent(frozenset({"core"}), "vpc-synthetic-2", SHOWN, frozenset()))
    with world.begin() as tx:
        refusal = world.gates.check_for_commit(tx, CHILD, "session-synthetic-1", grant.consent_epoch)
    assert refusal.code == "epoch-changed"  # the lesson cannot write under the new consent
    world.relay.pump()
    assert world.closer.calls == [(CHILD, "session-synthetic-1", "ConsentRevoked")] and world.gate().lease is None


@pytest.mark.invariant("FAM-P1", "integration")
def test_the_handler_that_crashes_is_redelivered_until_every_open_lesson_is_closed(make_world) -> None:
    world = make_world()
    world.granted_child()
    with world.begin() as tx:
        world.gates.acquire_for_start(tx, CHILD, "session-synthetic-1", 720)
    world.relay.pump()
    world.command(CHILD, RevokeConsent())
    world.closer.fail_times = 3
    passes = 0
    while world.outbox.pending() and passes < 10:
        world.relay.pump()
        passes += 1
    assert passes == 4 and world.gate().lease is None and world.outbox.pending() == ()


# --- deletion: the purge leaves no row of the child in any schema -------------------------------------------------------------


@pytest.mark.invariant("FAM-P1", "integration")
def test_the_purge_leaves_no_row_of_a_deleted_child_in_any_schema_and_a_late_write_is_refused(make_world) -> None:
    class Schema(RecordingTarget):
        def __init__(self, schema: str, rows: dict[str, list[str]]) -> None:
            super().__init__(schema)
            self.rows = rows

        def purge(self, child_id: str) -> None:
            super().purge(child_id)
            self.rows.pop(child_id, None)

    rows = {name: {CHILD: ["evidence-1", "evidence-2"], "child-synthetic-2": ["evidence-3"]} for name in ("tutoring", "progress")}
    targets = tuple(Schema(name, rows[name]) for name in rows)
    world = make_world(targets=targets)
    scope, (child,) = world.family()
    for schema in rows.values():
        schema[child] = ["evidence"]
    world.consent.grant(scope, child, world.request())
    targets[1].fail_times = 1  # a schema that cannot be reached once
    world.consent.delete(scope, child)
    world.relay.pump()
    assert world.purge.run().failed == ((child, "progress"),)
    world.purge.run()
    assert all(child not in schema for schema in rows.values()) and rows["tutoring"][CHILD] == ["evidence-1", "evidence-2"]
    with world.begin(child_id=child) as tx:
        assert world.households.of_child(tx, child) is None
    gate = world.gate(child)
    assert gate.consent is Consent.DELETED and (gate.blocks, gate.lease, gate.ledger) == (frozenset(), None, ())
    store = ChildDataStore()
    with world.begin(child_id=child) as tx:  # evidence redelivered after the purge finds a gate that says no
        with pytest.raises(GateRefused) as refused:
            store.write(tx, child, "evidence", world.gates.token(tx, child))
    assert refused.value.refusal.code == "consent-not-granted" and store.writes == []
