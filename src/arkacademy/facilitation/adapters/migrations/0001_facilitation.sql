-- specs/011-facilitation T001, T042: the schema `facilitation` (the event store of classes, the class index, the room runner's checkpoints, the outbox).
-- Applied by the platform's migrator (009 PLT-D9) as the schema owner after it has created the roles. Idempotent.
--
-- What the schema guarantees, and the invariant that needs it:
--   A1 (FAC-I1 to FAC-I6, FAC-P1 S-P1.3)  the log is append-only: the application role has no UPDATE and no DELETE grant on facilitation.events, and a
--               trigger refuses an UPDATE by anyone; only the purge role deletes (a class that ended and was purged, or a deleted child's class).
--   A2 (FAC-P4 S-P4.3)  a command is applied once: its first event is unique per (class_id, cmd_id); versions are unique and gapless per class, so a
--               writer that lost a race (two runners of one class, a teacher command racing a commit) gets a unique violation, which the committer
--               reads as "read again and decide again" (the `basis` rule makes that safe, FAC-D5).
--   PLT-P2 S8   every table here has a `class_id` column and none of the child columns (the events name children only inside their JSON payload, as the
--               class's own symbolic state with pseudonymous ids): row-level security is enabled and FORCED and the one policy of each reads
--               `app.class_id`, which the transaction sets (`select set_config('app.class_id', $1, true)`); with no scope a transaction sees nothing.
--   FAC-D21     the timers of the rooms are rows of `public.class_timers` (009), armed in the transaction of the event that sets each deadline with
--               `PgTimerStore.arm_in`; this schema holds none.
--   FAC-P2 (d), FAC-I6  the outbox row of a projection (participation, practice, alert, escalation, session) is written in the transaction of the event
--               it announces. It names no class or child column (its payloads carry pseudonymous ids and codes), so the relay, which moves the rows of
--               every class, needs no scope (as `family.outbox`, PLT-D8).
--
-- The roles granted to (arkacademy_app, arkacademy_purge) are the platform's: its migrator creates them before any context's migration runs.

CREATE SCHEMA IF NOT EXISTS facilitation;

-- The log of a class, one row per event (`Type@v1` and the payload of contracts/class-events.md). Several events may share the command that produced
-- them (`cmd_seq` counts them from 0): the command's id is unique on its first event only.
CREATE TABLE IF NOT EXISTS facilitation.events (
    class_id    text        NOT NULL CHECK (class_id ~ '^[A-Za-z0-9_.:-]{1,100}$'),
    version     integer     NOT NULL CHECK (version >= 1),
    event_id    text        NOT NULL CHECK (event_id ~ '^[A-Za-z0-9_.:-]{1,100}$'),
    cmd_id      text        NOT NULL CHECK (cmd_id ~ '^[A-Za-z0-9_.:-]{1,100}$'),
    cmd_seq     integer     NOT NULL CHECK (cmd_seq >= 0),
    type_ref    text        NOT NULL CHECK (type_ref ~ '^[A-Z][A-Za-z0-9]*@v[0-9]+$'),
    at          timestamptz NOT NULL,
    payload     jsonb       NOT NULL CHECK (jsonb_typeof(payload) = 'object'),
    PRIMARY KEY (class_id, version),
    UNIQUE (event_id)
);
CREATE UNIQUE INDEX IF NOT EXISTS events_one_command_once ON facilitation.events (class_id, cmd_id) WHERE cmd_seq = 0;

-- Where each class stands (status, time of its last event, the plan it runs): what the jobs and the console's list read.
CREATE TABLE IF NOT EXISTS facilitation.class_index (
    class_id    text        PRIMARY KEY CHECK (class_id ~ '^[A-Za-z0-9_.:-]{1,100}$'),
    status      text        NOT NULL CHECK (status IN ('Open', 'Running', 'Closing', 'Ended')),
    updated_at  timestamptz NOT NULL,
    plan_id     text        NOT NULL CHECK (plan_id ~ '^[A-Za-z0-9_.:-]{1,100}$')
);
CREATE INDEX IF NOT EXISTS class_index_by_status ON facilitation.class_index (status, updated_at);

-- The room runner's execution cursor: a node and an attempt counter, never the truth (FAC-P4 S-P4.1); replaced as a whole after every node.
CREATE TABLE IF NOT EXISTS facilitation.checkpoints (
    class_id    text        NOT NULL CHECK (class_id ~ '^[A-Za-z0-9_.:-]{1,100}$'),
    room_id     text        NOT NULL CHECK (room_id ~ '^[A-Za-z0-9_.:-]{1,100}$'),
    state       jsonb       NOT NULL CHECK (jsonb_typeof(state) = 'object'),
    updated_at  timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (class_id, room_id)
);

-- The transactional outbox (topics of contracts/class-events.md), written with the event it announces and relayed at least once.
CREATE TABLE IF NOT EXISTS facilitation.outbox (
    row_id      bigserial   PRIMARY KEY,
    topic       text        NOT NULL CHECK (topic IN ('facilitation.participation', 'facilitation.practice', 'facilitation.alert',
                                                      'facilitation.escalation', 'facilitation.session')),
    payload     jsonb       NOT NULL CHECK (jsonb_typeof(payload) = 'object'),
    created_at  timestamptz NOT NULL DEFAULT now(),
    done_at     timestamptz
);
CREATE INDEX IF NOT EXISTS outbox_pending ON facilitation.outbox (row_id) WHERE done_at IS NULL;

-- Belt and braces: the log is append-only for everyone, not only for the roles below.
CREATE OR REPLACE FUNCTION facilitation.refuse_update() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    RAISE EXCEPTION 'facilitation.% is append-only', TG_TABLE_NAME USING ERRCODE = 'insufficient_privilege';
END
$$;
DROP TRIGGER IF EXISTS events_are_append_only ON facilitation.events;
CREATE TRIGGER events_are_append_only BEFORE UPDATE ON facilitation.events
    FOR EACH ROW EXECUTE FUNCTION facilitation.refuse_update();

-- Row-level security (PLT-P2 S8): enabled and forced on the class tables; one policy each, tied to `app.class_id` in USING and WITH CHECK.
ALTER TABLE facilitation.events ENABLE ROW LEVEL SECURITY;
ALTER TABLE facilitation.events FORCE ROW LEVEL SECURITY;
DROP POLICY IF EXISTS by_class ON facilitation.events;
CREATE POLICY by_class ON facilitation.events
    USING (class_id = current_setting('app.class_id', true))
    WITH CHECK (class_id = current_setting('app.class_id', true));

ALTER TABLE facilitation.class_index ENABLE ROW LEVEL SECURITY;
ALTER TABLE facilitation.class_index FORCE ROW LEVEL SECURITY;
DROP POLICY IF EXISTS by_class ON facilitation.class_index;
CREATE POLICY by_class ON facilitation.class_index
    USING (class_id = current_setting('app.class_id', true))
    WITH CHECK (class_id = current_setting('app.class_id', true));

ALTER TABLE facilitation.checkpoints ENABLE ROW LEVEL SECURITY;
ALTER TABLE facilitation.checkpoints FORCE ROW LEVEL SECURITY;
DROP POLICY IF EXISTS by_class ON facilitation.checkpoints;
CREATE POLICY by_class ON facilitation.checkpoints
    USING (class_id = current_setting('app.class_id', true))
    WITH CHECK (class_id = current_setting('app.class_id', true));

GRANT USAGE ON SCHEMA facilitation TO arkacademy_app, arkacademy_purge;
GRANT SELECT, INSERT ON facilitation.events TO arkacademy_app;
GRANT SELECT, INSERT, UPDATE ON facilitation.class_index TO arkacademy_app;
GRANT SELECT, INSERT, UPDATE, DELETE ON facilitation.checkpoints TO arkacademy_app;
GRANT SELECT, DELETE ON facilitation.events, facilitation.class_index, facilitation.checkpoints TO arkacademy_purge;

-- The outbox names no class or child column and the relay moves the rows of every class: a row is written once and only its `done_at` changes.
GRANT SELECT, INSERT ON facilitation.outbox TO arkacademy_app;
GRANT UPDATE (done_at) ON facilitation.outbox TO arkacademy_app;
GRANT USAGE ON SEQUENCE facilitation.outbox_row_id_seq TO arkacademy_app;
