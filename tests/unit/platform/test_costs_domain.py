"""Cost lines without I/O: hour buckets, local days, what a line may hold, and the aggregation that the PostgreSQL store repeats in SQL
(specs/009-platform FR-PLT-13, T090, PLT-D14, PLT-D25). Synthetic figures only."""

from __future__ import annotations

from datetime import UTC, date, datetime, timedelta, timezone

import pytest

from arkacademy.platform.domain.costs import (
    CATEGORY_MODEL,
    DEFAULT_ZONE,
    UNKNOWN,
    VARIABLE_CATEGORIES,
    CostLine,
    Totals,
    UsageDay,
    UsageDelta,
    check_zone,
    clean_key,
    hour_bucket,
    local_day_of,
    micro_usd_of,
    usage_days,
    usd_text,
)

KST = timezone(timedelta(hours=9))
HOUR = datetime(2027, 1, 18, 3, 0, tzinfo=UTC)
SEOUL = "Asia/Seoul"


def refused(make, message: str) -> None:
    with pytest.raises(ValueError, match=f"^{message}$"):
        make()


# --- time -------------------------------------------------------------------------------------------------------------------------


def test_an_instant_belongs_to_the_hour_it_falls_in_at_utc() -> None:
    assert hour_bucket(datetime(2027, 1, 18, 3, 59, 59, 999999, tzinfo=UTC)) == HOUR
    assert hour_bucket(HOUR) == HOUR and hour_bucket(HOUR + timedelta(hours=1)) == HOUR + timedelta(hours=1)
    assert hour_bucket(datetime(2027, 1, 18, 12, 30, tzinfo=KST)) == HOUR  # the same instant, said in Korea
    assert hour_bucket(datetime(2027, 1, 18, 12, 30, tzinfo=KST)).utcoffset() == timedelta(0)
    refused(lambda: hour_bucket(datetime(2027, 1, 18, 3, 0)), "a time has a zone")


def test_a_bucket_is_counted_to_the_local_day_of_its_start() -> None:
    assert local_day_of(datetime(2027, 1, 17, 14, 0, tzinfo=UTC), SEOUL) == date(2027, 1, 17)
    assert local_day_of(datetime(2027, 1, 17, 15, 0, tzinfo=UTC), SEOUL) == date(2027, 1, 18)  # Korea is UTC+9, all year
    assert local_day_of(datetime(2027, 7, 17, 15, 0, tzinfo=UTC), SEOUL) == date(2027, 7, 18)
    assert local_day_of(datetime(2027, 1, 17, 15, 0, tzinfo=UTC), "UTC") == date(2027, 1, 17)
    assert local_day_of(datetime(2027, 1, 18, 7, 0, tzinfo=UTC), "America/Los_Angeles") == date(2027, 1, 17)  # Pacific time, UTC-8 in winter
    assert local_day_of(datetime(2027, 1, 18, 8, 0, tzinfo=UTC), "America/Los_Angeles") == date(2027, 1, 18)


@pytest.mark.parametrize("zone", ["Mars/Olympus", "", "../etc/passwd", "Asia//Seoul", 9, None])
def test_a_zone_is_the_name_of_a_time_zone(zone: object) -> None:
    refused(lambda: check_zone(zone), "a zone is the name of a time zone, such as Asia/Seoul")  # type: ignore[arg-type]
    refused(lambda: local_day_of(HOUR, zone), "a zone is the name of a time zone, such as Asia/Seoul")  # type: ignore[arg-type]
    assert str(check_zone(SEOUL)) == SEOUL


# --- what a line and a delta may hold ---------------------------------------------------------------------------------------------


def line(**changes: object) -> CostLine:
    fields: dict[str, object] = {"local_day": date(2027, 1, 18), "route": "tutoring.realize", "processor": "Anthropic", "category": "model",
                                 "amount_micro_usd": 1500}
    return CostLine(**{**fields, **changes})  # type: ignore[arg-type]


def test_a_cost_line_is_a_day_a_route_a_processor_a_category_and_an_amount_of_micro_dollars() -> None:
    made = line()
    assert (made.local_day, made.route, made.processor, made.category, made.amount_micro_usd) == (
        date(2027, 1, 18), "tutoring.realize", "Anthropic", "model", 1500)
    assert line(amount_micro_usd=0).amount_micro_usd == 0 and line(route="none").route == "none" and line(category="speech").category == "speech"
    assert line(processor="Microsoft Azure AI Speech").processor == "Microsoft Azure AI Speech"
    assert CATEGORY_MODEL == "model" and VARIABLE_CATEGORIES == ("model", "speech", "infrastructure")  # what `008` counts as the variable cost


@pytest.mark.parametrize(
    ("changes", "message"),
    [
        ({"local_day": datetime(2027, 1, 18, 0, 0)}, "a cost line is of a day"),
        ({"local_day": "2027-01-18"}, "a cost line is of a day"),
        ({"route": "Tutoring"}, "a route is a code name"),
        ({"route": ""}, "a route is a code name"),
        ({"route": "x" * 65}, "a route is a code name"),
        ({"category": "Speech"}, "a category is a code name"),
        ({"category": "two words"}, "a category is a code name"),
        ({"processor": ""}, "a processor is a short text"),
        ({"processor": "  "}, "a processor is a short text"),
        ({"processor": "a\nb"}, "a processor is a short text"),
        ({"processor": "x" * 81}, "a processor is a short text"),
        ({"amount_micro_usd": -1}, "an amount is a count of micro-dollars"),
        ({"amount_micro_usd": 1.5}, "an amount is a count of micro-dollars"),
        ({"amount_micro_usd": True}, "an amount is a count of micro-dollars"),
    ],
)
def test_a_cost_line_that_is_not_one_is_refused(changes: dict[str, object], message: str) -> None:
    refused(lambda: line(**changes), message)


def delta(**changes: object) -> UsageDelta:
    fields: dict[str, object] = {"bucket": HOUR, "route": "tutoring.realize", "model": "claude-opus-5-5", "processor": "Anthropic",
                                 "totals": Totals(calls=1, input_tokens=10, cost_micro_usd=100)}
    return UsageDelta(**{**fields, **changes})  # type: ignore[arg-type]


def test_a_delta_is_what_one_route_and_model_used_in_one_hour() -> None:
    made = delta()
    assert (made.bucket, made.route, made.model, made.processor, made.totals.calls) == (HOUR, "tutoring.realize", "claude-opus-5-5", "Anthropic", 1)
    assert delta(model="").model == "" and delta(totals=Totals()).totals == Totals()  # a failed call has no model


@pytest.mark.parametrize(
    ("changes", "message"),
    [
        ({"bucket": datetime(2027, 1, 18, 3, 0)}, "a bucket is an hour at UTC"),
        ({"bucket": datetime(2027, 1, 18, 3, 30, tzinfo=UTC)}, "a bucket is an hour at UTC"),
        ({"bucket": datetime(2027, 1, 18, 3, 0, 1, tzinfo=UTC)}, "a bucket is an hour at UTC"),
        ({"bucket": datetime(2027, 1, 18, 3, 0, 0, 1, tzinfo=UTC)}, "a bucket is an hour at UTC"),
        ({"bucket": datetime(2027, 1, 18, 12, 0, tzinfo=KST)}, "a bucket is an hour at UTC"),
        ({"route": "Tutoring"}, "a route is a code name"),
        ({"model": "Claude Opus"}, "a model is a code name or empty"),
        ({"model": "x" * 65}, "a model is a code name or empty"),
        ({"processor": ""}, "a processor is a short text"),
        ({"totals": Totals(calls=-1)}, "usage is counts that are not negative"),
        ({"totals": Totals(cost_micro_usd=-5)}, "usage is counts that are not negative"),
        ({"totals": Totals(unpriced_calls=-1)}, "usage is counts that are not negative"),
    ],
)
def test_a_delta_that_is_not_one_is_refused(changes: dict[str, object], message: str) -> None:
    refused(lambda: delta(**changes), message)


# --- the aggregation ----------------------------------------------------------------------------------------------------------------


def test_usage_is_summed_by_local_day_route_and_processor_inside_the_days_asked_for() -> None:
    d = date(2027, 1, 18)
    rows = [
        delta(bucket=datetime(2027, 1, 17, 14, 0, tzinfo=UTC), totals=Totals(calls=1, cost_micro_usd=7)),  # 23:00 on the 17th in Korea
        delta(bucket=datetime(2027, 1, 17, 15, 0, tzinfo=UTC), totals=Totals(calls=1, input_tokens=5, cost_micro_usd=100)),  # 00:00 on the 18th
        delta(bucket=datetime(2027, 1, 18, 14, 0, tzinfo=UTC), totals=Totals(calls=2, input_tokens=6, cost_micro_usd=200)),  # 23:00 on the 18th
        delta(bucket=datetime(2027, 1, 18, 15, 0, tzinfo=UTC), totals=Totals(calls=1, cost_micro_usd=9)),  # 00:00 on the 19th
        delta(bucket=datetime(2027, 1, 18, 3, 0, tzinfo=UTC), route="tutoring.hint", totals=Totals(calls=1, cost_micro_usd=40)),
        delta(bucket=datetime(2027, 1, 18, 3, 0, tzinfo=UTC), model="", totals=Totals(calls=1, failures=1)),  # a failed call
        delta(bucket=datetime(2027, 1, 18, 4, 0, tzinfo=UTC), processor="Other", totals=Totals(calls=1, unpriced_calls=1)),
    ]
    only_18 = usage_days(rows, d, d, SEOUL)
    assert [(u.local_day, u.route, u.processor) for u in only_18] == [
        (d, "tutoring.hint", "Anthropic"), (d, "tutoring.realize", "Anthropic"), (d, "tutoring.realize", "Other")]
    realize = next(u for u in only_18 if (u.route, u.processor) == ("tutoring.realize", "Anthropic"))
    assert realize.totals == Totals(calls=1 + 2 + 1, failures=1, input_tokens=5 + 6, cost_micro_usd=100 + 200)  # a model's and a failure's, one day's
    assert next(u for u in only_18 if u.processor == "Other").totals == Totals(calls=1, unpriced_calls=1)
    both = usage_days(rows, date(2027, 1, 17), d, SEOUL)
    assert len(both) == 4 and both[0] == UsageDay(date(2027, 1, 17), "tutoring.realize", "Anthropic", Totals(calls=1, cost_micro_usd=7))
    assert [u.local_day for u in usage_days(rows, date(2027, 1, 17), date(2027, 1, 19), SEOUL)] == sorted(u.local_day for u in usage_days(rows, date(2027, 1, 17), date(2027, 1, 19), SEOUL))
    assert usage_days(rows, date(2027, 2, 1), date(2027, 2, 2), SEOUL) == [] and usage_days([], d, d, SEOUL) == []


def test_the_same_hours_fall_on_other_days_in_another_zone() -> None:
    rows = [delta(bucket=datetime(2027, 1, 18, 3, 0, tzinfo=UTC), totals=Totals(calls=1, cost_micro_usd=5))]
    assert [u.local_day for u in usage_days(rows, date(2027, 1, 1), date(2027, 1, 31), SEOUL)] == [date(2027, 1, 18)]
    assert [u.local_day for u in usage_days(rows, date(2027, 1, 1), date(2027, 1, 31), "America/Los_Angeles")] == [date(2027, 1, 17)]


def test_the_days_asked_for_run_from_the_first_to_the_last_inclusive_and_never_backwards() -> None:
    rows = [delta(bucket=datetime(2027, 1, 18, 3, 0, tzinfo=UTC))]
    assert len(usage_days(rows, date(2027, 1, 18), date(2027, 1, 18), SEOUL)) == 1
    assert usage_days(rows, date(2027, 1, 19), date(2027, 1, 20), SEOUL) == [] and usage_days(rows, date(2027, 1, 16), date(2027, 1, 17), SEOUL) == []
    refused(lambda: usage_days(rows, date(2027, 1, 19), date(2027, 1, 18), SEOUL), "the first day is not after the last")


# --- what the ledger files under what name ----------------------------------------------------------------------------------------


def test_a_name_a_table_cannot_hold_is_tidied_or_filed_as_unknown_and_never_refused() -> None:
    assert (UNKNOWN, DEFAULT_ZONE) == ("unknown", "Asia/Seoul")
    assert clean_key("tutoring.realize", "claude-opus-5-5", "Anthropic") == ("tutoring.realize", "claude-opus-5-5", "Anthropic")
    assert clean_key("tutoring.realize", "", "Anthropic") == ("tutoring.realize", "", "Anthropic")  # a failed call names no model
    assert clean_key("Not A Route", "claude-opus-5-5", "Anthropic")[0] == "unknown"
    assert clean_key("tutoring.realize", "a-" + "b" * 70, "Anthropic")[1] == "unknown"  # a provider's model name that is no code name
    assert clean_key("tutoring.realize", "Claude Opus", "Anthropic")[1] == "unknown"
    assert clean_key("tutoring.realize", "claude-opus-5-5", "  Microsoft \n Azure\tAI  ")[2] == "Microsoft Azure AI"
    assert clean_key("tutoring.realize", "claude-opus-5-5", "")[2] == "unknown" and clean_key("r", "", "  \n ")[2] == "unknown"
    assert clean_key("tutoring.realize", "claude-opus-5-5", "bad\x00name")[2] == "unknown"
    assert clean_key("tutoring.realize", "claude-opus-5-5", "x" * 200)[2] == "x" * 80
    assert clean_key("tutoring.realize", "claude-opus-5-5", "x" * 79 + " yy")[2] == "x" * 79  # cut at 80 and tidied: no trailing space
    assert clean_key(None, None, None) == ("unknown", "unknown", "unknown")  # type: ignore[arg-type]
    for route, model, processor in [("x y", "m n", "p\x00"), ("", "Z", "\n"), ("r" * 80, "m" * 80, "p" * 800)]:
        made = UsageDelta(HOUR, *clean_key(route, model, processor), Totals())  # whatever came in, what comes out is a delta
        assert made.processor


# --- dollars and micro-dollars ---------------------------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("text", "micro"),
    [("5", 5_000_000), ("5.25", 5_250_000), ("0", 0), ("0.000001", 1), ("1234.5", 1_234_500_000), ("  7.5 ", 7_500_000), ("0.10", 100_000),
     ("12.345678", 12_345_678), ("007", 7_000_000)],
)
def test_an_amount_in_dollars_becomes_whole_micro_dollars_exactly(text: str, micro: int) -> None:
    assert micro_usd_of(text) == micro


@pytest.mark.parametrize("text", ["", "  ", "-1", "+1", "1.1234567", "abc", "1,5", "NaN", "1e2", ".5", "5.", "1_000", "$5", "5 usd", "٣"])
def test_an_amount_that_is_not_dollars_and_at_most_micro_dollars_is_refused(text: str) -> None:
    refused(lambda: micro_usd_of(text), "an amount is dollars with at most six decimals, such as 5.25")


def test_an_amount_that_is_not_a_text_is_refused_too() -> None:
    refused(lambda: micro_usd_of(5), "an amount is dollars with at most six decimals, such as 5.25")  # type: ignore[arg-type]


@pytest.mark.parametrize(("micro", "text"), [(5_250_000, "5.250000"), (1, "0.000001"), (0, "0.000000"), (1_234_567_890, "1234.567890"), (999_999, "0.999999")])
def test_micro_dollars_are_written_as_dollars_with_six_decimals(micro: int, text: str) -> None:
    assert usd_text(micro) == text and micro_usd_of(text) == micro


def test_a_negative_amount_is_not_written() -> None:
    refused(lambda: usd_text(-1), "an amount is a count of micro-dollars")
    refused(lambda: usd_text(True), "an amount is a count of micro-dollars")  # type: ignore[arg-type]
