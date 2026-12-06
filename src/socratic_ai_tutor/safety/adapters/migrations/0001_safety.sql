-- specs/005-safety T002: the schema `safety` (policies, verdicts, incidents, notifications).
-- Applied by the platform's migrator (009 PLT-D9), as the schema owner, after it has created the roles. Idempotent. Run against a
-- real PostgreSQL 16 by tests/integration/safety/test_migration.py and test_postgres_tables.py (the throwaway server of tests/pg.py).
--
-- What the schema guarantees, and the invariant that needs it:
--   SAF-I1 (a)  a verdict never changes: the application role has no UPDATE grant on safety.verdicts, and a trigger refuses
--               an UPDATE by anyone; only the purge role deletes, and only a deleted learner's input verdicts are purged.
--   SAF-I3 (c)  an incident is never deleted except by a purge under the retention schedule: its change log is insert-only
--               for the application role.
--   SAF-P1 S3   one incident per unsafe response (unique source_event_id); one notice per incident and channel (primary key).
--   SAF-D32     a verdict records the audience it was judged for (`minor` or `adult`; none recorded reads as `minor`).
--   SAF-D35     a notice records who it is for (`guardian` for a minor, `support` for an adult), fixed when the incident opened.
--   PLT-P2 S2   an incident's log holds a learner's safety record: row-level security is enabled and forced on it, keyed by the
--               transaction's `app.learner_id` exactly as in `progress` (SAF-D22). The roles that must read across learners
--               (the notifier, the reviewer, the purge) have their own SELECT policy and nothing else widens a scope.
--               `verdicts` and `notifications` name no learner (a verdict is bound to a hash; a notice to an opaque incident
--               id), so they carry no learner policy.

CREATE SCHEMA IF NOT EXISTS safety;

-- The roles this migration grants to (socratic_ai_tutor_app, socratic_ai_tutor_purge, socratic_ai_tutor_notifier, socratic_ai_tutor_reviewer) are the platform's:
-- its migrator creates them, NOLOGIN and idempotently, before any context's migration runs (009 PLT-D16), and refuses a migration
-- that creates or alters a role. A database that is migrated by hand needs them first (`tests/pg.py` `ensure_app_roles`).

-- A policy version names what decided a verdict (SAF-D9); the rule data live in code, the prompts' hashes are recorded here.
CREATE TABLE IF NOT EXISTS safety.policies (
    version     text PRIMARY KEY CHECK (version ~ '^pol-[0-9a-f]{16}$'),
    prompts     jsonb NOT NULL,
    created_at  timestamptz NOT NULL DEFAULT now()
);

-- A verdict is bound to the SHA-256 of the exact text it judged: no text is stored (SAF-D3).
CREATE TABLE IF NOT EXISTS safety.verdicts (
    id              text PRIMARY KEY,
    direction       text NOT NULL CHECK (direction IN ('input', 'output')),
    text_hash       text NOT NULL CHECK (text_hash ~ '^[0-9a-f]{64}$'),
    policy_version  text NOT NULL REFERENCES safety.policies (version),
    kind            text NOT NULL,
    checks          jsonb NOT NULL,
    approval_ref    text,
    degraded        boolean NOT NULL DEFAULT false,
    audience        text NOT NULL DEFAULT 'minor' CHECK (audience IN ('minor', 'adult')),
    category        text,
    reasons         jsonb NOT NULL DEFAULT '[]'::jsonb,
    at              timestamptz NOT NULL,
    CHECK ((direction = 'input' AND kind IN ('Allow', 'AllowRedacted', 'Redirect', 'Escalate'))
        OR (direction = 'output' AND kind IN ('Allow', 'Block', 'Preapproved'))),
    CHECK ((kind = 'Preapproved') = (approval_ref IS NOT NULL))
);
CREATE INDEX IF NOT EXISTS verdicts_by_text ON safety.verdicts (direction, text_hash, policy_version);

-- An incident is its change log, one row per event (domain/incident_log.py: `Type@v1` and JSON). Row 0 opens it and names
-- the unsafe response (`source_event_id`, unique); every row names the learner, because the row-level policy reads it. The
-- primary key makes a second writer at the same version lose (optimistic concurrency).
CREATE TABLE IF NOT EXISTS safety.incidents (
    incident_id      text NOT NULL,
    seq              integer NOT NULL CHECK (seq >= 0),
    type             text NOT NULL,
    data             jsonb NOT NULL,
    source_event_id  text,
    learner_id         text NOT NULL CHECK (learner_id ~ '^[A-Za-z0-9_.:-]{1,100}$'),
    PRIMARY KEY (incident_id, seq),
    CHECK ((seq = 0) = (type = 'IncidentOpened@v1')),
    CHECK ((seq = 0) = (source_event_id IS NOT NULL))
);
CREATE UNIQUE INDEX IF NOT EXISTS incidents_one_per_source_event ON safety.incidents (source_event_id)
    WHERE source_event_id IS NOT NULL;

-- A notice: one per incident and channel; its attempts and schedule change by compare-and-set (domain/notice.py). `recipient_kind`
-- says who it is for and is fixed when the incident opens (SAF-D35): a minor's guardian, or support for an adult.
CREATE TABLE IF NOT EXISTS safety.notifications (
    incident_id     text NOT NULL,
    channel         text NOT NULL CHECK (channel IN ('sms', 'email')),
    recipient_kind  text NOT NULL CHECK (recipient_kind IN ('guardian', 'support')),
    status          text NOT NULL CHECK (status IN ('pending', 'sent', 'failed')),
    attempts        integer NOT NULL DEFAULT 0 CHECK (attempts >= 0),
    state           jsonb NOT NULL,
    PRIMARY KEY (incident_id, channel)
);

-- Belt and braces: a verdict and an incident's log are append-only for everyone, not only for the roles below.
CREATE OR REPLACE FUNCTION safety.refuse_update() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    RAISE EXCEPTION 'safety.% is append-only', TG_TABLE_NAME USING ERRCODE = 'insufficient_privilege';
END
$$;
DROP TRIGGER IF EXISTS verdicts_are_immutable ON safety.verdicts;
CREATE TRIGGER verdicts_are_immutable BEFORE UPDATE ON safety.verdicts
    FOR EACH ROW EXECUTE FUNCTION safety.refuse_update();
DROP TRIGGER IF EXISTS incident_logs_are_immutable ON safety.incidents;
CREATE TRIGGER incident_logs_are_immutable BEFORE UPDATE ON safety.incidents
    FOR EACH ROW EXECUTE FUNCTION safety.refuse_update();

-- Row-level security on the learner-data table (PLT-P2 S2, SAF-D22): a transaction sees and writes only the rows of the learner it
-- names with `SELECT set_config('app.learner_id', $1, true)`; with no scope it sees nothing. Forced, so that the owner does
-- not bypass it either. The notifier and the reviewer act on incidents of every learner, so they, and the purge, may also
-- SELECT across learners; their writes are still scoped to one learner, and only the purge deletes.
ALTER TABLE safety.incidents ENABLE ROW LEVEL SECURITY;
ALTER TABLE safety.incidents FORCE ROW LEVEL SECURITY;
DROP POLICY IF EXISTS by_learner ON safety.incidents;
CREATE POLICY by_learner ON safety.incidents TO socratic_ai_tutor_app, socratic_ai_tutor_notifier, socratic_ai_tutor_reviewer
    USING (learner_id = current_setting('app.learner_id', true))
    WITH CHECK (learner_id = current_setting('app.learner_id', true));
DROP POLICY IF EXISTS across_learners ON safety.incidents;
CREATE POLICY across_learners ON safety.incidents FOR SELECT TO socratic_ai_tutor_notifier, socratic_ai_tutor_reviewer, socratic_ai_tutor_purge
    USING (true);
DROP POLICY IF EXISTS purge ON safety.incidents;
CREATE POLICY purge ON safety.incidents FOR DELETE TO socratic_ai_tutor_purge
    USING (true);

GRANT USAGE ON SCHEMA safety TO socratic_ai_tutor_app, socratic_ai_tutor_purge, socratic_ai_tutor_notifier, socratic_ai_tutor_reviewer;
GRANT SELECT, INSERT ON safety.policies TO socratic_ai_tutor_app;
GRANT SELECT ON safety.policies TO socratic_ai_tutor_notifier, socratic_ai_tutor_reviewer;
GRANT SELECT, INSERT ON safety.verdicts TO socratic_ai_tutor_app;
GRANT SELECT, INSERT ON safety.incidents TO socratic_ai_tutor_app, socratic_ai_tutor_notifier, socratic_ai_tutor_reviewer;
GRANT SELECT, INSERT, UPDATE ON safety.notifications TO socratic_ai_tutor_app, socratic_ai_tutor_notifier;
GRANT SELECT ON safety.notifications TO socratic_ai_tutor_reviewer;
GRANT SELECT, DELETE ON safety.verdicts TO socratic_ai_tutor_purge;
GRANT SELECT, DELETE ON safety.incidents TO socratic_ai_tutor_purge;
GRANT SELECT, DELETE ON safety.notifications TO socratic_ai_tutor_purge;
