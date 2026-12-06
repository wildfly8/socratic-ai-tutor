"""The deletion manifest is complete (specs/004-family T110, FR-FAM-7, SC-FAM-2, FAM-D10, FAM-D33; Constitution I): every schema of the
database that holds a learner's data has a registered purge target, or says why it has not yet.

The catalog is read the way the platform's row-level security lint reads it (`platform.adapters.pg_catalog.read_table_facts` over every
migration of every context, applied by the platform's migrator on a throwaway PostgreSQL 16): a table with a learner column
(`SCOPE_COLUMNS`: the learner column or the guardian column) makes its schema learner data. Every such schema, `family` excepted (the job's own), must be a key of
`family.contracts.LEARNER_DATA_SCHEMAS`, the expected set the deletion job holds; and every key must have a target class here, or be listed
in `PENDING` with the context that owes it. A new schema with a learner column, a key with no target and a pending key whose target has since
landed each fail the build, so that a context cannot add learner data and forget the deletion. The catalog's pure part runs without a server
(`undeclared`), so that its own mutants are killed by unit tests as well. Synthetic data only."""

from __future__ import annotations

import asyncio
from collections.abc import Iterable
from typing import Any

import pytest

from socratic_ai_tutor.family.application.purge import PurgeService
from socratic_ai_tutor.family.contracts import LEARNER_DATA_SCHEMAS
from socratic_ai_tutor.outcomes.adapters.family import OutcomesPurgeTarget
from socratic_ai_tutor.platform.adapters.pg_catalog import read_table_facts
from socratic_ai_tutor.platform.adapters.pg_migrations import PgMigrationStore, discover
from socratic_ai_tutor.platform.application.migrator import migrate
from socratic_ai_tutor.platform.domain.rls import SCOPE_COLUMNS, TableFacts, is_learner_data
from socratic_ai_tutor.progress.adapters.family import ProgressPurgeTarget
from socratic_ai_tutor.tutoring.adapters.purge import TutoringPurgeTarget
from socratic_ai_tutor.tutoring.adapters.thread_purge import ThreadsPurgeTarget
from socratic_ai_tutor.vision.adapters.purge import VisionPurgeTarget
from socratic_ai_tutor.voice.adapters.audio_store import AudioPurgeTarget
from tests.fixtures.family.world import World
from tests.integration.cross.manifest import PENDING

FAMILY = "family"  # the deletion job's own schema, removed last by the job itself
# Schemas of the database that hold no learner's data. `public` holds the platform's own tables (the relay's deliveries, the registry, the
# cost ledger, the job runs, the job runs): none has a learner column. A learner column in
# `public` is not covered by this line: `undeclared` reports it.
LEARNER_FREE = {"public": "platform tables: no learner column"}
# The manifest key of each target class: the implementation that registers under it. A key may not be a PostgreSQL schema (audio is an
# object store, vision holds nothing).
TARGETS: dict[str, type] = {
    "progress": ProgressPurgeTarget,
    "audio": AudioPurgeTarget,
    "outcomes": OutcomesPurgeTarget,
    "tutoring": TutoringPurgeTarget,
    "tutoring_cp": ThreadsPurgeTarget,
    "vision": VisionPurgeTarget,
}


def holders(facts: Iterable[TableFacts]) -> dict[str, list[str]]:
    """The schemas with a table that names a learner, and the tables."""
    found: dict[str, list[str]] = {}
    for table in facts:
        if is_learner_data(table):
            found.setdefault(table.schema, []).append(table.table)
    return found


def undeclared(facts: Iterable[TableFacts], expected: Iterable[str] = LEARNER_DATA_SCHEMAS) -> dict[str, list[str]]:
    """The schemas that hold a learner's data and are neither in the manifest nor declared learner-free: what would be left
    behind by a deletion. A learner column in a schema declared learner-free is reported too."""
    wanted = set(expected) | {FAMILY}
    found: dict[str, list[str]] = {}
    for table in facts:
        if is_learner_data(table) and table.schema not in wanted:
            found.setdefault(table.schema, []).append(table.table)
    return found


def facts(schema: str, table: str, *columns: str) -> TableFacts:
    return TableFacts(schema, table, frozenset(columns), True, True)


# --- the pure part ---------------------------------------------------------------------------------------------------------------------


@pytest.mark.invariant("FAM-P1", "unit")
def test_a_schema_with_a_learner_column_and_no_target_is_reported_wherever_the_column_is() -> None:
    new = [facts("newctx", "rows", "learner_id", "x"), facts("other", "rows", "learner_id"), facts("third", "rows", "guardian_id")]
    assert set(undeclared(new)) == {"newctx", "other", "third"}
    assert {"learner_id", "guardian_id"} == SCOPE_COLUMNS


@pytest.mark.invariant("FAM-P1", "unit")
def test_what_the_manifest_covers_and_what_holds_no_learner_is_not_reported() -> None:
    covered = [facts(schema, "rows", "learner_id") for schema in (*LEARNER_DATA_SCHEMAS, FAMILY)]
    assert undeclared(covered) == {}
    assert undeclared([facts("evaluation", "events", "run_id")]) == {}
    assert undeclared([facts("public", "leak", "learner_id")]) == {"public": ["leak"]}
    assert undeclared([facts("zz", "rows", "learner_id")], expected=("zz",)) == {}


@pytest.mark.invariant("FAM-P1", "unit")
def test_every_key_of_the_manifest_has_a_target_class_or_a_pending_owner_and_never_both() -> None:
    assert set(TARGETS) | set(PENDING) == LEARNER_DATA_SCHEMAS
    assert not set(TARGETS) & set(PENDING), "a pending key whose target landed: take it out of PENDING"
    for key, cls in TARGETS.items():
        assert cls.schema == key, f"{cls.__name__} registers under {cls.schema!r}"  # type: ignore[attr-defined]
    assert all(owner for owner in PENDING.values())


@pytest.mark.invariant("FAM-P1", "unit")
def test_the_deletion_service_expects_the_whole_manifest_by_default_and_the_safety_target_is_still_owed() -> None:
    world = World()
    service = PurgeService(world.db, world.gates, world.households, world.purges, [], world.clock)
    assert service.missing() == LEARNER_DATA_SCHEMAS  # no target: all seven are missing, so no deletion completes
    assert "safety" in PENDING and "safety" in LEARNER_DATA_SCHEMAS


# --- the catalog ----------------------------------------------------------------------------------------------------------------------


async def read_catalog(database: Any, extra: tuple[str, ...] = ()) -> list[TableFacts]:
    owner = await database.connect()
    try:
        found, problems = discover()
        assert problems == []
        await migrate(found, PgMigrationStore(owner))
        for statement in extra:
            await owner.execute(statement)
        return await read_table_facts(owner)
    finally:
        await owner.close()


@pytest.mark.invariant("FAM-P1", "integration")
def test_every_schema_that_holds_a_learners_data_in_the_migrated_database_is_in_the_manifest(pg_database: Any) -> None:
    tables = asyncio.run(read_catalog(pg_database))
    found = holders(tables)
    assert undeclared(tables) == {}, "a schema holds learner data and has no deletion target: add it to LEARNER_DATA_SCHEMAS and build its target"
    expected = set(found) - {FAMILY} - set(LEARNER_FREE)
    assert expected <= LEARNER_DATA_SCHEMAS
    # the catalog is not vacuous: the contexts that keep a learner's data are all in it, and the safety context's pending target is real
    assert {"progress", "tutoring", "outcomes", "safety", FAMILY} <= set(found)
    assert set(found) - {FAMILY} - set(LEARNER_FREE) == {"progress", "tutoring", "tutoring_cp", "outcomes", "safety"}
    assert set(found["tutoring_cp"]) == {"checkpoints", "checkpoint_blobs", "checkpoint_writes"}  # the library's threads, with a learner column (T131)
    assert {"incidents"} <= set(found["safety"]), "safety holds a learner's incidents: its target is owed (PENDING)"
    assert "evaluation" not in found and "audio" not in found and "vision" not in found  # these keys have no table: object store, memory


@pytest.mark.invariant("FAM-P1", "integration")
def test_a_new_schema_with_a_learner_column_fails_the_check(pg_database: Any) -> None:
    tables = asyncio.run(read_catalog(pg_database, (
        "CREATE SCHEMA zz_new", "CREATE TABLE zz_new.notes (learner_id text, note text)")))
    assert undeclared(tables) == {"zz_new": ["notes"]}
