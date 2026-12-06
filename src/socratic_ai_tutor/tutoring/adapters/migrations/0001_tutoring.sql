-- specs/001-tutoring T002: the schema `tutoring` (the event store of lessons, the session index, the turn graph's checkpoints, the outbox).
-- Applied by the platform's migrator (009 PLT-D9), as the schema owner, after it has created the roles. Idempotent. Run against a real
-- PostgreSQL 16 by tests/integration/tutoring/test_postgres_store.py (the throwaway server of tests/pg.py), as a login that is no superuser.
--
-- What the schema guarantees, and the invariant that needs it:
--   A1 (TUT-I1, TUT-P1 S-P1.3)  the log is append-only: the application role has no UPDATE and no DELETE grant on tutoring.events, and
--               a trigger refuses an UPDATE by anyone; only the purge role deletes, and only a deleted learner's rows (FAM-D10).
--   A2 (TUT-P2 S-P2.2)  a command is applied once: the first event of a command is unique per (session_id, cmd_id), and a session's
--               versions are unique and gapless (the store appends at the version it read, so a writer that lost the race gets a unique
--               violation, which the committer reads as "decide again on fresh state").
--   PLT-P2 S2   the events, the index and the checkpoints hold a learner's lesson: row-level security is enabled and forced on them, keyed
--               by the transaction's `app.learner_id` exactly as in `family`, `progress` and `safety`; with no scope a transaction sees
--               nothing, and a write for another learner is refused. The purge role (and only it) reads and deletes across learners: the
--               jobs that scan the sessions of every learner (inactivity, abandonment, the retention of checkpoints) read the index through it.
--   LRN-P1, SAF-P1 S4  the outbox row of a lifecycle, an evidence or a safety event is written in the transaction of the event it
--               announces. It names no learner column (its payloads carry pseudonymous ids and codes, never a word of a learner's), so the
--               relay, which moves the rows of every learner, needs no scope, as `family.outbox` (PLT-D8).
--
-- The roles this migration grants to (socratic_ai_tutor_app, socratic_ai_tutor_purge) are the platform's: its migrator creates them, NOLOGIN and
-- idempotently, before any context's migration runs (009 PLT-D16), and refuses a migration that creates or alters a role.

CREATE SCHEMA IF NOT EXISTS tutoring;

-- The log of a lesson, one row per event (`Type@v1` and the published payload of contracts/session-events.md). Several events may
-- share the command that produced them (`cmd_seq` counts them from 0): the command's id is unique on its first event only.
CREATE TABLE IF NOT EXISTS tutoring.events (
    session_id  text        NOT NULL CHECK (session_id ~ '^[A-Za-z0-9_.:-]{1,100}$'),
    version     integer     NOT NULL CHECK (version >= 1),
    event_id    text        NOT NULL CHECK (event_id ~ '^[A-Za-z0-9_.:-]{1,100}$'),
    cmd_id      text        NOT NULL CHECK (cmd_id ~ '^[A-Za-z0-9_.:-]{1,100}$'),
    cmd_seq     integer     NOT NULL CHECK (cmd_seq >= 0),
    learner_id  text        NOT NULL CHECK (learner_id ~ '^[A-Za-z0-9_.:-]{1,100}$'),
    type_ref    text        NOT NULL CHECK (type_ref ~ '^[A-Z][A-Za-z0-9]*@v[0-9]+$'),
    at          timestamptz NOT NULL,
    payload     jsonb       NOT NULL CHECK (jsonb_typeof(payload) = 'object'),
    PRIMARY KEY (session_id, version),
    UNIQUE (event_id)
);
CREATE UNIQUE INDEX IF NOT EXISTS events_one_command_once ON tutoring.events (session_id, cmd_id) WHERE cmd_seq = 0;
CREATE INDEX IF NOT EXISTS events_by_learner ON tutoring.events (learner_id, session_id);

-- The read model the jobs and the assembler read: where each session stands (status, time of its last event, the plan it is on).
CREATE TABLE IF NOT EXISTS tutoring.session_index (
    session_id  text        PRIMARY KEY CHECK (session_id ~ '^[A-Za-z0-9_.:-]{1,100}$'),
    learner_id  text        NOT NULL CHECK (learner_id ~ '^[A-Za-z0-9_.:-]{1,100}$'),
    status      text        NOT NULL CHECK (status IN ('Active', 'Paused', 'Completed', 'Ended')),
    updated_at  timestamptz NOT NULL,
    plan_id     text        NOT NULL CHECK (plan_id ~ '^[A-Za-z0-9_.:-]{1,100}$')
);
CREATE INDEX IF NOT EXISTS session_index_by_status ON tutoring.session_index (status, updated_at);
CREATE INDEX IF NOT EXISTS session_index_by_learner ON tutoring.session_index (learner_id, status);

-- The turn graph's execution cursor: a cache, never the truth (TUT-D2); replaced as a whole after every node, deleted 24 hours after
-- the lesson closes (TUT-D14). It holds the learner's redacted words and a draft until then, so it is learner data like the log.
CREATE TABLE IF NOT EXISTS tutoring.checkpoints (
    session_id  text        PRIMARY KEY CHECK (session_id ~ '^[A-Za-z0-9_.:-]{1,100}$'),
    learner_id  text        NOT NULL CHECK (learner_id ~ '^[A-Za-z0-9_.:-]{1,100}$'),
    state       jsonb       NOT NULL CHECK (jsonb_typeof(state) = 'object'),
    updated_at  timestamptz NOT NULL DEFAULT now()
);

-- The transactional outbox of this context (`tutoring.lifecycle`, `tutoring.evidence`, `tutoring.safety`), written in the transaction of
-- the event it announces and relayed at least once.
CREATE TABLE IF NOT EXISTS tutoring.outbox (
    row_id      bigserial   PRIMARY KEY,
    topic       text        NOT NULL CHECK (topic IN ('tutoring.lifecycle', 'tutoring.evidence', 'tutoring.safety')),
    payload     jsonb       NOT NULL CHECK (jsonb_typeof(payload) = 'object'),
    created_at  timestamptz NOT NULL DEFAULT now(),
    done_at     timestamptz
);
CREATE INDEX IF NOT EXISTS outbox_pending ON tutoring.outbox (row_id) WHERE done_at IS NULL;

-- Belt and braces: the log is append-only for everyone, not only for the roles below.
CREATE OR REPLACE FUNCTION tutoring.refuse_update() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    RAISE EXCEPTION 'tutoring.% is append-only', TG_TABLE_NAME USING ERRCODE = 'insufficient_privilege';
END
$$;
DROP TRIGGER IF EXISTS events_are_append_only ON tutoring.events;
CREATE TRIGGER events_are_append_only BEFORE UPDATE ON tutoring.events
    FOR EACH ROW EXECUTE FUNCTION tutoring.refuse_update();

-- Row-level security on the learner-data tables (PLT-P2 S2): a transaction sees and writes only the rows of the learner it names with
-- `SELECT set_config('app.learner_id', $1, true)`; with no scope it sees nothing. Forced, so that the owner does not bypass it either.
-- The purge role may also read and delete across learners; it writes nothing.
ALTER TABLE tutoring.events ENABLE ROW LEVEL SECURITY;
ALTER TABLE tutoring.events FORCE ROW LEVEL SECURITY;
DROP POLICY IF EXISTS by_learner ON tutoring.events;
CREATE POLICY by_learner ON tutoring.events TO socratic_ai_tutor_app
    USING (learner_id = current_setting('app.learner_id', true))
    WITH CHECK (learner_id = current_setting('app.learner_id', true));
DROP POLICY IF EXISTS across_learners ON tutoring.events;
CREATE POLICY across_learners ON tutoring.events FOR SELECT TO socratic_ai_tutor_purge USING (true);
DROP POLICY IF EXISTS purge ON tutoring.events;
CREATE POLICY purge ON tutoring.events FOR DELETE TO socratic_ai_tutor_purge USING (true);

ALTER TABLE tutoring.session_index ENABLE ROW LEVEL SECURITY;
ALTER TABLE tutoring.session_index FORCE ROW LEVEL SECURITY;
DROP POLICY IF EXISTS by_learner ON tutoring.session_index;
CREATE POLICY by_learner ON tutoring.session_index TO socratic_ai_tutor_app
    USING (learner_id = current_setting('app.learner_id', true))
    WITH CHECK (learner_id = current_setting('app.learner_id', true));
DROP POLICY IF EXISTS across_learners ON tutoring.session_index;
CREATE POLICY across_learners ON tutoring.session_index FOR SELECT TO socratic_ai_tutor_purge USING (true);
DROP POLICY IF EXISTS purge ON tutoring.session_index;
CREATE POLICY purge ON tutoring.session_index FOR DELETE TO socratic_ai_tutor_purge USING (true);

ALTER TABLE tutoring.checkpoints ENABLE ROW LEVEL SECURITY;
ALTER TABLE tutoring.checkpoints FORCE ROW LEVEL SECURITY;
DROP POLICY IF EXISTS by_learner ON tutoring.checkpoints;
CREATE POLICY by_learner ON tutoring.checkpoints TO socratic_ai_tutor_app
    USING (learner_id = current_setting('app.learner_id', true))
    WITH CHECK (learner_id = current_setting('app.learner_id', true));
DROP POLICY IF EXISTS across_learners ON tutoring.checkpoints;
CREATE POLICY across_learners ON tutoring.checkpoints FOR SELECT TO socratic_ai_tutor_purge USING (true);
DROP POLICY IF EXISTS purge ON tutoring.checkpoints;
CREATE POLICY purge ON tutoring.checkpoints FOR DELETE TO socratic_ai_tutor_purge USING (true);

GRANT USAGE ON SCHEMA tutoring TO socratic_ai_tutor_app, socratic_ai_tutor_purge;
GRANT SELECT, INSERT ON tutoring.events TO socratic_ai_tutor_app;
GRANT SELECT, INSERT, UPDATE ON tutoring.session_index TO socratic_ai_tutor_app;
GRANT SELECT, INSERT, UPDATE, DELETE ON tutoring.checkpoints TO socratic_ai_tutor_app;
GRANT SELECT, DELETE ON tutoring.events, tutoring.session_index, tutoring.checkpoints TO socratic_ai_tutor_purge;

-- The outbox names no learner column and the relay moves the rows of every learner: a row is written once and only its `done_at` is ever changed.
GRANT SELECT, INSERT ON tutoring.outbox TO socratic_ai_tutor_app;
GRANT UPDATE (done_at) ON tutoring.outbox TO socratic_ai_tutor_app;
GRANT USAGE ON SEQUENCE tutoring.outbox_row_id_seq TO socratic_ai_tutor_app;
