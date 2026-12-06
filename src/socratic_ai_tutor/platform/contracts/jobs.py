"""Scheduled jobs as other contexts use them (specs/009-platform FR-PLT-15, T052; PLT-D26).

A context that has work to do on a schedule (render the week's reports, audit the outbox at night, expire the offers that are due)
exposes `Job`s, and its composition root hands them to the platform's `Scheduler`:

    Job("family.nightly_audit", Daily(time(3, 30), "America/Los_Angeles"), audits.run)
    Job("progress.weekly_report", Every(3600), reports.render_due)

The first is the operator's own time, in the zone the operator names (the code has no default zone, PLT-Q20). The second is a time that
belongs to each learner: a weekly report is due at the end of the learner's own Sunday, in the zone the learner declared (`002`, `004`),
and zones differ and change their clocks on different days of the year, so no one schedule fits them. The job is due every hour and its
body selects the recipients whose local time has come and who have not had this week's report: what is due *now*, read in the body.

The body is an async function with no argument, **idempotent**: it does what is due *now*, so that a run that is repeated, taken over
by another process or caught up late does no harm. It raises `GiveUp(code)` for a failure that will not pass and `RetryLater(code,
delay_s=...)` for one that may; any other exception is a failure that may pass, recorded by its type's name and never its message. The
scheduler runs a job once per slot across every process that serves it, tries a failed attempt again (three attempts by default), cuts
an attempt off at the job's timeout (ten minutes by default) and tells telemetry the name, the attempt and the outcome of each.
Per-process work (flushing the cost ledger) is not a job.

A schedule is `Every(seconds)` (counted from the epoch, at most a week), `Daily(at, zone)` or `Weekly(weekday, at, zone)` with
`weekday` 0 for Monday to 6 for Sunday and `at` a wall-clock time in `zone`, which follows the zone's daylight-saving changes.
"""

from __future__ import annotations

from socratic_ai_tutor.platform.application.jobs import Job
from socratic_ai_tutor.platform.contracts.outbox import GiveUp, RetryLater
from socratic_ai_tutor.platform.domain.schedule import Daily, Every, Schedule, Weekly

__all__ = ["Daily", "Every", "GiveUp", "Job", "RetryLater", "Schedule", "Weekly"]
