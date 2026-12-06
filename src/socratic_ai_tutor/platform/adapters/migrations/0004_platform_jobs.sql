-- platform 0004: the runs of scheduled jobs (specs/009-platform FR-PLT-15, T052; PLT-D26).
--
-- One row per (job, slot): the slot is the instant the job was due in, which every process works out the same way (`domain/schedule.py`),
-- and the primary key is how the processes agree that one of them runs it. The row names no learner and holds no payload: a job's name, the
-- time, the count of attempts and a code (a type's name, never a message).
--
--   running   begun, not finished: past its lease (the job's timeout and a minute) another process takes it over as its next attempt
--   ok        done
--   retry     failed, and begun again by the first process to find `next_attempt_at` past
--   failed    given up on for this slot (the policy's attempts, or the body's word); an operator puts the latest one back with `jobs_admin requeue`
CREATE TABLE public.job_runs (
    name            text        NOT NULL CHECK (name ~ '^[a-z][a-z0-9]*([._-][a-z0-9]+)+$' AND length(name) <= 64),
    slot            timestamptz NOT NULL,
    attempts        integer     NOT NULL CHECK (attempts >= 1),
    started_at      timestamptz NOT NULL,
    finished_at     timestamptz,
    outcome         text        NOT NULL CHECK (outcome IN ('running', 'ok', 'retry', 'failed')),
    code            text        CHECK (code ~ '^[a-z][a-z0-9_.:-]{0,63}$'),
    next_attempt_at timestamptz,
    PRIMARY KEY (name, slot),
    CHECK ((outcome = 'running') = (finished_at IS NULL)),
    CHECK ((outcome = 'retry') = (next_attempt_at IS NOT NULL))
);

-- The scheduler runs in the API process (PLT-D24). A run is never deleted: the history is what an operator reads.
GRANT SELECT, INSERT, UPDATE ON public.job_runs TO socratic_ai_tutor_app;
