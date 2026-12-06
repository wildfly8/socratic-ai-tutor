"""Deletion: the purge of a learner's data from every schema within seven days (specs/004-family FR-FAM-7, FAM-D4, FAM-D10; SC-FAM-2).

The gate closes at once (`ConsentService.delete`); the `family.deletion` message then schedules this job. Each context
registers a manifest (a `PurgeTarget` for its schema), the job calls each until it has finished, records the completion
per schema, and last removes this context's own rows: the learner's profile and what the gate holds beyond its tombstone (a
deleted `LearnerId` is never reused). A target that fails is retried at the next run; the job is overdue when seven days
pass without it completing.

The job fails closed (T110, FAM-D33): the service holds the set of schemas that must have a target (`expected`, by default
`LEARNER_DATA_SCHEMAS`: every schema that holds a learner's data) and a job finishes only when every expected schema has a registered
target that has succeeded. A schema with no target is reported as `(learner, schema)` in `PurgeReport.failed` on every run, the job stays
open, the learner's profile and tombstone are not touched, and the job goes overdue after a week: a deletion that cannot be carried out is
visible, never silently complete (Constitution I). `missing()` names the schemas with no target.
"""

from __future__ import annotations

from collections.abc import Collection, Sequence
from dataclasses import dataclass, replace
from datetime import timedelta

from socratic_ai_tutor.family.application.gate_service import GateService
from socratic_ai_tutor.family.application.identity import PURGE_ROLE, learner_scope
from socratic_ai_tutor.family.application.ports import Database, HouseholdRows, PurgeJob, PurgeJobs
from socratic_ai_tutor.family.contracts import LEARNER_DATA_SCHEMAS, LearnerDeleted, PurgeTarget
from socratic_ai_tutor.family.domain.learner_gate import DEFAULT_LIMITS, LimitPolicy, PurgeGate
from socratic_ai_tutor.shared.clock import Clock

PURGE_WITHIN = timedelta(days=7)
FAMILY_SCHEMA = "family"


@dataclass(frozen=True)
class PurgeReport:
    completed: tuple[str, ...]  # learners whose purge finished in this run
    failed: tuple[tuple[str, str], ...]  # (learner, schema) that could not be purged and will be retried


class PurgeService:
    def __init__(self, db: Database, gates: GateService, households: HouseholdRows, jobs: PurgeJobs,
                 targets: Sequence[PurgeTarget], clock: Clock, within: timedelta = PURGE_WITHIN,
                 expected: Collection[str] = LEARNER_DATA_SCHEMAS, limits: LimitPolicy = DEFAULT_LIMITS) -> None:
        schemas = [target.schema for target in targets]
        if len(set(schemas)) != len(schemas) or FAMILY_SCHEMA in schemas:
            raise ValueError("a schema has one manifest, and the family schema is this service's own")
        if FAMILY_SCHEMA in expected:
            raise ValueError("the family schema is this service's own, never expected of a target")
        self._db = db
        self._gates = gates
        self._households = households
        self._jobs = jobs
        self._targets = tuple(targets)
        self._clock = clock
        self._within = within
        self._expected = frozenset(expected)
        self._limits = limits  # the band's default limit, which a purged gate's setting goes back to

    def missing(self) -> frozenset[str]:
        """The schemas that hold a learner's data and have no registered target: while there are any, no job finishes."""
        return self._expected - {target.schema for target in self._targets}

    def schedule(self, message: object) -> None:
        """The consumer of `family.deletion`: one job per deleted learner, whatever the number of deliveries."""
        if not isinstance(message, LearnerDeleted):
            return
        with self._db.begin(scope=learner_scope(message.learner_id)) as tx:
            if self._jobs.get(tx, message.learner_id) is None:
                now = self._clock.now()
                self._jobs.put(tx, PurgeJob(message.learner_id, now, now + self._within))

    def run(self) -> PurgeReport:
        completed: list[str] = []
        failed: list[tuple[str, str]] = []
        for job in self._all_jobs():
            if job.completed_at is not None:
                continue
            job, broken = self._purge_targets(job)
            failed.extend((job.learner_id, schema) for schema in broken)
            failed.extend((job.learner_id, schema) for schema in sorted(self.missing()))
            if not broken and not self.missing():
                self._finish(job)
                completed.append(job.learner_id)
        return PurgeReport(tuple(completed), tuple(failed))

    def overdue(self) -> tuple[PurgeJob, ...]:
        """The jobs that have not completed within the week they were given (SC-FAM-2 asks for none)."""
        now = self._clock.now()
        return tuple(job for job in self._all_jobs() if job.completed_at is None and job.due_at < now)

    def _all_jobs(self) -> tuple[PurgeJob, ...]:
        """Every learner's job, read by the purge's own role: it reads across learners and writes nothing (FAM-D18)."""
        with self._db.begin(role=PURGE_ROLE) as tx:
            return self._jobs.all(tx)

    def _purge_targets(self, job: PurgeJob) -> tuple[PurgeJob, list[str]]:
        broken: list[str] = []
        for target in self._targets:
            if target.schema in {schema for schema, _ in job.done}:
                continue
            try:
                target.purge(job.learner_id)  # type: ignore[arg-type]
            except Exception:  # noqa: BLE001  (a manifest that fails is retried at the next run)
                broken.append(target.schema)
                continue
            job = replace(job, done=(*job.done, (target.schema, self._clock.now())))
            with self._db.begin(scope=learner_scope(job.learner_id)) as tx:
                self._jobs.put(tx, job)
        return job, broken

    def _finish(self, job: PurgeJob) -> None:
        with self._db.begin(scope=learner_scope(job.learner_id)) as tx:  # the profile, the tombstone and the job: the learner's own
            self._households.remove_learner(tx, job.learner_id)
            self._gates.apply(tx, job.learner_id, PurgeGate(self._limits))
            now = self._clock.now()
            self._jobs.put(tx, replace(job, done=(*job.done, (FAMILY_SCHEMA, now)), completed_at=now))
