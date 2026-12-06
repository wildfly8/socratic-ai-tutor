-- outcomes 0001: the tables of the outcomes context (specs/008-outcomes T002; plan.md; invariants.md A1 to A3).
--
-- Run once, by the migration runner of 009-platform, as the schema owner. The aggregates are rebuilt from one append-only change log; what the
-- proofs assume of the database is enforced here as well as in the code, so that a bug in the code cannot break it:
--   OUT-I1  a protocol's log is append-only (its lock cannot be rewritten);
--   OUT-I3  a sequence number is used once and never again (unique, and no row is ever deleted), and an enrollment's number, arm, learner and
--           participant key never change (a trigger);
--   OUT-I5  a decision is a log row that is never changed; a snapshot is stored under the hash of its own content (checked here) and never replaced.
-- Rows that belong to a learner are visible to a transaction scoped to that learner (`app.learner_id`, set by the repository in the transaction) and to
-- the pilot's operations (`app.role = 'ops'`); the policies are forced, so the owner does not bypass them either (009-platform PLT-P2 S2).
-- A deletion (family.deletion) is the one change to the log: `outcomes.purge_learner`, below.

CREATE SCHEMA outcomes;

-- Streams: 'protocol:*' and 'decisions:*' hold no learner data (scope cohort); 'register:*' names learners (scope ops); 'assessment:*',
-- 'offer:*' and 'survey:*' belong to one learner (scope learner). `payload` is the event as the codec wrote it.
CREATE TABLE outcomes.event_log (
    stream   text    NOT NULL CHECK (stream ~ '^[A-Za-z0-9_.:-]{1,255}$'),
    seq      integer NOT NULL CHECK (seq >= 1),
    scope    text    NOT NULL CHECK (scope IN ('cohort', 'ops', 'learner')),
    learner_id text    CHECK (learner_id ~ '^[A-Za-z0-9_.:-]{1,100}$'),
    type     text    NOT NULL CHECK (type ~ '^[a-z]+\.[A-Za-z0-9]+$'),
    payload  jsonb   NOT NULL,
    PRIMARY KEY (stream, seq),
    CHECK ((scope = 'learner') = (learner_id IS NOT NULL)),
    CHECK (scope = CASE WHEN stream LIKE 'protocol:%' OR stream LIKE 'decisions:%' THEN 'cohort'
                        WHEN stream LIKE 'register:%' THEN 'ops' ELSE 'learner' END)
);
CREATE INDEX event_log_learner ON outcomes.event_log (learner_id) WHERE learner_id IS NOT NULL;

CREATE FUNCTION outcomes.log_is_append_only() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    IF current_setting('outcomes.purging', true) = 'on' THEN
        IF TG_OP = 'DELETE' AND OLD.scope = 'learner' THEN RETURN OLD; END IF;  -- family.deletion: a learner's own rows may be purged ...
        IF TG_OP = 'UPDATE' AND OLD.scope = 'ops' THEN RETURN NEW; END IF;  -- ... and the learner's id in the register replaced by a tombstone
    END IF;
    RAISE EXCEPTION 'the event log is append-only' USING ERRCODE = 'integrity_constraint_violation';
END $$;
CREATE TRIGGER event_log_append_only BEFORE UPDATE OR DELETE ON outcomes.event_log FOR EACH ROW EXECUTE FUNCTION outcomes.log_is_append_only();

CREATE FUNCTION outcomes.refuse_truncate() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    RAISE EXCEPTION 'this table is never truncated' USING ERRCODE = 'integrity_constraint_violation';
END $$;
CREATE TRIGGER event_log_no_truncate BEFORE TRUNCATE ON outcomes.event_log FOR EACH STATEMENT EXECUTE FUNCTION outcomes.refuse_truncate();

-- The register's read model for one learner, written in the transaction that appends the register's events (so a lesson's start, scoped to its
-- learner, reads the enrollment without reading the register). OUT-I3's P as table constraints: a number is used once, the arm is A or B, and
-- nothing about the assignment ever changes.
CREATE TABLE outcomes.enrollment_state (
    learner_id         text        PRIMARY KEY CHECK (learner_id ~ '^[A-Za-z0-9_.:-]{1,100}$'),
    seq              integer     NOT NULL UNIQUE CHECK (seq >= 1),
    participant_key  text        NOT NULL UNIQUE CHECK (participant_key ~ '^[A-Za-z0-9_.:-]{1,100}$'),
    arm              text        NOT NULL CHECK (arm IN ('A', 'B')),
    stratum          text        NOT NULL CHECK (stratum IN ('typical', 'speech_language_difference')),
    consent_epoch    integer     NOT NULL CHECK (consent_epoch >= 0),
    assent_at        timestamptz,  -- a minor's assent; an adult learner gives their own consent and has none
    enrolled_at      timestamptz NOT NULL,
    status           text        NOT NULL CHECK (status IN ('Active', 'Withdrawn', 'Completed')),
    window_opened_at timestamptz,
    ended_at         timestamptz,
    withdrawn_reason text,
    CHECK ((status = 'Active') = (ended_at IS NULL)),
    CHECK (status <> 'Completed' OR window_opened_at IS NOT NULL),
    CHECK ((status = 'Withdrawn') = (withdrawn_reason IS NOT NULL))
);

CREATE FUNCTION outcomes.assignment_is_fixed() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    IF current_setting('outcomes.purging', true) = 'on' THEN  -- family.deletion: only the learner's id changes, to a tombstone
        IF TG_OP = 'DELETE' THEN RETURN OLD; END IF;
        IF (NEW.seq, NEW.arm, NEW.participant_key, NEW.enrolled_at, NEW.status) IS NOT DISTINCT FROM (OLD.seq, OLD.arm, OLD.participant_key, OLD.enrolled_at, OLD.status) THEN
            RETURN NEW;
        END IF;
    END IF;
    IF TG_OP = 'DELETE' THEN
        RAISE EXCEPTION 'an enrollment is never deleted: its number is never reused' USING ERRCODE = 'integrity_constraint_violation';
    END IF;
    IF NEW.seq <> OLD.seq OR NEW.arm <> OLD.arm OR NEW.participant_key <> OLD.participant_key OR NEW.enrolled_at <> OLD.enrolled_at
       OR NEW.learner_id <> OLD.learner_id OR OLD.status <> 'Active' OR (OLD.window_opened_at IS NOT NULL AND NEW.window_opened_at IS DISTINCT FROM OLD.window_opened_at) THEN
        RAISE EXCEPTION 'an assignment never changes' USING ERRCODE = 'integrity_constraint_violation';
    END IF;
    RETURN NEW;
END $$;
CREATE TRIGGER enrollment_assignment_is_fixed BEFORE UPDATE OR DELETE ON outcomes.enrollment_state FOR EACH ROW EXECUTE FUNCTION outcomes.assignment_is_fixed();

-- The exposure index (OUT-I4 A3): which sessions showed a learner which claims (`<inquiry id>/<claim id>`); a cache of `001`'s lifecycle,
-- never the authority for a delayed item.
CREATE TABLE outcomes.ledger_session (
    learner_id   text        NOT NULL CHECK (learner_id ~ '^[A-Za-z0-9_.:-]{1,100}$'),
    session_id text        NOT NULL CHECK (session_id ~ '^[A-Za-z0-9_.:-]{1,100}$'),
    claims     text[]      NOT NULL DEFAULT '{}',
    concealed  text[]      NOT NULL DEFAULT '{}',
    started_at timestamptz,
    closed_at  timestamptz,
    PRIMARY KEY (learner_id, session_id),
    CHECK (started_at IS NULL OR closed_at IS NULL OR closed_at >= started_at)
);

-- The row that a transaction locks to serialize the commands on the whole register, and the row it locks per learner: FOR SHARE by a lesson's
-- start (it reads the held-out set under it), FOR UPDATE by an administration, the delay-window job and the consumers (OUT-P1 S1, OUT-I4 S3).
CREATE TABLE outcomes.register_lock (id integer PRIMARY KEY CHECK (id = 1));
CREATE TABLE outcomes.learner_lock (learner_id text PRIMARY KEY CHECK (learner_id ~ '^[A-Za-z0-9_.:-]{1,100}$'));

-- A snapshot (OUT-I5 S1): stored under the SHA-256 of its own content, which the database checks, and never changed.
CREATE TABLE outcomes.snapshot (
    snapshot_hash text        PRIMARY KEY CHECK (snapshot_hash ~ '^[0-9a-f]{64}$'),
    protocol_hash text        NOT NULL CHECK (protocol_hash ~ '^[0-9a-f]{64}$'),
    taken_at      timestamptz NOT NULL,
    content       text        NOT NULL,
    CHECK (snapshot_hash = encode(sha256(convert_to(content, 'UTF8')), 'hex'))
);
CREATE FUNCTION outcomes.snapshot_is_immutable() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    RAISE EXCEPTION 'a snapshot is never changed' USING ERRCODE = 'integrity_constraint_violation';
END $$;
CREATE TRIGGER snapshot_immutable BEFORE UPDATE OR DELETE ON outcomes.snapshot FOR EACH ROW EXECUTE FUNCTION outcomes.snapshot_is_immutable();
CREATE TRIGGER snapshot_no_truncate BEFORE TRUNCATE ON outcomes.snapshot FOR EACH STATEMENT EXECUTE FUNCTION outcomes.refuse_truncate();

-- Row-level security: enabled and forced on every table that holds a learner's data.
ALTER TABLE outcomes.event_log ENABLE ROW LEVEL SECURITY;
ALTER TABLE outcomes.event_log FORCE ROW LEVEL SECURITY;
CREATE POLICY visible ON outcomes.event_log
    USING (scope = 'cohort'
           OR current_setting('app.role', true) = 'ops'
           OR (scope = 'learner' AND learner_id = current_setting('app.learner_id', true)))
    WITH CHECK (scope = 'cohort'
                OR current_setting('app.role', true) = 'ops'
                OR (scope = 'learner' AND learner_id = current_setting('app.learner_id', true)));

DO $$
DECLARE
    table_name text;
BEGIN
    FOREACH table_name IN ARRAY ARRAY['enrollment_state', 'ledger_session', 'learner_lock'] LOOP
        EXECUTE format('ALTER TABLE outcomes.%I ENABLE ROW LEVEL SECURITY', table_name);
        EXECUTE format('ALTER TABLE outcomes.%I FORCE ROW LEVEL SECURITY', table_name);
        EXECUTE format('CREATE POLICY by_learner ON outcomes.%I USING (learner_id = current_setting(''app.learner_id'', true) '
                       'OR current_setting(''app.role'', true) = ''ops'') WITH CHECK (learner_id = current_setting(''app.learner_id'', true) '
                       'OR current_setting(''app.role'', true) = ''ops'')', table_name);
    END LOOP;
END $$;

-- family.deletion (FR-FAM-7): the learner's own rows go (assessments, offer, surveys, ledger, lock); the register keeps the enrollment, with its
-- number, arm and participant key, and the learner's id is replaced by a tombstone, so that the analysis and the snapshots, which hold only
-- participant keys, stay complete and nothing links them to the learner any more. It is the one change that the log allows (OUT-Q8).
CREATE FUNCTION outcomes.purge_learner(deleted_learner text) RETURNS text LANGUAGE plpgsql AS $$
DECLARE
    tombstone text := 'deleted-' || replace(gen_random_uuid()::text, '-', '');
BEGIN
    PERFORM set_config('outcomes.purging', 'on', true);
    DELETE FROM outcomes.event_log WHERE scope = 'learner' AND learner_id = deleted_learner;
    DELETE FROM outcomes.ledger_session WHERE learner_id = deleted_learner;
    DELETE FROM outcomes.learner_lock WHERE learner_id = deleted_learner;
    UPDATE outcomes.event_log SET payload = jsonb_set(payload, '{learner_id}', to_jsonb(tombstone))
        WHERE scope = 'ops' AND payload->>'learner_id' = deleted_learner;
    UPDATE outcomes.enrollment_state SET learner_id = tombstone WHERE learner_id = deleted_learner;
    PERFORM set_config('outcomes.purging', 'off', true);
    RETURN tombstone;
END $$;
