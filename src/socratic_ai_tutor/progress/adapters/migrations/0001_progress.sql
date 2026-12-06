-- progress 0001: the tables of the progress context, per concept (specs/002-learner-progress T064; data-model.md §5; invariants.md A1 to A5).
--
-- Rewritten in place for the concept model (LRN-2026-12-03 b): nothing was deployed, so the earlier tables held only test data.
--
-- Run once, by the migration runner of 009-platform, as the schema owner. The application role gets rows only through row-level
-- security keyed by the transaction's `app.learner_id`, which the repository sets from the learner scope in the same transaction
-- (009-platform PLT-P2 S2); every policy is forced, so the owner does not bypass it either. `learner_id` stays the scope's name until the
-- mechanical rename to `learner`.

CREATE SCHEMA progress;

-- One row per learner: the version of the learner's progress (a report's cut-off) and the row that a write transaction locks
-- FOR UPDATE after the gate's share lock, so that two transactions of one learner never interleave (A4).
CREATE TABLE progress.learner (
    learner_id text   PRIMARY KEY CHECK (learner_id ~ '^[A-Za-z0-9_.:-]{1,100}$'),
    version    bigint NOT NULL DEFAULT 0 CHECK (version >= 0)
);

-- The set E (A1): one record for each event and concept; `seq` is the learner's version when the record was applied. The records of one
-- resolved question that credits several concepts are several rows, written in one transaction with the event's `processed_events` row
-- (A5): wholly or not at all.
CREATE TABLE progress.evidence (
    learner_id      text        NOT NULL REFERENCES progress.learner ON DELETE CASCADE,
    event_id        text        NOT NULL CHECK (event_id ~ '^[A-Za-z0-9_.:-]{1,100}$'),
    concept_id      text        NOT NULL CHECK (concept_id ~ '^[A-Za-z0-9_.:-]{1,100}$'),
    seq             bigint      NOT NULL CHECK (seq >= 1),
    session_id      text        NOT NULL CHECK (session_id ~ '^[A-Za-z0-9_.:-]{1,100}$'),
    inquiry_id      text        NOT NULL CHECK (inquiry_id ~ '^[A-Za-z0-9_.:-]{1,100}$'),
    inquiry_version integer     NOT NULL CHECK (inquiry_version >= 1),
    claim_id        text        NOT NULL CHECK (claim_id ~ '^[A-Za-z0-9_.:-]{1,100}$'),
    outcome         text        NOT NULL CHECK (outcome IN ('independent', 'unverified', 'supported', 'explained')),
    occurred_at     timestamptz NOT NULL,
    local_day       date        NOT NULL,
    PRIMARY KEY (learner_id, event_id, concept_id),
    UNIQUE (learner_id, seq)
);

-- The closed sessions of `Life` (LRN-I4 c), from tutoring.lifecycle: the same set semantics and the same version.
CREATE TABLE progress.session_facts (
    learner_id     text        NOT NULL REFERENCES progress.learner ON DELETE CASCADE,
    event_id       text        NOT NULL CHECK (event_id ~ '^[A-Za-z0-9_.:-]{1,100}$'),
    seq            bigint      NOT NULL CHECK (seq >= 1),
    session_id     text        NOT NULL CHECK (session_id ~ '^[A-Za-z0-9_.:-]{1,100}$'),
    closed_at      timestamptz NOT NULL,
    local_day      date        NOT NULL,
    completed      boolean     NOT NULL,
    active_seconds integer     NOT NULL CHECK (active_seconds BETWEEN 0 AND 86400),
    PRIMARY KEY (learner_id, event_id),
    UNIQUE (learner_id, seq)
);

-- σ(c): a cache of F(E_c) (LRN-I1), recomputed from `evidence` when it is rehydrated and never trusted. What the proofs say of a
-- snapshot is a table constraint, so that a bug cannot write one that breaks them:
--   LRN-I3 P: the box is 1 to 5 and the next review time is the last evidence time plus the box's interval of 0, 1, 2, 4 or 7 days
--             (counted in hours, so that the daylight saving time of a zone cannot move it);
--   LRN-I2 P: a concept is Understood exactly when independent records exist from two sessions on two local days and the last verified
--             record is Independent (the converse keeps the cache from holding back what the evidence shows); it is Met exactly when no
--             independent record exists; only a concept with nothing but unverified records has no last articulation.
-- The key of the last record in canonical order is (last_at, last_event_id, concept_id).
CREATE TABLE progress.concept_state (
    learner_id           text        NOT NULL REFERENCES progress.learner ON DELETE CASCADE,
    concept_id           text        NOT NULL CHECK (concept_id ~ '^[A-Za-z0-9_.:-]{1,100}$'),
    state                text        NOT NULL CHECK (state IN ('Met', 'Practicing', 'Understood')),
    box                  smallint    NOT NULL CHECK (box BETWEEN 1 AND 5),
    last_at              timestamptz NOT NULL,
    next_at              timestamptz NOT NULL,
    indep_sessions       text[]      NOT NULL DEFAULT '{}',
    indep_days           date[]      NOT NULL DEFAULT '{}',
    last_articulation    text        CHECK (last_articulation IN ('Independent', 'Supported', 'Explained')),
    last_event_id        text        NOT NULL CHECK (last_event_id ~ '^[A-Za-z0-9_.:-]{1,100}$'),
    last_inquiry_id      text        NOT NULL CHECK (last_inquiry_id ~ '^[A-Za-z0-9_.:-]{1,100}$'),
    last_inquiry_version integer     NOT NULL CHECK (last_inquiry_version >= 1),
    PRIMARY KEY (learner_id, concept_id),
    CHECK (next_at = last_at + make_interval(hours => CASE box WHEN 1 THEN 0 WHEN 2 THEN 24 WHEN 3 THEN 48 WHEN 4 THEN 96 ELSE 168 END)),
    CHECK ((cardinality(indep_sessions) = 0) = (cardinality(indep_days) = 0)),
    CHECK ((state = 'Met') = (cardinality(indep_sessions) = 0)),
    CHECK ((state = 'Understood') = (cardinality(indep_sessions) >= 2 AND cardinality(indep_days) >= 2
                                     AND last_articulation IS NOT DISTINCT FROM 'Independent')),
    CHECK (last_articulation IS NOT NULL OR state = 'Met')
);

-- The reports: immutable snapshots (LRN-I4), stored once per learner, cut-off and period and never updated. `report` is the closed record
-- of typed fields (never text); the English wording is rendered from it by fixed templates. `ordinal` is the order of rendering.
CREATE TABLE progress.reports (
    ordinal      bigint GENERATED ALWAYS AS IDENTITY,
    learner_id   text   NOT NULL REFERENCES progress.learner ON DELETE CASCADE,
    cut_off      bigint NOT NULL CHECK (cut_off >= 0),
    period_start date,
    period_end   date,
    report       jsonb  NOT NULL CHECK (jsonb_typeof(report) = 'object'),
    CHECK ((period_start IS NULL) = (period_end IS NULL)),
    CHECK (period_end IS NULL OR period_end >= period_start)
);
CREATE UNIQUE INDEX reports_once ON progress.reports
    (learner_id, cut_off, coalesce(period_start, '-infinity'::date), coalesce(period_end, 'infinity'::date));

-- What was done with each published event (SC-LRN-2): unique event_id; a drop for lack of consent carries no learner (FAM-P1).
CREATE TABLE progress.processed_events (
    event_id   text PRIMARY KEY CHECK (event_id ~ '^[A-Za-z0-9_.:-]{1,100}$'),
    topic      text NOT NULL,
    handled    text NOT NULL CHECK (handled IN ('applied', 'duplicate', 'conflict', 'dropped', 'ignored')),
    reason     text,
    learner_id text,
    CHECK ((handled = 'dropped') = (reason IS NOT NULL))
);

-- Row-level security: enabled and forced on every table that holds a learner's data (PLT-P2 S2).
DO $$
DECLARE
    table_name text;
BEGIN
    FOREACH table_name IN ARRAY ARRAY['learner', 'evidence', 'session_facts', 'concept_state', 'reports'] LOOP
        EXECUTE format('ALTER TABLE progress.%I ENABLE ROW LEVEL SECURITY', table_name);
        EXECUTE format('ALTER TABLE progress.%I FORCE ROW LEVEL SECURITY', table_name);
        EXECUTE format('CREATE POLICY by_learner ON progress.%I USING (learner_id = current_setting(''app.learner_id'', true)) '
                       'WITH CHECK (learner_id = current_setting(''app.learner_id'', true))', table_name);
    END LOOP;
END $$;

ALTER TABLE progress.processed_events ENABLE ROW LEVEL SECURITY;
ALTER TABLE progress.processed_events FORCE ROW LEVEL SECURITY;
CREATE POLICY by_learner ON progress.processed_events
    USING (learner_id IS NULL OR learner_id = current_setting('app.learner_id', true))
    WITH CHECK (learner_id IS NULL OR learner_id = current_setting('app.learner_id', true));
