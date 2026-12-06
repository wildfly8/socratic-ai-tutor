"""The tutoring context's second entry in the deletion manifest: the turn graph's checkpoint threads (specs/009-platform T131, PLT-D39,
FR-PLT-24; specs/004-family FR-FAM-7, FAM-D10, FAM-D33; specs/001-tutoring T167).

LangGraph's saver keeps a lesson's graph state in three tables of the schema `tutoring_cp` (`checkpoints`, `checkpoint_blobs`,
`checkpoint_writes`: migration 0003), each with the learner column that the platform adds, because the library's own tables name only a
free-text thread id. The deletion manifest has a key for every schema that holds a learner's data (`family.contracts.LEARNER_DATA_SCHEMAS`),
so this schema has a key of its own, `tutoring_cp`, and `ThreadsPurgeTarget` is what `TutoringPurgeTarget` is for `tutoring`: the call
refuses unless the learner's gate says `Deleted` (`PurgeRefused`, a fixed word: a revocation removes nothing), and then the purgers delete
the learner's rows and nothing of any other learner's. A deletion job registers both targets and finishes only when both succeeded.

`PgThreadsPurger` is the PostgreSQL purger: one transaction as the platform's purge role (`socratic_ai_tutor_purge`, whose policies `purge`
and `across_learners` in migration 0003 let it delete every row of the three tables, and which has no right on any other), so that a failure
leaves every table as it was. It names no scope: the role's policies name no learner. The tables are those of `THREAD_TABLES`;
`tests/integration/platform/test_checkpoint_purge_pg.py` fails when a table of the schema holds a learner column and is not in the list, so
that a release of the library that adds a table cannot leave a learner's rows out of a deletion.
"""

from __future__ import annotations

from .purge import PURGE_ROLE, Database, TutoringPurgeTarget

__all__ = ["DELETES", "SCHEMA", "THREAD_TABLES", "PgThreadsPurger", "ThreadsPurgeTarget"]

SCHEMA = "tutoring_cp"
THREAD_TABLES = ("checkpoint_writes", "checkpoint_blobs", "checkpoints")  # `checkpoint_migrations` holds version numbers and no learner
DELETES = tuple(f"DELETE FROM {SCHEMA}.{table} WHERE learner_id = $1 RETURNING 1" for table in THREAD_TABLES)


class PgThreadsPurger:
    """`LearnerRowsPurger` over PostgreSQL for the checkpoint threads: one transaction as the purge role, every table or none."""

    def __init__(self, db: Database, role: str = PURGE_ROLE) -> None:
        self._db, self._role = db, role

    def purge_learner(self, learner_id: str) -> int:
        deleted = 0
        with self._db.begin(role=self._role) as tx:
            for sql in DELETES:
                deleted += len(tx.fetch(sql, learner_id))
        return deleted


class ThreadsPurgeTarget(TutoringPurgeTarget):
    """`family.contracts.PurgeTarget` for the schema `tutoring_cp`: the gate check and the all-or-nothing call of the tutoring target, over
    the purgers of the checkpoint threads."""

    schema = SCHEMA
