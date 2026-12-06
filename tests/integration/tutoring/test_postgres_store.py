"""The tutoring storage on a real PostgreSQL 16 (specs/001-tutoring T002, T046; invariants A1, A2, TUT-P2 S-P2.2, PLT-P2 S2, FAM-D3): what the
schema itself guarantees to a login that is no superuser, and the lesson's co-transactions with the family context's real learner gate in
one transaction. Skipped where PostgreSQL 16 is not installed. Synthetic data only."""

from __future__ import annotations

import asyncio
import json
from typing import Any

import asyncpg
import pytest

from socratic_ai_tutor.family.contracts import GateDeletionReader, PurgeRefused
from socratic_ai_tutor.family.domain.learner_gate import RequestDeletion, RevokeConsent
from socratic_ai_tutor.safety.contracts import TOPIC, BlockRefused, Escalation
from socratic_ai_tutor.shared.scope import LearnerScope
from socratic_ai_tutor.tutoring.adapters.pg_event_store import PgOutbox, PgSessionStore
from socratic_ai_tutor.tutoring.adapters.purge import PgTutoringPurger, TutoringPurgeTarget
from socratic_ai_tutor.tutoring.application.service import audience_of
from socratic_ai_tutor.tutoring.contracts import decode_event
from socratic_ai_tutor.tutoring.domain import EndReason, Label, ResponseRecorded, Status, rehydrate
from socratic_ai_tutor.tutoring.testing.doubles import CrashInjector, ScriptedLearner, WorkerCrash
from socratic_ai_tutor.tutoring.testing.world import TutoringWorld
from tests.fixtures.family.pg import APP, PURGE, connect_as, login_role
from tests.fixtures.family.world import LEARNER
from tests.fixtures.family.world import World as FamilyWorld
from tests.fixtures.tutoring.pg import PgKit, tutoring_files
from tests.property.tutoring.factories import DISCLOSURE_WORDS, SAYS, validity_plan

SESSION = "session-synthetic-1"
SCOPE = LearnerScope(LEARNER)  # type: ignore[arg-type]
EVENT_SQL = ("INSERT INTO tutoring.events (session_id, version, event_id, cmd_id, cmd_seq, learner_id, type_ref, at, payload) "
             "VALUES ($1, $2, $3, $4, 0, $5, 'SessionPaused@v2', now(), '{}'::jsonb)")


@pytest.fixture
def pg(pg_database: Any):
    kit = PgKit(pg_database)
    yield kit
    kit.close()


async def acting(database: Any, login: str, role: str, learner: str | None, *statements: tuple[str, tuple[Any, ...]]) -> list[Any]:
    """Statements run as `role` (a role the login is a member of) in the scope of `learner`, in one transaction; the results of each."""
    connection = await connect_as(database, login)
    try:
        async with connection.transaction():
            await connection.execute(f"SET LOCAL ROLE {role}")
            if learner is not None:
                await connection.execute("SELECT set_config('app.learner_id', $1, true)", learner)
            return [await connection.fetch(sql, *args) for sql, args in statements]
    finally:
        await connection.close()


def run(coroutine: Any) -> Any:
    return asyncio.run(coroutine)


# --- what the schema itself guarantees -----------------------------------------------------------------------------------------------


def test_the_migration_is_applied_by_the_platforms_migrator_with_the_lint_satisfied(pg: PgKit) -> None:
    assert {f.context for f in tutoring_files()} == {"platform", "family", "tutoring"}
    tables = run(_owner_fetch(pg, "SELECT relname, relrowsecurity, relforcerowsecurity FROM pg_class c JOIN pg_namespace n ON n.oid = c.relnamespace "
                                  "WHERE n.nspname = 'tutoring' AND relkind = 'r' ORDER BY relname"))
    protected = {r["relname"]: (r["relrowsecurity"], r["relforcerowsecurity"]) for r in tables}
    assert protected == {"checkpoints": (True, True), "events": (True, True), "outbox": (False, False), "session_index": (True, True)}


async def _owner_fetch(pg: PgKit, sql: str, *args: Any) -> list[Any]:
    connection = await asyncpg.connect(pg.database.dsn)
    try:
        return await connection.fetch(sql, *args)
    finally:
        await connection.close()


@pytest.mark.invariant("TUT-P2", "integration")
def test_the_database_itself_refuses_a_command_that_is_applied_twice_at_another_version(pg: PgKit) -> None:
    """A2: `(session_id, cmd_id)` is unique on the first event of a command, whatever the application does: a second row of the same
    command at the next version is refused by the database (an unconstrained schema would store the command twice)."""
    login = run(_login(pg))
    run(acting(pg.database, login, APP, LEARNER, (EVENT_SQL, (SESSION, 1, "evt-1", "cmd-1", LEARNER))))
    with pytest.raises(asyncpg.UniqueViolationError):
        run(acting(pg.database, login, APP, LEARNER, (EVENT_SQL, (SESSION, 2, "evt-2", "cmd-1", LEARNER))))
    run(acting(pg.database, login, APP, LEARNER, (EVENT_SQL, (SESSION, 2, "evt-2", "cmd-2", LEARNER))))  # another command at that version is fine
    with pytest.raises(asyncpg.UniqueViolationError):  # nor can a writer that lost the race take the version another one has
        run(acting(pg.database, login, APP, LEARNER, (EVENT_SQL, (SESSION, 2, "evt-3", "cmd-3", LEARNER))))


async def _login(pg: PgKit) -> str:
    owner = await pg.database.connect()
    try:
        return await login_role(owner, APP, PURGE)
    finally:
        await owner.close()


def test_the_log_is_append_only_for_the_application_and_the_purge_deletes_only_what_it_may(pg: PgKit) -> None:
    login = run(_login(pg))
    run(acting(pg.database, login, APP, LEARNER, (EVENT_SQL, (SESSION, 1, "evt-1", "cmd-1", LEARNER))))
    for sql in ("UPDATE tutoring.events SET cmd_id = 'x'", "DELETE FROM tutoring.events"):
        with pytest.raises(asyncpg.InsufficientPrivilegeError):
            run(acting(pg.database, login, APP, LEARNER, (sql, ())))
    [seen] = run(acting(pg.database, login, PURGE, None, ("SELECT count(*) AS n FROM tutoring.events", ())))
    assert seen[0]["n"] == 1  # the purge reads across learners
    with pytest.raises(asyncpg.InsufficientPrivilegeError):
        run(acting(pg.database, login, PURGE, None, (EVENT_SQL, (SESSION, 2, "evt-2", "cmd-2", LEARNER))))  # and writes nothing
    run(acting(pg.database, login, PURGE, None, ("DELETE FROM tutoring.events", ())))
    [seen] = run(acting(pg.database, login, APP, LEARNER, ("SELECT count(*) AS n FROM tutoring.events", ())))
    assert seen[0]["n"] == 0


def test_a_transaction_sees_only_its_own_learners_rows_and_writes_only_for_them(pg: PgKit) -> None:
    login = run(_login(pg))
    run(acting(pg.database, login, APP, LEARNER, (EVENT_SQL, (SESSION, 1, "evt-1", "cmd-1", LEARNER))))
    [mine] = run(acting(pg.database, login, APP, LEARNER, ("SELECT count(*) AS n FROM tutoring.events", ())))
    [theirs] = run(acting(pg.database, login, APP, "learner-synthetic-2", ("SELECT count(*) AS n FROM tutoring.events", ())))
    [none] = run(acting(pg.database, login, APP, None, ("SELECT count(*) AS n FROM tutoring.events", ())))
    assert (mine[0]["n"], theirs[0]["n"], none[0]["n"]) == (1, 0, 0)
    with pytest.raises(asyncpg.PostgresError):  # a row for a learner other than the transaction's is refused
        run(acting(pg.database, login, APP, "learner-synthetic-2", (EVENT_SQL, (SESSION + "-2", 1, "evt-9", "cmd-9", LEARNER))))


def test_a_superuser_is_not_what_the_application_connects_as(pg: PgKit) -> None:
    [row] = run(_owner_fetch(pg, "SELECT rolsuper, rolbypassrls FROM pg_roles WHERE rolname = $1", pg.login))
    assert (row["rolsuper"], row["rolbypassrls"]) == (False, False)  # superusers bypass row-level security: these tests would prove nothing


# --- the lesson with the real learner gate, in one transaction ----------------------------------------------------------------------


class Escalations:
    """`EscalationRecording` over this database: the gate's block and the outbox row of `tutoring.safety`, in the caller's transaction."""

    def __init__(self, gate: Any) -> None:
        self._gate, self._outbox = gate, PgOutbox()

    def record(self, tx: Any, escalation: Escalation) -> None:
        refusal = self._gate.set_safety_block(tx, escalation.learner_id, escalation.event_id)
        if refusal is not None:
            raise BlockRefused(refusal.code)
        self._outbox.add(tx, TOPIC, escalation.to_payload())


def pg_world(pg: PgKit, *, session: str = SESSION, learner: str = LEARNER, crash: CrashInjector | None = None,
             family: FamilyWorld | None = None, prefix: str = "event") -> tuple[FamilyWorld, TutoringWorld]:
    if family is None:
        family = FamilyWorld(storage=pg.storage)
        family.granted_learner(learner)
    world = TutoringWorld(validity_plan(), session_id=session, learner_id=learner, crash=crash, clock=family.clock,
                          store=PgSessionStore(pg.db), gate=family.gates, escalations=Escalations(family.gates), event_prefix=prefix)
    return family, world


def log(world: TutoringWorld) -> tuple[Any, ...]:
    return world.store.read(SCOPE, world.session_id)


@pytest.mark.invariant("TUT-P2", "integration")
def test_a_lesson_starts_and_ends_with_the_gate_in_the_same_transaction(pg: PgKit) -> None:
    family, world = pg_world(pg)
    assert world.start().ok
    lease = family.gate(LEARNER).lease
    assert lease is not None and lease.session_id == SESSION and len(log(world)) == 1
    world.run(ScriptedLearner())  # the tutor opens
    world.run(ScriptedLearner(world.says("u-1", "I want to stop")))
    state = rehydrate(s.event for s in log(world))
    assert state is not None and state.status is Status.ENDED and state.end_reason is EndReason.LEARNER_STOPPED
    assert family.gate(LEARNER).lease is None  # the lease was released by the commit that closed the lesson (FAM-D3)
    topics = run(_owner_fetch(pg, "SELECT topic FROM tutoring.outbox ORDER BY row_id"))
    assert topics[0]["topic"] == "tutoring.lifecycle" and [r["topic"] for r in topics][-1] == "tutoring.lifecycle"


@pytest.mark.invariant("TUT-P2", "integration")
def test_a_start_the_gate_refuses_writes_nothing(pg: PgKit) -> None:
    family, world = pg_world(pg)
    family.command(LEARNER, RevokeConsent())
    refused = world.start()
    assert refused.refusal is not None and refused.refusal.code == "consent-not-granted" and log(world) == ()
    assert run(_owner_fetch(pg, "SELECT count(*) AS n FROM tutoring.session_index"))[0]["n"] == 0


@pytest.mark.invariant("TUT-I10", "integration")
def test_a_disclosure_sets_the_safety_block_and_writes_its_row_in_the_transaction_of_the_event(pg: PgKit) -> None:
    """TUT-I10: the learner gate's safety block is set in the same transaction as the unsafe response and its safety row (FAM-D3, SAF-P1)."""
    family, world = pg_world(pg)
    assert world.start().ok
    world.run(ScriptedLearner())
    world.classifier.default = Label.DISCLOSURE
    world.run(ScriptedLearner(world.says("u-1", DISCLOSURE_WORDS)))
    unsafe = next(s.event_id for s in log(world) if isinstance(s.event, ResponseRecorded))
    assert family.gate(LEARNER).blocks == frozenset({unsafe})
    rows = run(_owner_fetch(pg, "SELECT payload FROM tutoring.outbox WHERE topic = 'tutoring.safety'"))
    assert len(rows) == 1 and json.loads(rows[0]["payload"])["event_id"] == unsafe
    assert audience_of("adult").value == json.loads(rows[0]["payload"])["audience"]
    end = rehydrate(s.event for s in log(world))
    assert end is not None and end.end_reason is EndReason.SAFETY


@pytest.mark.invariant("TUT-P2", "integration")
@pytest.mark.parametrize(("node", "point"), [("commit_response", "after_store"), ("commit_move", "after_store"), ("speak", "before"),
                                             ("call_model", "after_store")])
def test_a_worker_that_dies_over_postgresql_leaves_the_log_it_would_have_left_alive(pg: PgKit, node: str, point: str) -> None:
    def play(world: TutoringWorld) -> list[tuple[str, int]]:
        assert world.start().ok
        learner = ScriptedLearner()
        for _ in range(8):
            try:
                world.run(learner)
                world.run(ScriptedLearner(world.says("u-1", SAYS["c-validity"])))
                break
            except WorkerCrash:
                continue
        return [(type(s.event).__name__, s.version) for s in log(world)]

    _, alive = pg_world(pg)
    expected = play(alive)
    pg.reset()  # the same database, emptied: the second lesson is the one that dies
    pg.storage.reset()
    family, crashed = pg_world(pg, crash=CrashInjector(node, point))
    assert play(crashed) == expected and crashed.runner.crash is not None
    assert family.gate(LEARNER).lease is None  # it ran to the end: the close released the lease


def test_the_scope_is_set_in_every_transaction_so_that_the_gate_does_not_fail_closed(pg: PgKit) -> None:
    family, _ = pg_world(pg)
    with pg.db.begin() as tx:  # a transaction in no scope
        refused = family.gates.acquire_for_start(tx, LEARNER, SESSION, 720)
        assert getattr(refused, "code", None) == "unknown-learner"
    with pg.db.begin(scope=SCOPE) as tx:
        assert not hasattr(family.gates.acquire_for_start(tx, LEARNER, SESSION, 720), "code")


def test_a_row_whose_schema_the_codec_cannot_read_is_an_error_that_carries_no_word_of_the_lesson(pg: PgKit) -> None:
    login = run(_login(pg))
    run(acting(pg.database, login, APP, LEARNER, (EVENT_SQL.replace("@v2", "@v1"), (SESSION, 1, "evt-1", "cmd-1", LEARNER))))
    with pytest.raises(RuntimeError, match="^the store holds an event that the codec cannot read$"):
        PgSessionStore(pg.db).read(SCOPE, SESSION)
    assert decode_event is not None


# --- the deletion manifest's entry (T097, FAM-D10): the purge role deletes a deleted learner's rows and nothing else ---------------------------

SIBLING = "learner-synthetic-2"
COUNTS = ("SELECT (SELECT count(*) FROM tutoring.events WHERE learner_id = $1) AS events, "
          "(SELECT count(*) FROM tutoring.session_index WHERE learner_id = $1) AS sessions, "
          ""
          "(SELECT count(*) FROM tutoring.outbox WHERE payload::text LIKE '%' || $1 || '%') AS outbox")


async def counts(pg: PgKit, learner: str) -> tuple[int, ...]:
    """What the owner (who sees every row; a superuser is the only way to count across learners) finds of a learner, table by table."""
    row = (await _owner_fetch(pg, COUNTS, learner))[0]
    return (row["events"], row["sessions"], row["outbox"])


def with_two_learners(pg: PgKit) -> tuple[FamilyWorld, TutoringWorld]:
    family, world = pg_world(pg)
    family.granted_learner(SIBLING)
    _, sibling = pg_world(pg, session="session-synthetic-2", learner=SIBLING, family=family, prefix="sibling")
    sibling.escalations = world.escalations
    assert world.start().ok and sibling.start().ok
    return family, world


def purge_target(pg: PgKit, family: FamilyWorld) -> TutoringPurgeTarget:
    return TutoringPurgeTarget(GateDeletionReader(family.gates, lambda learner: family.begin(30, learner)), PgTutoringPurger(pg.db))


@pytest.mark.invariant("FAM-P1", "integration")
def test_the_purge_role_deletes_a_deleted_learners_lessons_from_every_table_and_only_hers(pg: PgKit) -> None:
    family, _ = with_two_learners(pg)
    sibling = run(counts(pg, SIBLING))
    assert all(n > 0 for n in run(counts(pg, LEARNER))) and all(n > 0 for n in sibling)
    family.command(LEARNER, RequestDeletion())
    purge_target(pg, family).purge(LEARNER)
    assert run(counts(pg, LEARNER)) == (0, 0, 0)
    assert run(counts(pg, SIBLING)) == sibling
    purge_target(pg, family).purge(LEARNER)  # idempotent
    assert run(counts(pg, SIBLING)) == sibling


@pytest.mark.invariant("FAM-P1", "integration")
def test_a_purge_on_any_other_word_than_deleted_deletes_nothing(pg: PgKit) -> None:
    family, _ = with_two_learners(pg)
    before = (run(counts(pg, LEARNER)), run(counts(pg, SIBLING)))
    with pytest.raises(PurgeRefused, match="^not_deleted$"):
        purge_target(pg, family).purge(LEARNER)  # granted
    family.command(LEARNER, RevokeConsent())
    with pytest.raises(PurgeRefused, match="^not_deleted$"):
        purge_target(pg, family).purge(LEARNER)  # revoked: a revocation removes none of the data
    assert (run(counts(pg, LEARNER)), run(counts(pg, SIBLING))) == before


@pytest.mark.invariant("FAM-P1", "integration")
def test_the_purge_is_one_transaction_and_the_application_role_cannot_delete_the_outbox(pg: PgKit) -> None:
    login = run(_login(pg))
    with pytest.raises(asyncpg.InsufficientPrivilegeError):
        run(acting(pg.database, login, APP, LEARNER, ("DELETE FROM tutoring.outbox", ())))
    family, _ = with_two_learners(pg)
    family.command(LEARNER, RequestDeletion())
    failing = PgTutoringPurger(pg.db, role="socratic_ai_tutor_app")  # a role that may not delete: the first statement fails, nothing is deleted
    before = run(counts(pg, LEARNER))
    with pytest.raises(asyncpg.PostgresError):
        failing.purge_learner(LEARNER)
    assert run(counts(pg, LEARNER)) == before
