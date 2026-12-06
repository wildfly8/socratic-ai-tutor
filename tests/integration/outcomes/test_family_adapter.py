"""The outcomes context's entry in the deletion manifest of `004-family` (`family.contracts.PurgeTarget`; specs/004-family FR-FAM-7, FAM-D10; specs/008-outcomes
OUT-D17, OUT-Q8): `OutcomesPurgeTarget` purges a learner's rows from the schema `outcomes` and keeps the pseudonymous enrollment, only once the learner gate says the learner
is `Deleted`, idempotently, and from synchronous code whether or not an event loop is running. Synthetic data only."""

from __future__ import annotations

import asyncio
import inspect
import os

import pytest

from socratic_ai_tutor.family.contracts import GateToken, PurgeTarget
from socratic_ai_tutor.outcomes.adapters.family import OutcomesPurgeTarget, PurgeRefused
from socratic_ai_tutor.outcomes.domain.schedule import AssessmentKind
from tests.integration.outcomes.harness import PRE_DAY, World, person, ready, run, sit
from tests.integration.outcomes.test_postgres_store import migrated_store, query


class StaticGate:
    """`LearnerGateReader` for a test: the consent status of each learner, `granted` unless the test says otherwise."""

    def __init__(self) -> None:
        self.status: dict[str, str] = {}

    async def token(self, learner_id: str) -> GateToken:
        status = self.status.get(learner_id, "granted")
        return GateToken(status == "granted", frozenset({"core", "research"}), 1, learner_id=learner_id, consent_status=status)


class RecordingStore:
    """What the target needs of the PostgreSQL store: its purge, which says the tombstone."""

    def __init__(self) -> None:
        self.purged: list[str] = []

    async def purge_learner(self, learner_id: str) -> str:
        self.purged.append(learner_id)
        return "deleted-synthetic-1"


def target(store, gate) -> OutcomesPurgeTarget:
    return OutcomesPurgeTarget(store, gate)


def test_the_target_is_the_schema_outcomes_and_has_the_shape_the_deletion_manifest_calls() -> None:
    manifest: PurgeTarget = target(RecordingStore(), StaticGate())
    assert manifest.schema == "outcomes" and OutcomesPurgeTarget.schema == "outcomes"
    assert list(inspect.signature(manifest.purge).parameters) == list(inspect.signature(PurgeTarget.purge).parameters)[1:] == ["learner_id"]
    assert not inspect.iscoroutinefunction(manifest.purge)  # the manifest's job is synchronous


def test_a_purge_waits_for_the_gate_to_say_deleted_and_a_learner_who_has_only_revoked_loses_nothing() -> None:
    store, gate = RecordingStore(), StaticGate()
    purging = target(store, gate)
    for status in ("granted", "revoked", "none", ""):
        gate.status[person(1)] = status
        with pytest.raises(PurgeRefused, match="^not_deleted$"):
            purging.purge(person(1))
    assert store.purged == []  # a revocation ends the data's use; only a deletion removes it
    gate.status[person(1)] = "deleted"
    purging.purge(person(1))
    assert store.purged == [person(1)]
    purging.purge(person(1))  # the job may call again after it has finished
    assert store.purged == [person(1), person(1)]


def test_a_malformed_learner_id_is_refused_and_nothing_is_purged() -> None:
    store, gate = RecordingStore(), StaticGate()
    for bad in ("not an id", "", "x" * 101):
        with pytest.raises(PurgeRefused, match="^invalid$"):
            target(store, gate).purge(bad)
    assert store.purged == []


def test_the_target_can_be_called_from_code_that_runs_inside_an_event_loop() -> None:
    async def scenario() -> None:
        store, gate = RecordingStore(), StaticGate()
        gate.status[person(1)] = "deleted"
        target(store, gate).purge(person(1))  # a loop is running here: the purge runs in a thread of its own
        assert store.purged == [person(1)]

    asyncio.run(scenario())


@pytest.mark.skipif(os.environ.get("HYPOTHESIS_PROFILE") == "mutants", reason="the mutation runs use the in-memory store")
def test_a_purge_on_postgres_removes_the_learners_rows_keeps_the_enrollment_under_a_tombstone_and_changes_nothing_when_repeated(pg_database) -> None:
    async def scenario() -> None:
        store = await migrated_store(pg_database)
        world = World(store=store)
        await ready(world)
        world.go_to(PRE_DAY)
        await sit(world, person(1), AssessmentKind.PRE)
        await sit(world, person(2), AssessmentKind.PRE)
        before = await world.register()
        gate = StaticGate()
        purging = target(store, gate)

        async def streams_of(who: str) -> list:
            return await query(pg_database, "SELECT 1 FROM outcomes.event_log WHERE stream LIKE $1", f"assessment:{who}:%")

        with pytest.raises(PurgeRefused, match="^not_deleted$"):
            await asyncio.to_thread(purging.purge, person(1))  # the manifest's job calls it from a thread with no loop of its own
        assert len(await streams_of(person(1))) > 0
        gate.status[person(1)] = "deleted"
        await asyncio.to_thread(purging.purge, person(1))
        assert await streams_of(person(1)) == [] and len(await streams_of(person(2))) > 0  # nobody else's rows go
        after = await world.register()
        assert [(e.seq, e.arm, e.participant_key) for e in after.enrollments] == [(e.seq, e.arm, e.participant_key) for e in before.enrollments]
        assert after.of(person(1)) is None and sum(1 for e in after.enrollments if e.learner_id.startswith("deleted-")) == 1
        await asyncio.to_thread(purging.purge, person(1))  # again: the learner's id is not in the register any more, and nothing else changes
        assert await world.register() == after

    run(scenario())
