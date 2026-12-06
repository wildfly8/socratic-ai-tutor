"""The lint's thread-schema rule (specs/009-platform PLT-D39 (2), PLT-D17, T124; PLT-P2 S2, S6).

A *thread schema* is a schema of tables that a library keys by a free-text thread id (`tutoring_cp`, LangGraph's checkpoint tables): learner
data whether or not the library names a learner. The lint refuses a table of such a schema that has no learner column (`no-learner-column`),
so that a later migration, or a later release of the library, cannot add a table that no policy, purge or sweep can find the learner of; the
one named exemption is `checkpoint_migrations`, which holds version numbers only. A table that has the column is then held to the rules of
every learner table (forced row-level security, a scoped policy) by the lint's own code.
"""

from __future__ import annotations

import asyncio

import pytest

from socratic_ai_tutor.platform.application.migrator import MigrationRefused, migrate
from socratic_ai_tutor.platform.domain.migrations import MigrationFile
from socratic_ai_tutor.platform.domain.rls import (
    CHILD_COLUMNS,
    LEARNER_COLUMNS,
    THREAD_SCHEMAS,
    Finding,
    PolicyFacts,
    TableFacts,
    errors_of,
    has_learner_column,
    lint_tables,
)
from tests.unit.platform.doubles import MemoryMigrationStore

pytestmark = pytest.mark.invariant("PLT-P2", "unit")  # S6 and A12: the lease, the thread schema, the lint and the scan of `setup()` are evidence of the invariant

APP = frozenset({"socratic_ai_tutor_app"})
SCOPED = (PolicyFacts("by_child", "all", APP, True),)


def table(schema: str, name: str, *columns: str, locked: bool = True) -> TableFacts:
    return TableFacts(schema, name, frozenset(columns), locked, locked, SCOPED if locked else ())


def run(coroutine):
    return asyncio.run(coroutine)


def test_the_registry_holds_the_checkpoint_schema_and_its_one_exemption() -> None:
    assert dict(THREAD_SCHEMAS) == {"tutoring_cp": frozenset({"checkpoint_migrations"})}
    assert isinstance(THREAD_SCHEMAS["tutoring_cp"], frozenset)
    with pytest.raises(TypeError):
        THREAD_SCHEMAS["elsewhere"] = frozenset()  # type: ignore[index]


def test_the_learner_columns_are_the_child_columns_without_the_guardians() -> None:
    assert LEARNER_COLUMNS == CHILD_COLUMNS - {"guardian_id"} == {"child_id", "learner_id"}


def test_a_table_has_a_learner_column_when_it_names_one_of_them() -> None:
    assert has_learner_column(table("s", "t", "child_id"))
    assert has_learner_column(table("s", "t", "learner_id", "x"))
    assert not has_learner_column(table("s", "t", "guardian_id"))
    assert not has_learner_column(table("s", "t", "thread_id", "note"))


@pytest.mark.parametrize("locked", [True, False])
def test_a_table_of_a_thread_schema_without_a_learner_column_is_refused(locked: bool) -> None:
    findings = lint_tables([table("tutoring_cp", "checkpoint_extras", "thread_id", "note", locked=locked)])
    assert findings == (Finding("tutoring_cp.checkpoint_extras", "no-learner-column"),)
    assert findings[0].is_error and errors_of(findings) == findings


def test_the_named_exemption_is_not_refused() -> None:
    assert lint_tables([table("tutoring_cp", "checkpoint_migrations", "v", locked=False)]) == ()


def test_the_exemption_is_a_table_of_that_schema_by_its_name_and_no_other() -> None:
    assert lint_tables([table("tutoring_cp", "checkpoint_migrations_copy", "v")]) == (Finding("tutoring_cp.checkpoint_migrations_copy", "no-learner-column"),)
    assert lint_tables([table("tutoring_cp", "Checkpoint_Migrations", "v")]) == (Finding("tutoring_cp.Checkpoint_Migrations", "no-learner-column"),)
    registry = {"other_cp": frozenset(), "tutoring_cp": frozenset({"checkpoint_migrations"})}
    assert lint_tables([table("other_cp", "checkpoint_migrations", "v")], thread_schemas=registry) == (
        Finding("other_cp.checkpoint_migrations", "no-learner-column"),
    )


@pytest.mark.parametrize("column", ["child_id", "learner_id"])
def test_a_protected_table_of_a_thread_schema_with_a_learner_column_passes(column: str) -> None:
    assert lint_tables([table("tutoring_cp", "checkpoints", "thread_id", column, "checkpoint")]) == ()


def test_a_table_with_the_column_but_without_protection_gets_the_usual_findings_and_not_this_one() -> None:
    findings = lint_tables([table("tutoring_cp", "checkpoints", "thread_id", "learner_id", locked=False)])
    assert findings == (Finding("tutoring_cp.checkpoints", "rls-not-enabled"),)


def test_a_guardian_column_is_not_a_learner_column() -> None:
    findings = lint_tables([table("tutoring_cp", "checkpoint_notes", "thread_id", "guardian_id", locked=False)])
    assert findings == (Finding("tutoring_cp.checkpoint_notes", "no-learner-column"), Finding("tutoring_cp.checkpoint_notes", "rls-not-enabled"))


def test_a_table_of_another_schema_without_a_learner_column_is_not_this_rules_business() -> None:
    assert lint_tables([table("tutoring", "notes", "thread_id", "note", locked=False), table("public", "schema_migrations", "version")]) == ()


def test_a_schema_that_merely_starts_like_a_thread_schema_is_not_one() -> None:
    assert lint_tables([table("tutoring_cp2", "t", "x"), table("tutoring", "t", "x"), table("tutoring_c", "t", "x")]) == ()


def test_the_exemption_does_not_exempt_a_table_that_holds_a_learners_rows_from_protection() -> None:
    findings = lint_tables([table("tutoring_cp", "checkpoint_migrations", "v", "learner_id", locked=False)])
    assert findings == (Finding("tutoring_cp.checkpoint_migrations", "rls-not-enabled"),)


def test_the_findings_come_in_the_order_of_the_table_names_the_new_code_first_for_a_table() -> None:
    tables = [
        table("tutoring_cp", "checkpoint_writes", "thread_id", "learner_id"),
        table("tutoring_cp", "b_extra", "thread_id"),
        table("tutoring_cp", "a_notes", "guardian_id", locked=False),
        table("tutoring_cp", "checkpoint_migrations", "v"),
    ]
    assert lint_tables(tables) == (
        Finding("tutoring_cp.a_notes", "no-learner-column"),
        Finding("tutoring_cp.a_notes", "rls-not-enabled"),
        Finding("tutoring_cp.b_extra", "no-learner-column"),
    )


def test_a_registry_that_is_empty_turns_the_rule_off_and_a_custom_one_is_honoured() -> None:
    extra = table("tutoring_cp", "checkpoint_extras", "thread_id")
    assert lint_tables([extra], thread_schemas={}) == ()
    assert lint_tables([table("x_cp", "t", "a")], thread_schemas={"x_cp": frozenset()}) == (Finding("x_cp.t", "no-learner-column"),)
    assert lint_tables([table("x_cp", "t", "a")], thread_schemas={"x_cp": frozenset({"t"})}) == ()


def test_the_exemptions_argument_still_comes_second_and_the_registry_third() -> None:
    extra = table("tutoring_cp", "checkpoint_extras", "thread_id")
    assert lint_tables([extra], {}, THREAD_SCHEMAS) == (Finding("tutoring_cp.checkpoint_extras", "no-learner-column"),)
    assert lint_tables([extra], {"tutoring_cp.checkpoint_extras": "reason"}) == (
        Finding("tutoring_cp.checkpoint_extras", "no-learner-column"),
        Finding("tutoring_cp.checkpoint_extras", "stale-exemption"),
    )


def mig(sql: str, version: int = 1) -> MigrationFile:
    return MigrationFile.make("tutoring", f"{version:04d}_step.sql", sql)


def facts_of(executed: list[str]) -> list[TableFacts]:
    """The catalog after the statements: `CREATE TABLE schema.name (cols);` makes a locked table with those columns."""
    out: list[TableFacts] = []
    for sql in executed:
        for line in sql.splitlines():
            if line.startswith("CREATE TABLE "):
                name, _, rest = line[len("CREATE TABLE "):].partition(" (")
                schema, _, relation = name.partition(".")
                out.append(table(schema, relation, *(c.strip().split()[0] for c in rest.rstrip(");").split(","))))
    return out


def test_the_migrator_refuses_a_migration_that_adds_a_table_without_a_learner_column_to_the_thread_schema() -> None:
    store = MemoryMigrationStore(facts=facts_of)
    good = mig("CREATE TABLE tutoring_cp.checkpoints (thread_id, learner_id);", 1)
    bad = mig("CREATE TABLE tutoring_cp.checkpoint_extras (thread_id, note);", 2)
    with pytest.raises(MigrationRefused) as raised:
        run(migrate([good, bad], store))
    assert raised.value.codes == ("rls:no-learner-column:tutoring_cp.checkpoint_extras",)
    assert store.executed == [good.sql] and store.events[-2:] == ["rollback", "unlock"]  # the refused migration did not survive


def test_the_migrator_applies_a_migration_that_adds_a_table_with_the_column_and_the_exempt_one() -> None:
    store = MemoryMigrationStore(facts=facts_of)
    report = run(migrate([mig("CREATE TABLE tutoring_cp.checkpoints (thread_id, learner_id);\nCREATE TABLE tutoring_cp.checkpoint_migrations (v);")], store))
    assert [(a.context, a.version) for a in report.applied] == [("tutoring", 1)] and report.notices == ()
