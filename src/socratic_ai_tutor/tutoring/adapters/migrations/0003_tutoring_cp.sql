-- specs/009-platform T123 (PLT-D39, FR-PLT-24, PLT-P2 S6), specs/001-tutoring T163: the schema `tutoring_cp`, the turn graph's checkpoint tables.
-- Applied by the platform's migrator (009 PLT-D9), as the schema owner, after 0002. Idempotent. Run against a real PostgreSQL 16 by
-- tests/integration/platform/test_checkpoint_schema_pg.py and test_checkpoint_lease_pg.py, with the real library, as a login that is no superuser.
--
-- The tables are LangGraph's, `checkpoints`, `checkpoint_blobs`, `checkpoint_writes` and `checkpoint_migrations`, exactly as
-- `PostgresSaver.setup()` makes them at langgraph-checkpoint-postgres 3.2.1 (the ten `MIGRATIONS` of the library applied in order, the three
-- `CREATE INDEX CONCURRENTLY` made as plain indexes because a migration's transaction cannot run the concurrent form). The library NEVER makes them:
-- the application role has no DDL right, no module of `src/` calls `setup()` (tests/unit/platform/test_checkpoint_schema.py scans for it), and the
-- catalog-equivalence test (tests/integration/platform/test_checkpoint_schema_pg.py, the one place that calls it, on a scratch schema of a
-- throwaway database) fails a release of the library whose tables differ from these: the answer to such a failure is a new additive migration of
-- `tutoring` (0004 and on), never an edit of this file. The names are unqualified in the library's SQL, so a connection reaches them with
-- `search_path` set to `tutoring_cp` alone (the platform's scoped connection, platform/adapters/pg_scoped_connection.py).
--
-- What the platform adds, on the three tables that hold a graph's state (`checkpoint_migrations` holds version numbers only: the lint's one named
-- exemption, domain/rls.py THREAD_SCHEMAS):
--   * a learner column, `learner_id`, whose default is the learner of the transaction's scope, `current_setting('app.learner_id', true)`, so that the
--     library's own INSERTs, which never name it, store the learner they run for; a statement with no scope has no learner to store (NULL) and one
--     whose scope is empty has an empty one, and both are refused by NOT NULL and by the form check, as every other table of the context;
--   * an index on it, row-level security enabled and FORCED, the policy `by_learner` for the application role tied to `app.learner_id` in USING and WITH
--     CHECK (a row of another learner is neither seen nor changed, and a write for another learner is refused), and the policies `across_learners`
--     (read) and `purge` (delete) for the purge role, named as in 0001_tutoring.sql;
--   * the grants: USAGE on the schema to the application and purge roles, SELECT, INSERT, UPDATE and DELETE on the three tables to the application
--     role (a closed lesson's thread is deleted, `delete_thread`, as that learner), SELECT and DELETE to the purge role (a deleted learner's rows, FAM-D33),
--     and no grant at all on `checkpoint_migrations`.
-- The library's primary keys stay, because its ON CONFLICT targets name them: a key that exists under another learner makes an upsert fail (DO UPDATE:
-- the row is not the scope's to change) or skip (DO NOTHING) and never changes that learner's row. The thread id is the session id: a key, never a
-- credential, because the rows under it can be seen and written only under the scope that wrote them. The checkpoint is a resume accelerator and never
-- the truth (TUT-D2); `tutoring.checkpoints`, the cursor of the framework-free runner, is retired by 001's own migration (PLT-D9).

CREATE SCHEMA IF NOT EXISTS tutoring_cp;

-- The library's tables (MIGRATIONS 0 to 9 of langgraph-checkpoint-postgres 3.2.1, in their final shape and the column order that `setup()` gives them).
CREATE TABLE IF NOT EXISTS tutoring_cp.checkpoint_migrations (
    v INTEGER PRIMARY KEY
);
CREATE TABLE IF NOT EXISTS tutoring_cp.checkpoints (
    thread_id TEXT NOT NULL,
    checkpoint_ns TEXT NOT NULL DEFAULT '',
    checkpoint_id TEXT NOT NULL,
    parent_checkpoint_id TEXT,
    type TEXT,
    checkpoint JSONB NOT NULL,
    metadata JSONB NOT NULL DEFAULT '{}',
    PRIMARY KEY (thread_id, checkpoint_ns, checkpoint_id)
);
CREATE TABLE IF NOT EXISTS tutoring_cp.checkpoint_blobs (
    thread_id TEXT NOT NULL,
    checkpoint_ns TEXT NOT NULL DEFAULT '',
    channel TEXT NOT NULL,
    version TEXT NOT NULL,
    type TEXT NOT NULL,
    blob BYTEA,
    PRIMARY KEY (thread_id, checkpoint_ns, channel, version)
);
CREATE TABLE IF NOT EXISTS tutoring_cp.checkpoint_writes (
    thread_id TEXT NOT NULL,
    checkpoint_ns TEXT NOT NULL DEFAULT '',
    checkpoint_id TEXT NOT NULL,
    task_id TEXT NOT NULL,
    idx INTEGER NOT NULL,
    channel TEXT NOT NULL,
    type TEXT,
    blob BYTEA NOT NULL,
    task_path TEXT NOT NULL DEFAULT '',
    PRIMARY KEY (thread_id, checkpoint_ns, checkpoint_id, task_id, idx)
);
CREATE INDEX IF NOT EXISTS checkpoints_thread_id_idx ON tutoring_cp.checkpoints (thread_id);
CREATE INDEX IF NOT EXISTS checkpoint_blobs_thread_id_idx ON tutoring_cp.checkpoint_blobs (thread_id);
CREATE INDEX IF NOT EXISTS checkpoint_writes_thread_id_idx ON tutoring_cp.checkpoint_writes (thread_id);

-- The library's version, so that a `setup()` (which no process calls) would find nothing to do: its migrations 0 to 9 are applied.
INSERT INTO tutoring_cp.checkpoint_migrations (v) SELECT version FROM generate_series(0, 9) AS version ON CONFLICT DO NOTHING;

-- The platform's additions on the three tables that hold a graph's state (PLT-P2 S6): the learner column with its default, an index on it,
-- row-level security enabled and forced, and the policies.
DO $$
DECLARE
    table_name text;
BEGIN
    FOREACH table_name IN ARRAY ARRAY['checkpoints', 'checkpoint_blobs', 'checkpoint_writes'] LOOP
        EXECUTE format('ALTER TABLE tutoring_cp.%I ADD COLUMN IF NOT EXISTS learner_id text NOT NULL '
                       'DEFAULT current_setting(''app.learner_id'', true) CHECK (learner_id ~ ''^[A-Za-z0-9_.:-]{1,100}$'')', table_name);
        EXECUTE format('CREATE INDEX IF NOT EXISTS %I ON tutoring_cp.%I (learner_id)', table_name || '_by_learner', table_name);
        EXECUTE format('ALTER TABLE tutoring_cp.%I ENABLE ROW LEVEL SECURITY', table_name);
        EXECUTE format('ALTER TABLE tutoring_cp.%I FORCE ROW LEVEL SECURITY', table_name);
        EXECUTE format('DROP POLICY IF EXISTS by_learner ON tutoring_cp.%I', table_name);
        EXECUTE format('CREATE POLICY by_learner ON tutoring_cp.%I TO socratic_ai_tutor_app '
                       'USING (learner_id = current_setting(''app.learner_id'', true)) '
                       'WITH CHECK (learner_id = current_setting(''app.learner_id'', true))', table_name);
        EXECUTE format('DROP POLICY IF EXISTS across_learners ON tutoring_cp.%I', table_name);
        EXECUTE format('CREATE POLICY across_learners ON tutoring_cp.%I FOR SELECT TO socratic_ai_tutor_purge USING (true)', table_name);
        EXECUTE format('DROP POLICY IF EXISTS purge ON tutoring_cp.%I', table_name);
        EXECUTE format('CREATE POLICY purge ON tutoring_cp.%I FOR DELETE TO socratic_ai_tutor_purge USING (true)', table_name);
    END LOOP;
END $$;

GRANT USAGE ON SCHEMA tutoring_cp TO socratic_ai_tutor_app, socratic_ai_tutor_purge;
GRANT SELECT, INSERT, UPDATE, DELETE ON tutoring_cp.checkpoints, tutoring_cp.checkpoint_blobs, tutoring_cp.checkpoint_writes TO socratic_ai_tutor_app;
GRANT SELECT, DELETE ON tutoring_cp.checkpoints, tutoring_cp.checkpoint_blobs, tutoring_cp.checkpoint_writes TO socratic_ai_tutor_purge;
