"""The PostgreSQL progress store (specs/002-learner-progress plan.md; tables of `migrations/0001_progress.sql`), on asyncpg.

It has the semantics of `InMemoryProgressStore`, with the database's own locks doing the work the proofs assume (A1 to A4):

- a write transaction holds `004`'s child gate row `FOR SHARE` (`GateAccess.share`: `family.contracts.ChildGate.token`, read by the
  family storage on a transaction of its own, since INTEGRATION 1) from before this store's transaction begins until after it has
  committed (FAM-P1: a revocation or deletion, which takes the exclusive lock, either commits before it or waits for it), and then
  locks the learner's row FOR UPDATE, so that two transactions of one learner never interleave (A4). This store's connection holds
  privileges on the schema `progress` and on nothing else: it never touches `family`'s tables;
- a read-only transaction is REPEATABLE READ: σ, E and `Life` are one snapshot (LRN-I4 S4.2), and it takes no lock (the gate is read
  before it begins, in a transaction that ends at once);
- the repository asks the token again before it writes (A3): a write under a token that does not permit it, or that is no longer
  current (the hold of the gate has lapsed), is refused with `GateRefused`;
- the unique `(learner_id, event_id)`, `(learner_id, seq)` and `processed_events.event_id` of the migration are what make the set
  semantics of LRN-I1 and LRN-P1 hold even if a bug in the code did not;
- `app.child_id` is set from the learner scope in the transaction, so row-level security shows it only that learner (PLT-P2). The
  nightly audits read every learner and every `processed_events` row through `connect_audit`, a role that bypasses row-level
  security (T036); the application's own connection does not.

Reads rehydrate the aggregate from `evidence`, `lessons` and `reports`; `word_state` is a cache of F(E) that is written with
them (for queries in SQL) and never trusted on a read (O4).

Nothing here quotes a child's data in an error: a database error passes up as asyncpg raised it.
"""

from __future__ import annotations

import json
from collections.abc import AsyncIterator, Awaitable, Callable
from contextlib import asynccontextmanager
from datetime import date

import asyncpg

from socratic_ai_tutor.family.contracts import GateToken
from socratic_ai_tutor.progress.application.ports import CORE_SCOPE, GateAccess, Handled, ProcessedRecord, ReadOnlyTransaction, drop_reason
from socratic_ai_tutor.progress.domain.evidence import Evidence, Kind, LessonFact, Outcome
from socratic_ai_tutor.progress.domain.progress import AppliedEvidence, AppliedLesson, LearnerProgress
from socratic_ai_tutor.progress.domain.report import DatedItem, GuardianReport, ReportPeriod
from socratic_ai_tutor.shared.ids import require_id

Connect = Callable[[], Awaitable[asyncpg.Connection]]


def report_to_json(report: GuardianReport) -> str:
    return json.dumps({
        "learner_id": report.learner_id, "cut_off": report.cut_off,
        "period": None if report.period is None else [report.period.start.isoformat(), report.period.end.isoformat()],
        "met": [[d.item_id, d.day.isoformat()] for d in report.met],
        "recalled": [[d.item_id, d.day.isoformat()] for d in report.recalled],
        "mastered": list(report.mastered), "lessons_completed": report.lessons_completed, "active_minutes": report.active_minutes,
    }, separators=(",", ":"))


def report_from_json(text: str) -> GuardianReport:
    body = json.loads(text)
    period = None if body["period"] is None else ReportPeriod(date.fromisoformat(body["period"][0]), date.fromisoformat(body["period"][1]))
    return GuardianReport(
        body["learner_id"], body["cut_off"], period,
        tuple(DatedItem(item, date.fromisoformat(day)) for item, day in body["met"]),
        tuple(DatedItem(item, date.fromisoformat(day)) for item, day in body["recalled"]),
        tuple(body["mastered"]), body["lessons_completed"], body["active_minutes"])


class _Transaction:
    def __init__(self, connection: asyncpg.Connection, learner_id: str, token: GateToken, read_only: bool) -> None:
        self._connection, self._learner_id, self._read_only = connection, learner_id, read_only
        self.token = token
        self._loaded: LearnerProgress | None = None
        self._staged: LearnerProgress | None = None
        self._purged = False
        self._records: dict[str, ProcessedRecord] = {}

    def _require_writable(self) -> None:
        if self._read_only:
            raise ReadOnlyTransaction("this transaction is read-only")

    async def _read(self) -> LearnerProgress:
        c, learner = self._connection, self._learner_id
        evidence = [AppliedEvidence(Evidence(r["event_id"], r["session_id"], r["item_id"], r["item_version"], Kind(r["kind"]),
                                             Outcome(r["outcome"]), r["occurred_at"], r["local_day"]), r["seq"])
                    for r in await c.fetch("SELECT * FROM progress.evidence WHERE learner_id = $1", learner)]
        lessons = [AppliedLesson(LessonFact(r["event_id"], r["session_id"], r["closed_at"], r["local_day"], r["completed"],
                                            r["active_seconds"]), r["seq"])
                   for r in await c.fetch("SELECT * FROM progress.lessons WHERE learner_id = $1", learner)]
        reports = [report_from_json(r["report"]) for r in await c.fetch(
            "SELECT report::text AS report FROM progress.reports WHERE learner_id = $1 "
            "ORDER BY cut_off, period_start NULLS FIRST", learner)]
        return LearnerProgress.rehydrate(learner, evidence, lessons, reports)

    async def load(self) -> LearnerProgress:
        if self._staged is not None:
            return self._staged
        if self._purged:
            return LearnerProgress(self._learner_id)
        if self._loaded is None:
            self._loaded = await self._read()
        return self._loaded

    async def save(self, progress: LearnerProgress) -> None:
        self._require_writable()
        if progress.learner_id != self._learner_id:
            raise ValueError("this transaction belongs to another learner")
        self.token.require(child_id=self._learner_id, scope=CORE_SCOPE)  # A3: the repository asks the token before it writes
        self._staged = progress

    async def record_processed(self, record: ProcessedRecord) -> None:
        self._require_writable()
        staged = self._records.get(record.event_id)
        if staged is None or staged.handled is not Handled.APPLIED:
            self._records[record.event_id] = record

    async def purge(self) -> None:
        self._require_writable()
        self._purged, self._staged = True, None
        self._records = {k: r for k, r in self._records.items() if r.learner_id != self._learner_id}

    async def flush(self) -> None:
        """Write what the transaction staged; the database transaction around it commits them together or not at all."""
        c, learner = self._connection, self._learner_id
        if self._staged is not None:  # A3, again at the moment of writing: the hold of the gate may have lapsed since `save`
            self.token.require(child_id=learner, scope=CORE_SCOPE)
        if self._purged:
            await c.execute("DELETE FROM progress.learner WHERE learner_id = $1", learner)  # cascades to every table
            await c.execute("DELETE FROM progress.processed_events WHERE learner_id = $1", learner)
        if self._staged is not None:
            baseline = LearnerProgress(learner) if self._purged else (self._loaded or await self._read())
            await c.execute("INSERT INTO progress.learner (learner_id) VALUES ($1) ON CONFLICT DO NOTHING", learner)
            await self._write(self._staged, baseline)
        for record in self._records.values():
            await c.execute(
                "INSERT INTO progress.processed_events (event_id, topic, handled, reason, learner_id) VALUES ($1, $2, $3, $4, $5) "
                "ON CONFLICT (event_id) DO UPDATE SET topic = EXCLUDED.topic, handled = EXCLUDED.handled, reason = EXCLUDED.reason, "
                "learner_id = EXCLUDED.learner_id WHERE progress.processed_events.handled <> 'applied'",
                record.event_id, record.topic, record.handled.value, record.reason, record.learner_id)

    async def _write(self, progress: LearnerProgress, baseline: LearnerProgress) -> None:
        c, learner = self._connection, self._learner_id
        new_evidence = [a for event_id, a in progress.evidence.items() if event_id not in baseline.evidence]
        for a in new_evidence:
            e = a.evidence
            await c.execute(
                "INSERT INTO progress.evidence (learner_id, event_id, seq, session_id, item_id, item_version, kind, outcome, "
                "occurred_at, local_day) VALUES ($1, $2, $3, $4, $5, $6, $7, $8, $9, $10)",
                learner, e.event_id, a.seq, e.session_id, e.item_id, e.item_version, e.kind.value, e.outcome.value, e.occurred_at,
                e.local_day)
        for event_id, a in progress.lessons.items():
            if event_id not in baseline.lessons:
                f = a.fact
                await c.execute("INSERT INTO progress.lessons (learner_id, event_id, seq, session_id, closed_at, local_day, completed, "
                                "active_seconds) VALUES ($1, $2, $3, $4, $5, $6, $7, $8)", learner, f.event_id, a.seq, f.session_id,
                                f.closed_at, f.local_day, f.completed, f.active_seconds)
        for item in {a.evidence.item_id for a in new_evidence}:
            w = progress.words[item]
            await c.execute(
                "INSERT INTO progress.word_state (learner_id, item_id, state, box, last_at, next_at, indep_sessions, indep_days, "
                "last_recall, last_key_at, last_key_event, last_version) VALUES ($1, $2, $3, $4, $5, $6, $7, $8, $9, $10, $11, $12) "
                "ON CONFLICT (learner_id, item_id) DO UPDATE SET state = EXCLUDED.state, box = EXCLUDED.box, last_at = EXCLUDED.last_at, "
                "next_at = EXCLUDED.next_at, indep_sessions = EXCLUDED.indep_sessions, indep_days = EXCLUDED.indep_days, "
                "last_recall = EXCLUDED.last_recall, last_key_at = EXCLUDED.last_key_at, last_key_event = EXCLUDED.last_key_event, "
                "last_version = EXCLUDED.last_version",
                learner, item, w.state.value, w.box, w.last_at, w.next_at, sorted(w.indep_sessions), sorted(w.indep_days),
                w.last_recall.value if w.last_recall else None, w.last_key[0], w.last_key[1], w.last_version)
        for report in progress.reports:
            if report not in baseline.reports:
                period = report.period
                await c.execute("INSERT INTO progress.reports (learner_id, cut_off, period_start, period_end, report) "
                                "VALUES ($1, $2, $3, $4, $5::jsonb)", learner, report.cut_off, period and period.start,
                                period and period.end, report_to_json(report))
        await c.execute("UPDATE progress.learner SET version = $2 WHERE learner_id = $1", learner, progress.version)


class PgProgressStore:
    """`connect` opens a connection for each transaction (a pool's `acquire` in the service), as the application role; `gate` is `004`'s
    child gate (`adapters/family.py`); `connect_audit` opens the connection of the nightly audits, as a role that bypasses row-level
    security, and is the application's own `connect` when none is given (which then sees every learner only as a superuser would)."""

    def __init__(self, connect: Connect, gate: GateAccess, *, connect_audit: Connect | None = None) -> None:
        self._connect, self._gate = connect, gate
        self._connect_audit = connect if connect_audit is None else connect_audit

    @asynccontextmanager
    async def begin(self, learner_id: str, *, read_only: bool = False) -> AsyncIterator[_Transaction]:
        require_id(learner_id, "a learner id")
        if read_only:
            token = await self._gate.read(learner_id)
            async with self._open(learner_id, token, read_only=True) as transaction:
                yield transaction
            return
        # the gate row stays locked until this store's transaction has committed: the first block ends after the second
        async with self._gate.share(learner_id) as token, self._open(learner_id, token, read_only=False) as transaction:
            yield transaction

    @asynccontextmanager
    async def _open(self, learner_id: str, token: GateToken, *, read_only: bool) -> AsyncIterator[_Transaction]:
        connection = await self._connect()
        try:
            async with connection.transaction(isolation="repeatable_read" if read_only else "read_committed", readonly=read_only):
                await connection.execute("SELECT set_config('app.child_id', $1, true)", learner_id)
                if not read_only and drop_reason(token) is None:  # nothing about a child is written once consent has ended
                    await connection.execute("INSERT INTO progress.learner (learner_id) VALUES ($1) ON CONFLICT DO NOTHING", learner_id)
                    await connection.fetchval("SELECT version FROM progress.learner WHERE learner_id = $1 FOR UPDATE", learner_id)
                transaction = _Transaction(connection, learner_id, token, read_only)
                yield transaction
                await transaction.flush()
        finally:
            await connection.close()

    async def learner_ids(self) -> list[str]:
        """For the nightly audit: every learner, which only a role that is not bound to one learner can see (T036)."""
        connection = await self._connect_audit()
        try:
            return [r["learner_id"] for r in await connection.fetch("SELECT learner_id FROM progress.learner ORDER BY learner_id")]
        finally:
            await connection.close()

    async def processed_records(self) -> list[ProcessedRecord]:
        """For the nightly audit of the outbox (SC-LRN-2): every `processed_events` row, whatever its learner."""
        connection = await self._connect_audit()
        try:
            return [ProcessedRecord(r["event_id"], r["topic"], Handled(r["handled"]), r["reason"], r["learner_id"])
                    for r in await connection.fetch("SELECT * FROM progress.processed_events ORDER BY event_id")]
        finally:
            await connection.close()
