-- platform 0005: the durable timers of a live class (specs/009-platform FR-PLT-19, T065, PLT-D31; `011` FAC-D21).
--
-- One row per (class, timer): a class's deadlines (a phase's end, the time box, the silence bound, the console-acknowledgement timeout, the
-- watchdog) are rows and not a process's memory, so that a crash loses none. The row names a class and a timer, both pseudonymous ids, the kind
-- (a closed set), the time it is due and where it is in its life; it names no child and holds no payload. The primary key makes arming idempotent.
--
--   armed      waiting for its time
--   claimed    taken by a sweep for a lease (`claimed_until`): past the lease another sweep takes it again, so a dead process loses nothing
--   fired      delivered; it is never fired again
--   cancelled  the class ended or the plan moved on
--
-- A class table (PLT-P2 S8): row-level security is forced and every statement is tied to the class by `app.class_id`, which the sweep sets under
-- each running class's own `ClassScope`. No statement reaches another class's timers and none deletes one: the history stays.
CREATE TABLE public.class_timers (
    class_id      text        NOT NULL CHECK (class_id ~ '^[A-Za-z0-9_.:-]{1,100}$'),
    timer_id      text        NOT NULL CHECK (timer_id ~ '^[A-Za-z0-9_.:-]{1,100}$'),
    kind          text        NOT NULL CHECK (kind IN ('phase', 'time_box', 'silence', 'acknowledgement', 'watchdog')),
    due_at        timestamptz NOT NULL,
    state         text        NOT NULL DEFAULT 'armed' CHECK (state IN ('armed', 'claimed', 'fired', 'cancelled')),
    claimed_until timestamptz,
    fired_at      timestamptz,
    attempts      integer     NOT NULL DEFAULT 0 CHECK (attempts >= 0),
    PRIMARY KEY (class_id, timer_id),
    CHECK ((state = 'claimed') = (claimed_until IS NOT NULL)),
    CHECK ((state = 'fired') = (fired_at IS NOT NULL))
);

CREATE INDEX class_timers_due ON public.class_timers (class_id, due_at) WHERE state IN ('armed', 'claimed');

ALTER TABLE public.class_timers ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.class_timers FORCE ROW LEVEL SECURITY;

CREATE POLICY class_timers_by_class ON public.class_timers
    USING (class_id = current_setting('app.class_id', true))
    WITH CHECK (class_id = current_setting('app.class_id', true));

GRANT SELECT, INSERT, UPDATE ON public.class_timers TO arkacademy_app;
