"""The safety tables with data, against a real PostgreSQL 16 (the throwaway server of `tests/pg.py`; skipped where it is not installed).

SAF-I3: an incident's change log goes through `jsonb` and back to the same state, and two writers at one version never both win.
SAF-P1 (b): the table makes one incident of an unsafe response however many consumers deliver it at once, and one winner of a
compare-and-set on a notice. PLT-P2 S2 (SAF-D22): row-level security on the incident log, by role. The PostgreSQL adapters that
will do these things (T040) are not built; these are the facts they will stand on.
"""

from __future__ import annotations

import asyncio
import json
from datetime import timedelta

import asyncpg
import pytest

from socratic_ai_tutor.safety.adapters.memory import InMemoryIncidents, InMemoryVerdicts
from socratic_ai_tutor.safety.application.incidents import IncidentConsumer, IncidentService, ReviewService
from socratic_ai_tutor.safety.contracts import Escalation
from socratic_ai_tutor.safety.domain.categories import Channel, Severity
from socratic_ai_tutor.safety.domain.categories import EscalationCategory as E
from socratic_ai_tutor.safety.domain.incident import AckParty, IncidentStatus, MarkNotified, RecordAcknowledgement, fold
from socratic_ai_tutor.safety.domain.incident_log import decode_event, encode_event
from socratic_ai_tutor.shared.result import Ok
from tests.integration.safety.harness import new_clock, new_ids
from tests.integration.safety.pg_support import (
    APPEND,
    OPEN,
    acting_as,
    connect_as,
    login_role,
    migrated,
    refused,
    run,
    skip_in_mutation_runs,
    wait_until_blocked,
)

NOTE = "read the notice and the transcript \u2014 a follow-up call is needed (caf\u00e9)"
STORED = "SELECT incident_id, seq FROM safety.incidents ORDER BY incident_id, seq"


def jsonb(data: object) -> str:
    return json.dumps(data, ensure_ascii=False)


# --- SAF-I3: the stored form ------------------------------------------------------------------------------------------


@skip_in_mutation_runs
@pytest.mark.invariant("SAF-I3", "integration")
def test_an_incident_log_goes_through_jsonb_and_a_new_connection_and_folds_to_the_same_state(pg_database) -> None:
    clock, repo = new_clock(), InMemoryIncidents()
    service = IncidentService(repo)
    consumer = IncidentConsumer(incidents=repo, verdicts=InMemoryVerdicts(), ids=new_ids("inc"), clock=clock)
    review = ReviewService(service, clock)
    consumer.handle(Escalation("sess-1", "learner-1", "evt-1", "v-1", E.SELF_HARM).to_payload())
    service.execute("inc-1", MarkNotified(Channel.EMAIL, clock.now()))
    service.execute("inc-1", RecordAcknowledgement(clock.now() + timedelta(minutes=2), AckParty.GUARDIAN))
    clock.advance(3600)
    review.review("inc-1", "reviewer-1", NOTE)
    clock.advance(60)
    review.close("inc-1")
    expected = service.get("inc-1")
    assert expected is not None and expected.status is IncidentStatus.CLOSED and expected.version == 5

    async def scenario() -> None:
        owner = await migrated(pg_database)
        try:
            async with acting_as(owner, "socratic_ai_tutor_app", "learner-1"):  # the writer: one row per event, in the learner's scope
                for seq, event in enumerate(repo.load("inc-1")):
                    type_ref, data = encode_event(event)
                    if seq == 0:
                        await owner.execute(OPEN, "inc-1", "evt-1", "learner-1", jsonb(data))
                    else:
                        await owner.execute(APPEND, "inc-1", seq, type_ref, jsonb(data), "learner-1")
            reader = await pg_database.connect()  # a restart: another connection, another process's view
            try:
                async with acting_as(reader, "socratic_ai_tutor_reviewer"):
                    rows = await reader.fetch("SELECT type, data FROM safety.incidents WHERE incident_id = 'inc-1' ORDER BY seq")
            finally:
                await reader.close()
            assert [r["type"] for r in rows] == [
                "IncidentOpened@v1", "RecipientNotified@v1", "AcknowledgementRecorded@v1", "IncidentReviewed@v1", "IncidentClosed@v1"]
            decoded = [decode_event(r["type"], json.loads(r["data"])) for r in rows]
            assert all(isinstance(d, Ok) for d in decoded)
            assert fold(d.value for d in decoded) == expected  # type: ignore[union-attr]
            assert NOTE in rows[3]["data"] and expected.severity is Severity.CRITICAL  # non-ASCII text stays as written in the database
        finally:
            await owner.close()

    run(scenario())


@skip_in_mutation_runs
@pytest.mark.invariant("SAF-I3", "integration")
@pytest.mark.parametrize("first_commits", [True, False])
def test_two_writers_at_the_same_version_of_an_incident_never_both_win(pg_database, first_commits: bool) -> None:
    """The primary key is the version: the second writer waits for the first and loses if it commits, wins if it rolls back."""

    async def scenario() -> None:
        owner = await migrated(pg_database)
        first, second, watcher = await pg_database.connect(), await pg_database.connect(), await pg_database.connect()
        try:
            async with acting_as(owner, "socratic_ai_tutor_app", "learner-1"):
                await owner.execute(OPEN, "inc-1", "evt-1", "learner-1", "{}")

            async def second_writer() -> str:
                try:
                    async with acting_as(second, "socratic_ai_tutor_app", "learner-1"):
                        await second.execute(APPEND, "inc-1", 1, "IncidentReviewed@v1", jsonb({"writer": "second"}), "learner-1")
                    return "won"
                except asyncpg.UniqueViolationError:
                    return "lost"

            outcome = None
            try:
                async with acting_as(first, "socratic_ai_tutor_app", "learner-1"):
                    await first.execute(APPEND, "inc-1", 1, "RecipientNotified@v1", jsonb({"writer": "first"}), "learner-1")
                    waiting = asyncio.create_task(second_writer())
                    await wait_until_blocked(watcher)  # the second writer read the same version and is stuck behind the first
                    assert not waiting.done()
                    if not first_commits:
                        raise _GiveUp
            except _GiveUp:
                pass
            outcome = await waiting
            assert outcome == ("lost" if first_commits else "won")
            rows = await owner.fetch("SELECT seq, data FROM safety.incidents WHERE incident_id = 'inc-1' ORDER BY seq")
            assert [r["seq"] for r in rows] == [0, 1]
            assert json.loads(rows[1]["data"]) == {"writer": "first" if first_commits else "second"}
        finally:
            for connection in (first, second, watcher, owner):
                await connection.close()

    run(scenario())


class _GiveUp(Exception):
    """The first writer's transaction is abandoned, as a crashed worker's is."""


# --- SAF-P1 (b): many consumers, one incident; many notifiers, one winner ---------------------------------------------


@skip_in_mutation_runs
@pytest.mark.invariant("SAF-P1", "integration")
def test_an_unsafe_response_delivered_to_many_consumers_at_once_opens_one_incident(pg_database) -> None:
    consumers = 8

    async def scenario() -> None:
        owner = await migrated(pg_database)
        connections = [await pg_database.connect() for _ in range(consumers)]
        barrier = asyncio.Barrier(consumers)

        async def deliver(number: int, connection: asyncpg.Connection) -> str:
            await barrier.wait()
            try:
                async with acting_as(connection, "socratic_ai_tutor_app", "learner-1"):
                    await connection.execute(OPEN, f"inc-{number}", "evt-1", "learner-1", "{}")
                return "opened"
            except asyncpg.UniqueViolationError as lost:
                return str(lost.constraint_name)

        try:
            results = await asyncio.gather(*(deliver(n, c) for n, c in enumerate(connections)))
            assert sorted(results) == ["incidents_one_per_source_event"] * (consumers - 1) + ["opened"]
            assert await owner.fetchval("SELECT count(*) FROM safety.incidents WHERE source_event_id = 'evt-1'") == 1
        finally:
            for connection in (*connections, owner):
                await connection.close()

    run(scenario())


@skip_in_mutation_runs
@pytest.mark.invariant("SAF-P1", "integration")
def test_many_notifiers_ensuring_and_claiming_one_notice_leave_one_row_and_one_claim(pg_database) -> None:
    """`ensure` is `INSERT ... ON CONFLICT DO NOTHING` and `replace(expected, new)` is a compare-and-set on the notice's state."""
    workers = 6
    ensure = ("INSERT INTO safety.notifications (incident_id, channel, recipient_kind, status, attempts, state) "
              "VALUES ('inc-1', 'email', 'support', 'pending', 0, $1::jsonb) ON CONFLICT (incident_id, channel) DO NOTHING")
    claim = ("UPDATE safety.notifications SET attempts = attempts + 1, state = $1::jsonb "
             "WHERE incident_id = 'inc-1' AND channel = 'email' AND state = $2::jsonb")

    async def scenario() -> None:
        owner = await migrated(pg_database)
        connections = [await pg_database.connect() for _ in range(workers)]
        barrier = asyncio.Barrier(workers)

        async def together(connection: asyncpg.Connection, statement: str, *args: str) -> str:
            """The statement of one notifier, started when every notifier is ready."""
            await barrier.wait()
            async with acting_as(connection, "socratic_ai_tutor_notifier"):
                return str(await connection.execute(statement, *args))

        try:
            created = await asyncio.gather(*(together(c, ensure, jsonb({"attempts": 0})) for c in connections))
            assert sorted(created) == ["INSERT 0 0"] * (workers - 1) + ["INSERT 0 1"]
            claimed = await asyncio.gather(*(together(c, claim, jsonb({"attempts": 1, "worker": n}), jsonb({"attempts": 0}))
                                             for n, c in enumerate(connections)))
            assert sorted(claimed) == ["UPDATE 0"] * (workers - 1) + ["UPDATE 1"]  # one worker holds the attempt
            row = await owner.fetchrow("SELECT attempts, recipient_kind, state FROM safety.notifications")
            assert row["attempts"] == 1 and json.loads(row["state"])["attempts"] == 1
            assert row["recipient_kind"] == "support"  # who it is for is not changed by an attempt (SAF-D35)
        finally:
            for connection in (*connections, owner):
                await connection.close()

    run(scenario())


# --- PLT-P2 S2 (SAF-D22): row-level security on the incident log -------------------------------------------------------


async def seed(owner: asyncpg.Connection) -> None:
    """Two learners' incidents, written by the superuser (who skips the policy): learner-1 has two rows, learner-2 one."""
    await owner.execute(OPEN, "inc-1", "evt-1", "learner-1", "{}")
    await owner.execute(APPEND, "inc-1", 1, "RecipientNotified@v1", "{}", "learner-1")
    await owner.execute(OPEN, "inc-2", "evt-2", "learner-2", "{}")


async def rows_seen(connection: asyncpg.Connection, learner: str | None) -> list[tuple[str, int]]:
    async with connection.transaction():
        if learner is not None:
            await connection.execute("SELECT set_config('app.learner_id', $1, true)", learner)
        return [(r["incident_id"], r["seq"]) for r in await connection.fetch(STORED)]


@skip_in_mutation_runs
def test_a_transaction_of_the_application_role_sees_and_writes_only_the_learner_it_names(pg_database) -> None:
    async def scenario() -> None:
        owner = await migrated(pg_database)
        app = await connect_as(pg_database, await login_role(owner, "socratic_ai_tutor_app"))
        try:
            await seed(owner)
            assert await rows_seen(app, None) == []  # no scope, no rows
            assert await rows_seen(app, "learner-1") == [("inc-1", 0), ("inc-1", 1)]
            assert await rows_seen(app, "learner-2") == [("inc-2", 0)]
            assert await rows_seen(app, "learner-3") == []
            assert await rows_seen(app, None) == []  # a scope ends with its transaction
            async with app.transaction():
                await app.execute("SELECT set_config('app.learner_id', 'learner-1', true)")
                assert await app.fetch("SELECT * FROM safety.incidents WHERE incident_id = 'inc-2'") == []  # knowing an id is no key
                error = await refused(app, APPEND, "inc-1", 2, "RecipientNotified@v1", "{}", "learner-2")  # a row of another learner
                assert isinstance(error, asyncpg.InsufficientPrivilegeError) and "row-level security" in str(error)
                error = await refused(app, OPEN, "inc-3", "evt-3", "learner-2", "{}")
                assert isinstance(error, asyncpg.InsufficientPrivilegeError) and "row-level security" in str(error)
                await app.execute(APPEND, "inc-1", 2, "AcknowledgementRecorded@v1", "{}", "learner-1")  # its own rows are its to write
                for statement in ("UPDATE safety.incidents SET data = '{}'", "DELETE FROM safety.incidents"):
                    error = await refused(app, statement)
                    assert isinstance(error, asyncpg.InsufficientPrivilegeError) and "permission denied" in str(error), statement
            async with app.transaction():  # an unscoped transaction cannot write at all
                error = await refused(app, APPEND, "inc-1", 3, "RecipientNotified@v1", "{}", "learner-1")
                assert isinstance(error, asyncpg.InsufficientPrivilegeError) and "row-level security" in str(error)
            assert await rows_seen(app, "learner-1") == [("inc-1", 0), ("inc-1", 1), ("inc-1", 2)]
        finally:
            await app.close()
            await owner.close()

    run(scenario())


@skip_in_mutation_runs
@pytest.mark.parametrize("role", ["socratic_ai_tutor_notifier", "socratic_ai_tutor_reviewer"])
def test_the_notifier_and_the_reviewer_read_every_learners_incidents_but_write_only_in_one_learners_scope(pg_database, role: str) -> None:
    async def scenario() -> None:
        owner = await migrated(pg_database)
        worker = await connect_as(pg_database, await login_role(owner, role))
        try:
            await seed(owner)
            # the reviewer's queue and the notifier's loop span learners
            assert await rows_seen(worker, None) == [("inc-1", 0), ("inc-1", 1), ("inc-2", 0)]
            assert await rows_seen(worker, "learner-2") == [("inc-1", 0), ("inc-1", 1), ("inc-2", 0)]
            async with worker.transaction():
                await worker.execute("SELECT set_config('app.learner_id', 'learner-1', true)")
                error = await refused(worker, APPEND, "inc-2", 1, "RecipientNotified@v1", "{}", "learner-2")  # not another learner's event
                assert isinstance(error, asyncpg.InsufficientPrivilegeError) and "row-level security" in str(error)
                await worker.execute(APPEND, "inc-1", 2, "IncidentReviewed@v1", "{}", "learner-1")
                for statement in ("UPDATE safety.incidents SET data = '{}'", "DELETE FROM safety.incidents"):
                    error = await refused(worker, statement)
                    assert isinstance(error, asyncpg.InsufficientPrivilegeError) and "permission denied" in str(error), statement
            async with worker.transaction():
                error = await refused(worker, APPEND, "inc-1", 3, "RecipientNotified@v1", "{}", "learner-1")  # a sweep is read-only
                assert isinstance(error, asyncpg.InsufficientPrivilegeError) and "row-level security" in str(error)
        finally:
            await worker.close()
            await owner.close()

    run(scenario())


@skip_in_mutation_runs
def test_the_purge_role_sees_and_deletes_across_learners_and_writes_nothing(pg_database) -> None:
    async def scenario() -> None:
        owner = await migrated(pg_database)
        purge = await connect_as(pg_database, await login_role(owner, "socratic_ai_tutor_purge"))
        try:
            await seed(owner)
            assert await rows_seen(purge, None) == [("inc-1", 0), ("inc-1", 1), ("inc-2", 0)]
            async with purge.transaction():
                await purge.execute("SELECT set_config('app.learner_id', 'learner-1', true)")
                for statement in ("UPDATE safety.incidents SET data = '{}'",):
                    error = await refused(purge, statement)
                    assert isinstance(error, asyncpg.InsufficientPrivilegeError) and "permission denied" in str(error)
                error = await refused(purge, APPEND, "inc-1", 2, "RecipientNotified@v1", "{}", "learner-1")
                assert isinstance(error, asyncpg.InsufficientPrivilegeError) and "permission denied" in str(error)
                deleted = await purge.execute("DELETE FROM safety.incidents WHERE incident_id = 'inc-2'")  # another learner's, by retention
                assert deleted == "DELETE 1"
            assert await rows_seen(purge, None) == [("inc-1", 0), ("inc-1", 1)]
        finally:
            await purge.close()
            await owner.close()

    run(scenario())


@skip_in_mutation_runs
def test_forced_row_level_security_binds_the_table_owner_and_a_role_without_a_policy_sees_nothing(pg_database) -> None:
    async def scenario() -> None:
        owner = await migrated(pg_database)
        schema_owner, outsider = await login_role(owner), await login_role(owner)
        await owner.execute(f"ALTER TABLE safety.incidents OWNER TO {schema_owner}; "
                            f"GRANT USAGE ON SCHEMA safety TO {schema_owner}, {outsider}; "
                            f"GRANT SELECT, INSERT ON safety.incidents TO {outsider}")
        as_owner, as_outsider = await connect_as(pg_database, schema_owner), await connect_as(pg_database, outsider)
        try:
            await seed(owner)
            assert await rows_seen(as_owner, None) == [] and await rows_seen(as_owner, "learner-1") == []  # forced: the owner has no policy
            await owner.execute("ALTER TABLE safety.incidents NO FORCE ROW LEVEL SECURITY")
            assert len(await rows_seen(as_owner, None)) == 3  # what an unforced table does, so the line above is a test of FORCE
            await owner.execute("ALTER TABLE safety.incidents FORCE ROW LEVEL SECURITY")
            assert await rows_seen(as_owner, None) == []
            # granted, but no policy names it
            assert await rows_seen(as_outsider, None) == [] and await rows_seen(as_outsider, "learner-1") == []
            async with as_outsider.transaction():
                await as_outsider.execute("SELECT set_config('app.learner_id', 'learner-1', true)")
                error = await refused(as_outsider, APPEND, "inc-1", 2, "RecipientNotified@v1", "{}", "learner-1")
                assert isinstance(error, asyncpg.InsufficientPrivilegeError) and "row-level security" in str(error)
        finally:
            await as_owner.close()
            await as_outsider.close()
            await owner.close()

    run(scenario())
