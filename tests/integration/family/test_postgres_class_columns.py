"""The class extension of the schema on a throwaway PostgreSQL 16 (FAM-2026-12-02, T107; `0002_family_group.sql`): the forced
row-level security of the first migration covers the new columns and the second migration adds no table, so the probes of
`test_postgres_rls.py` still pass; this file probes what is new, as logins that are no superuser: a child's scope changes its own
lease kind, class limit and class minutes and no sibling's, the notifier and a guardian's scope read none of them, the constraints
refuse a gate the model never reaches (`group_session` without `core`, a class pair used past its limit or without one, a kind without
a lease), and the migration applies again and leaves the schema as sound."""

from __future__ import annotations

import os
from pathlib import Path

import pytest

from arkacademy.family.adapters import pg_family
from tests.fixtures.family.pg import APP, NOTIFIER, migrated
from tests.integration.family.test_postgres_rls import all_problems, attempt, fixture_of, refused, run, visible

pytestmark = pytest.mark.skipif(os.environ.get("HYPOTHESIS_PROFILE") == "mutants",
                                reason="mutation runs use the in-memory implementation")

SECOND = Path(pg_family.MIGRATIONS[1])


def test_the_second_migration_is_the_class_extension_and_adds_no_table() -> None:
    assert SECOND.name == "0002_family_group.sql" and len(pg_family.MIGRATIONS) == 2
    text = SECOND.read_text(encoding="utf-8")
    assert "CREATE TABLE" not in text.upper() and "DROP TABLE" not in text.upper() and "DROP COLUMN" not in text.upper()


def test_the_probes_of_the_first_migration_still_find_the_schema_sound_and_the_second_can_be_applied_again(pg_database) -> None:
    async def scenario() -> None:
        owner = await migrated(pg_database)
        await owner.execute(SECOND.read_text(encoding="utf-8"))  # idempotent
        f = await fixture_of(pg_database, owner)
        try:
            found = await all_problems(f)
            assert found == {name: [] for name in found}, found
        finally:
            await f.close()

    run(scenario())


def test_a_childs_scope_changes_its_own_class_columns_and_no_siblings_and_nobody_else_reads_them(pg_database) -> None:
    async def scenario() -> None:
        f = await fixture_of(pg_database, await migrated(pg_database))
        try:
            lease = ("UPDATE family.child_gate SET scopes = '{core,group_session}', lease_session = 'class-1', lease_day = '2027-01-18', "
                     "lease_reserved_s = 600, lease_epoch = 1, lease_kind = 'class', class_limit_setting_s = 1800 WHERE child_id = $1")
            assert await attempt(f.app, lease, "child-1a", child="child-1a") == "UPDATE 1"
            assert refused(await attempt(f.app, lease, "child-1b", child="child-1a"))  # a sibling's gate is another child's
            assert refused(await attempt(f.app, lease, "child-1a", guardian="guardian-1a"))  # a guardian's scope sees no gate row
            ledger = "UPDATE family.gate_ledger SET class_limit_s = 3600, class_used_s = 600 WHERE child_id = $1"
            assert await attempt(f.app, ledger, "child-1a", child="child-1a") == "UPDATE 1"
            assert refused(await attempt(f.app, ledger, "child-1b", child="child-1a"))
            insert = ("INSERT INTO family.gate_ledger (child_id, day, limit_s, class_limit_s, class_used_s) "
                      "VALUES ($1, '2027-01-19', NULL, 3600, 0)")
            assert await attempt(f.app, insert, "child-1a", child="child-1a") == "INSERT 0 1"  # a day made by the class pair alone
            assert await attempt(f.app, insert, "child-1b", child="child-1a") == "DENIED"  # a row for a sibling: the policy refuses it
            # nobody but the child's own scope reads the new columns: the notifier's grant on a gate is two columns, and no more
            for column in ("lease_kind", "class_limit_setting_s", "scopes", "lease_session"):
                status = await attempt(f.app, f"SELECT {column} FROM family.child_gate", role=NOTIFIER)
                assert status == "DENIED", f"the notifier reads {column}"
            assert await attempt(f.app, "SELECT child_id, consent FROM family.child_gate", role=NOTIFIER) == "SELECT 3"
            assert await visible(f.app, "child_gate", guardian="guardian-1a") == set()
            assert await visible(f.app, "child_gate", child="child-1a") == {"child-1a"}
            assert await visible(f.app, "child_gate", child="child-2a", role=APP) == {"child-2a"}
        finally:
            await f.close()

    run(scenario())


@pytest.mark.parametrize(("statement", "why"), [
    ("UPDATE family.child_gate SET scopes = '{group_session}' WHERE child_id = 'child-1a'", "group_session without core"),
    ("UPDATE family.child_gate SET scopes = '{core,group-session}' WHERE child_id = 'child-1a'", "a scope that does not exist"),
    ("UPDATE family.child_gate SET lease_kind = 'meeting', lease_session = 'x', lease_day = '2027-01-18', lease_reserved_s = 1, "
     "lease_epoch = 1 WHERE child_id = 'child-1a'", "a kind that is none of the two"),
    ("UPDATE family.child_gate SET lease_kind = 'class' WHERE child_id = 'child-1a'", "a kind without a lease"),
    ("UPDATE family.child_gate SET class_limit_setting_s = -1 WHERE child_id = 'child-1a'", "a negative class limit"),
    ("UPDATE family.gate_ledger SET class_limit_s = 600, class_used_s = 601 WHERE child_id = 'child-1a'", "class time used past its limit"),
    ("UPDATE family.gate_ledger SET class_limit_s = NULL, class_used_s = 1 WHERE child_id = 'child-1a'", "class time used with no limit"),
    ("UPDATE family.gate_ledger SET limit_s = NULL, used_s = 1 WHERE child_id = 'child-1a'", "lesson time used with no limit"),
    ("UPDATE family.gate_ledger SET limit_s = NULL, class_limit_s = NULL WHERE child_id = 'child-1a'", "a day with no limit at all"),
    ("INSERT INTO family.consent_records (child_id, epoch, kind, guardian_id, at, scopes, disclosure) "
     "VALUES ('child-1a', 9, 'updated', 'guardian-1a', now(), '{core,group-session}', '{}')", "a consent record's scope that does not exist"),
])
def test_the_constraints_refuse_a_gate_the_model_never_reaches(pg_database, statement: str, why: str) -> None:
    async def scenario() -> None:
        f = await fixture_of(pg_database, await migrated(pg_database))
        try:
            owner_status = None
            try:
                owner_status = await f.owner.execute(statement)
            except Exception as problem:  # noqa: BLE001  (a constraint refused it, which is the point)
                owner_status = f"ERROR {type(problem).__name__}"
            assert str(owner_status).startswith("ERROR"), f"{why}: {owner_status}"
            assert "Check" in str(owner_status) or "Violation" in str(owner_status), (why, owner_status)
        finally:
            await f.close()

    run(scenario())


def test_a_class_pair_and_a_lesson_pair_can_each_be_used_alone_and_together(pg_database) -> None:
    async def scenario() -> None:
        f = await fixture_of(pg_database, await migrated(pg_database))
        try:
            statements = [
                "UPDATE family.gate_ledger SET class_limit_s = 3600, class_used_s = 3600 WHERE child_id = 'child-1a'",  # both pairs
                "UPDATE family.gate_ledger SET limit_s = NULL, used_s = 0 WHERE child_id = 'child-1a'",  # the class pair alone
                "INSERT INTO family.gate_ledger (child_id, day, limit_s) VALUES ('child-1a', '2027-01-20', 1200)",  # the lesson pair alone
                "INSERT INTO family.consent_records (child_id, epoch, kind, guardian_id, at, scopes, disclosure) "
                "VALUES ('child-1a', 9, 'updated', 'guardian-1a', now(), '{core,group_session}', '{}')",  # the class scope is recordable
            ]
            for statement in statements:
                assert (await f.owner.execute(statement)).split()[0] in ("UPDATE", "INSERT")
        finally:
            await f.close()

    run(scenario())
