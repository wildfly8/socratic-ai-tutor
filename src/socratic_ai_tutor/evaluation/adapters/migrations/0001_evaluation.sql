-- The evaluation context's schema (specs/007-evaluation T002; plan.md; invariants.md assumptions A1 and A3).
--
-- Additive and idempotent (`009-platform` PLT-D9). No learner data lives here: transcripts stay in `001`'s store and are referenced by
-- session id, so there is no row-level security; what the schema holds is configuration, measurements and verdicts.
--
-- Every aggregate is an append-only change log (invariants.md, "Standard rehydration"): `events` holds the logs of the versioned
-- artifacts (EVL-I1), the evaluation runs (EVL-I2, EVL-I3), the calibrations (EVL-I4), the review batches (EVL-I5) and the capability
-- benchmarks (EVL-I6). The primary key `(stream_kind, stream_id, version)` is the optimistic concurrency the code relies on: of two
-- writers that decided on the same version, one insert wins. The triggers repeat, where SQL can say it, the rules the aggregates
-- enforce (a frozen version is never edited; nothing follows a verdict; a concluded benchmark takes no more items), so that a
-- defect of the application cannot write a log the model never reaches. `verdicts` is what the deploy job reads by digest (EVL-P1).

CREATE SCHEMA IF NOT EXISTS evaluation;

DO $$
BEGIN
    CREATE DOMAIN evaluation.short_id AS text CHECK (VALUE ~ '^[A-Za-z0-9_.:-]{1,100}$');
EXCEPTION WHEN duplicate_object THEN NULL;
END
$$;

CREATE TABLE IF NOT EXISTS evaluation.events (
    stream_kind text                 NOT NULL CHECK (stream_kind IN ('artifact', 'run', 'calibration', 'review_batch', 'benchmark')),
    stream_id   evaluation.short_id  NOT NULL,
    version     integer              NOT NULL CHECK (version >= 1),
    event_type  text                 NOT NULL CHECK (event_type ~ '^[A-Z][A-Za-z0-9]{0,63}$'),
    payload     jsonb                NOT NULL CHECK (jsonb_typeof(payload) = 'object'),
    at          timestamptz          NOT NULL,
    PRIMARY KEY (stream_kind, stream_id, version)
);

-- A log is append-only for everyone, the schema's owner included (A1).
CREATE OR REPLACE FUNCTION evaluation.refuse_change() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    RAISE EXCEPTION 'evaluation.% is append-only', TG_TABLE_NAME USING ERRCODE = 'insufficient_privilege';
END
$$;

DROP TRIGGER IF EXISTS events_are_append_only ON evaluation.events;
CREATE TRIGGER events_are_append_only BEFORE UPDATE OR DELETE ON evaluation.events
    FOR EACH ROW EXECUTE FUNCTION evaluation.refuse_change();

-- The first event of a stream is its creation, and the creation event of each kind is the only one that may start one.
CREATE OR REPLACE FUNCTION evaluation.guard_append() RETURNS trigger LANGUAGE plpgsql AS $$
DECLARE
    first_type text;
BEGIN
    IF NEW.version = 1 THEN
        first_type := CASE NEW.stream_kind
            WHEN 'artifact' THEN 'ArtifactDrafted' WHEN 'run' THEN 'RunCreated' WHEN 'review_batch' THEN 'BatchCreated'
            WHEN 'calibration' THEN 'CalibrationRecorded' ELSE 'BenchmarkDefined' END;
        IF NEW.event_type <> first_type THEN
            RAISE EXCEPTION 'a % stream starts with %', NEW.stream_kind, first_type USING ERRCODE = 'check_violation';
        END IF;
    END IF;
    -- EVL-I1: a frozen version is never edited, and is frozen once.
    IF NEW.stream_kind = 'artifact' AND NEW.event_type IN ('ArtifactEdited', 'ArtifactFrozen')
       AND EXISTS (SELECT 1 FROM evaluation.events e WHERE e.stream_kind = 'artifact' AND e.stream_id = NEW.stream_id
                   AND e.event_type = 'ArtifactFrozen') THEN
        RAISE EXCEPTION 'a frozen version never changes' USING ERRCODE = 'check_violation';
    END IF;
    -- EVL-I2: nothing follows a run's verdict, and there is one.
    IF NEW.stream_kind = 'run' AND EXISTS (SELECT 1 FROM evaluation.events e WHERE e.stream_kind = 'run'
                                           AND e.stream_id = NEW.stream_id AND e.event_type = 'VerdictIssued') THEN
        RAISE EXCEPTION 'a verdict is final' USING ERRCODE = 'check_violation';
    END IF;
    -- EVL-I6: a concluded benchmark takes no more items and is not defined again; only its expiry may follow.
    IF NEW.stream_kind = 'benchmark' AND NEW.event_type <> 'BenchmarkExpired'
       AND EXISTS (SELECT 1 FROM evaluation.events e WHERE e.stream_kind = 'benchmark' AND e.stream_id = NEW.stream_id
                   AND e.event_type = 'BenchmarkConcluded') THEN
        RAISE EXCEPTION 'a concluded benchmark never changes' USING ERRCODE = 'check_violation';
    END IF;
    -- EVL-I5: a review batch's reviews are append-only, and a reviewer reviews an item once (S3).
    IF NEW.stream_kind = 'review_batch' AND NEW.event_type = 'ReviewSubmitted'
       AND EXISTS (SELECT 1 FROM evaluation.events e WHERE e.stream_kind = 'review_batch' AND e.stream_id = NEW.stream_id
                   AND e.event_type = 'ReviewSubmitted' AND e.payload->>'reviewer' = NEW.payload->>'reviewer'
                   AND e.payload->>'item_id' = NEW.payload->>'item_id') THEN
        RAISE EXCEPTION 'a review is never edited' USING ERRCODE = 'check_violation';
    END IF;
    RETURN NEW;
END
$$;

DROP TRIGGER IF EXISTS events_follow_the_aggregates_rules ON evaluation.events;
CREATE TRIGGER events_follow_the_aggregates_rules BEFORE INSERT ON evaluation.events
    FOR EACH ROW EXECUTE FUNCTION evaluation.guard_append();

CREATE INDEX IF NOT EXISTS events_by_kind ON evaluation.events (stream_kind, stream_id) WHERE version = 1;

-- The signed verdicts the deploy job reads by the exact image digest (EVL-P1 S1). One per run; immutable.
CREATE TABLE IF NOT EXISTS evaluation.verdicts (
    run_id       evaluation.short_id PRIMARY KEY,
    build_digest evaluation.short_id NOT NULL,
    result       text                NOT NULL CHECK (result IN ('Pass', 'Fail')),
    payload      jsonb               NOT NULL CHECK (jsonb_typeof(payload) = 'object' AND payload->>'result' = result
                                                     AND payload->>'build_digest' = build_digest AND payload->>'run_id' = run_id),
    signature    text                NOT NULL CHECK (signature ~ '^[0-9a-f]{64}$'),
    issued_at    timestamptz         NOT NULL
);
CREATE INDEX IF NOT EXISTS verdicts_by_digest ON evaluation.verdicts (build_digest, issued_at);

DROP TRIGGER IF EXISTS verdicts_are_immutable ON evaluation.verdicts;
CREATE TRIGGER verdicts_are_immutable BEFORE UPDATE OR DELETE ON evaluation.verdicts
    FOR EACH ROW EXECUTE FUNCTION evaluation.refuse_change();
