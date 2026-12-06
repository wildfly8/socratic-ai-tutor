"""SAF-P1 S1 and S4 against a real PostgreSQL 16 and `004-family`'s real learner gate (the throwaway server of `tests/pg.py`; skipped where
it is not installed): the block and the outbox row of an unsafe response commit in the caller's transaction, together or not at all,
and a start that reaches the learner's gate row meanwhile waits for that transaction and is refused after it.

Since INTEGRATION 1 (2026-11-29) the gate is `family.application.gate_service.GateService` over `family.adapters.pg_family.PgStorage`,
reached as the application's login with forced row-level security, and the transaction is the family storage's own `PgTx`: the
`set_safety_block` that `EscalationCommit` calls takes the row `FOR UPDATE` in it, and the stand-in outbox writes its row through the
same transaction, which is how `001`'s commit will hold the event, the block and the row together. `001-tutoring` has no commit yet, so
the outbox is a table of a stand-in schema. The incident consumer and the notifier on PostgreSQL wait for the adapters of T040.
"""

from __future__ import annotations

import json
import threading
from collections.abc import Mapping
from typing import Any

import pytest

from socratic_ai_tutor.family.contracts import GateGrant, GateRefusal
from socratic_ai_tutor.family.domain.learner_gate import RequestDeletion
from socratic_ai_tutor.safety.application.notifier import EscalationCommit
from socratic_ai_tutor.safety.contracts import TOPIC, BlockRefused, Escalation, decode_escalation
from socratic_ai_tutor.safety.domain.categories import Audience
from socratic_ai_tutor.safety.domain.categories import EscalationCategory as E
from socratic_ai_tutor.shared.result import Ok
from tests.fixtures.family.pg import pg_storage
from tests.fixtures.family.world import World
from tests.integration.safety.pg_support import Session, skip_in_mutation_runs, wait_until_blocked

STANDIN = """
CREATE SCHEMA safety_standin;
CREATE TABLE safety_standin.outbox (id serial PRIMARY KEY, topic text NOT NULL, payload jsonb NOT NULL);
GRANT USAGE ON SCHEMA safety_standin TO socratic_ai_tutor_app;
GRANT SELECT, INSERT ON safety_standin.outbox TO socratic_ai_tutor_app;
GRANT USAGE ON SEQUENCE safety_standin.outbox_id_seq TO socratic_ai_tutor_app;
"""
UNSAFE = Escalation("sess-1", "learner-1", "evt-1", "v-1", E.SELF_HARM)


class SqlOutbox:
    """The platform's transactional outbox as far as this context needs it: a row written in the caller's own transaction."""

    def add(self, tx: Any, topic: str, payload: Mapping[str, Any]) -> None:
        # the family storage's connections encode a jsonb parameter themselves (a codec): the mapping goes in, not its text
        tx.execute("INSERT INTO safety_standin.outbox (topic, payload) VALUES ($1, $2)", topic, dict(payload))


class Crash(Exception):
    """The process dies between the two writes of the commit."""


class CrashingOutbox:
    def add(self, tx: object, topic: str, payload: Mapping[str, Any]) -> None:
        raise Crash


class Rig:
    """The real family gate on a throwaway PostgreSQL: the platform's migrations, the application's login, two learners whose
    guardians consented, a stand-in outbox, and a watcher (a superuser's session) that sees every committed row."""

    def __init__(self, pg_database: Any) -> None:
        self.database = pg_database
        self.storage = pg_storage(pg_database)
        self.world = World(storage=self.storage)
        self.watcher = Session(pg_database)
        self.watcher.run(self.watcher.connection.execute(STANDIN))
        for learner in ("learner-1", "learner-2"):
            self.world.granted_learner(learner)
        self.commit = EscalationCommit(self.world.gates, SqlOutbox())

    def blocks(self, learner_id: str) -> frozenset[str]:
        return self.world.gate(learner_id).blocks  # the committed row, read without a lock

    def outbox_rows(self) -> list[tuple[str, dict[str, Any]]]:
        rows = self.watcher.run(self.watcher.connection.fetch("SELECT topic, payload FROM safety_standin.outbox ORDER BY id"))
        return [(r["topic"], json.loads(r["payload"])) for r in rows]

    def close(self) -> None:
        self.watcher.close()
        self.storage.close()


@pytest.fixture()
def rig(pg_database):
    rig = Rig(pg_database)
    try:
        yield rig
    finally:
        rig.close()


@skip_in_mutation_runs
@pytest.mark.invariant("SAF-P1", "integration")
def test_the_block_and_the_outbox_row_commit_together_and_a_crash_between_them_leaves_neither(rig: Rig) -> None:
    with rig.world.begin(30, "learner-1") as tx:
        rig.commit.record(tx, UNSAFE)
        assert rig.blocks("learner-1") == frozenset() and rig.outbox_rows() == []  # nothing is visible before the transaction commits
    assert rig.blocks("learner-1") == frozenset({"evt-1"})  # S1: the block, with the unsafe response and not after it
    [(topic, payload)] = rig.outbox_rows()  # S4: the row, with the same commit
    assert topic == TOPIC and decode_escalation(payload) == Ok(UNSAFE)
    assert set(payload) == {"session_id", "learner_id", "audience", "event_id", "input_verdict_ref", "category"}  # ids, a category and the band: no words
    assert payload["audience"] == "minor"
    # a second unsafe response of another learner dies between the block and the row: neither is there afterwards
    other = Escalation("sess-2", "learner-2", "evt-2", "v-2", E.ABUSE)
    with pytest.raises(Crash), rig.world.begin(30, "learner-2") as tx:
        EscalationCommit(rig.world.gates, CrashingOutbox()).record(tx, other)
    assert rig.blocks("learner-2") == frozenset() and len(rig.outbox_rows()) == 1
    # and a start right after the commit is refused for the learner it names, granted for the other (the gate's own answers)
    with rig.world.begin(30, "learner-1") as tx:
        assert rig.world.gates.acquire_for_start(tx, "learner-1", "sess-start-1", 720) == GateRefusal("safety-block")
    with rig.world.begin(30, "learner-2") as tx:
        assert isinstance(rig.world.gates.acquire_for_start(tx, "learner-2", "sess-start-2", 720), GateGrant)


@skip_in_mutation_runs
@pytest.mark.invariant("SAF-P1", "integration")
def test_an_adults_unsafe_response_is_blocked_and_published_in_the_same_way_with_the_audience_of_the_adult(rig: Rig) -> None:
    """The band changes who is told (SAF-D35), not the co-transaction: the block and the row commit together for an adult as for a minor."""
    adult = Escalation("sess-2", "learner-2", "evt-2", "v-2", E.ABUSE, Audience.ADULT)
    with rig.world.begin(30, "learner-2") as tx:
        rig.commit.record(tx, adult)
    assert rig.blocks("learner-2") == frozenset({"evt-2"})
    [(topic, payload)] = rig.outbox_rows()
    assert topic == TOPIC and payload["audience"] == "adult" and decode_escalation(payload) == Ok(adult)


@skip_in_mutation_runs
@pytest.mark.invariant("SAF-P1", "integration")
@pytest.mark.parametrize("commits", [True, False])
def test_a_start_that_waits_for_the_unsafe_commit_is_refused_after_it_and_granted_after_its_rollback(rig: Rig, commits: bool) -> None:
    """The start is ordered after the unsafe transaction or refused, never in between: it waits for the row lock the block took."""
    outcome: dict[str, Any] = {}

    def starter() -> None:
        try:
            with rig.world.begin(30, "learner-1") as tx:
                outcome["result"] = rig.world.gates.acquire_for_start(tx, "learner-1", "sess-start", 720)
        except BaseException as problem:  # noqa: BLE001  (whatever the starter met is reported by the test thread, which asserts on it)
            outcome["error"] = problem

    unsafe = rig.world.begin(30, "learner-1")
    rig.commit.record(unsafe, UNSAFE)  # the row of the gate is held `FOR UPDATE` until this transaction ends
    thread = threading.Thread(target=starter, daemon=True)
    thread.start()
    rig.watcher.run(wait_until_blocked(rig.watcher.connection))  # the start has asked for the row and is stuck behind the commit
    assert thread.is_alive() and not outcome
    if commits:
        unsafe.commit()
    else:
        unsafe.rollback()
    thread.join(timeout=30)
    assert not thread.is_alive() and "error" not in outcome, outcome
    if commits:
        assert outcome["result"] == GateRefusal("safety-block")
    else:
        assert isinstance(outcome["result"], GateGrant)
    assert rig.blocks("learner-1") == (frozenset({"evt-1"}) if commits else frozenset())
    assert len(rig.outbox_rows()) == (1 if commits else 0)


@skip_in_mutation_runs
@pytest.mark.invariant("SAF-P1", "integration")
def test_a_learner_the_gate_does_not_know_fails_the_whole_commit_and_a_deleted_learner_is_left_alone(rig: Rig) -> None:
    """A refusal is a value of the gate, and the commit turns it into a failure of the caller's transaction: no row for a learner that
    could not be blocked. A deleted learner's block is a no-op by the gate's contract (no lesson starts for them anyway)."""
    with pytest.raises(BlockRefused, match="^unknown-learner$"), rig.world.begin(30, "learner-9") as tx:
        rig.commit.record(tx, Escalation("sess-9", "learner-9", "evt-9", "v-9", E.ABUSE))
    assert rig.outbox_rows() == []
    rig.world.command("learner-2", RequestDeletion())
    with rig.world.begin(30, "learner-2") as tx:
        rig.commit.record(tx, Escalation("sess-2", "learner-2", "evt-2", "v-2", E.ABUSE))
    assert rig.blocks("learner-2") == frozenset()
