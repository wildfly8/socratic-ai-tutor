"""The database roles of the service and the bootstrap that creates them (specs/009-platform PLT-D16, PLT-D17; PLT-P2 A3)."""

from __future__ import annotations

import asyncio

import pytest

from socratic_ai_tutor.platform.adapters.pg_migrations import discover
from socratic_ai_tutor.platform.application.migrator import MigrationRefused, ensure_roles
from socratic_ai_tutor.platform.domain.migrations import role_statements
from socratic_ai_tutor.platform.domain.roles import CROSS_LEARNER, ROLES, RoleFacts, RoleSpec, create_role_sql, role_problems
from tests.unit.platform.doubles import MemoryRoleStore


def run(coroutine):
    return asyncio.run(coroutine)


def test_the_registry_has_the_application_and_the_three_cross_learner_roles() -> None:
    assert sorted(ROLES) == ["socratic_ai_tutor_app", "socratic_ai_tutor_notifier", "socratic_ai_tutor_purge", "socratic_ai_tutor_reviewer"]
    assert {"socratic_ai_tutor_purge", "socratic_ai_tutor_notifier", "socratic_ai_tutor_reviewer"} == CROSS_LEARNER and "socratic_ai_tutor_app" not in CROSS_LEARNER
    assert all(spec.purpose and spec.name == name for name, spec in ROLES.items())
    with pytest.raises(ValueError, match="^a role is a lower-case word$"):
        RoleSpec("Bad Role", "x")


def test_a_role_is_created_without_a_login_and_without_any_power_over_isolation() -> None:
    sql = create_role_sql("socratic_ai_tutor_app")
    assert sql == "CREATE ROLE socratic_ai_tutor_app NOLOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOREPLICATION NOBYPASSRLS"
    for name in ("socratic_ai_tutor_x", "postgres", "x; DROP TABLE y", ""):
        with pytest.raises(ValueError, match="^only a role of the registry is created$"):
            create_role_sql(name)


def test_the_problems_of_the_roles_that_exist() -> None:
    clean = [RoleFacts(name) for name in ROLES]
    assert role_problems(clean) == ()
    assert role_problems(clean[1:]) == ("missing:socratic_ai_tutor_app",)
    for attribute in ("superuser", "bypass_rls", "create_role", "create_db", "replication"):
        broken = [RoleFacts(clean[0].name, **{attribute: True}), *clean[1:]]
        assert role_problems(broken) == (f"{attribute.replace('_', '')}:socratic_ai_tutor_app",)
    assert role_problems([RoleFacts("socratic_ai_tutor_app", superuser=True, bypass_rls=True), *clean[1:]]) == ("bypassrls:socratic_ai_tutor_app", "superuser:socratic_ai_tutor_app")
    assert role_problems([RoleFacts("elsewhere", superuser=True), *clean]) == ()  # only the platform's roles are judged
    assert role_problems([RoleFacts("only")], {"only": RoleSpec("only", "x")}) == ()


@pytest.mark.invariant("PLT-P2", "unit")
def test_the_bootstrap_creates_the_missing_roles_once_and_is_idempotent() -> None:
    store = MemoryRoleStore()
    assert run(ensure_roles(store)) == tuple(sorted(ROLES)) and sorted(store.roles) == sorted(ROLES)
    assert store.created == sorted(ROLES)
    assert run(ensure_roles(store)) == () and store.created == sorted(ROLES)  # nothing is created twice
    store.roles.pop("socratic_ai_tutor_purge")
    assert run(ensure_roles(store)) == ("socratic_ai_tutor_purge",)


@pytest.mark.invariant("PLT-P2", "unit")
@pytest.mark.parametrize(("attribute", "code"), [("superuser", "superuser"), ("bypass_rls", "bypassrls"), ("create_role", "createrole"),
                                                 ("create_db", "createdb"), ("replication", "replication")])
def test_the_bootstrap_refuses_a_role_that_can_bypass_isolation(attribute: str, code: str) -> None:
    store = MemoryRoleStore({"socratic_ai_tutor_app": RoleFacts("socratic_ai_tutor_app", **{attribute: True})})
    with pytest.raises(MigrationRefused) as raised:
        run(ensure_roles(store))
    assert raised.value.codes == (f"roles:{code}:socratic_ai_tutor_app",)


def test_a_role_that_was_created_by_the_bootstrap_has_none_of_those_attributes() -> None:
    store = MemoryRoleStore()
    run(ensure_roles(store))
    assert role_problems(store.roles.values()) == ()


# --- roles inside a context's migration -----------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("sql", "kinds"),
    [
        ("CREATE ROLE socratic_ai_tutor_x NOLOGIN;", ("create-role",)), ("create user bob", ("create-role",)), ("CREATE GROUP g", ("create-role",)),
        ("ALTER ROLE socratic_ai_tutor_app BYPASSRLS", ("alter-role",)), ("ALTER USER x SET search_path = a", ("alter-role",)), ("DROP ROLE x", ("drop-role",)),
        ("DROP OWNED BY x", ("drop-role",)), ("SET ROLE socratic_ai_tutor_purge", ("set-role",)), ("SET LOCAL ROLE x", ("set-role",)),
        ("SET SESSION AUTHORIZATION x", ("set-role",)), ("RESET ROLE", ("set-role",)),
        ("GRANT socratic_ai_tutor_app TO socratic_ai_tutor_notifier", ("grant-role",)), ("REVOKE socratic_ai_tutor_app FROM x", ("grant-role",)),
        ("DO $$ BEGIN CREATE ROLE r NOLOGIN; END $$", ("create-role",)),
        ("CREATE ROLE a; GRANT a TO b; SET ROLE a", ("create-role", "grant-role", "set-role")),
    ],
)
def test_statements_that_create_change_or_use_a_role_are_named(sql: str, kinds: tuple[str, ...]) -> None:
    assert role_statements(sql) == kinds


@pytest.mark.parametrize(
    "sql",
    ["GRANT SELECT, INSERT ON safety.verdicts TO socratic_ai_tutor_app", "GRANT USAGE ON SCHEMA safety TO socratic_ai_tutor_app, socratic_ai_tutor_purge",
     "REVOKE ALL ON TABLE t FROM PUBLIC", "ALTER DEFAULT PRIVILEGES IN SCHEMA s GRANT SELECT ON TABLES TO socratic_ai_tutor_app",
     "CREATE POLICY p ON t TO socratic_ai_tutor_app USING (true)", "-- CREATE ROLE x\nSELECT 'DROP ROLE y'", "CREATE TABLE role_names (role text)",
     "SELECT set_config('app.learner_id', 'c', true)", "INSERT INTO t VALUES ('SET ROLE x')"],
)
def test_grants_on_tables_and_policies_for_a_role_are_what_a_migration_may_do(sql: str) -> None:
    assert role_statements(sql) == ()


def test_no_migration_of_any_context_creates_changes_or_uses_a_role() -> None:
    """The roles are the platform's bootstrap (PLT-D16): every migration the repository holds only grants on its own tables."""
    files, problems = discover()
    assert problems == [] and {"platform", "family", "progress", "safety", "evaluation", "outcomes"} <= {f.context for f in files}
    assert {f"{f.context}:{f.version}": role_statements(f.sql) for f in files if role_statements(f.sql)} == {}
