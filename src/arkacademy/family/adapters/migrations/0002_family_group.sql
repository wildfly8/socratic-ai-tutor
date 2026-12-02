-- The class extension of the family schema (specs/004-family FAM-2026-12-02, FAM-D27, FAM-D28; tasks T100, T107).
--
-- The `group_session` consent scope (a fifth value beside core, audio, research and vision: separate, off by default, never implied by
-- `core`: a gate that has it also has `core`), the lease's kind (a lesson or a live class: the same single slot, so a child is never in
-- a lesson and a class at once) and the class minutes of the daily ledger (a second pair `class_limit_s` / `class_used_s` with its own
-- limit captured at the pair's first use, and the class limit's setting). Additive and idempotent. No table is created, so the forced
-- row-level security of 0001 covers every new column unchanged (the policies are per row, the grants per table; the notifier's column
-- grant on `child_gate` still names two columns), and the platform's lint has nothing new to say.
--
-- The CHECK on the lease kind is NOT VALID: a lease written before this migration (there is none outside throwaway databases) has no
-- kind and is read as a lesson's; every row written from now on must have one.

ALTER TABLE family.child_gate ADD COLUMN IF NOT EXISTS lease_kind text;
ALTER TABLE family.child_gate ADD COLUMN IF NOT EXISTS class_limit_setting_s integer NOT NULL DEFAULT 3600;

ALTER TABLE family.child_gate DROP CONSTRAINT IF EXISTS child_gate_scopes_check;
ALTER TABLE family.child_gate ADD CONSTRAINT child_gate_scopes_check
    CHECK (scopes <@ ARRAY['core', 'audio', 'research', 'vision', 'group_session']);
ALTER TABLE family.child_gate DROP CONSTRAINT IF EXISTS group_session_needs_core;
ALTER TABLE family.child_gate ADD CONSTRAINT group_session_needs_core
    CHECK (NOT ('group_session' = ANY (scopes)) OR 'core' = ANY (scopes));
ALTER TABLE family.child_gate DROP CONSTRAINT IF EXISTS lease_kind_is_known;
ALTER TABLE family.child_gate ADD CONSTRAINT lease_kind_is_known
    CHECK (lease_kind IN ('lesson', 'class')) NOT VALID;
ALTER TABLE family.child_gate DROP CONSTRAINT IF EXISTS lease_kind_goes_with_the_lease;
ALTER TABLE family.child_gate ADD CONSTRAINT lease_kind_goes_with_the_lease
    CHECK (lease_session IS NOT NULL OR lease_kind IS NULL) NOT VALID;
ALTER TABLE family.child_gate DROP CONSTRAINT IF EXISTS class_limit_setting_is_not_negative;
ALTER TABLE family.child_gate ADD CONSTRAINT class_limit_setting_is_not_negative CHECK (class_limit_setting_s >= 0);

ALTER TABLE family.consent_records DROP CONSTRAINT IF EXISTS consent_records_scopes_check;
ALTER TABLE family.consent_records ADD CONSTRAINT consent_records_scopes_check
    CHECK (scopes <@ ARRAY['core', 'audio', 'research', 'vision', 'group_session']);

-- A day's lesson pair and class pair each have their own captured limit; a pair that was never used or set has none (NULL), and
-- a pair that has used time has its limit (FAM-I2 S1, S1').
ALTER TABLE family.gate_ledger ALTER COLUMN limit_s DROP NOT NULL;
ALTER TABLE family.gate_ledger ADD COLUMN IF NOT EXISTS class_limit_s integer CHECK (class_limit_s >= 0);
ALTER TABLE family.gate_ledger ADD COLUMN IF NOT EXISTS class_used_s integer NOT NULL DEFAULT 0 CHECK (class_used_s >= 0);
ALTER TABLE family.gate_ledger DROP CONSTRAINT IF EXISTS class_used_within_the_limit;
ALTER TABLE family.gate_ledger ADD CONSTRAINT class_used_within_the_limit CHECK (class_used_s <= class_limit_s);
ALTER TABLE family.gate_ledger DROP CONSTRAINT IF EXISTS a_pair_is_used_only_with_its_limit;
ALTER TABLE family.gate_ledger ADD CONSTRAINT a_pair_is_used_only_with_its_limit
    CHECK ((used_s = 0 OR limit_s IS NOT NULL) AND (class_used_s = 0 OR class_limit_s IS NOT NULL));
ALTER TABLE family.gate_ledger DROP CONSTRAINT IF EXISTS a_day_has_a_limit;
ALTER TABLE family.gate_ledger ADD CONSTRAINT a_day_has_a_limit CHECK (limit_s IS NOT NULL OR class_limit_s IS NOT NULL);
