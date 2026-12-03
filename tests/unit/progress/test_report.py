"""The guardian report record and how it is built (LRN-I4, LRN-D6; FR-LRN-6): facts only, a closed set of typed fields."""

from __future__ import annotations

import dataclasses
from dataclasses import FrozenInstanceError, fields
from datetime import date, datetime, timedelta

import pytest

from socratic_ai_tutor.progress.domain.evidence import Outcome
from socratic_ai_tutor.progress.domain.report import DatedItem, GuardianReport, ReportPeriod, build_report
from tests.property.progress.strategies import LEARNER, intro, lesson, local_day_of, at, progress_of, recall

I = Outcome.INDEPENDENT
JAN18, JAN19, JAN20 = date(2027, 1, 18), date(2027, 1, 19), date(2027, 1, 20)


def report_of(*records, period: ReportPeriod | None = None) -> GuardianReport:
    return progress_of(*records).render_report(period)[1]


def test_a_report_is_a_closed_record_of_typed_fields_and_nothing_else() -> None:
    # LRN-I4 (d): no feeling, attention, effort, frustration, comparison, score or free text can be a field
    assert [(f.name, str(f.type)) for f in fields(GuardianReport)] == [
        ("learner_id", "str"), ("cut_off", "int"), ("period", "ReportPeriod | None"),
        ("met", "tuple[DatedItem, ...]"), ("recalled", "tuple[DatedItem, ...]"), ("mastered", "tuple[str, ...]"),
        ("lessons_completed", "int"), ("active_minutes", "int")]
    assert [(f.name, str(f.type)) for f in fields(DatedItem)] == [("item_id", "str"), ("day", "date")]
    assert [(f.name, str(f.type)) for f in fields(ReportPeriod)] == [("start", "date"), ("end", "date")]


def test_a_report_is_immutable() -> None:
    report = report_of(intro("evt-1"))
    with pytest.raises(FrozenInstanceError):
        report.cut_off = 9  # type: ignore[misc]


def test_a_report_with_no_evidence_states_nothing() -> None:
    report = build_report(LEARNER, 0, [], {}, [], None)
    assert report == GuardianReport(LEARNER, 0, None, (), (), (), 0, 0)
    assert report_of() == report


def test_the_report_lists_what_was_met_recalled_on_their_own_and_mastered() -> None:
    report = report_of(
        intro("evt-1", 0), recall("evt-2", I, 1, session="sess-1"), recall("evt-3", I, 25, session="sess-2"),  # brave: mastered
        intro("evt-4", 2, item="item-calm"), recall("evt-5", Outcome.SUPPORTED, 3, item="item-calm"),  # calm: met only
        recall("evt-6", Outcome.UNVERIFIED, 30, item="item-dog"),  # dog: heard doubtfully, once
        recall("evt-7", Outcome.FAILED, 31, item="item-moon"),  # moon: revealed
    )
    assert report.met == (DatedItem("item-brave", JAN18), DatedItem("item-calm", JAN18), DatedItem("item-dog", JAN19),
                          DatedItem("item-moon", JAN19))
    assert report.recalled == (DatedItem("item-brave", JAN18),)
    assert report.mastered == ("item-brave",)


def test_a_word_with_only_unverified_recalls_is_met_and_not_recalled_on_its_own() -> None:
    report = report_of(intro("evt-1", 0), recall("evt-2", Outcome.UNVERIFIED, 1), recall("evt-3", Outcome.UNVERIFIED, 25))
    assert [d.item_id for d in report.met] == ["item-brave"]
    assert report.recalled == () and report.mastered == ()


def test_a_word_with_only_supported_recalls_is_not_recalled_on_its_own() -> None:
    report = report_of(intro("evt-1", 0), recall("evt-2", Outcome.SUPPORTED, 1))
    assert report.recalled == () and report.mastered == ()


def test_an_introduction_alone_is_not_a_recall() -> None:
    report = report_of(intro("evt-1", 0, outcome=Outcome.REVEALED))
    assert [d.item_id for d in report.met] == ["item-brave"] and report.recalled == ()


def test_a_word_first_seen_in_a_recall_is_met_on_the_day_of_that_recall() -> None:
    # F folds the recall of an unseen word as its introduction (invariants.md), so the report agrees with the state
    report = report_of(recall("evt-1", I, 2))
    assert report.met == (DatedItem("item-brave", JAN18),) and report.recalled == (DatedItem("item-brave", JAN18),)


def test_the_date_of_a_word_is_the_day_of_its_first_evidence_in_canonical_order() -> None:
    late_first = report_of(intro("evt-2", 30), intro("evt-1", 0))  # the earlier record arrives last
    assert late_first.met == (DatedItem("item-brave", JAN18),)
    recalled = report_of(intro("evt-1", 0), recall("evt-3", I, 30), recall("evt-2", I, 1))
    assert recalled.recalled == (DatedItem("item-brave", JAN18),)  # the first independent recall, not the first arrival
    assert report_of(intro("evt-1", 0), recall("evt-2", I, 30)).recalled == (DatedItem("item-brave", JAN19),)


def test_the_local_day_of_the_evidence_is_the_date_not_the_utc_day() -> None:
    record = intro("evt-1", 15)  # 00:00 the next day in Seoul
    assert record.occurred_at.date() == JAN18 and local_day_of(record.occurred_at) == JAN19
    assert report_of(record).met == (DatedItem("item-brave", JAN19),)


def test_lists_are_ordered_by_day_then_item_and_mastered_by_item() -> None:
    report = report_of(intro("evt-1", 30, item="item-brave"), intro("evt-2", 0, item="item-moon"),
                       intro("evt-3", 0, item="item-calm"), intro("evt-4", 30, item="item-dog"))
    assert [(d.item_id, d.day) for d in report.met] == [
        ("item-calm", JAN18), ("item-moon", JAN18), ("item-brave", JAN19), ("item-dog", JAN19)]


def test_mastered_words_are_listed_by_item() -> None:
    records = []
    for number, item in enumerate(("item-moon", "item-brave")):
        records += [intro(f"evt-{number}a", 0, item=item), recall(f"evt-{number}b", I, 1, item=item, session="sess-1"),
                    recall(f"evt-{number}c", I, 25, item=item, session="sess-2")]
    assert report_of(*records).mastered == ("item-brave", "item-moon")


# --- lessons and minutes (LRN-I4 c) -------------------------------------------------------------------------------------------


def test_lessons_completed_and_whole_active_minutes_are_counted_from_the_lesson_facts() -> None:
    report = report_of(lesson("life-1", seconds=540), lesson("life-2", hours=1, completed=False, seconds=125),
                       lesson("life-3", hours=2, seconds=59))
    assert report.lessons_completed == 2 and report.active_minutes == 12  # 724 s: whole minutes, never rounded up


def test_the_minutes_are_summed_before_they_are_floored() -> None:
    report = report_of(lesson("life-1", seconds=59), lesson("life-2", hours=1, seconds=59))
    assert report.active_minutes == 1  # 118 s, not 0 + 0


def test_a_lesson_with_no_active_time_counts_as_a_lesson_and_adds_no_minutes() -> None:
    report = report_of(lesson("life-1", seconds=0), lesson("life-2", hours=1, completed=False, seconds=0))
    assert (report.lessons_completed, report.active_minutes) == (1, 0)


def test_the_period_limits_the_lessons_and_minutes_to_its_days_inclusive() -> None:
    facts = [lesson("life-1", hours=0, seconds=600), lesson("life-2", hours=24, seconds=600),
             lesson("life-3", hours=48, seconds=600), lesson("life-4", hours=72, seconds=600)]  # Jan 18, 19, 20, 21
    whole = report_of(*facts)
    assert (whole.lessons_completed, whole.active_minutes, whole.period) == (4, 40, None)
    window = report_of(*facts, period=ReportPeriod(JAN19, JAN20))
    assert (window.lessons_completed, window.active_minutes) == (2, 20) and window.period == ReportPeriod(JAN19, JAN20)
    single = report_of(*facts, period=ReportPeriod(JAN20, JAN20))
    assert (single.lessons_completed, single.active_minutes) == (1, 10)
    assert report_of(*facts, period=ReportPeriod(date(2027, 2, 1), date(2027, 2, 2))).lessons_completed == 0


def test_the_period_does_not_limit_the_word_lists() -> None:
    records = [intro("evt-1", 0), intro("evt-2", 30, item="item-calm")]
    window = report_of(*records, period=ReportPeriod(JAN19, JAN19))
    assert [d.item_id for d in window.met] == ["item-brave", "item-calm"]  # cumulative, each with its date


# --- cut-off, idempotence, as_of ------------------------------------------------------------------------------------------------


def test_the_cut_off_is_the_version_of_the_snapshot_rendered() -> None:
    state = progress_of(intro("evt-1"), lesson("life-1"), recall("evt-2", I, 1))
    state, report = state.render_report()
    assert report.cut_off == 3 and report.learner_id == LEARNER and state.reports == (report,)


def test_rendering_the_same_cut_off_and_period_twice_stores_one_report() -> None:
    state, first = progress_of(intro("evt-1")).render_report()
    again, second = state.render_report()
    assert again is state and second == first and len(again.reports) == 1
    more, third = state.render_report(ReportPeriod(JAN18, JAN18))  # another period: another report
    assert len(more.reports) == 2 and third.period == ReportPeriod(JAN18, JAN18)
    later, fourth = state.apply_evidence(recall("evt-2", I, 1))[0].render_report()  # another cut-off: another report
    assert fourth.cut_off == 2 and len(later.reports) == 2


def test_rendering_does_not_change_the_evidence_or_the_words() -> None:
    state = progress_of(intro("evt-1"), recall("evt-2", I, 1))
    rendered, _ = state.render_report()
    assert dataclasses.replace(rendered, reports=()) == state


def test_a_report_rendered_as_of_an_earlier_version_states_what_the_evidence_showed_then() -> None:
    state = progress_of(intro("evt-1", 0), lesson("life-1"), recall("evt-2", I, 1), recall("evt-3", I, 25, session="sess-2"))
    now_report = state.render_report()[1]
    then_report = state.render_report(as_of=2)[1]
    assert now_report.mastered == ("item-brave",) and now_report.cut_off == 4
    assert then_report.cut_off == 2 and then_report.mastered == () and then_report.recalled == ()
    assert then_report.lessons_completed == 1 and then_report == state.as_of(2).render_report()[1]


def test_rendering_as_of_a_version_the_learner_has_not_reached_is_refused() -> None:
    with pytest.raises(ValueError, match="^as_of is a version this learner has reached$"):
        progress_of(intro("evt-1")).render_report(as_of=5)


def test_a_report_is_the_same_whatever_the_arrival_order_of_the_evidence() -> None:
    records = [intro("evt-1", 0), recall("evt-2", I, 1), recall("evt-3", I, 25, session="sess-2"),
               recall("evt-4", Outcome.UNVERIFIED, 26, item="item-calm")]
    forward = progress_of(*records).render_report()[1]
    backward = progress_of(*reversed(records)).render_report()[1]
    assert dataclasses.replace(backward, cut_off=forward.cut_off) == forward


# --- validation ----------------------------------------------------------------------------------------------------------------


@pytest.mark.parametrize("name", ["cut_off", "lessons_completed", "active_minutes"])
@pytest.mark.parametrize("bad", [-1, True, 1.5, "1", None])
def test_the_counts_of_a_report_are_non_negative_integers(name: str, bad: object) -> None:
    values = dict(learner_id=LEARNER, cut_off=0, period=None, met=(), recalled=(), mastered=(), lessons_completed=0, active_minutes=0)
    values[name] = bad
    with pytest.raises(ValueError, match=f"^{name} is a non-negative integer$"):
        GuardianReport(**values)  # type: ignore[arg-type]


def test_a_report_names_its_learner_with_a_short_identifier() -> None:
    with pytest.raises(ValueError, match="^a learner id is a short identifier$"):
        GuardianReport("has space", 0, None, (), (), (), 0, 0)


def test_a_period_is_two_dates_in_order() -> None:
    assert ReportPeriod(JAN18, JAN18).contains(JAN18)
    for bad in (("2027-01-18", JAN19), (JAN18, None), (datetime(2027, 1, 18), JAN19), (JAN18, datetime(2027, 1, 19))):
        with pytest.raises(ValueError, match="^a period starts and ends on dates$"):
            ReportPeriod(*bad)  # type: ignore[arg-type]
    with pytest.raises(ValueError, match="^a period ends on or after its start day$"):
        ReportPeriod(JAN19, JAN18)


def test_a_period_contains_its_first_and_last_day_and_nothing_outside() -> None:
    period = ReportPeriod(JAN18, JAN20)
    assert [period.contains(JAN18 + timedelta(days=n)) for n in range(-1, 4)] == [False, True, True, True, False]


@pytest.mark.parametrize("day,start", [
    (date(2027, 1, 18), date(2027, 1, 18)), (date(2027, 1, 20), date(2027, 1, 18)), (date(2027, 1, 24), date(2027, 1, 18)),
    (date(2027, 1, 25), date(2027, 1, 25)), (date(2027, 1, 17), date(2027, 1, 11)),
])
def test_a_week_runs_from_monday_to_sunday(day: date, start: date) -> None:
    week = ReportPeriod.week_of(day)
    assert week == ReportPeriod(start, start + timedelta(days=6)) and week.contains(day)
    assert start.weekday() == 0
