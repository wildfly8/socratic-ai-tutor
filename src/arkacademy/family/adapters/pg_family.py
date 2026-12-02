"""The PostgreSQL implementation of the family context's storage ports (specs/004-family plan.md, FAM-D17; T040).

It satisfies the same tests as `adapters/memory.py`. The ports are synchronous (the gate's co-transactions are called from
`001`'s transactions), asyncpg is not: a `PgDatabase` runs an event loop in a thread of its own and every call waits for its
coroutine, so that any number of threads can each hold a transaction. A `PgTx` is one connection in one transaction
(READ COMMITTED); the gate row is read `FOR SHARE` or `FOR UPDATE` (`NOWAIT` for a transaction that will not wait) and written
by the transaction that holds it `FOR UPDATE`, which is what FAM-P1's proof assumes (A2). The `Tx` handle also gives the
platform's own repositories (`001`'s event store) the same connection, so that the gate and `SessionStarted` commit together.

Every transaction runs as a database role and in a scope (FAM-D18): `SET LOCAL ROLE` (the application's `arkacademy_app`
unless the job works across children), then `set_config('app.child_id' or 'app.guardian_id', ..., true)` from the scope
object, which is what the forced row-level security of `migrations/0001_family.sql` reads. The connecting login is a
member of the roles it may take and is no superuser: a superuser ignores row-level security. A transaction with no scope sees
no child's row.

The processor registry is `009-platform`'s and is not here. Synthetic data only in the tests; the connection string is
the caller's and never logged.
"""

from __future__ import annotations

import asyncio
import concurrent.futures
import json
import threading
from collections.abc import Awaitable, Callable
from pathlib import Path
from typing import Any, TypeVar

import asyncpg
from asyncpg import exceptions as pg_errors

from arkacademy.family.application.identity import APP_ROLE, ROLES
from arkacademy.family.application.ports import (
    ConsentRecord,
    OutboxRow,
    PurgeJob,
    ReconsentRequest,
)
from arkacademy.family.contracts import Entitlement, Tx
from arkacademy.family.domain.child_gate import ChildGate, Consent, Lease, LeaseKind, LedgerDay
from arkacademy.family.domain.household import ChildProfile, Guardian, Household
from arkacademy.shared.childdata import GuardianContact, Interests, Nickname
from arkacademy.shared.scope import GuardianScope, LearnerScope, require_child_scope

from . import codec
from .locks import LockModeError, LockTimeout

T = TypeVar("T")
MIGRATIONS = tuple(sorted((Path(__file__).resolve().parent / "migrations").glob("*.sql")))  # the platform migrator applies them
TABLES = ("gate_log", "gate_ledger", "consent_records", "outbox", "purge_done", "purge_jobs", "entitlements",
          "reconsent_requests", "children", "guardians", "households", "child_gate")


async def _init(connection: asyncpg.Connection) -> None:
    await connection.set_type_codec("jsonb", encoder=json.dumps, decoder=json.loads, schema="pg_catalog")


def scope_setting(scope: LearnerScope | GuardianScope) -> tuple[str, str]:
    """The transaction-local setting the policies read for `scope` (009-platform `domain.scoped.scope_setting`, PLT-P2 A3)."""
    if isinstance(scope, LearnerScope):
        return "app.child_id", scope.child_id
    if isinstance(scope, GuardianScope):
        return "app.guardian_id", scope.guardian_id
    raise TypeError("a scope is a LearnerScope or a GuardianScope")


class PgDatabase:
    """A pool of connections behind synchronous calls. A transaction takes `default_role` unless it names another of the
    context's roles (None: no `SET ROLE`, for the owner's pool that sets up and empties a test database)."""

    def __init__(self, dsn: str, *, pool_size: int = 16, default_role: str | None = APP_ROLE) -> None:
        self._default_role = default_role
        self._loop = asyncio.new_event_loop()
        self._thread = threading.Thread(target=self._loop.run_forever, name="family-postgres", daemon=True)
        self._thread.start()
        self.commit_lock = threading.RLock()  # commits of this process are ordered: the sequence is the commit order
        self.commit_seq = 0
        self._next_tx = 0
        self._tx_lock = threading.Lock()
        self._pool: asyncpg.Pool = self.run(self._create_pool(dsn, pool_size))  # created on the loop it will be used on

    @staticmethod
    async def _create_pool(dsn: str, pool_size: int) -> asyncpg.Pool:
        return await asyncpg.create_pool(dsn, min_size=1, max_size=pool_size, init=_init)

    def run(self, awaitable: Awaitable[T]) -> T:
        """Waits for an awaitable on the loop thread (asyncpg hands out some that are not coroutines)."""

        async def wait() -> T:
            return await awaitable

        return asyncio.run_coroutine_threadsafe(wait(), self._loop).result()

    def begin(self, lock_timeout_s: float | None = None, *, scope: LearnerScope | GuardianScope | None = None,
              role: str | None = None) -> PgTx:
        if scope is not None:
            require_child_scope(scope)  # an operator's or a class's scope reaches no row of this context (FAM-D31)
        with self._tx_lock:
            self._next_tx += 1
            tx_id = f"tx-{self._next_tx}"
        return PgTx(self, tx_id, lock_timeout_s, scope, self._default_role if role is None else role)

    def script(self, sql: str) -> None:
        """Runs a script as the connecting login, outside any role or scope: only the owner's pool does (`PgStorage.reset`)."""
        self.run(self._pool.execute(sql))

    def close(self) -> None:
        """Closes the pool, waiting for the connections that are out for a few seconds and then cutting them: a transaction that
        was never ended must not keep a process from ending."""
        try:
            asyncio.run_coroutine_threadsafe(self._pool.close(), self._loop).result(10)
        except concurrent.futures.TimeoutError:
            self._loop.call_soon_threadsafe(self._pool.terminate)
        self._loop.call_soon_threadsafe(self._loop.stop)
        self._thread.join(10)


class PgTx:
    def __init__(self, db: PgDatabase, tx_id: str, lock_timeout_s: float | None,
                 scope: LearnerScope | GuardianScope | None = None, role: str | None = APP_ROLE) -> None:
        if role is not None and role not in ROLES:
            raise ValueError("a transaction runs as one of the context's roles")
        self._db = db
        self._tx_id = tx_id
        self._open = True
        self._callbacks: list[Callable[[int], None]] = []
        self.commit_seq: int | None = None
        self.nowait = lock_timeout_s == 0
        self.exclusive: set[str] = set()  # the children whose gate row this transaction holds FOR UPDATE
        self.logged: dict[str, int] = {}  # how many events of a child's log this transaction has seen stored
        self._connection: asyncpg.Connection = db.run(db._pool.acquire())
        self._transaction = self._connection.transaction()
        try:
            db.run(self._transaction.start())
            if role is not None:  # the name comes from the fixed set above
                db.run(self._connection.execute(f"SET LOCAL ROLE {role}"))
            if scope is not None:
                name, value = scope_setting(scope)
                db.run(self._connection.execute("SELECT set_config($1, $2, true)", name, value))
            if lock_timeout_s is not None:
                milliseconds = max(1, int(lock_timeout_s * 1000))  # a wait of 0 is `NOWAIT` on the rows and 1 ms elsewhere
                db.run(self._connection.execute(f"SET LOCAL lock_timeout = '{milliseconds}ms'"))
        except BaseException:
            self._release()
            raise

    @property
    def tx_id(self) -> str:
        return self._tx_id

    @property
    def is_open(self) -> bool:
        return self._open

    def use_scope(self, scope: LearnerScope) -> None:
        """Moves the transaction to another child's scope: the database shows that child's rows and no other's; the row locks
        already taken stay until the transaction ends (a class row that names several children, FAM-D29)."""
        if not self._open:
            raise RuntimeError("the transaction has ended")
        name, value = scope_setting(scope)
        self._db.run(self._connection.execute("SELECT set_config($1, $2, true)", name, value))

    # --- SQL, for this context's repositories and for the platform's own in the same transaction -------------------------

    def _call(self, method: str, sql: str, args: tuple[Any, ...]) -> Any:
        if not self._open:
            raise RuntimeError("the transaction has ended")
        try:
            return self._db.run(getattr(self._connection, method)(sql, *args))
        except pg_errors.LockNotAvailableError:
            raise LockTimeout("a lock was not granted in time") from None

    def execute(self, sql: str, *args: Any) -> str:
        return self._call("execute", sql, args)

    def fetch(self, sql: str, *args: Any) -> list[asyncpg.Record]:
        return self._call("fetch", sql, args)

    def fetchrow(self, sql: str, *args: Any) -> asyncpg.Record | None:
        return self._call("fetchrow", sql, args)

    def fetchval(self, sql: str, *args: Any) -> Any:
        return self._call("fetchval", sql, args)

    # --- the end -------------------------------------------------------------------------------------------------------

    def after_commit(self, callback: Callable[[int], None]) -> None:
        if not self._open:
            raise RuntimeError("the transaction has ended")
        self._callbacks.append(callback)

    def commit(self) -> None:
        if not self._open:
            raise RuntimeError("the transaction has ended")
        try:
            with self._db.commit_lock:
                self._db.run(self._transaction.commit())
                self._db.commit_seq += 1
                seq = self._db.commit_seq
                self._open = False
                self.commit_seq = seq
                for callback in self._callbacks:
                    callback(seq)
        finally:
            if self._open:  # the COMMIT itself failed: nothing was committed
                self._open = False
                try:
                    self._db.run(self._transaction.rollback())
                except Exception:  # noqa: BLE001
                    pass
            self._release()

    def rollback(self) -> None:
        if not self._open:
            return
        self._open = False
        try:
            self._db.run(self._transaction.rollback())
        finally:
            self._release()

    def _release(self) -> None:
        connection, self._connection = self._connection, None  # type: ignore[assignment]
        if connection is not None:
            self._db.run(self._db._pool.release(connection))

    def __enter__(self) -> PgTx:
        return self

    def __exit__(self, exc_type: Any, exc: Any, tb: Any) -> None:
        if not self._open:
            return
        if exc_type is None:
            self.commit()
        else:
            self.rollback()


def _pg(tx: Tx) -> PgTx:
    if not isinstance(tx, PgTx):
        raise TypeError("these repositories work inside a transaction of the PostgreSQL database")
    return tx


# --- the gate ---------------------------------------------------------------------------------------------------------------

_GATE_COLUMNS = ("child_id, consent, scopes, vpc_ref, disclosure, epoch, blocks, lease_session, lease_day, lease_reserved_s, "
                 "lease_epoch, limit_setting_s, lease_kind, class_limit_setting_s")


def _gate_values(gate: ChildGate) -> list[Any]:
    lease = gate.lease
    return [gate.child_id, gate.consent.value, sorted(gate.scopes), gate.vpc_ref, sorted(gate.disclosure), gate.epoch,
            sorted(gate.blocks), None if lease is None else lease.session_id, None if lease is None else lease.day,
            None if lease is None else lease.reserved_s, None if lease is None else lease.consent_epoch, gate.limit_setting_s,
            None if lease is None else lease.kind.value, gate.class_limit_setting_s]


class PgGateRows:
    def __init__(self, db: PgDatabase) -> None:
        self._db = db

    def _load(self, t: PgTx, row: asyncpg.Record) -> ChildGate:
        child_id = row["child_id"]
        ledger = tuple(LedgerDay(r["day"], r["limit_s"], r["used_s"], r["class_limit_s"], r["class_used_s"]) for r in t.fetch(
            "SELECT day, limit_s, used_s, class_limit_s, class_used_s FROM family.gate_ledger WHERE child_id = $1 ORDER BY day",
            child_id))
        log = tuple(codec.decode_event(r["event_type"], r["version"], r["data"]) for r in t.fetch(
            "SELECT event_type, version, data FROM family.gate_log WHERE child_id = $1 ORDER BY seq", child_id))
        t.logged[child_id] = len(log)
        lease = None
        if row["lease_session"] is not None:
            lease = Lease(row["lease_session"], row["lease_day"], row["lease_reserved_s"], row["lease_epoch"],
                          LeaseKind(row["lease_kind"] or LeaseKind.LESSON.value))
        return ChildGate(child_id, Consent(row["consent"]), frozenset(row["scopes"]), row["vpc_ref"],
                         frozenset(row["disclosure"]), row["epoch"], frozenset(row["blocks"]), lease, ledger,
                         row["limit_setting_s"], row["class_limit_setting_s"], log)

    def _read(self, tx: Tx, child_id: str, mode: str) -> ChildGate | None:
        t = _pg(tx)
        suffix = " NOWAIT" if t.nowait else ""
        row = t.fetchrow(f"SELECT {_GATE_COLUMNS} FROM family.child_gate WHERE child_id = $1 FOR {mode}{suffix}", child_id)
        if row is None:
            return None
        if mode == "UPDATE":
            t.exclusive.add(child_id)
        return self._load(t, row)

    def create(self, tx: Tx, gate: ChildGate) -> bool:
        t = _pg(tx)
        placeholders = ", ".join(f"${n}" for n in range(1, 15))
        inserted = t.fetchval(f"INSERT INTO family.child_gate ({_GATE_COLUMNS}) VALUES ({placeholders}) "
                              "ON CONFLICT (child_id) DO NOTHING RETURNING child_id", *_gate_values(gate))
        if inserted is None:
            return False
        t.exclusive.add(gate.child_id)
        t.logged[gate.child_id] = 0
        self._store_parts(t, gate)
        return True

    def read_shared(self, tx: Tx, child_id: str) -> ChildGate | None:
        return self._read(tx, child_id, "SHARE")

    def read_exclusive(self, tx: Tx, child_id: str) -> ChildGate | None:
        return self._read(tx, child_id, "UPDATE")

    def write(self, tx: Tx, gate: ChildGate) -> None:
        t = _pg(tx)
        if gate.child_id not in t.exclusive:
            raise LockModeError("a gate row is written under FOR UPDATE")
        t.execute("UPDATE family.child_gate SET consent = $2, scopes = $3, vpc_ref = $4, disclosure = $5, epoch = $6, "
                  "blocks = $7, lease_session = $8, lease_day = $9, lease_reserved_s = $10, lease_epoch = $11, "
                  "limit_setting_s = $12, lease_kind = $13, class_limit_setting_s = $14 WHERE child_id = $1", *_gate_values(gate))
        self._store_parts(t, gate)

    @staticmethod
    def _store_parts(t: PgTx, gate: ChildGate) -> None:
        t.execute("DELETE FROM family.gate_ledger WHERE child_id = $1", gate.child_id)
        for entry in gate.ledger:
            t.execute("INSERT INTO family.gate_ledger (child_id, day, limit_s, used_s, class_limit_s, class_used_s) "
                      "VALUES ($1, $2, $3, $4, $5, $6)",
                      gate.child_id, entry.day, entry.limit_s, entry.used_s, entry.class_limit_s, entry.class_used_s)
        stored = t.logged.get(gate.child_id, 0)
        for seq, event in enumerate(gate.log[stored:], start=stored):  # the log only ever grows (append-only)
            event_type, version, data = codec.encode_event(event)
            t.execute("INSERT INTO family.gate_log (child_id, seq, event_type, version, occurred_at, data) "
                      "VALUES ($1, $2, $3, $4, now(), $5)", gate.child_id, seq, event_type, version, data)
        t.logged[gate.child_id] = len(gate.log)

    def child_ids(self, tx: Tx) -> tuple[str, ...]:
        return tuple(r["child_id"] for r in _pg(tx).fetch("SELECT child_id FROM family.child_gate ORDER BY child_id"))

    def peek(self, tx: Tx, child_id: str) -> ChildGate | None:
        t = _pg(tx)
        row = t.fetchrow(f"SELECT {_GATE_COLUMNS} FROM family.child_gate WHERE child_id = $1", child_id)
        return None if row is None else self._load(t, row)

    def consent_of(self, tx: Tx, child_id: str) -> Consent | None:
        status = _pg(tx).fetchval("SELECT consent FROM family.child_gate WHERE child_id = $1", child_id)
        return None if status is None else Consent(status)


# --- the outbox, households, records, jobs ------------------------------------------------------------------------------------


class PgOutbox:
    def __init__(self, db: PgDatabase) -> None:
        self._db = db

    def add(self, tx: Tx, topic: str, payload: object) -> None:
        _pg(tx).execute("INSERT INTO family.outbox (topic, payload) VALUES ($1, $2)", topic, codec.encode_payload(topic, payload))

    def pending(self) -> tuple[OutboxRow, ...]:
        with self._db.begin() as tx:
            rows = tx.fetch("SELECT row_id, topic, payload FROM family.outbox WHERE done_at IS NULL ORDER BY row_id")
        return tuple(OutboxRow(r["row_id"], r["topic"], codec.decode_payload(r["topic"], r["payload"])) for r in rows)

    def done(self, row_id: int) -> None:
        with self._db.begin() as tx:
            tx.execute("UPDATE family.outbox SET done_at = now() WHERE row_id = $1", row_id)


class PgHouseholds:
    def __init__(self, db: PgDatabase) -> None:
        self._db = db

    def get(self, tx: Tx, household_id: str) -> Household | None:
        t = _pg(tx)
        if t.fetchval("SELECT household_id FROM family.households WHERE household_id = $1", household_id) is None:
            return None
        guardians = tuple(Guardian(r["guardian_id"], r["channel"], GuardianContact(r["contact"])) for r in t.fetch(
            "SELECT guardian_id, channel, contact FROM family.guardians WHERE household_id = $1 ORDER BY position", household_id))
        children = tuple(ChildProfile(r["child_id"], Nickname(r["nickname"]), r["age_band"], Interests(tuple(r["interests"])))
                         for r in t.fetch("SELECT child_id, nickname, age_band, interests FROM family.children "
                                          "WHERE household_id = $1 ORDER BY position", household_id))
        return Household(household_id, guardians, children)

    def put(self, tx: Tx, household: Household) -> None:
        """Stores the household as it is. Rows that stay are updated in place and rows that went are deleted, never all
        deleted and written again: under row-level security the household's guardians are what makes its rows visible."""
        t = _pg(tx)
        guardian_ids = [g.guardian_id for g in household.guardians]
        t.execute("INSERT INTO family.households (household_id, guardian_ids) VALUES ($1, $2) "
                  "ON CONFLICT (household_id) DO UPDATE SET guardian_ids = EXCLUDED.guardian_ids",
                  household.household_id, guardian_ids)
        for position, guardian in enumerate(household.guardians):
            t.execute("INSERT INTO family.guardians (guardian_id, household_id, position, channel, contact) "
                      "VALUES ($1, $2, $3, $4, $5) ON CONFLICT (guardian_id) DO UPDATE SET household_id = EXCLUDED.household_id, "
                      "position = EXCLUDED.position, channel = EXCLUDED.channel, contact = EXCLUDED.contact",
                      guardian.guardian_id, household.household_id, position, guardian.channel, guardian.contact.reveal())
        t.execute("DELETE FROM family.guardians WHERE household_id = $1 AND NOT (guardian_id = ANY($2::text[]))",
                  household.household_id, guardian_ids)
        for position, child in enumerate(household.children):
            t.execute("INSERT INTO family.children (child_id, household_id, position, nickname, age_band, interests) "
                      "VALUES ($1, $2, $3, $4, $5, $6) ON CONFLICT (child_id) DO UPDATE SET household_id = EXCLUDED.household_id, "
                      "position = EXCLUDED.position, nickname = EXCLUDED.nickname, age_band = EXCLUDED.age_band, "
                      "interests = EXCLUDED.interests",
                      child.child_id, household.household_id, position, child.nickname.reveal(), child.age_band,
                      list(child.interests.reveal()))
        t.execute("DELETE FROM family.children WHERE household_id = $1 AND NOT (child_id = ANY($2::text[]))",
                  household.household_id, [c.child_id for c in household.children])

    def of_guardian(self, tx: Tx, guardian_id: str) -> Household | None:
        household_id = _pg(tx).fetchval("SELECT household_id FROM family.guardians WHERE guardian_id = $1", guardian_id)
        return None if household_id is None else self.get(tx, household_id)

    def of_child(self, tx: Tx, child_id: str) -> Household | None:
        household_id = _pg(tx).fetchval("SELECT household_id FROM family.children WHERE child_id = $1", child_id)
        return None if household_id is None else self.get(tx, household_id)

    def has_child(self, tx: Tx, child_id: str) -> bool:
        return _pg(tx).fetchval("SELECT count(*) FROM family.children WHERE child_id = $1", child_id) > 0

    def remove_child(self, tx: Tx, child_id: str) -> bool:
        return _pg(tx).execute("DELETE FROM family.children WHERE child_id = $1", child_id) != "DELETE 0"


class PgConsentRecords:
    def __init__(self, db: PgDatabase) -> None:
        self._db = db

    def append(self, tx: Tx, record: ConsentRecord) -> None:
        _pg(tx).execute(
            "INSERT INTO family.consent_records (child_id, epoch, kind, guardian_id, at, scopes, disclosure, vpc_ref, "
            "notice_version, research_assent) VALUES ($1, $2, $3, $4, $5, $6, $7, $8, $9, $10)",
            record.child_id, record.epoch, record.kind, record.guardian_id, record.at, sorted(record.scopes),
            sorted(record.disclosure), record.vpc_ref, record.notice_version, record.research_assent)

    def of_child(self, tx: Tx, child_id: str) -> tuple[ConsentRecord, ...]:
        rows = _pg(tx).fetch("SELECT child_id, epoch, kind, guardian_id, at, scopes, disclosure, vpc_ref, notice_version, "
                             "research_assent FROM family.consent_records WHERE child_id = $1 ORDER BY epoch", child_id)
        return tuple(ConsentRecord(r["child_id"], r["epoch"], r["kind"], r["guardian_id"], r["at"], frozenset(r["scopes"]),
                                   frozenset(r["disclosure"]), r["vpc_ref"], r["notice_version"], r["research_assent"])
                     for r in rows)


class PgPurgeJobs:
    def __init__(self, db: PgDatabase) -> None:
        self._db = db

    def put(self, tx: Tx, job: PurgeJob) -> None:
        t = _pg(tx)
        t.execute("INSERT INTO family.purge_jobs (child_id, requested_at, due_at, completed_at) VALUES ($1, $2, $3, $4) "
                  "ON CONFLICT (child_id) DO UPDATE SET completed_at = EXCLUDED.completed_at",
                  job.child_id, job.requested_at, job.due_at, job.completed_at)
        for schema, at in job.done:  # the list only grows: a schema is purged once
            t.execute("INSERT INTO family.purge_done (child_id, schema_name, done_at) VALUES ($1, $2, $3) "
                      "ON CONFLICT (child_id, schema_name) DO UPDATE SET done_at = EXCLUDED.done_at", job.child_id, schema, at)

    @staticmethod
    def _jobs(t: PgTx, where: str, *args: Any) -> tuple[PurgeJob, ...]:
        jobs = []
        for row in t.fetch(f"SELECT child_id, requested_at, due_at, completed_at FROM family.purge_jobs {where} "
                           "ORDER BY child_id", *args):
            done = t.fetch("SELECT schema_name, done_at FROM family.purge_done WHERE child_id = $1 ORDER BY done_at, "
                           "schema_name", row["child_id"])
            jobs.append(PurgeJob(row["child_id"], row["requested_at"], row["due_at"],
                                 tuple((d["schema_name"], d["done_at"]) for d in done), row["completed_at"]))
        return tuple(jobs)

    def get(self, tx: Tx, child_id: str) -> PurgeJob | None:
        found = self._jobs(_pg(tx), "WHERE child_id = $1", child_id)
        return found[0] if found else None

    def all(self, tx: Tx) -> tuple[PurgeJob, ...]:
        return self._jobs(_pg(tx), "")


class PgEntitlements:
    def __init__(self, db: PgDatabase) -> None:
        self._db = db

    def put(self, tx: Tx, entitlement: Entitlement) -> None:
        _pg(tx).execute("INSERT INTO family.entitlements (child_id, kind, since) VALUES ($1, $2, $3) "
                        "ON CONFLICT (child_id) DO UPDATE SET kind = EXCLUDED.kind, since = EXCLUDED.since",
                        entitlement.child_id, entitlement.kind, entitlement.since)

    def get(self, tx: Tx, child_id: str) -> Entitlement | None:
        rows = _pg(tx).fetch("SELECT child_id, kind, since FROM family.entitlements WHERE child_id = $1", child_id)
        return Entitlement(rows[0]["child_id"], rows[0]["kind"], rows[0]["since"]) if rows else None


class PgReconsentRequests:
    def __init__(self, db: PgDatabase) -> None:
        self._db = db

    def put(self, tx: Tx, request: ReconsentRequest) -> None:
        _pg(tx).execute("INSERT INTO family.reconsent_requests (child_id, missing, asked_at) VALUES ($1, $2, $3) "
                        "ON CONFLICT (child_id) DO UPDATE SET missing = EXCLUDED.missing, asked_at = EXCLUDED.asked_at",
                        request.child_id, sorted(request.missing), request.asked_at)

    def delete(self, tx: Tx, child_id: str) -> None:
        _pg(tx).execute("DELETE FROM family.reconsent_requests WHERE child_id = $1", child_id)

    def get(self, tx: Tx, child_id: str) -> ReconsentRequest | None:
        rows = _pg(tx).fetch("SELECT child_id, missing, asked_at FROM family.reconsent_requests WHERE child_id = $1", child_id)
        return ReconsentRequest(rows[0]["child_id"], frozenset(rows[0]["missing"]), rows[0]["asked_at"]) if rows else None


class PgStorage:
    """Every repository over one database, as `MemoryStorage` is for the in-memory one.

    `dsn` is the application's login: a member of the roles it takes, no superuser. The schema is the platform migrator's
    (`MIGRATIONS` are its files); `owner_dsn`, when given, is the owner's login for what only the owner may do, which a test
    database needs between tests (`reset`)."""

    def __init__(self, dsn: str, *, owner_dsn: str | None = None, pool_size: int = 16) -> None:
        self.db = PgDatabase(dsn, pool_size=pool_size)
        self._owner = None if owner_dsn is None else PgDatabase(owner_dsn, pool_size=2, default_role=None)
        self.gate_rows = PgGateRows(self.db)
        self.outbox = PgOutbox(self.db)
        self.households = PgHouseholds(self.db)
        self.consents = PgConsentRecords(self.db)
        self.purges = PgPurgeJobs(self.db)
        self.entitlements = PgEntitlements(self.db)
        self.reconsents = PgReconsentRequests(self.db)

    def reset(self) -> None:
        """Empties every table (for tests that share one database); the append-only triggers guard rows, not TRUNCATE. The
        owner's login does it: the application's cannot."""
        if self._owner is None:
            raise RuntimeError("only the owner empties the tables")
        self._owner.script("TRUNCATE " + ", ".join(f"family.{table}" for table in TABLES) + " RESTART IDENTITY")

    def close(self) -> None:
        self.db.close()
        if self._owner is not None:
            self._owner.close()
