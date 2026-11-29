-- progress 0001: the tables of the progress context (specs/002-learner-progress T002; plan.md; invariants.md A1 to A4).
--
-- Run once, by the migration runner of 009-platform, as the schema owner. The application role gets rows only through
-- row-level security keyed by the transaction's `app.child_id`, which the repository sets from the learner scope in the same
-- transaction (009-platform PLT-P2 S2); every policy is forced, so the owner does not bypass it either.

CREATE SCHEMA progress;

-- One row per learner: the version of the learner's progress (a report's cut-off) and the row that a write transaction locks
-- FOR UPDATE after the child gate's share lock, so that two transactions of one learner never interleave (A4).
CREATE TABLE progress.learner (
    learner_id text   PRIMARY KEY CHECK (learner_id ~ '^[A-Za-z0-9_.:-]{1,100}$'),
    version    bigint NOT NULL DEFAULT 0 CHECK (version >= 0)
);

-- The set E (A1): unique (learner_id, event_id); `seq` is the learner's version when the record was applied.
CREATE TABLE progress.evidence (
    learner_id   text        NOT NULL REFERENCES progress.learner ON DELETE CASCADE,
    event_id     text        NOT NULL CHECK (event_id ~ '^[A-Za-z0-9_.:-]{1,100}$'),
    seq          bigint      NOT NULL CHECK (seq >= 1),
    session_id   text        NOT NULL CHECK (session_id ~ '^[A-Za-z0-9_.:-]{1,100}$'),
    item_id      text        NOT NULL CHECK (item_id ~ '^[A-Za-z0-9_.:-]{1,100}$'),
    item_version integer     NOT NULL CHECK (item_version >= 1),
    kind         text        NOT NULL CHECK (kind IN ('introduction', 'recall')),
    outcome      text        NOT NULL CHECK (outcome IN ('answered', 'revealed', 'independent', 'unverified', 'supported', 'failed')),
    occurred_at  timestamptz NOT NULL,
    local_day    date        NOT NULL,
    PRIMARY KEY (learner_id, event_id),
    UNIQUE (learner_id, seq),
    CHECK ((kind = 'introduction' AND outcome IN ('answered', 'revealed'))
        OR (kind = 'recall' AND outcome IN ('independent', 'unverified', 'supported', 'failed')))
);

-- The closed lessons of `Life` (LRN-I4 c), from tutoring.lifecycle: the same set semantics and the same version.
CREATE TABLE progress.lessons (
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

-- σ(w): a cache of F(E_w) (LRN-I1), recomputed from `evidence` when it is rehydrated. LRN-I3's P is a table constraint: the box
-- is 1 to 5 and the next review time is the last evidence time plus the box's interval of 0, 1, 2, 4 or 7 days (in hours, so that
-- the daylight saving time of a session's time zone cannot move it).
CREATE TABLE progress.word_state (
    learner_id     text        NOT NULL REFERENCES progress.learner ON DELETE CASCADE,
    item_id        text        NOT NULL CHECK (item_id ~ '^[A-Za-z0-9_.:-]{1,100}$'),
    state          text        NOT NULL CHECK (state IN ('Introduced', 'Practicing', 'Mastered')),
    box            smallint    NOT NULL CHECK (box BETWEEN 1 AND 5),
    last_at        timestamptz NOT NULL,
    next_at        timestamptz NOT NULL,
    indep_sessions text[]      NOT NULL DEFAULT '{}',
    indep_days     date[]      NOT NULL DEFAULT '{}',
    last_recall    text        CHECK (last_recall IN ('Independent', 'Supported', 'Failed')),
    last_key_at    timestamptz NOT NULL,
    last_key_event text        NOT NULL,
    last_version   integer     NOT NULL CHECK (last_version >= 1),
    PRIMARY KEY (learner_id, item_id),
    CHECK (next_at = last_at + make_interval(hours => CASE box WHEN 1 THEN 0 WHEN 2 THEN 24 WHEN 3 THEN 48 WHEN 4 THEN 96 ELSE 168 END))
);

-- The guardian reports: immutable snapshots (LRN-I4), stored once per learner, cut-off and period. `report` is the closed record
-- of typed fields (never text); the Korean and English wording is rendered from it by fixed templates.
CREATE TABLE progress.reports (
    learner_id   text   NOT NULL REFERENCES progress.learner ON DELETE CASCADE,
    cut_off      bigint NOT NULL CHECK (cut_off >= 0),
    period_start date,
    period_end   date,
    report       jsonb  NOT NULL,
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

-- Row-level security: enabled and forced on every table that holds a child's data (PLT-P2 S2).
DO $$
DECLARE
    table_name text;
BEGIN
    FOREACH table_name IN ARRAY ARRAY['learner', 'evidence', 'lessons', 'word_state', 'reports'] LOOP
        EXECUTE format('ALTER TABLE progress.%I ENABLE ROW LEVEL SECURITY', table_name);
        EXECUTE format('ALTER TABLE progress.%I FORCE ROW LEVEL SECURITY', table_name);
        EXECUTE format('CREATE POLICY by_child ON progress.%I USING (learner_id = current_setting(''app.child_id'', true)) '
                       'WITH CHECK (learner_id = current_setting(''app.child_id'', true))', table_name);
    END LOOP;
END $$;

ALTER TABLE progress.processed_events ENABLE ROW LEVEL SECURITY;
ALTER TABLE progress.processed_events FORCE ROW LEVEL SECURITY;
CREATE POLICY by_child ON progress.processed_events
    USING (learner_id IS NULL OR learner_id = current_setting('app.child_id', true))
    WITH CHECK (learner_id IS NULL OR learner_id = current_setting('app.child_id', true));
