"""The PostgreSQL implementation of the family context's storage ports (specs/004-family plan.md, FAM-D17; T040).

It satisfies the same tests as `adapters/memory.py`. The ports are synchronous (the gate's co-transactions are called from
`001`'s transactions), asyncpg is not: a `PgDatabase` runs an event loop in a thread of its own and every call waits for its
coroutine, so that any number of threads can each hold a transaction. A `PgTx` is one connection in one transaction
(READ COMMITTED); the gate row is read `FOR SHARE` or `FOR UPDATE` (`NOWAIT` for a transaction that will not wait) and written
by the transaction that holds it `FOR UPDATE`, which is what FAM-P1's proof assumes (A2). The `Tx` handle also gives the
platform's own repositories (`001`'s event store) the same connection, so that the gate and `SessionStarted` commit together.

Every transaction runs as a database role and in a scope (FAM-D18): `SET LOCAL ROLE` (the application's `socratic_ai_tutor_app`
unless the job works across learners), then `set_config('app.learner_id' or 'app.guardian_id', ..., true)` from the scope
object, which is what the forced row-level security of `migrations/0001_family.sql` reads. The connecting login is a
member of the roles it may take and is no superuser: a superuser ignores row-level security. A transaction with no scope sees
no learner's row.

The processor registry is `009-platform`'s and is not here. Synthetic data only in the tests; the connection string is
the caller's and never logged.
"""

from __future__ import annotations

import asyncio
import concurrent.futures
import contextlib
import json
import threading
from collections.abc import Awaitable, Callable
from pathlib import Path
from typing import Any, TypeVar

import asyncpg
from asyncpg import exceptions as pg_errors

from socratic_ai_tutor.family.application.identity import APP_ROLE, ROLES
from socratic_ai_tutor.family.application.ports import (
    ConsentRecord,
    OutboxRow,
    PurgeJob,
    ReconsentRequest,
)
from socratic_ai_tutor.family.contracts import Entitlement, Tx
from socratic_ai_tutor.family.domain.band import AgeBand, PartyKind
from socratic_ai_tutor.family.domain.household import (
    Contact,
    Guardian,
    Household,
    Jurisdiction,
    LearnerProfile,
    TimeZone,
)
from socratic_ai_tutor.family.domain.learner_gate import Consent, LearnerGate, Lease, LedgerDay
from socratic_ai_tutor.shared.learnerdata import GuardianContact, Nickname
from socratic_ai_tutor.shared.scope import GuardianScope, LearnerScope

from . import codec
from .locks import LockModeError, LockTimeout

T = TypeVar("T")
MIGRATIONS = tuple(sorted((Path(__file__).resolve().parent / "migrations").glob("*.sql")))  # the platform migrator applies them
TABLES = ("gate_log", "gate_ledger", "consent_records", "outbox", "purge_done", "purge_jobs", "entitlements",
          "reconsent_requests", "learners", "guardians", "households", "learner_gate")


async def _init(connection: asyncpg.Connection) -> None:
    await connection.set_type_codec("jsonb", encoder=json.dumps, decoder=json.loads, schema="pg_catalog")


def scope_setting(scope: LearnerScope | GuardianScope) -> tuple[str, str]:
    """The transaction-local setting the policies read for `scope` (009-platform `domain.scoped.scope_setting`, PLT-P2 A3)."""
    if isinstance(scope, LearnerScope):
        return "app.learner_id", scope.learner_id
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
        self.exclusive: set[str] = set()  # the learners whose gate row this transaction holds FOR UPDATE
        self.logged: dict[str, int] = {}  # how many events of a learner's log this transaction has seen stored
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
                with contextlib.suppress(Exception):  # the COMMIT failed: whatever the rollback says, nothing was committed
                    self._db.run(self._transaction.rollback())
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
        connection, self._connection = self._connection, None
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

_GATE_COLUMNS = ("learner_id, band, consent, scopes, vpc_ref, disclosure, epoch, blocks, lease_session, lease_day, "
                 "lease_reserved_s, lease_epoch, limit_setting_s, basis")


def _gate_values(gate: LearnerGate) -> list[Any]:
    lease = gate.lease
    return [gate.learner_id, gate.band.value, gate.consent.value, sorted(gate.scopes), gate.vpc_ref, sorted(gate.disclosure),
            gate.epoch, sorted(gate.blocks), None if lease is None else lease.session_id, None if lease is None else lease.day,
            None if lease is None else lease.reserved_s, None if lease is None else lease.consent_epoch, gate.limit_setting_s,
            None if gate.basis is None else gate.basis.value]


class PgGateRows:
    def __init__(self, db: PgDatabase) -> None:
        self._db = db

    def _load(self, t: PgTx, row: asyncpg.Record) -> LearnerGate:
        learner_id = row["learner_id"]
        ledger = tuple(LedgerDay(r["day"], r["limit_s"], r["used_s"]) for r in t.fetch(
            "SELECT day, limit_s, used_s FROM family.gate_ledger WHERE learner_id = $1 ORDER BY day", learner_id))
        log = tuple(codec.decode_event(r["event_type"], r["version"], r["data"]) for r in t.fetch(
            "SELECT event_type, version, data FROM family.gate_log WHERE learner_id = $1 ORDER BY seq", learner_id))
        t.logged[learner_id] = len(log)
        lease = None
        if row["lease_session"] is not None:
            lease = Lease(row["lease_session"], row["lease_day"], row["lease_reserved_s"], row["lease_epoch"])
        return LearnerGate(learner_id, AgeBand(row["band"]), Consent(row["consent"]), frozenset(row["scopes"]), row["vpc_ref"],
                         frozenset(row["disclosure"]), row["epoch"], frozenset(row["blocks"]), lease, ledger,
                         row["limit_setting_s"], None if row["basis"] is None else PartyKind(row["basis"]), log)

    def _read(self, tx: Tx, learner_id: str, mode: str) -> LearnerGate | None:
        t = _pg(tx)
        suffix = " NOWAIT" if t.nowait else ""
        row = t.fetchrow(f"SELECT {_GATE_COLUMNS} FROM family.learner_gate WHERE learner_id = $1 FOR {mode}{suffix}", learner_id)
        if row is None:
            return None
        if mode == "UPDATE":
            t.exclusive.add(learner_id)
        return self._load(t, row)

    def create(self, tx: Tx, gate: LearnerGate) -> bool:
        t = _pg(tx)
        placeholders = ", ".join(f"${n}" for n in range(1, 15))
        inserted = t.fetchval(f"INSERT INTO family.learner_gate ({_GATE_COLUMNS}) VALUES ({placeholders}) "
                              "ON CONFLICT (learner_id) DO NOTHING RETURNING learner_id", *_gate_values(gate))
        if inserted is None:
            return False
        t.exclusive.add(gate.learner_id)
        t.logged[gate.learner_id] = 0
        self._store_parts(t, gate)
        return True

    def read_shared(self, tx: Tx, learner_id: str) -> LearnerGate | None:
        return self._read(tx, learner_id, "SHARE")

    def read_exclusive(self, tx: Tx, learner_id: str) -> LearnerGate | None:
        return self._read(tx, learner_id, "UPDATE")

    def write(self, tx: Tx, gate: LearnerGate) -> None:
        t = _pg(tx)
        if gate.learner_id not in t.exclusive:
            raise LockModeError("a gate row is written under FOR UPDATE")
        t.execute("UPDATE family.learner_gate SET consent = $3, scopes = $4, vpc_ref = $5, disclosure = $6, epoch = $7, "
                  "blocks = $8, lease_session = $9, lease_day = $10, lease_reserved_s = $11, lease_epoch = $12, "
                  "limit_setting_s = $13, basis = $14 WHERE learner_id = $1 AND band = $2",  # the band is never written again
                  *_gate_values(gate))
        self._store_parts(t, gate)

    @staticmethod
    def _store_parts(t: PgTx, gate: LearnerGate) -> None:
        t.execute("DELETE FROM family.gate_ledger WHERE learner_id = $1", gate.learner_id)
        for entry in gate.ledger:
            t.execute("INSERT INTO family.gate_ledger (learner_id, day, limit_s, used_s) VALUES ($1, $2, $3, $4)",
                      gate.learner_id, entry.day, entry.limit_s, entry.used_s)
        stored = t.logged.get(gate.learner_id, 0)
        for seq, event in enumerate(gate.log[stored:], start=stored):  # the log only ever grows (append-only)
            event_type, version, data = codec.encode_event(event)
            t.execute("INSERT INTO family.gate_log (learner_id, seq, event_type, version, occurred_at, data) "
                      "VALUES ($1, $2, $3, $4, now(), $5)", gate.learner_id, seq, event_type, version, data)
        t.logged[gate.learner_id] = len(gate.log)

    def learner_ids(self, tx: Tx) -> tuple[str, ...]:
        return tuple(r["learner_id"] for r in _pg(tx).fetch("SELECT learner_id FROM family.learner_gate ORDER BY learner_id"))

    def peek(self, tx: Tx, learner_id: str) -> LearnerGate | None:
        t = _pg(tx)
        row = t.fetchrow(f"SELECT {_GATE_COLUMNS} FROM family.learner_gate WHERE learner_id = $1", learner_id)
        return None if row is None else self._load(t, row)

    def consent_of(self, tx: Tx, learner_id: str) -> Consent | None:
        status = _pg(tx).fetchval("SELECT consent FROM family.learner_gate WHERE learner_id = $1", learner_id)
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


_PROFILE_COLUMNS = "learner_id, nickname, age_band, jurisdiction, time_zone, channel, contact"


def _profile(row: asyncpg.Record) -> LearnerProfile:
    contact = None if row["contact"] is None else Contact(row["channel"], GuardianContact(row["contact"]))
    return LearnerProfile(row["learner_id"], Nickname(row["nickname"]), AgeBand(row["age_band"]), Jurisdiction(row["jurisdiction"]),
                          TimeZone(row["time_zone"]), contact)


class PgHouseholds:
    def __init__(self, db: PgDatabase) -> None:
        self._db = db

    def get(self, tx: Tx, household_id: str) -> Household | None:
        t = _pg(tx)
        if t.fetchval("SELECT household_id FROM family.households WHERE household_id = $1", household_id) is None:
            return None
        guardians = tuple(Guardian(r["guardian_id"], r["channel"], GuardianContact(r["contact"])) for r in t.fetch(
            "SELECT guardian_id, channel, contact FROM family.guardians WHERE household_id = $1 ORDER BY position", household_id))
        learners = tuple(_profile(r) for r in t.fetch(f"SELECT {_PROFILE_COLUMNS} FROM family.learners "
                                                      "WHERE household_id = $1 ORDER BY position", household_id))
        return Household(household_id, guardians, learners)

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
        for position, learner in enumerate(household.learners):
            contact = learner.contact  # an adult's own; a minor has none
            t.execute("INSERT INTO family.learners (learner_id, household_id, position, nickname, age_band, jurisdiction, "
                      "time_zone, channel, contact) VALUES ($1, $2, $3, $4, $5, $6, $7, $8, $9) "
                      "ON CONFLICT (learner_id) DO UPDATE SET household_id = EXCLUDED.household_id, "  # the band and the jurisdiction stay
                      "position = EXCLUDED.position, nickname = EXCLUDED.nickname, time_zone = EXCLUDED.time_zone, "
                      "channel = EXCLUDED.channel, contact = EXCLUDED.contact",
                      learner.learner_id, household.household_id, position, learner.nickname.reveal(), learner.band.value,
                      learner.jurisdiction.reveal(), learner.time_zone.reveal(),
                      None if contact is None else contact.channel, None if contact is None else contact.address.reveal())
        t.execute("DELETE FROM family.learners WHERE household_id = $1 AND NOT (learner_id = ANY($2::text[]))",
                  household.household_id, [c.learner_id for c in household.learners])

    def of_guardian(self, tx: Tx, guardian_id: str) -> Household | None:
        household_id = _pg(tx).fetchval("SELECT household_id FROM family.guardians WHERE guardian_id = $1", guardian_id)
        return None if household_id is None else self.get(tx, household_id)

    def of_learner(self, tx: Tx, learner_id: str) -> Household | None:
        household_id = _pg(tx).fetchval("SELECT household_id FROM family.learners WHERE learner_id = $1", learner_id)
        return None if household_id is None else self.get(tx, household_id)

    def has_learner(self, tx: Tx, learner_id: str) -> bool:
        return _pg(tx).fetchval("SELECT count(*) FROM family.learners WHERE learner_id = $1", learner_id) > 0

    def profile_of(self, tx: Tx, learner_id: str) -> LearnerProfile | None:
        row = _pg(tx).fetchrow(f"SELECT {_PROFILE_COLUMNS} FROM family.learners WHERE learner_id = $1", learner_id)
        return None if row is None else _profile(row)

    def remove_learner(self, tx: Tx, learner_id: str) -> bool:
        """Deletes the profile; an adult's account, which holds the adult alone, goes with it (a minor's household keeps its
        guardians: the statement matches no household that has one)."""
        t = _pg(tx)
        household_id = t.fetchval("SELECT household_id FROM family.learners WHERE learner_id = $1", learner_id)
        if t.execute("DELETE FROM family.learners WHERE learner_id = $1", learner_id) == "DELETE 0":
            return False
        t.execute("DELETE FROM family.households WHERE household_id = $1 AND cardinality(guardian_ids) = 0 "
                  "AND NOT EXISTS (SELECT 1 FROM family.learners WHERE household_id = $1)", household_id)
        return True


class PgConsentRecords:
    def __init__(self, db: PgDatabase) -> None:
        self._db = db

    def append(self, tx: Tx, record: ConsentRecord) -> None:
        _pg(tx).execute(
            "INSERT INTO family.consent_records (learner_id, epoch, kind, party_kind, party_id, at, scopes, disclosure, vpc_ref, "
            "notice_version, research_assent) VALUES ($1, $2, $3, $4, $5, $6, $7, $8, $9, $10, $11)",
            record.learner_id, record.epoch, record.kind, record.party_kind, record.party_id, record.at, sorted(record.scopes),
            sorted(record.disclosure), record.vpc_ref, record.notice_version, record.research_assent)

    def of_learner(self, tx: Tx, learner_id: str) -> tuple[ConsentRecord, ...]:
        rows = _pg(tx).fetch("SELECT learner_id, epoch, kind, party_kind, party_id, at, scopes, disclosure, vpc_ref, notice_version, "
                             "research_assent FROM family.consent_records WHERE learner_id = $1 ORDER BY epoch", learner_id)
        return tuple(ConsentRecord(r["learner_id"], r["epoch"], r["kind"], r["party_kind"], r["party_id"], r["at"],
                                   frozenset(r["scopes"]), frozenset(r["disclosure"]), r["vpc_ref"], r["notice_version"],
                                   r["research_assent"])
                     for r in rows)


class PgPurgeJobs:
    def __init__(self, db: PgDatabase) -> None:
        self._db = db

    def put(self, tx: Tx, job: PurgeJob) -> None:
        t = _pg(tx)
        t.execute("INSERT INTO family.purge_jobs (learner_id, requested_at, due_at, completed_at) VALUES ($1, $2, $3, $4) "
                  "ON CONFLICT (learner_id) DO UPDATE SET completed_at = EXCLUDED.completed_at",
                  job.learner_id, job.requested_at, job.due_at, job.completed_at)
        for schema, at in job.done:  # the list only grows: a schema is purged once
            t.execute("INSERT INTO family.purge_done (learner_id, schema_name, done_at) VALUES ($1, $2, $3) "
                      "ON CONFLICT (learner_id, schema_name) DO UPDATE SET done_at = EXCLUDED.done_at", job.learner_id, schema, at)

    @staticmethod
    def _jobs(t: PgTx, where: str, *args: Any) -> tuple[PurgeJob, ...]:
        jobs = []
        for row in t.fetch(f"SELECT learner_id, requested_at, due_at, completed_at FROM family.purge_jobs {where} "
                           "ORDER BY learner_id", *args):
            done = t.fetch("SELECT schema_name, done_at FROM family.purge_done WHERE learner_id = $1 ORDER BY done_at, "
                           "schema_name", row["learner_id"])
            jobs.append(PurgeJob(row["learner_id"], row["requested_at"], row["due_at"],
                                 tuple((d["schema_name"], d["done_at"]) for d in done), row["completed_at"]))
        return tuple(jobs)

    def get(self, tx: Tx, learner_id: str) -> PurgeJob | None:
        found = self._jobs(_pg(tx), "WHERE learner_id = $1", learner_id)
        return found[0] if found else None

    def all(self, tx: Tx) -> tuple[PurgeJob, ...]:
        return self._jobs(_pg(tx), "")


class PgEntitlements:
    def __init__(self, db: PgDatabase) -> None:
        self._db = db

    def put(self, tx: Tx, entitlement: Entitlement) -> None:
        _pg(tx).execute("INSERT INTO family.entitlements (learner_id, kind, since) VALUES ($1, $2, $3) "
                        "ON CONFLICT (learner_id) DO UPDATE SET kind = EXCLUDED.kind, since = EXCLUDED.since",
                        entitlement.learner_id, entitlement.kind, entitlement.since)

    def get(self, tx: Tx, learner_id: str) -> Entitlement | None:
        rows = _pg(tx).fetch("SELECT learner_id, kind, since FROM family.entitlements WHERE learner_id = $1", learner_id)
        return Entitlement(rows[0]["learner_id"], rows[0]["kind"], rows[0]["since"]) if rows else None


class PgReconsentRequests:
    def __init__(self, db: PgDatabase) -> None:
        self._db = db

    def put(self, tx: Tx, request: ReconsentRequest) -> None:
        _pg(tx).execute("INSERT INTO family.reconsent_requests (learner_id, missing, asked_at) VALUES ($1, $2, $3) "
                        "ON CONFLICT (learner_id) DO UPDATE SET missing = EXCLUDED.missing, asked_at = EXCLUDED.asked_at",
                        request.learner_id, sorted(request.missing), request.asked_at)

    def delete(self, tx: Tx, learner_id: str) -> None:
        _pg(tx).execute("DELETE FROM family.reconsent_requests WHERE learner_id = $1", learner_id)

    def get(self, tx: Tx, learner_id: str) -> ReconsentRequest | None:
        rows = _pg(tx).fetch("SELECT learner_id, missing, asked_at FROM family.reconsent_requests WHERE learner_id = $1", learner_id)
        return ReconsentRequest(rows[0]["learner_id"], frozenset(rows[0]["missing"]), rows[0]["asked_at"]) if rows else None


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
