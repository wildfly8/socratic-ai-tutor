-- The family context's schema (specs/004-family; FR-FAM-1, FR-FAM-3, FR-FAM-7; FAM-D3, FAM-D4, FAM-D9, FAM-D10, FAM-D18).
--
-- Applied by the platform's migrator, as the schema owner, and idempotent (`009-platform` PLT-D9). One row per child in `child_gate`
-- is what every lesson start, lesson commit and child-data write locks: `FOR SHARE` to read, `FOR UPDATE` to change (invariants.md
-- A2). The constraints repeat the cheap parts of the invariants where a CHECK can say them (FAM-I1 (b), FAM-I2 without the
-- reservation, FAM-I3 (a)), so that a defect of the application cannot write a gate the model never reaches. Personal data of a
-- guardian (`contact`) is encrypted at rest by the platform and never reaches telemetry; a child holds a nickname, an age band
-- and interests, nothing else (FAM-D1).
--
-- Row-level security (specs/004-family T047, FAM-D18; 009-platform PLT-P2 S2, PLT-D12; constitution principle I) is part of this
-- migration, at its end, and not a migration of its own: the platform's lint runs after every migration over every table, so a
-- later migration would leave the tables unprotected in between, and the lint refuses that once its list of known gaps no longer
-- exempts them. This file had not been applied to any database but throwaway ones when the policies were added (FAM-2026-11-29).
-- The roles it names are the platform's (`socratic_ai_tutor_app`, `socratic_ai_tutor_purge`, `socratic_ai_tutor_notifier`), created by its bootstrap before
-- any migration; nothing here creates or changes a role, it only grants on this schema's tables to roles that exist.
--
-- Who sees what. The application role runs every statement of a request in one transaction that names its scope with
-- `SELECT set_config('app.child_id', $1, true)` or `set_config('app.guardian_id', $1, true)` (PLT-P2 A3); with no scope a
-- transaction sees nothing and writes nothing. Every policy is forced, so the owner does not bypass it either, and every
-- policy names the role it is for, so the owner has none: the schema owner reads no child's row either.
--
--   child scope     the rows of that child only: the gate with its ledger and log, the consent records, the entitlement, the
--                   re-consent request, the purge job, and the child's own profile (a sibling's rows are another child's).
--   guardian scope  the household the guardian is in: the household row, its guardians and its children's profiles. A guardian
--                   acts on one child's gate and records under that child's scope (`GuardianScope.learner`), never under
--                   the household's, so a guardian scope sees no gate row (PLT-P2 S5).
--   cross-child     the notifier reads households, guardians and children, and of a gate only the child and its consent status
--                   (two columns: not the lease, the blocks, the verification reference or the limit), to reach a household's
--                   guardians (SAF-P1's notices, the nightly re-consent scan); the purge reads the purge jobs to find the
--                   deletions that are due. Both only read: every write is made under one child's scope.
--
-- No role has TRUNCATE, REFERENCES or TRIGGER on these tables (TRUNCATE ignores row-level security and the append-only triggers
-- are row triggers), and they are closed to PUBLIC whatever the database's default privileges say.
--
-- Household membership is a property of the household's own row (`households.guardian_ids`), so that no policy reads the
-- table it protects (PostgreSQL refuses a policy that refers to its own table): a guardian is in a household because a
-- guardian of it put them there, and only a member can change the row (USING and WITH CHECK both name the scope's guardian).
-- The policies of `guardians` and `children` ask `households` and repeat its condition, so each one names the scope itself.

CREATE SCHEMA IF NOT EXISTS family;

DO $$
BEGIN
    CREATE DOMAIN family.short_id AS text CHECK (VALUE ~ '^[A-Za-z0-9_.:-]{1,100}$');
EXCEPTION WHEN duplicate_object THEN NULL;
END
$$;

CREATE TABLE IF NOT EXISTS family.households (
    household_id family.short_id PRIMARY KEY,
    guardian_ids text[] NOT NULL DEFAULT '{}'  -- who is in the household: what the policies of its guardians and children read
);

CREATE TABLE IF NOT EXISTS family.guardians (
    guardian_id  family.short_id PRIMARY KEY,
    household_id family.short_id NOT NULL REFERENCES family.households ON DELETE CASCADE,
    position     smallint NOT NULL DEFAULT 0,
    channel      family.short_id NOT NULL,
    contact      text NOT NULL CHECK (char_length(contact) BETWEEN 1 AND 254)
);
CREATE INDEX IF NOT EXISTS guardians_by_household ON family.guardians (household_id);

CREATE TABLE IF NOT EXISTS family.children (
    child_id     family.short_id PRIMARY KEY,
    household_id family.short_id NOT NULL REFERENCES family.households ON DELETE CASCADE,
    position     smallint NOT NULL DEFAULT 0,
    nickname     text NOT NULL CHECK (char_length(nickname) BETWEEN 1 AND 40),
    age_band     smallint NOT NULL CHECK (age_band IN (4, 5, 6)),
    interests    text[] NOT NULL DEFAULT '{}' CHECK (cardinality(interests) <= 20)
);
CREATE INDEX IF NOT EXISTS children_by_household ON family.children (household_id);

-- The child gate. Not a foreign key to `children`: the tombstone (consent `deleted`, the epoch) outlives the profile, because
-- a deleted ChildId is never reused (FAM-D4).
CREATE TABLE IF NOT EXISTS family.child_gate (
    child_id        family.short_id PRIMARY KEY,
    consent         text NOT NULL DEFAULT 'none' CHECK (consent IN ('none', 'granted', 'revoked', 'deleted')),
    scopes          text[] NOT NULL DEFAULT '{}' CHECK (scopes <@ ARRAY['core', 'audio', 'research', 'vision']),
    vpc_ref         family.short_id,
    disclosure      text[] NOT NULL DEFAULT '{}',
    epoch           integer NOT NULL DEFAULT 0 CHECK (epoch >= 0),
    blocks          text[] NOT NULL DEFAULT '{}',
    lease_session   family.short_id,
    lease_day       date,
    lease_reserved_s integer CHECK (lease_reserved_s >= 0),
    lease_epoch     integer CHECK (lease_epoch >= 0),
    limit_setting_s integer NOT NULL DEFAULT 1200 CHECK (limit_setting_s >= 0),
    CONSTRAINT granted_has_core_and_a_verification CHECK (
        consent <> 'granted' OR ('core' = ANY (scopes) AND vpc_ref IS NOT NULL)),
    CONSTRAINT one_lease_slot CHECK (
        (lease_session IS NULL) = (lease_day IS NULL)
        AND (lease_session IS NULL) = (lease_reserved_s IS NULL)
        AND (lease_session IS NULL) = (lease_epoch IS NULL))
);

-- The daily ledger: one row per day with its limit captured at the day's first entry (FAM-I2, S1).
CREATE TABLE IF NOT EXISTS family.gate_ledger (
    child_id family.short_id NOT NULL REFERENCES family.child_gate ON DELETE CASCADE,
    day      date NOT NULL,
    limit_s  integer NOT NULL CHECK (limit_s >= 0),
    used_s   integer NOT NULL DEFAULT 0 CHECK (used_s >= 0),
    PRIMARY KEY (child_id, day),
    CONSTRAINT used_within_the_limit CHECK (used_s <= limit_s)
);

-- The gate's append-only change log (the history variable of FAM-I1 (c); rehydration O4). A change is a new row.
CREATE TABLE IF NOT EXISTS family.gate_log (
    child_id    family.short_id NOT NULL REFERENCES family.child_gate,
    seq         bigint NOT NULL CHECK (seq >= 0),
    event_type  text NOT NULL CHECK (event_type ~ '^[A-Za-z][A-Za-z0-9]{0,63}$'),
    version     smallint NOT NULL DEFAULT 1 CHECK (version >= 1),
    occurred_at timestamptz NOT NULL,
    data        jsonb NOT NULL,
    PRIMARY KEY (child_id, seq)
);

-- Consent as evidence: who, when, on what verification, accepting what (FAM-D5, FAM-D11). Append-only.
CREATE TABLE IF NOT EXISTS family.consent_records (
    child_id        family.short_id NOT NULL,
    epoch           integer NOT NULL CHECK (epoch >= 1),
    kind            text NOT NULL CHECK (kind IN ('granted', 'updated', 'revoked', 'deleted')),
    guardian_id     family.short_id NOT NULL,
    at              timestamptz NOT NULL,
    scopes          text[] NOT NULL CHECK (scopes <@ ARRAY['core', 'audio', 'research', 'vision']),
    disclosure      text[] NOT NULL,
    vpc_ref         family.short_id,
    notice_version  text,
    research_assent boolean NOT NULL DEFAULT false,
    PRIMARY KEY (child_id, epoch)
);

CREATE OR REPLACE FUNCTION family.refuse_change() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    RAISE EXCEPTION '% is append-only', TG_TABLE_NAME;
END
$$;

DROP TRIGGER IF EXISTS gate_log_is_append_only ON family.gate_log;
CREATE TRIGGER gate_log_is_append_only BEFORE UPDATE OR DELETE ON family.gate_log
    FOR EACH ROW EXECUTE FUNCTION family.refuse_change();
DROP TRIGGER IF EXISTS consent_records_are_append_only ON family.consent_records;
CREATE TRIGGER consent_records_are_append_only BEFORE UPDATE OR DELETE ON family.consent_records
    FOR EACH ROW EXECUTE FUNCTION family.refuse_change();

-- The transactional outbox of this context (`family.consent`, `family.deletion`, `family.safety_ack`), written in the
-- transaction of the change it announces and relayed at least once.
CREATE TABLE IF NOT EXISTS family.outbox (
    row_id     bigserial PRIMARY KEY,
    topic      text NOT NULL CHECK (topic IN ('family.consent', 'family.deletion', 'family.safety_ack')),
    payload    jsonb NOT NULL,
    created_at timestamptz NOT NULL DEFAULT now(),
    done_at    timestamptz
);
CREATE INDEX IF NOT EXISTS outbox_pending ON family.outbox (row_id) WHERE done_at IS NULL;

-- The purge of a deleted child's data from every schema within seven days (FR-FAM-7, FAM-D10).
CREATE TABLE IF NOT EXISTS family.purge_jobs (
    child_id     family.short_id PRIMARY KEY,
    requested_at timestamptz NOT NULL,
    due_at       timestamptz NOT NULL CHECK (due_at > requested_at),
    completed_at timestamptz
);
CREATE TABLE IF NOT EXISTS family.purge_done (
    child_id    family.short_id NOT NULL REFERENCES family.purge_jobs ON DELETE CASCADE,
    schema_name text NOT NULL,
    done_at     timestamptz NOT NULL,
    PRIMARY KEY (child_id, schema_name)
);

-- Entitlement (FR-FAM-10, FAM-D13): the kind and since when; no card or bank data is held.
CREATE TABLE IF NOT EXISTS family.entitlements (
    child_id family.short_id PRIMARY KEY,
    kind     text NOT NULL CHECK (kind IN ('pilot', 'paid')),
    since    timestamptz NOT NULL
);

-- What a guardian is asked to accept again after the processor registry changed (FR-FAM-8).
CREATE TABLE IF NOT EXISTS family.reconsent_requests (
    child_id  family.short_id PRIMARY KEY,
    missing   text[] NOT NULL CHECK (cardinality(missing) >= 1),
    asked_at  timestamptz NOT NULL
);

-- Row-level security, 1: enabled and forced: the lint of 009-platform T014 refuses a child-data table without both.
ALTER TABLE family.households ENABLE ROW LEVEL SECURITY;
ALTER TABLE family.households FORCE ROW LEVEL SECURITY;
ALTER TABLE family.guardians ENABLE ROW LEVEL SECURITY;
ALTER TABLE family.guardians FORCE ROW LEVEL SECURITY;
ALTER TABLE family.children ENABLE ROW LEVEL SECURITY;
ALTER TABLE family.children FORCE ROW LEVEL SECURITY;
ALTER TABLE family.child_gate ENABLE ROW LEVEL SECURITY;
ALTER TABLE family.child_gate FORCE ROW LEVEL SECURITY;
ALTER TABLE family.gate_ledger ENABLE ROW LEVEL SECURITY;
ALTER TABLE family.gate_ledger FORCE ROW LEVEL SECURITY;
ALTER TABLE family.gate_log ENABLE ROW LEVEL SECURITY;
ALTER TABLE family.gate_log FORCE ROW LEVEL SECURITY;
ALTER TABLE family.consent_records ENABLE ROW LEVEL SECURITY;
ALTER TABLE family.consent_records FORCE ROW LEVEL SECURITY;
ALTER TABLE family.entitlements ENABLE ROW LEVEL SECURITY;
ALTER TABLE family.entitlements FORCE ROW LEVEL SECURITY;
ALTER TABLE family.reconsent_requests ENABLE ROW LEVEL SECURITY;
ALTER TABLE family.reconsent_requests FORCE ROW LEVEL SECURITY;
ALTER TABLE family.purge_jobs ENABLE ROW LEVEL SECURITY;
ALTER TABLE family.purge_jobs FORCE ROW LEVEL SECURITY;
ALTER TABLE family.purge_done ENABLE ROW LEVEL SECURITY;
ALTER TABLE family.purge_done FORCE ROW LEVEL SECURITY;

-- Row-level security, 2: the household, its guardians and its children's profiles: by the guardian's scope.
DROP POLICY IF EXISTS by_guardian ON family.households;
CREATE POLICY by_guardian ON family.households TO socratic_ai_tutor_app
    USING (NULLIF(current_setting('app.guardian_id', true), '') = ANY (guardian_ids))
    WITH CHECK (NULLIF(current_setting('app.guardian_id', true), '') = ANY (guardian_ids));
DROP POLICY IF EXISTS across_households ON family.households;
CREATE POLICY across_households ON family.households FOR SELECT TO socratic_ai_tutor_notifier USING (true);

DROP POLICY IF EXISTS by_household ON family.guardians;
CREATE POLICY by_household ON family.guardians TO socratic_ai_tutor_app
    USING (household_id IN (SELECT h.household_id FROM family.households h
                             WHERE NULLIF(current_setting('app.guardian_id', true), '') = ANY (h.guardian_ids)))
    WITH CHECK (household_id IN (SELECT h.household_id FROM family.households h
                                  WHERE NULLIF(current_setting('app.guardian_id', true), '') = ANY (h.guardian_ids)));
DROP POLICY IF EXISTS across_households ON family.guardians;
CREATE POLICY across_households ON family.guardians FOR SELECT TO socratic_ai_tutor_notifier USING (true);

DROP POLICY IF EXISTS by_household ON family.children;
CREATE POLICY by_household ON family.children TO socratic_ai_tutor_app
    USING (household_id IN (SELECT h.household_id FROM family.households h
                             WHERE NULLIF(current_setting('app.guardian_id', true), '') = ANY (h.guardian_ids)))
    WITH CHECK (household_id IN (SELECT h.household_id FROM family.households h
                                  WHERE NULLIF(current_setting('app.guardian_id', true), '') = ANY (h.guardian_ids)));
-- A child reads its own profile (the realizer's context, 001), and the deletion of the child removes it under the child's scope.
DROP POLICY IF EXISTS by_child ON family.children;
CREATE POLICY by_child ON family.children FOR SELECT TO socratic_ai_tutor_app
    USING (child_id = current_setting('app.child_id', true));
DROP POLICY IF EXISTS by_child_purge ON family.children;
CREATE POLICY by_child_purge ON family.children FOR DELETE TO socratic_ai_tutor_app
    USING (child_id = current_setting('app.child_id', true));
DROP POLICY IF EXISTS across_households ON family.children;
CREATE POLICY across_households ON family.children FOR SELECT TO socratic_ai_tutor_notifier USING (true);

-- Row-level security, 3: everything else a child has: by the child's scope.
DROP POLICY IF EXISTS by_child ON family.child_gate;
CREATE POLICY by_child ON family.child_gate TO socratic_ai_tutor_app
    USING (child_id = current_setting('app.child_id', true))
    WITH CHECK (child_id = current_setting('app.child_id', true));
DROP POLICY IF EXISTS across_children ON family.child_gate;
CREATE POLICY across_children ON family.child_gate FOR SELECT TO socratic_ai_tutor_notifier USING (true);

DROP POLICY IF EXISTS by_child ON family.gate_ledger;
CREATE POLICY by_child ON family.gate_ledger TO socratic_ai_tutor_app
    USING (child_id = current_setting('app.child_id', true))
    WITH CHECK (child_id = current_setting('app.child_id', true));

DROP POLICY IF EXISTS by_child ON family.gate_log;
CREATE POLICY by_child ON family.gate_log TO socratic_ai_tutor_app
    USING (child_id = current_setting('app.child_id', true))
    WITH CHECK (child_id = current_setting('app.child_id', true));

DROP POLICY IF EXISTS by_child ON family.consent_records;
CREATE POLICY by_child ON family.consent_records TO socratic_ai_tutor_app
    USING (child_id = current_setting('app.child_id', true))
    WITH CHECK (child_id = current_setting('app.child_id', true));

DROP POLICY IF EXISTS by_child ON family.entitlements;
CREATE POLICY by_child ON family.entitlements TO socratic_ai_tutor_app
    USING (child_id = current_setting('app.child_id', true))
    WITH CHECK (child_id = current_setting('app.child_id', true));

DROP POLICY IF EXISTS by_child ON family.reconsent_requests;
CREATE POLICY by_child ON family.reconsent_requests TO socratic_ai_tutor_app
    USING (child_id = current_setting('app.child_id', true))
    WITH CHECK (child_id = current_setting('app.child_id', true));

DROP POLICY IF EXISTS by_child ON family.purge_jobs;
CREATE POLICY by_child ON family.purge_jobs TO socratic_ai_tutor_app
    USING (child_id = current_setting('app.child_id', true))
    WITH CHECK (child_id = current_setting('app.child_id', true));
DROP POLICY IF EXISTS across_children ON family.purge_jobs;
CREATE POLICY across_children ON family.purge_jobs FOR SELECT TO socratic_ai_tutor_purge USING (true);

DROP POLICY IF EXISTS by_child ON family.purge_done;
CREATE POLICY by_child ON family.purge_done TO socratic_ai_tutor_app
    USING (child_id = current_setting('app.child_id', true))
    WITH CHECK (child_id = current_setting('app.child_id', true));
DROP POLICY IF EXISTS across_children ON family.purge_done;
CREATE POLICY across_children ON family.purge_done FOR SELECT TO socratic_ai_tutor_purge USING (true);

-- Privileges, 4: what each role needs and no more. A row lock needs UPDATE (`SELECT ... FOR SHARE` on the gate), and it applies
-- the UPDATE policy as well as the SELECT policy, so a lock on another child's gate is taken on no row.
REVOKE ALL ON ALL TABLES IN SCHEMA family FROM PUBLIC;
GRANT USAGE ON SCHEMA family TO socratic_ai_tutor_app, socratic_ai_tutor_purge, socratic_ai_tutor_notifier;

GRANT SELECT, INSERT ON family.households TO socratic_ai_tutor_app;
GRANT UPDATE (guardian_ids) ON family.households TO socratic_ai_tutor_app;
GRANT SELECT, INSERT, UPDATE, DELETE ON family.guardians TO socratic_ai_tutor_app;
GRANT SELECT, INSERT, UPDATE, DELETE ON family.children TO socratic_ai_tutor_app;
GRANT SELECT, INSERT, UPDATE ON family.child_gate TO socratic_ai_tutor_app;
GRANT SELECT, INSERT, UPDATE, DELETE ON family.gate_ledger TO socratic_ai_tutor_app;
GRANT SELECT, INSERT ON family.gate_log TO socratic_ai_tutor_app;
GRANT SELECT, INSERT ON family.consent_records TO socratic_ai_tutor_app;
GRANT SELECT, INSERT, UPDATE ON family.entitlements TO socratic_ai_tutor_app;
GRANT SELECT, INSERT, UPDATE, DELETE ON family.reconsent_requests TO socratic_ai_tutor_app;
GRANT SELECT, INSERT, UPDATE ON family.purge_jobs TO socratic_ai_tutor_app;
GRANT SELECT, INSERT, UPDATE ON family.purge_done TO socratic_ai_tutor_app;

-- The outbox names no child column (its payloads carry pseudonymous ids and codes, never a word of a child's or a contact), and
-- the relay moves the rows of every child (PLT-D8): a row is written once and only its `done_at` is ever changed.
GRANT SELECT, INSERT ON family.outbox TO socratic_ai_tutor_app;
GRANT UPDATE (done_at) ON family.outbox TO socratic_ai_tutor_app;
GRANT USAGE ON SEQUENCE family.outbox_row_id_seq TO socratic_ai_tutor_app;

GRANT SELECT ON family.households, family.guardians, family.children TO socratic_ai_tutor_notifier;
GRANT SELECT (child_id, consent) ON family.child_gate TO socratic_ai_tutor_notifier;
GRANT SELECT ON family.purge_jobs, family.purge_done TO socratic_ai_tutor_purge;
