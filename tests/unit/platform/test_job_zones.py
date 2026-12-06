"""A job whose recipients live in zones with daylight-saving time (specs/009-platform FR-PLT-15, T105, PLT-Q20; PLT-D26).

A time that belongs to a learner (a weekly report at the end of the learner's own Sunday) is the learner's own zone's, which `002` and `004`
hold, and zones change their clocks on different days of the year. So the job's schedule has no zone for it: the job is due every hour
(`Every(3600)`) and its body selects, among its recipients, those whose local time has come and who have not had this week's report. This file
writes such a job as an example, runs it through the platform's scheduler over the weeks in which Los Angeles, New York, London and Sydney
change their clocks, with a zone that never changes (Phoenix) and a half-hour zone (Kolkata) beside them, and judges it against instants
written out by hand from the zones' rules for 2027 (not read from `zoneinfo`, which the example uses).

Two controls show that the judgement can fail: a body that reads each recipient's zone at its standard offset all the year misses by an hour
in the summer, and a `Weekly` schedule in one zone is the wrong time for every recipient in another. Synthetic ids only.
"""

from __future__ import annotations

import asyncio
from dataclasses import dataclass, field
from datetime import UTC, date, datetime, time, timedelta
from zoneinfo import ZoneInfo

import pytest

from socratic_ai_tutor.platform.adapters.memory_jobs import MemoryJobStore
from socratic_ai_tutor.platform.application.jobs import Job, RunOutcome, Scheduler
from socratic_ai_tutor.platform.domain.schedule import Every, Weekly, next_slot
from socratic_ai_tutor.shared.clock import ManualClock

SUNDAY, EVENING = 6, time(18, 0)
HOUR = timedelta(hours=1)

RECIPIENTS = {
    "learner-la-1": "America/Los_Angeles",  # UTC-8, UTC-7 from 2027-03-14 to 2027-11-07
    "learner-ny-1": "America/New_York",  # UTC-5, UTC-4 on the same two days
    "learner-lon-1": "Europe/London",  # UTC+0, UTC+1 from 2027-03-28 to 2027-10-31
    "learner-syd-1": "Australia/Sydney",  # UTC+11 in the southern summer, UTC+10 from 2027-04-04 to 2027-10-03
    "learner-phx-1": "America/Phoenix",  # UTC-7 all year
    "learner-del-1": "Asia/Kolkata",  # UTC+5:30 all year
}

# The two windows: from a Saturday at 00:00 UTC, so that the first Sunday is a day in; each ends on a Tuesday, after the last Sunday evening
# of every recipient. The first run of a window is a catch-up of the Sunday before it (a body does what is due *now*).
SPRING = (datetime(2027, 2, 27, tzinfo=UTC), datetime(2027, 4, 13, tzinfo=UTC))  # the Sundays of 2027-02-28 to 2027-04-11
AUTUMN = (datetime(2027, 9, 25, tzinfo=UTC), datetime(2027, 11, 16, tzinfo=UTC))  # the Sundays of 2027-09-26 to 2027-11-14


def at(month: int, day: int, hour: int) -> datetime:
    return datetime(2027, month, day, hour, tzinfo=UTC)


# What each recipient is sent, and when, in the weeks in which a clock changes: the first hourly run at or after 18:00 on their Sunday,
# written out from the rules of 2027 (the United States on 03-14 and 11-07, Europe on 03-28 and 10-31, Sydney on 04-04 and 10-03).
EXPECTED = {
    "learner-la-1": {
        date(2027, 3, 7): at(3, 8, 2),  # 18:00 at UTC-8: Monday 02:00 at UTC
        date(2027, 3, 14): at(3, 15, 1),  # the clocks went forward that morning: 18:00 at UTC-7 is an hour earlier at UTC
        date(2027, 10, 31): at(11, 1, 1),
        date(2027, 11, 7): at(11, 8, 2),  # and back: an hour later again
    },
    "learner-ny-1": {
        date(2027, 3, 7): at(3, 7, 23),
        date(2027, 3, 14): at(3, 14, 22),
        date(2027, 10, 31): at(10, 31, 22),
        date(2027, 11, 7): at(11, 7, 23),
    },
    "learner-lon-1": {
        date(2027, 3, 21): at(3, 21, 18),
        date(2027, 3, 28): at(3, 28, 17),  # Europe went forward at 01:00 UTC that day
        date(2027, 10, 24): at(10, 24, 17),
        date(2027, 10, 31): at(10, 31, 18),
    },
    "learner-syd-1": {
        date(2027, 3, 28): at(3, 28, 7),  # 18:00 at UTC+11
        date(2027, 4, 4): at(4, 4, 8),  # the clocks went back that morning: UTC+10
        date(2027, 9, 26): at(9, 26, 8),
        date(2027, 10, 3): at(10, 3, 7),  # and forward again
    },
    "learner-phx-1": {  # no change: 18:00 at UTC-7 is Monday 01:00 at UTC, in every week
        date(2027, 3, 7): at(3, 8, 1),
        date(2027, 3, 14): at(3, 15, 1),
        date(2027, 11, 7): at(11, 8, 1),
    },
    "learner-del-1": {  # 18:00 at UTC+5:30 is 12:30 at UTC: the run of 13:00, which is 18:30 there, in every week
        date(2027, 3, 7): at(3, 7, 13),
        date(2027, 3, 14): at(3, 14, 13),
        date(2027, 10, 31): at(10, 31, 13),
    },
}


@dataclass
class WeeklyReports:
    """The example job's body. Idempotent: it sends what is due now and has not been sent, whatever number of times and whenever it runs."""

    clock: ManualClock
    zones: dict[str, str]
    sent: dict[tuple[str, date], datetime] = field(default_factory=dict)
    calls: int = 0

    def offset(self, zone: ZoneInfo, now: datetime) -> timedelta:
        """How far the recipient's clock is from UTC at `now`: the zone's rules, so that its changes are followed."""
        return now.astimezone(zone).utcoffset() or timedelta(0)

    def week_due(self, zone: ZoneInfo, now: datetime) -> date:
        """The latest Sunday whose evening has come in `zone`, as a local date."""
        local = (now + self.offset(zone, now)).replace(tzinfo=None)
        sunday = local.date() - timedelta(days=(local.weekday() - SUNDAY) % 7)
        if local < datetime.combine(sunday, EVENING):
            sunday -= timedelta(days=7)
        return sunday

    async def __call__(self) -> None:
        self.calls += 1
        now = self.clock.now()
        for learner, name in self.zones.items():
            sunday = self.week_due(ZoneInfo(name), now)
            if (learner, sunday) not in self.sent:
                self.sent[(learner, sunday)] = now


class JanuaryOffsetReports(WeeklyReports):
    """The control: a body that fixes each recipient's offset at its January value and never follows a change of the clocks."""

    def offset(self, zone: ZoneInfo, now: datetime) -> timedelta:
        return datetime(now.year, 1, 15, 12, tzinfo=UTC).astimezone(zone).utcoffset() or timedelta(0)


def simulate(body: WeeklyReports, window: tuple[datetime, datetime]) -> tuple[Scheduler, MemoryJobStore]:
    """Registers the body as an hourly job and moves the clock through the window one hour at a time, asking for what is due at every hour."""
    start, end = window
    store = MemoryJobStore()
    scheduler = Scheduler(store, body.clock)
    scheduler.register(Job("progress.weekly_report", Every(3600), body))

    async def drive() -> None:
        while body.clock.now() < end:
            await scheduler.run_due()
            body.clock.advance(3600)

    assert body.clock.now() == start
    asyncio.run(drive())
    return scheduler, store


def reports(body_type: type[WeeklyReports], window: tuple[datetime, datetime]) -> tuple[WeeklyReports, MemoryJobStore]:
    body = body_type(ManualClock(window[0]), dict(RECIPIENTS))
    _, store = simulate(body, window)
    return body, store


def local_reading(learner: str, instant: datetime) -> datetime:
    return instant.astimezone(ZoneInfo(RECIPIENTS[learner]))


def misread(body: WeeklyReports, window: tuple[datetime, datetime]) -> list[tuple[str, date]]:
    """The deliveries of the window's own Sundays that are not at 18:00 to 18:59 on the recipient's own Sunday, by the recipient's own clock."""
    wrong = []
    for (learner, sunday), instant in body.sent.items():
        if sunday < sundays(window)[0]:
            continue  # the catch-up of the run that began the window is judged apart
        local = local_reading(learner, instant)
        if not (local.date() == sunday and local.weekday() == SUNDAY and time(18, 0) <= local.time() < time(19, 0)):
            wrong.append((learner, sunday))
    return wrong


def sundays(window: tuple[datetime, datetime]) -> list[date]:
    first = window[0].date() + timedelta(days=1)
    assert first.weekday() == SUNDAY
    return [first + timedelta(days=7 * week) for week in range((window[1].date() - first).days // 7 + 1) if first + timedelta(days=7 * week) < window[1].date()]


# --- the example job, through the scheduler -----------------------------------------------------------------------------------------


@pytest.fixture(scope="module", params=["spring", "autumn"])
def window_run(request: pytest.FixtureRequest) -> tuple[tuple[datetime, datetime], WeeklyReports, MemoryJobStore]:
    window = SPRING if request.param == "spring" else AUTUMN
    body, store = reports(WeeklyReports, window)
    return window, body, store


def test_the_scheduler_runs_the_hourly_job_once_for_every_hour_and_every_run_is_recorded(window_run) -> None:
    (start, end), body, store = window_run
    hours = int((end - start) / HOUR)
    assert body.calls == hours and len(store.runs) == hours
    assert {slot for (_, slot) in store.runs} == {start + HOUR * hour for hour in range(hours)}  # one run for each hour at UTC
    assert {record.outcome for record in store.runs.values()} == {RunOutcome.OK.value}


def test_every_recipient_is_sent_each_sundays_report_once_at_18_00_on_their_own_clock(window_run) -> None:
    window, body, _ = window_run
    caught_up = {(learner, sunday) for (learner, sunday) in body.sent if sunday < sundays(window)[0]}
    assert caught_up == {(learner, sundays(window)[0] - timedelta(days=7)) for learner in RECIPIENTS}  # the run that started the window
    assert all(body.sent[key] == window[0] for key in caught_up)  # at once: it was due when the process began
    for learner in RECIPIENTS:
        assert sorted(sunday for (who, sunday) in body.sent if who == learner and sunday >= sundays(window)[0]) == sundays(window)
    assert len(body.sent) == len(RECIPIENTS) * (len(sundays(window)) + 1)  # none twice, none on another day of the week
    assert misread(body, window) == []


def test_the_delivery_instants_are_those_written_out_by_hand_for_the_weeks_in_which_a_clock_changes(window_run) -> None:
    window, body, _ = window_run
    checked = 0
    for learner, weeks in EXPECTED.items():
        for sunday, instant in weeks.items():
            if window[0] <= instant < window[1]:
                assert body.sent[(learner, sunday)] == instant, (learner, sunday)
                checked += 1
    assert checked == (12 if window == SPRING else 10)  # every entry of the table that falls in the window was compared, none skipped


def test_the_tables_cover_the_weeks_of_the_changes_in_both_windows() -> None:
    entries = [instant for weeks in EXPECTED.values() for instant in weeks.values()]
    assert sum(SPRING[0] <= instant < SPRING[1] for instant in entries) == 12 and sum(AUTUMN[0] <= instant < AUTUMN[1] for instant in entries) == 10
    assert len(entries) == 22 and all(sunday.weekday() == SUNDAY for weeks in EXPECTED.values() for sunday in weeks)


def test_a_zone_that_changes_its_clocks_is_sent_at_a_different_hour_at_utc_before_and_after_and_one_that_does_not_is_not() -> None:
    hour_at_utc = {learner: {instant.hour for instant in weeks.values()} for learner, weeks in EXPECTED.items()}
    assert [len(hour_at_utc[who]) for who in ("learner-la-1", "learner-ny-1", "learner-lon-1", "learner-syd-1")] == [2, 2, 2, 2]
    assert [len(hour_at_utc[who]) for who in ("learner-phx-1", "learner-del-1")] == [1, 1]


# --- the controls: the judgement can fail ----------------------------------------------------------------------------------------------


def test_a_body_that_never_follows_a_change_of_the_clocks_is_an_hour_off_in_the_summer_for_exactly_the_zones_that_change() -> None:
    body, _ = reports(JanuaryOffsetReports, SPRING)
    wrong = misread(body, SPRING)
    assert {learner for learner, _ in wrong} == {"learner-la-1", "learner-ny-1", "learner-lon-1", "learner-syd-1"}
    assert ("learner-la-1", date(2027, 3, 14)) in wrong and ("learner-la-1", date(2027, 3, 7)) not in wrong  # right until its clocks change
    assert ("learner-syd-1", date(2027, 4, 4)) in wrong and ("learner-syd-1", date(2027, 3, 28)) not in wrong
    assert not [key for key in wrong if key[0] in ("learner-phx-1", "learner-del-1")]
    assert body.sent[("learner-la-1", date(2027, 3, 14))] != EXPECTED["learner-la-1"][date(2027, 3, 14)]


def test_one_weekly_schedule_in_one_zone_is_the_wrong_time_for_the_recipients_in_other_zones() -> None:
    operators = Weekly(SUNDAY, EVENING, "America/Los_Angeles")
    body, _ = reports(WeeklyReports, SPRING)
    sunday = date(2027, 3, 7)
    slot = next_slot(operators, datetime(2027, 3, 7, 12, tzinfo=UTC))
    assert slot == EXPECTED["learner-la-1"][sunday] and slot == body.sent[("learner-la-1", sunday)]  # right for the zone it names
    assert local_reading("learner-ny-1", slot).time() == time(21, 0)  # three hours late for New York, which the body sent at 18:00 there
    assert local_reading("learner-lon-1", slot).time() == time(2, 0) and local_reading("learner-lon-1", slot).weekday() == 0
    assert local_reading("learner-syd-1", slot).time() == time(13, 0) and local_reading("learner-syd-1", slot).weekday() == 0
    assert slot != body.sent[("learner-ny-1", sunday)] and slot != body.sent[("learner-lon-1", sunday)]
