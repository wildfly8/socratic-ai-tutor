"""The migrator's logic against a store in memory: order, refusals, the lint inside the transaction, destructive statements, the lock
(specs/009-platform T006, PLT-D9, PLT-D12)."""

from __future__ import annotations

import asyncio

import pytest

from socratic_ai_tutor.platform.adapters.exporters import InMemoryExporter
from socratic_ai_tutor.platform.application.migrator import MigrationRefused, Notice, migrate
from socratic_ai_tutor.platform.application.telemetry import Telemetry
from socratic_ai_tutor.platform.domain.migrations import Applied, MigrationFile
from socratic_ai_tutor.platform.domain.rls import PolicyFacts, TableFacts
from socratic_ai_tutor.platform.domain.roles import ROLES
from socratic_ai_tutor.shared.clock import ManualClock
from tests.unit.platform.doubles import MemoryMigrationStore


def run(coroutine):
    return asyncio.run(coroutine)


def mig(context: str, version: int, sql: str = "SELECT 1;") -> MigrationFile:
    return MigrationFile.make(context, f"{version:04d}_step.sql", sql)


def facts_from(executed: list[str]) -> list[TableFacts]:
    """The catalog after the statements: a table for each `CREATE TABLE name (cols)`, locked when the text says so."""
    out: list[TableFacts] = []
    for sql in executed:
        for line in sql.splitlines():
            if line.startswith("CREATE TABLE "):
                name, _, rest = line[len("CREATE TABLE "):].partition(" (")
                schema, _, table = name.partition(".")
                columns = frozenset(c.strip().split()[0] for c in rest.rstrip(");").split(","))
                locked = "-- locked" in sql
                out.append(TableFacts(schema, table, columns, locked, locked, (PolicyFacts("by_learner", "all", frozenset(), True),) if locked else ()))
    return out


def test_it_applies_every_pending_migration_in_order_records_each_and_holds_the_lock_for_the_run() -> None:
    store = MemoryMigrationStore()
    files = [mig("progress", 1, "SELECT 'progress';"), mig("family", 1, "SELECT 'family';"), mig("platform", 1, "SELECT 'platform';"), mig("family", 2, "SELECT 'family 2';")]
    report = run(migrate(files, store))
    assert store.executed == ["SELECT 'platform';", "SELECT 'family';", "SELECT 'family 2';", "SELECT 'progress';"]
    assert [(a.context, a.version) for a in report.applied] == [("platform", 1), ("family", 1), ("family", 2), ("progress", 1)]
    assert [(a.context, a.version, a.checksum) for a in store.history] == [(m.context, m.version, m.checksum) for m in sorted(files, key=lambda m: ["platform", "family", "progress"].index(m.context) * 10 + m.version)]
    assert store.events[0] == "lock" and store.events[-1] == "unlock" and store.events.count("commit") == 4 and report.notices == ()


def test_a_second_run_applies_nothing() -> None:
    store = MemoryMigrationStore()
    files = [mig("family", 1), mig("family", 2)]
    run(migrate(files, store))
    again = run(migrate(files, store))
    assert again.applied == () and len(store.history) == 2 and store.events.count("begin") == 2


def test_a_new_migration_is_applied_after_the_ones_that_were_applied_before() -> None:
    store = MemoryMigrationStore()
    run(migrate([mig("family", 1, "SELECT 1;")], store))
    report = run(migrate([mig("family", 1, "SELECT 1;"), mig("family", 2, "SELECT 2;")], store))
    assert [a.version for a in report.applied] == [2] and store.executed == ["SELECT 1;", "SELECT 2;"]


@pytest.mark.parametrize(
    ("files", "history", "code"),
    [
        ([mig("family", 1, "SELECT 2;")], [mig("family", 1, "SELECT 1;")], "changed:family:1"),
        ([], [mig("family", 1)], "missing-file:family:1"),
        ([mig("family", 1), mig("family", 3)], [], "gap:family"),
        ([mig("elsewhere", 1)], [], "unknown-context:elsewhere:1"),
        ([mig("family", 1), mig("family", 2), mig("family", 3)], [mig("family", 1), mig("family", 3)], "out-of-order:family:2"),
    ],
)
def test_a_disagreement_between_the_files_and_the_history_refuses_everything_before_anything_runs(files, history, code) -> None:
    store = MemoryMigrationStore([Applied(m.context, m.version, m.name, m.checksum) for m in history])
    with pytest.raises(MigrationRefused) as raised:
        run(migrate([*files, mig("progress", 1)], store))
    assert code in raised.value.codes and str(raised.value) == "migration refused: " + ", ".join(raised.value.codes)
    assert store.executed == [] and "begin" not in store.events and store.events[-1] == "unlock"


@pytest.mark.invariant("PLT-P2", "unit")
def test_a_migration_that_leaves_a_learner_table_unlocked_is_refused_and_rolled_back_but_the_earlier_ones_stay() -> None:
    store = MemoryMigrationStore(facts=facts_from)
    good = mig("platform", 1, "CREATE TABLE public.plain (id, note);")
    locked = mig("family", 1, "CREATE TABLE family.kids (learner_id, nickname);\n-- locked")
    open_ = mig("progress", 1, "CREATE TABLE progress.evidence (learner_id, outcome);")
    with pytest.raises(MigrationRefused) as raised:
        run(migrate([good, locked, open_], store, exemptions={}))
    assert raised.value.codes == ("rls:rls-not-enabled:progress.evidence",)
    assert [(a.context, a.version) for a in store.history] == [("platform", 1), ("family", 1)]
    assert store.events.count("rollback") == 1 and store.events.count("commit") == 2 and store.events[-1] == "unlock"
    assert store.executed == [good.sql, locked.sql]  # the refused migration's SQL did not survive


def test_a_known_gap_is_let_through_and_a_stale_one_is_reported() -> None:
    store = MemoryMigrationStore(facts=facts_from)
    exempt = mig("family", 1, "CREATE TABLE family.kids (learner_id, nickname);")
    report = run(migrate([exempt], store, exemptions={"family.kids": "004 owes it", "family.gone": "x"}))
    assert [a.version for a in report.applied] == [1] and report.notices == ()
    fixed = mig("family", 2, "CREATE TABLE family.more (note);\n-- locked")
    store2 = MemoryMigrationStore(facts=lambda executed: [*facts_from(executed), TableFacts("family", "kids", frozenset({"learner_id"}), True, True, (PolicyFacts("by_learner", "all", frozenset(), True),))])
    report2 = run(migrate([mig("family", 1, "SELECT 1;"), fixed], store2, exemptions={"family.kids": "004 owes it"}))
    assert report2.notices == (Notice("stale-exemption", "family.kids"),)


def test_no_table_is_exempt_by_default_not_even_one_of_the_family_tables_that_once_were() -> None:
    for context, table, column in (("family", "family.learner_gate", "learner_id"), ("progress", "progress.evidence", "learner_id")):
        store = MemoryMigrationStore(facts=facts_from)
        with pytest.raises(MigrationRefused) as raised:
            run(migrate([mig(context, 1, f"CREATE TABLE {table} ({column}, x);")], store))
        assert raised.value.codes == (f"rls:rls-not-enabled:{table}",) and store.executed == []
        locked = MemoryMigrationStore(facts=facts_from)
        assert run(migrate([mig(context, 1, f"-- locked\nCREATE TABLE {table} ({column}, x);")], locked)).notices == ()


@pytest.mark.invariant("PLT-P2", "unit")
def test_a_migration_that_destroys_data_needs_a_dated_amendment() -> None:
    store = MemoryMigrationStore()
    bad = mig("family", 1, "DROP TABLE family.old;\nTRUNCATE family.other;")
    with pytest.raises(MigrationRefused) as raised:
        run(migrate([bad], store))
    assert raised.value.codes == ("destructive:drop-table:family:1", "destructive:truncate:family:1")
    assert store.executed == [] and "begin" not in store.events
    approved = mig("family", 1, "-- destructive-approved: FAM-2026-12-01\nDROP TABLE family.old;")
    assert [a.version for a in run(migrate([approved], store)).applied] == [1]


def test_a_destructive_word_in_a_comment_does_not_stop_a_migration() -> None:
    store = MemoryMigrationStore()
    run(migrate([mig("family", 1, "-- we will DROP TABLE nothing\nSELECT 'TRUNCATE';")], store))
    assert len(store.history) == 1


def test_a_failure_inside_a_migration_rolls_it_back_and_the_lock_is_released() -> None:
    class Boom(MemoryMigrationStore):
        def facts_after(self, executed: list[str]):
            raise RuntimeError("the catalog is away")

    store = Boom()
    with pytest.raises(RuntimeError):
        run(migrate([mig("family", 1)], store))
    assert store.history == [] and store.events == ["lock", "begin", "execute", "rollback", "unlock"]


def test_telemetry_counts_what_was_applied_and_logs_a_refusal_by_its_number_of_codes() -> None:
    exporter = InMemoryExporter()
    telemetry = Telemetry(exporter, ManualClock(), strict=True)
    run(migrate([mig("family", 1), mig("family", 2)], MemoryMigrationStore(), telemetry=telemetry))
    assert [(f["name"], f["value"]) for f in exporter.forms()] == [("db.migrations_applied", 2)]
    with pytest.raises(MigrationRefused):
        run(migrate([mig("family", 1), mig("family", 3)], MemoryMigrationStore(), telemetry=telemetry))
    refusal = exporter.forms()[-1]
    assert refusal["name"] == "db.migration_refused" and refusal["level"] == "error" and refusal["attributes"] == {"count": 1}
    run(migrate([], MemoryMigrationStore(), telemetry=telemetry))
    assert len(exporter.forms()) == 2  # nothing applied: nothing counted


# --- roles -----------------------------------------------------------------------------------------------------------------


@pytest.mark.invariant("PLT-P2", "unit")
def test_the_roles_exist_before_the_first_migration_runs_and_the_report_says_which_were_created() -> None:
    store = MemoryMigrationStore()
    report = run(migrate([mig("family", 1)], store))
    assert report.roles_created == tuple(sorted(ROLES)) and sorted(store.roles) == sorted(ROLES)
    assert store.events == ["lock", "begin", "execute", "commit", "unlock"]  # created inside the lock, before anything else
    assert run(migrate([mig("family", 1)], store)).roles_created == ()


def test_a_role_that_can_bypass_row_level_security_stops_the_run_before_any_migration() -> None:
    from socratic_ai_tutor.platform.domain.roles import RoleFacts

    store = MemoryMigrationStore(roles={"socratic_ai_tutor_app": RoleFacts("socratic_ai_tutor_app", bypass_rls=True)})
    with pytest.raises(MigrationRefused) as raised:
        run(migrate([mig("family", 1)], store))
    assert raised.value.codes == ("roles:bypassrls:socratic_ai_tutor_app",) and store.executed == [] and "begin" not in store.events and store.events[-1] == "unlock"


@pytest.mark.invariant("PLT-P2", "unit")
@pytest.mark.parametrize(
    ("sql", "code"),
    [("CREATE ROLE socratic_ai_tutor_x NOLOGIN;", "roles:create-role:family:1"), ("ALTER ROLE socratic_ai_tutor_app BYPASSRLS;", "roles:alter-role:family:1"),
     ("DROP ROLE socratic_ai_tutor_app;", "roles:drop-role:family:1"), ("SET ROLE socratic_ai_tutor_purge;", "roles:set-role:family:1"),
     ("GRANT socratic_ai_tutor_app TO socratic_ai_tutor_purge;", "roles:grant-role:family:1")],
)
def test_a_context_migration_that_creates_or_changes_a_role_is_refused(sql: str, code: str) -> None:
    store = MemoryMigrationStore()
    with pytest.raises(MigrationRefused) as raised:
        run(migrate([mig("family", 1, sql)], store))
    assert raised.value.codes == (code,) and store.executed == [] and "begin" not in store.events


def test_grants_on_tables_to_the_platforms_roles_are_what_a_migration_may_do() -> None:
    store = MemoryMigrationStore()
    run(migrate([mig("family", 1, "GRANT SELECT, INSERT ON family.t TO socratic_ai_tutor_app;")], store))
    assert len(store.history) == 1


def test_no_migration_of_any_context_may_create_change_or_use_a_role_not_even_safetys_first_which_once_did() -> None:
    for context in ("safety", "family", "progress"):
        for sql, code in (("CREATE ROLE socratic_ai_tutor_app NOLOGIN;", "create-role"), ("ALTER ROLE socratic_ai_tutor_app BYPASSRLS;", "alter-role"),
                          ("GRANT socratic_ai_tutor_app TO somebody;", "grant-role")):
            store = MemoryMigrationStore()
            with pytest.raises(MigrationRefused) as raised:
                run(migrate([mig(context, 1, sql)], store))
            assert raised.value.codes == (f"roles:{code}:{context}:1",) and store.executed == [] and store.history == []
