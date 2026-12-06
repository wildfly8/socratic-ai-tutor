"""When a scheduled job is due: the slots of an interval, a day and a week, in the zone of the families (specs/009-platform FR-PLT-15, T052,
PLT-D26). Pure functions of an instant; no clock is read."""

from __future__ import annotations

from datetime import UTC, datetime, time, timedelta, timezone

import pytest

from socratic_ai_tutor.platform.domain.schedule import Daily, Every, Weekly, check_name, latest_slot, next_slot

TOKYO, PACIFIC = "Asia/Tokyo", "America/Los_Angeles"


def at(*parts: int) -> datetime:
    return datetime(*parts, tzinfo=UTC)  # type: ignore[arg-type]


def refused(make, message: str) -> None:
    with pytest.raises(ValueError, match=f"^{message}$"):
        make()


# --- an interval ---------------------------------------------------------------------------------------------------------------------


def test_an_interval_is_counted_from_the_epoch_so_that_every_process_agrees_on_its_slots() -> None:
    quarter = Every(900)
    assert latest_slot(quarter, at(2027, 1, 18, 3, 7, 30)) == at(2027, 1, 18, 3, 0) and next_slot(quarter, at(2027, 1, 18, 3, 7, 30)) == at(2027, 1, 18, 3, 15)
    assert latest_slot(quarter, at(2027, 1, 18, 3, 15)) == at(2027, 1, 18, 3, 15)  # the instant of a slot is in it
    assert next_slot(quarter, at(2027, 1, 18, 3, 15)) == at(2027, 1, 18, 3, 30)  # and the next is strictly after
    assert latest_slot(Every(3600), at(2027, 1, 18, 3, 59, 59, 999999)) == at(2027, 1, 18, 3, 0)
    assert latest_slot(Every(86400), at(2027, 1, 18, 23, 59)) == at(2027, 1, 18, 0, 0)
    assert latest_slot(Every(1), at(2027, 1, 18, 3, 7, 30, 600000)) == at(2027, 1, 18, 3, 7, 30)


def test_an_instant_in_another_zone_has_the_slot_of_the_same_instant() -> None:
    plus_nine = datetime(2027, 1, 18, 12, 7, tzinfo=timezone(timedelta(hours=9)))  # 03:07 UTC
    assert latest_slot(Every(900), plus_nine) == at(2027, 1, 18, 3, 0) and next_slot(Every(900), plus_nine) == at(2027, 1, 18, 3, 15)
    assert latest_slot(Daily(time(3, 30), TOKYO), plus_nine).utcoffset() == timedelta(0)  # slots are always at UTC


@pytest.mark.parametrize("seconds", [0, -5, 1.5, "60", True, None, 7 * 86400 + 1])
def test_an_interval_is_a_whole_number_of_seconds_of_at_most_a_week(seconds: object) -> None:
    refused(lambda: Every(seconds), "an interval is a whole number of seconds, at most a week")  # type: ignore[arg-type]


def test_an_interval_of_a_week_and_of_a_second_are_allowed() -> None:
    assert Every(1).seconds == 1 and Every(7 * 86400).seconds == 7 * 86400


# --- a day -----------------------------------------------------------------------------------------------------------------------------


def test_a_daily_slot_is_the_wall_clock_time_in_the_zone() -> None:
    nightly = Daily(time(3, 30), TOKYO)  # 03:30 in Tokyo is 18:30 the day before at UTC
    assert latest_slot(nightly, at(2027, 1, 18, 10, 0)) == at(2027, 1, 17, 18, 30)  # 19:00 on the 18th in Tokyo: today's 03:30 has passed
    assert next_slot(nightly, at(2027, 1, 18, 10, 0)) == at(2027, 1, 18, 18, 30)
    assert latest_slot(nightly, at(2027, 1, 17, 18, 30)) == at(2027, 1, 17, 18, 30) and next_slot(nightly, at(2027, 1, 17, 18, 30)) == at(2027, 1, 18, 18, 30)
    assert latest_slot(nightly, at(2027, 1, 17, 18, 29, 59)) == at(2027, 1, 16, 18, 30)  # a second before
    assert latest_slot(Daily(time(0, 0), TOKYO), at(2027, 1, 17, 15, 0)) == at(2027, 1, 17, 15, 0)  # midnight in Tokyo
    assert latest_slot(Daily(time(23, 59, 59), "UTC"), at(2027, 1, 18, 0, 0)) == at(2027, 1, 17, 23, 59, 59)


def test_a_daily_slot_follows_the_clock_of_a_zone_that_changes_it() -> None:
    morning = Daily(time(9, 0), PACIFIC)
    assert latest_slot(morning, at(2027, 1, 18, 20, 0)) == at(2027, 1, 18, 17, 0)  # 09:00 PST is 17:00 UTC
    assert latest_slot(morning, at(2027, 7, 18, 20, 0)) == at(2027, 7, 18, 16, 0)  # 09:00 PDT is 16:00 UTC


def test_a_time_that_does_not_exist_one_day_of_the_year_is_the_moment_the_clock_would_have_shown_it() -> None:
    gap = Daily(time(2, 30), PACIFIC)  # on 2027-03-14 the clock goes from 02:00 to 03:00
    assert latest_slot(gap, at(2027, 3, 14, 12, 0)) == at(2027, 3, 14, 10, 30)  # 03:30 PDT, as 02:30 PST would be
    assert latest_slot(gap, at(2027, 3, 13, 12, 0)) == at(2027, 3, 13, 10, 30)  # an ordinary day: 02:30 PST
    assert next_slot(gap, at(2027, 3, 13, 12, 0)) == at(2027, 3, 14, 10, 30)


def test_a_time_that_happens_twice_one_day_of_the_year_is_the_first_time() -> None:
    twice = Daily(time(1, 30), PACIFIC)  # on 2027-11-07 the clock goes from 02:00 back to 01:00
    assert latest_slot(twice, at(2027, 11, 7, 12, 0)) == at(2027, 11, 7, 8, 30)  # 01:30 PDT, the first one
    assert next_slot(twice, at(2027, 11, 7, 12, 0)) == at(2027, 11, 8, 9, 30)  # the next day is 01:30 PST


@pytest.mark.parametrize(
    ("moment", "zone", "message"),
    [
        (time(3, 0, tzinfo=UTC), TOKYO, "a time of day is a wall-clock time without a zone"),
        ("03:00", TOKYO, "a time of day is a wall-clock time without a zone"),
        (time(3, 0), "Mars/Olympus", "a zone is the name of a time zone, such as America/Los_Angeles"),
        (time(3, 0), "", "a zone is the name of a time zone, such as America/Los_Angeles"),
        (time(3, 0), None, "a zone is the name of a time zone, such as America/Los_Angeles"),
    ],
)
def test_a_day_is_a_wall_clock_time_in_a_named_zone(moment: object, zone: object, message: str) -> None:
    refused(lambda: Daily(moment, zone), message)  # type: ignore[arg-type]
    refused(lambda: Weekly(0, moment, zone), message)  # type: ignore[arg-type]


# --- a week ----------------------------------------------------------------------------------------------------------------------------


def test_a_weekly_slot_is_a_weekday_and_a_time_in_the_zone_with_monday_as_zero() -> None:
    sunday_evening = Weekly(6, time(18, 0), TOKYO)  # Sunday 18:00 in Tokyo is Sunday 09:00 at UTC; 2027-01-17 is a Sunday
    assert at(2027, 1, 17).weekday() == 6
    assert latest_slot(sunday_evening, at(2027, 1, 20, 12, 0)) == at(2027, 1, 17, 9, 0)  # Wednesday: the Sunday before
    assert next_slot(sunday_evening, at(2027, 1, 20, 12, 0)) == at(2027, 1, 24, 9, 0)
    assert latest_slot(sunday_evening, at(2027, 1, 17, 9, 0)) == at(2027, 1, 17, 9, 0)  # on the slot
    assert latest_slot(sunday_evening, at(2027, 1, 17, 8, 59, 59)) == at(2027, 1, 10, 9, 0)  # a second before: last week's
    assert latest_slot(sunday_evening, at(2027, 1, 17, 9, 0, 1)) == at(2027, 1, 17, 9, 0)
    assert latest_slot(Weekly(0, time(0, 0), "UTC"), at(2027, 1, 18, 0, 0)) == at(2027, 1, 18, 0, 0)  # a Monday midnight
    assert latest_slot(Weekly(0, time(0, 0), "UTC"), at(2027, 1, 17, 23, 59)) == at(2027, 1, 11, 0, 0)


def test_a_weekday_in_the_zone_may_be_another_weekday_at_utc() -> None:
    monday_morning = Weekly(0, time(3, 0), TOKYO)  # Monday 03:00 in Tokyo is Sunday 18:00 at UTC
    assert latest_slot(monday_morning, at(2027, 1, 20, 0, 0)) == at(2027, 1, 17, 18, 0)
    assert at(2027, 1, 17, 18, 0).weekday() == 6


@pytest.mark.parametrize("weekday", [-1, 7, 1.0, "0", True, None])
def test_a_weekday_is_from_zero_for_monday_to_six_for_sunday(weekday: object) -> None:
    refused(lambda: Weekly(weekday, time(3, 0), TOKYO), "a weekday is 0 for Monday to 6 for Sunday")  # type: ignore[arg-type]


def test_every_slot_is_after_the_one_before_it_and_the_next_one_is_after_now() -> None:
    schedules = [Every(60), Every(3600), Daily(time(3, 30), TOKYO), Daily(time(2, 30), PACIFIC), Weekly(6, time(18, 0), TOKYO), Weekly(2, time(1, 30), PACIFIC)]
    for schedule in schedules:
        now = at(2027, 1, 1, 0, 0)
        while now < at(2027, 12, 31):
            latest, following = latest_slot(schedule, now), next_slot(schedule, now)
            assert latest <= now < following, (schedule, now)
            assert latest_slot(schedule, following) == following and latest_slot(schedule, following - timedelta(seconds=1)) < following
            now += timedelta(hours=7, minutes=13)


# --- names ------------------------------------------------------------------------------------------------------------------------------


@pytest.mark.parametrize("name", ["progress.weekly_report", "outcomes.delay-window", "a.b", "x" * 31 + "." + "y" * 32])
def test_a_job_is_named_by_a_code_name_of_two_or_more_segments(name: str) -> None:
    assert check_name(name) == name


@pytest.mark.parametrize("name", ["", "report", "Progress.Report", "a b.c", "a..b", ".a.b", "a.b.", "x" * 70 + ".y", "x" * 32 + "." + "y" * 32, None, 3])
def test_a_name_that_is_not_one_is_refused(name: object) -> None:
    refused(lambda: check_name(name), "a job is named by a code name such as progress.weekly_report, at most 64 characters")  # type: ignore[arg-type]
