"""The schema of the safety context (specs/005-safety tasks T002; invariants SAF-I1 (a) (c), SAF-I3 (c), SAF-P1 S3; decision SAF-D22).

The static tests read the migration and always run. The live tests apply it to a real PostgreSQL 16 (the throwaway server of
`tests/pg.py`, skipped where it is not installed) and check that the grants, constraints, triggers and row-level policies do
what the invariants assume of the database. `test_postgres_tables.py` goes on with data: the stored form of an incident, writers
racing, row-level security by role; `test_postgres_escalation.py` with the co-transaction of SAF-P1.
"""

from __future__ import annotations

import re

import asyncpg
import pytest

from tests.integration.safety.pg_support import APPEND, OPEN, SQL, acting_as, migrated, refused, run, skip_in_mutation_runs

TABLES = ["safety.policies", "safety.verdicts", "safety.incidents", "safety.notifications"]
ROLES = {"socratic_ai_tutor_app", "socratic_ai_tutor_purge", "socratic_ai_tutor_notifier", "socratic_ai_tutor_reviewer"}


def grants(table: str, role: str) -> set[str]:
    found: set[str] = set()
    for match in re.finditer(r"GRANT\s+([A-Z, ]+?)\s+ON\s+(safety\.\w+)\s+TO\s+([\w, ]+);", SQL):
        privileges, on, to = match.groups()
        if on == table and role in [r.strip() for r in to.split(",")]:
            found |= {p.strip() for p in privileges.split(",")}
    return found


def table_bodies() -> dict[str, str]:
    return {name: body for name, body in re.findall(r"CREATE TABLE IF NOT EXISTS (safety\.\w+) \((.*?)\n\);", SQL, re.S)}


# --- the static tests ---------------------------------------------------------------------------------------------------


def test_the_migration_creates_no_role_and_changes_none_because_the_platforms_migrator_owns_roles() -> None:
    """009 PLT-D16: roles belong to the cluster; a migration that creates or alters one, or sets one, is refused by the migrator."""
    statements = re.sub(r"--[^\n]*", "", SQL)
    assert not re.search(r"\b(CREATE|ALTER|DROP)\s+(ROLE|USER|GROUP)\b|\bSET\s+(LOCAL\s+|SESSION\s+)?ROLE\b", statements, re.I)
    assert not re.search(r"\bGRANT\s+\w+\s+TO\b", statements, re.I), "a role-membership grant is the platform's too"
    granted_to = {r.strip() for m in re.finditer(r"\bTO\s+([\w, ]+);", statements) for r in m.group(1).split(",")}
    assert granted_to <= ROLES  # it only grants to the roles of the platform's registry


@pytest.mark.invariant("SAF-I1", "unit")
def test_the_application_role_can_insert_and_read_verdicts_but_never_update_or_delete_them() -> None:
    assert grants("safety.verdicts", "socratic_ai_tutor_app") == {"SELECT", "INSERT"}
    assert grants("safety.verdicts", "socratic_ai_tutor_purge") == {"SELECT", "DELETE"}  # only a purge removes (SAF-I1 (a))
    assert grants("safety.verdicts", "socratic_ai_tutor_notifier") == grants("safety.verdicts", "socratic_ai_tutor_reviewer") == set()
    assert re.search(r"CREATE TRIGGER verdicts_are_immutable BEFORE UPDATE ON safety\.verdicts", SQL)


@pytest.mark.invariant("SAF-I3", "unit")
def test_an_incident_log_is_insert_only_for_the_roles_that_write_it_and_deleted_only_by_the_purge_role() -> None:
    for role in ("socratic_ai_tutor_app", "socratic_ai_tutor_notifier", "socratic_ai_tutor_reviewer"):
        assert grants("safety.incidents", role) == {"SELECT", "INSERT"}, role
    assert grants("safety.incidents", "socratic_ai_tutor_purge") == {"SELECT", "DELETE"}
    assert re.search(r"CREATE TRIGGER incident_logs_are_immutable BEFORE UPDATE ON safety\.incidents", SQL)


@pytest.mark.invariant("SAF-P1", "unit")
def test_one_incident_per_unsafe_response_and_one_notice_per_incident_and_channel() -> None:
    assert "CREATE UNIQUE INDEX IF NOT EXISTS incidents_one_per_source_event ON safety.incidents (source_event_id)" in SQL
    assert re.search(r"CREATE TABLE IF NOT EXISTS safety\.notifications \(.*?PRIMARY KEY \(incident_id, channel\)", SQL, re.S)
    assert re.search(r"CREATE TABLE IF NOT EXISTS safety\.incidents \(.*?PRIMARY KEY \(incident_id, seq\)", SQL, re.S)
    assert grants("safety.notifications", "socratic_ai_tutor_app") == grants("safety.notifications", "socratic_ai_tutor_notifier") == {
        "SELECT", "INSERT", "UPDATE"}
    assert grants("safety.notifications", "socratic_ai_tutor_reviewer") == {"SELECT"}  # the reviewer reads a notice, never sends one


def test_a_verdict_records_its_audience_and_a_notice_who_it_is_for_and_no_language_is_stored() -> None:
    """SAF-D32 and SAF-D35: the audience is `minor` or `adult` and always recorded (none given reads as `minor`); the recipient of a
    notice is a guardian or support; English is the only language, so no table has a language column."""
    bodies = table_bodies()
    assert re.search(r"audience\s+text NOT NULL DEFAULT 'minor' CHECK \(audience IN \('minor', 'adult'\)\)", bodies["safety.verdicts"])
    assert re.search(r"recipient_kind\s+text NOT NULL CHECK \(recipient_kind IN \('guardian', 'support'\)\)", bodies["safety.notifications"])
    assert re.search(r"channel\s+text NOT NULL CHECK \(channel IN \('sms', 'email'\)\)", bodies["safety.notifications"])
    assert not any(re.search(r"^\s{4}language\s", body, re.M) for body in bodies.values())


def test_the_migration_creates_the_four_tables_of_the_spec_in_the_schema_safety_and_is_repeatable() -> None:
    assert [f"safety.{name}" for name in re.findall(r"CREATE TABLE IF NOT EXISTS safety\.(\w+) \(", SQL)] == TABLES
    assert "CREATE SCHEMA IF NOT EXISTS safety;" in SQL
    assert not re.search(r"CREATE TABLE (?!IF NOT EXISTS)", SQL)  # every creation is repeatable
    assert not re.search(r"CREATE POLICY (?!\w+ ON safety\.\w+ (?:FOR \w+ )?TO)", SQL)  # every policy names its roles
    assert SQL.count("DROP POLICY IF EXISTS") == SQL.count("CREATE POLICY")  # and replaces itself when the migration runs again
    assert not re.search(r"rolname", SQL)  # no role is looked for or made here: the platform's migrator has made them


def test_no_learner_text_is_a_column_of_any_table() -> None:
    columns = re.findall(r"^\s{4}(\w+)\s+(?:text|jsonb|integer|boolean|timestamptz)\b", SQL, re.M)
    assert not {"text", "transcript", "words", "utterance", "audio"} & set(columns)


def test_every_table_with_a_learner_column_forces_row_level_security_and_has_a_policy() -> None:
    """The migration lint of PLT-D12, for this schema: a table with a `learner_id` column and no forced policy is refused."""
    with_learner = [name for name, body in table_bodies().items() if re.search(r"^\s{4}learner_id\s", body, re.M)]
    assert with_learner == ["safety.incidents"]
    for name in with_learner:
        assert f"ALTER TABLE {name} ENABLE ROW LEVEL SECURITY;" in SQL
        assert f"ALTER TABLE {name} FORCE ROW LEVEL SECURITY;" in SQL
        assert re.search(rf"CREATE POLICY \w+ ON {re.escape(name)} ", SQL)
    assert "learner_id = current_setting('app.learner_id', true)" in SQL  # the scope of `progress` and of PLT-P2 S2


# --- the schema in a real database ---------------------------------------------------------------------------------------

POLICY = "INSERT INTO safety.policies (version, prompts) VALUES ('pol-0123456789abcdef', '{}')"
VERDICT = ("INSERT INTO safety.verdicts (id, direction, text_hash, policy_version, kind, checks, approval_ref, at) "
           "VALUES ($1, $2, repeat('a', 64), 'pol-0123456789abcdef', $3, '[]', $4, now())")


@skip_in_mutation_runs
def test_the_migration_applies_twice_creates_the_tables_and_grants_to_the_platforms_roles_with_the_forced_policies(pg_database) -> None:
    async def scenario() -> None:
        connection = await migrated(pg_database)
        try:
            await connection.execute(SQL)  # additive and idempotent: a migrator that runs again changes nothing
            tables = {r["table_name"] for r in await connection.fetch(
                "SELECT table_name FROM information_schema.tables WHERE table_schema = 'safety'")}
            assert tables == {t.removeprefix("safety.") for t in TABLES}
            roles = {r["rolname"] for r in await connection.fetch("SELECT rolname FROM pg_roles WHERE rolname LIKE 'socratic_ai_tutor\\_%'")}
            assert roles == ROLES  # the platform's four, created before the migration (the fixture does what its migrator does)
            can_login = await connection.fetch("SELECT rolname FROM pg_roles WHERE rolname LIKE 'socratic_ai_tutor\\_%' AND rolcanlogin")
            assert not can_login  # the roles are for the deployment to grant to its own logins
            flags = {r["relname"]: (r["relrowsecurity"], r["relforcerowsecurity"]) for r in await connection.fetch(
                "SELECT relname, relrowsecurity, relforcerowsecurity FROM pg_class "
                "WHERE relnamespace = 'safety'::regnamespace AND relkind = 'r'")}
            assert flags == {"policies": (False, False), "verdicts": (False, False), "notifications": (False, False),
                             "incidents": (True, True)}
            policies = {(r["policyname"], r["cmd"]) for r in await connection.fetch(
                "SELECT policyname, cmd FROM pg_policies WHERE schemaname = 'safety' AND tablename = 'incidents'")}
            assert policies == {("by_learner", "ALL"), ("across_learners", "SELECT"), ("purge", "DELETE")}
        finally:
            await connection.close()

    run(scenario())


@skip_in_mutation_runs
@pytest.mark.invariant("SAF-I1", "integration")
def test_the_application_role_cannot_update_or_delete_a_verdict_and_nobody_can_update_one(pg_database) -> None:
    async def scenario() -> None:
        connection = await migrated(pg_database)
        try:
            async with acting_as(connection, "socratic_ai_tutor_app"):
                await connection.execute(POLICY)
                await connection.execute(VERDICT, "v-1", "output", "Allow", None)
                assert await connection.fetchval("SELECT kind FROM safety.verdicts WHERE id = 'v-1'") == "Allow"
                for statement in ("UPDATE safety.verdicts SET kind = 'Block' WHERE id = 'v-1'",
                                  "DELETE FROM safety.verdicts WHERE id = 'v-1'",
                                  "UPDATE safety.policies SET prompts = '[]'", "DELETE FROM safety.policies"):
                    error = await refused(connection, statement)
                    assert isinstance(error, asyncpg.InsufficientPrivilegeError) and "permission denied" in str(error), statement
            # not even a superuser or the owner updates one (the trigger), so no grant that is added later can open it
            error = await refused(connection, "UPDATE safety.verdicts SET kind = 'Block' WHERE id = 'v-1'")
            assert isinstance(error, asyncpg.InsufficientPrivilegeError) and "append-only" in str(error)
            async with acting_as(connection, "socratic_ai_tutor_purge"):  # the purge role deletes (a deleted learner's input verdicts) and only that
                error = await refused(connection, "UPDATE safety.verdicts SET kind = 'Block' WHERE id = 'v-1'")
                assert isinstance(error, asyncpg.InsufficientPrivilegeError) and "permission denied" in str(error)
                error = await refused(connection, VERDICT, "v-2", "output", "Allow", None)
                assert isinstance(error, asyncpg.InsufficientPrivilegeError) and "permission denied" in str(error)
                assert await connection.execute("DELETE FROM safety.verdicts WHERE id = 'v-1'") == "DELETE 1"
            assert await connection.fetchval("SELECT count(*) FROM safety.verdicts") == 0
        finally:
            await connection.close()

    run(scenario())


@skip_in_mutation_runs
@pytest.mark.invariant("SAF-I1", "integration")
def test_a_verdict_row_is_one_the_domain_can_make_and_a_preapproval_is_a_row_only_with_its_approval(pg_database) -> None:
    async def scenario() -> None:
        connection = await migrated(pg_database)
        try:
            await connection.execute(POLICY)
            for number, (direction, kind, approval) in enumerate([
                    ("input", "Allow", None), ("input", "AllowRedacted", None), ("input", "Redirect", None), ("input", "Escalate", None),
                    ("output", "Allow", None), ("output", "Block", None), ("output", "Preapproved", "appr-1")]):
                await connection.execute(VERDICT, f"v-{number}", direction, kind, approval)
            for direction, kind, approval in [
                    ("input", "Block", None), ("input", "Preapproved", "appr-1"),
                    ("output", "Redirect", None), ("output", "Escalate", None), ("output", "AllowRedacted", None),
                    ("output", "Preapproved", None),  # SAF-I1 (c): a pre-approval without an approval is not a row
                    ("output", "Allow", "appr-1"),  # and an approval reference on a verdict that is not one
                    ("sideways", "Allow", None)]:
                error = await refused(connection, VERDICT, "v-x", direction, kind, approval)
                assert isinstance(error, asyncpg.CheckViolationError), (direction, kind, approval)
            insert = ("INSERT INTO safety.verdicts (id, direction, text_hash, policy_version, kind, checks, audience, at) "
                      "VALUES ($1, 'input', $2, $3, 'Allow', '[]', $4, now())")
            for args, expected in [
                    (("v-y", "not-a-hash", "pol-0123456789abcdef", "minor"), asyncpg.CheckViolationError),  # a SHA-256, never the text
                    (("v-z", "a" * 64, "pol-ffffffffffffffff", "minor"), asyncpg.ForeignKeyViolationError),  # to the policy that decided it
                    (("v-w", "a" * 64, "pol-0123456789abcdef", "learner"), asyncpg.CheckViolationError),  # the audience is minor or adult
                    (("v-w", "a" * 64, "pol-0123456789abcdef", "fr"), asyncpg.CheckViolationError),
                    (("v-w", "a" * 64, "pol-0123456789abcdef", None), asyncpg.NotNullViolationError)]:  # and is never left out (SAF-D32)
                assert isinstance(await refused(connection, insert, *args), expected), args
            for audience in ("minor", "adult"):
                await connection.execute(insert, f"v-{audience}", "a" * 64, "pol-0123456789abcdef", audience)
            await connection.execute("INSERT INTO safety.verdicts (id, direction, text_hash, policy_version, kind, checks, at) "
                                     "VALUES ('v-none', 'input', $1, 'pol-0123456789abcdef', 'Allow', '[]', now())", "a" * 64)
            assert await connection.fetchval("SELECT audience FROM safety.verdicts WHERE id = 'v-adult'") == "adult"
            assert await connection.fetchval("SELECT audience FROM safety.verdicts WHERE id = 'v-none'") == "minor"  # missing reads as minor
            error = await refused(connection, VERDICT, "v-0", "output", "Allow", None)  # one id, one verdict
            assert isinstance(error, asyncpg.UniqueViolationError)
            assert isinstance(await refused(connection, "INSERT INTO safety.policies (version, prompts) VALUES ('latest', '{}')"),
                              asyncpg.CheckViolationError)
        finally:
            await connection.close()

    run(scenario())


@skip_in_mutation_runs
@pytest.mark.invariant("SAF-I3", "integration")
@pytest.mark.invariant("SAF-P1", "integration")
def test_the_incident_log_is_one_row_per_event_with_one_row_zero_per_unsafe_response(pg_database) -> None:
    async def scenario() -> None:
        connection = await migrated(pg_database)
        try:
            async with acting_as(connection, "socratic_ai_tutor_app", "learner-1"):
                await connection.execute(OPEN, "inc-1", "evt-1", "learner-1", "{}")
                await connection.execute(APPEND, "inc-1", 1, "RecipientNotified@v1", "{}", "learner-1")
                # SAF-P1 S3: a second incident for the same unsafe response is refused by the table, not by the code
                error = await refused(connection, OPEN, "inc-2", "evt-1", "learner-1", "{}")
                assert isinstance(error, asyncpg.UniqueViolationError) and error.constraint_name == "incidents_one_per_source_event"
                # a writer that read an old version loses: the primary key is the version
                error = await refused(connection, APPEND, "inc-1", 1, "IncidentReviewed@v1", "{}", "learner-1")
                assert isinstance(error, asyncpg.UniqueViolationError) and error.constraint_name == "incidents_pkey"
                error = await refused(connection, OPEN, "inc-1", "evt-9", "learner-1", "{}")
                assert isinstance(error, asyncpg.UniqueViolationError) and error.constraint_name == "incidents_pkey"
                # the shape of the log: row 0 opens it and only row 0 does; only row 0 names the unsafe response
                for statement, args in [
                        (APPEND, ("inc-3", 0, "RecipientNotified@v1", "{}", "learner-1")),  # a log that begins with another event
                        (APPEND, ("inc-3", 1, "IncidentOpened@v1", "{}", "learner-1")),  # an opening in the middle
                        (APPEND, ("inc-3", -1, "RecipientNotified@v1", "{}", "learner-1")),
                        ("INSERT INTO safety.incidents (incident_id, seq, type, data, source_event_id, learner_id) "
                         "VALUES ('inc-3', 1, 'RecipientNotified@v1', '{}', 'evt-3', 'learner-1')", ()),  # a later row naming a cause
                        ("INSERT INTO safety.incidents (incident_id, seq, type, data, learner_id) "
                         "VALUES ('inc-3', 0, 'IncidentOpened@v1', '{}', 'learner-1')", ()),  # an opening without its cause
                ]:
                    assert isinstance(await refused(connection, statement, *args), asyncpg.CheckViolationError), (statement, args)
                # SAF-I3 (c): the application never edits or deletes an incident
                for statement in ("UPDATE safety.incidents SET data = '{\"x\": 1}'", "DELETE FROM safety.incidents"):
                    error = await refused(connection, statement)
                    assert isinstance(error, asyncpg.InsufficientPrivilegeError) and "permission denied" in str(error), statement
            error = await refused(connection, "UPDATE safety.incidents SET data = '{\"x\": 1}'")  # and nobody else does either
            assert isinstance(error, asyncpg.InsufficientPrivilegeError) and "append-only" in str(error)
            error = await refused(connection, "INSERT INTO safety.incidents (incident_id, seq, type, data) "
                                  "VALUES ('inc-1', 2, 'RecipientNotified@v1', '{}')")  # no row without its learner
            assert isinstance(error, asyncpg.NotNullViolationError)
            for learner in ("has space", "", "x" * 101):  # a learner id is the short identifier of every context (a superuser skips the policy)
                error = await refused(connection, APPEND, "inc-1", 2, "RecipientNotified@v1", "{}", learner)
                assert isinstance(error, asyncpg.CheckViolationError)
            assert await connection.fetchval("SELECT count(*) FROM safety.incidents") == 2
        finally:
            await connection.close()

    run(scenario())


@skip_in_mutation_runs
@pytest.mark.invariant("SAF-I3", "integration")
def test_only_the_purge_role_removes_an_incident_and_it_can_do_nothing_else(pg_database) -> None:
    async def scenario() -> None:
        connection = await migrated(pg_database)
        try:
            for learner in ("learner-1", "learner-2"):
                async with acting_as(connection, "socratic_ai_tutor_app", learner):
                    await connection.execute(OPEN, f"inc-{learner[-1]}", f"evt-{learner[-1]}", learner, "{}")
            async with acting_as(connection, "socratic_ai_tutor_purge"):  # no scope: the retention schedule works across learners
                assert await connection.fetchval("SELECT count(*) FROM safety.incidents") == 2
                for statement in ("INSERT INTO safety.incidents (incident_id, seq, type, data, source_event_id, learner_id) "
                                  "VALUES ('inc-9', 0, 'IncidentOpened@v1', '{}', 'evt-9', 'learner-1')",
                                  "UPDATE safety.incidents SET data = '{}'"):
                    error = await refused(connection, statement)
                    assert isinstance(error, asyncpg.InsufficientPrivilegeError) and "permission denied" in str(error), statement
                assert await connection.execute("DELETE FROM safety.incidents WHERE incident_id = 'inc-1'") == "DELETE 1"
                assert await connection.fetchval("SELECT count(*) FROM safety.incidents") == 1
        finally:
            await connection.close()

    run(scenario())


@skip_in_mutation_runs
@pytest.mark.invariant("SAF-P1", "integration")
def test_a_notice_is_one_row_per_incident_and_channel_in_a_known_state(pg_database) -> None:
    async def scenario() -> None:
        connection = await migrated(pg_database)
        notice = ("INSERT INTO safety.notifications (incident_id, channel, recipient_kind, status, attempts, state) "
                  "VALUES ($1, $2, $3, $4, $5, '{}')")
        try:
            async with acting_as(connection, "socratic_ai_tutor_app"):
                await connection.execute(notice, "inc-1", "sms", "guardian", "pending", 0)
                await connection.execute(notice, "inc-1", "email", "guardian", "pending", 0)  # another channel of the same incident
                await connection.execute(notice, "inc-2", "sms", "support", "pending", 0)  # the alert for an adult (SAF-D35)
                error = await refused(connection, notice, "inc-1", "sms", "guardian", "pending", 0)
                assert isinstance(error, asyncpg.UniqueViolationError) and error.constraint_name == "notifications_pkey"
                for channel, kind, status, attempts in [
                        ("fax", "guardian", "pending", 0), ("business_message", "guardian", "pending", 0),  # no such channel any more
                        ("sms", "contact", "pending", 0), ("sms", "learner", "pending", 0),  # a recipient is a guardian or support
                        ("sms", "guardian", "queued", 0), ("sms", "guardian", "pending", -1)]:
                    error = await refused(connection, notice, "inc-3", channel, kind, status, attempts)
                    assert isinstance(error, asyncpg.CheckViolationError), (channel, kind, status, attempts)
                error = await refused(connection, notice, "inc-3", "sms", None, "pending", 0)  # and is never left out
                assert isinstance(error, asyncpg.NotNullViolationError)
                assert await connection.execute("UPDATE safety.notifications SET status = 'sent', attempts = 1 "
                                                "WHERE incident_id = 'inc-1' AND channel = 'sms'") == "UPDATE 1"
                error = await refused(connection, "DELETE FROM safety.notifications")
                assert isinstance(error, asyncpg.InsufficientPrivilegeError) and "permission denied" in str(error)
            async with acting_as(connection, "socratic_ai_tutor_reviewer"):
                assert await connection.fetchval("SELECT count(*) FROM safety.notifications") == 3
                error = await refused(connection, "UPDATE safety.notifications SET status = 'sent'")
                assert isinstance(error, asyncpg.InsufficientPrivilegeError) and "permission denied" in str(error)
        finally:
            await connection.close()

    run(scenario())
