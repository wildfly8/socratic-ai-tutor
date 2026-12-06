"""The progress report record and how it is built (LRN-I4, LRN-D6, LRN-D16; FR-LRN-6): facts only, a closed set of typed fields."""

from __future__ import annotations

import dataclasses
from dataclasses import FrozenInstanceError, fields
from datetime import date, datetime, timedelta

import pytest

from socratic_ai_tutor.progress.domain.report import DatedConcept, ProgressReport, ReportPeriod, build_report
from tests.property.progress.strategies import (
    LEARNER,
    explained,
    independent,
    local_day_of,
    progress_of,
    session_fact,
    supported,
    unverified,
)

JAN18, JAN19, JAN20 = date(2027, 1, 18), date(2027, 1, 19), date(2027, 1, 20)


def report_of(*records, period: ReportPeriod | None = None) -> ProgressReport:
    return progress_of(*records).render_report(period)[1]


def test_a_report_is_a_closed_record_of_typed_fields_and_nothing_else() -> None:
    # LRN-I4 (d): no feeling, attention, effort, difficulty, comparison, score or free text can be a field
    assert [(f.name, str(f.type)) for f in fields(ProgressReport)] == [
        ("learner_id", "str"), ("cut_off", "int"), ("period", "ReportPeriod | None"),
        ("met", "tuple[DatedConcept, ...]"), ("articulated", "tuple[DatedConcept, ...]"), ("understood", "tuple[str, ...]"),
        ("sessions_completed", "int"), ("active_minutes", "int")]
    assert [(f.name, str(f.type)) for f in fields(DatedConcept)] == [("concept_id", "str"), ("day", "date")]
    assert [(f.name, str(f.type)) for f in fields(ReportPeriod)] == [("start", "date"), ("end", "date")]


def test_a_report_is_immutable() -> None:
    report = report_of(independent("evt-1"))
    with pytest.raises(FrozenInstanceError):
        report.cut_off = 9  # type: ignore[misc]


def test_a_report_with_no_evidence_states_nothing() -> None:
    report = build_report(LEARNER, 0, [], {}, [], None)
    assert report == ProgressReport(LEARNER, 0, None, (), (), (), 0, 0)
    assert report_of() == report


def test_the_report_lists_what_was_met_put_into_words_and_understood() -> None:
    report = report_of(
        independent("evt-1", 1, session="sess-1"), independent("evt-2", 25, session="sess-2"),  # modus ponens: understood
        supported("evt-3", 2, concept="c-valid-argument"), explained("evt-4", 3, concept="c-valid-argument"),  # met only
        unverified("evt-5", 30, concept="c-fallacy"),  # heard doubtfully, once
        independent("evt-6", 31, concept="c-sound-argument"),  # put into words once
    )
    assert report.met == (DatedConcept("c-modus-ponens", JAN18), DatedConcept("c-valid-argument", JAN18),
                          DatedConcept("c-fallacy", JAN19), DatedConcept("c-sound-argument", JAN19))
    assert report.articulated == (DatedConcept("c-modus-ponens", JAN18), DatedConcept("c-sound-argument", JAN19))
    assert report.understood == ("c-modus-ponens",)


def test_a_concept_with_only_unverified_records_is_met_and_not_put_into_words() -> None:
    report = report_of(unverified("evt-1", 0), unverified("evt-2", 25))
    assert [d.concept_id for d in report.met] == ["c-modus-ponens"]
    assert report.articulated == () and report.understood == ()


def test_a_concept_with_only_supported_or_explained_records_is_not_put_into_words() -> None:
    report = report_of(supported("evt-1", 0), explained("evt-2", 1, concept="c-fallacy"))
    assert [d.concept_id for d in report.met] == ["c-fallacy", "c-modus-ponens"]  # one day: by concept
    assert report.articulated == () and report.understood == ()


def test_a_concept_first_seen_in_an_independent_record_is_met_on_the_day_of_that_record() -> None:
    # F folds the first record of an unseen concept as its meeting (invariants.md), so the report agrees with the state
    report = report_of(independent("evt-1", 2))
    assert report.met == (DatedConcept("c-modus-ponens", JAN18),) and report.articulated == (DatedConcept("c-modus-ponens", JAN18),)


def test_the_date_of_a_concept_is_the_day_of_its_first_evidence_in_canonical_order() -> None:
    late_first = report_of(supported("evt-2", 30), supported("evt-1", 0))  # the earlier record arrives last
    assert late_first.met == (DatedConcept("c-modus-ponens", JAN18),)
    articulated = report_of(supported("evt-1", 0), independent("evt-3", 30), independent("evt-2", 1))
    assert articulated.articulated == (DatedConcept("c-modus-ponens", JAN18),)  # the first independent record, not the first arrival
    assert report_of(supported("evt-1", 0), independent("evt-2", 30)).articulated == (DatedConcept("c-modus-ponens", JAN19),)


def test_the_local_day_of_the_evidence_is_the_date_not_the_utc_day() -> None:
    record = independent("evt-1", 17)  # 01:00 UTC on the next date, still the evening of Monday in the learner's zone
    assert record.occurred_at.date() == JAN19 and local_day_of(record.occurred_at) == JAN18
    assert report_of(record).met == (DatedConcept("c-modus-ponens", JAN18),)


def test_lists_are_ordered_by_day_then_concept_and_understood_by_concept() -> None:
    report = report_of(supported("evt-1", 30, concept="c-brave"), supported("evt-2", 0, concept="c-moon"),
                       supported("evt-3", 0, concept="c-calm"), supported("evt-4", 30, concept="c-dog"))
    assert [(d.concept_id, d.day) for d in report.met] == [
        ("c-calm", JAN18), ("c-moon", JAN18), ("c-brave", JAN19), ("c-dog", JAN19)]


def test_understood_concepts_are_listed_by_concept() -> None:
    records = []
    for number, concept in enumerate(("c-moon", "c-brave")):
        records += [independent(f"evt-{number}b", 1, concept=concept, session="sess-1"),
                    independent(f"evt-{number}c", 25, concept=concept, session="sess-2")]
    assert report_of(*records).understood == ("c-brave", "c-moon")


def test_a_concept_that_was_understood_and_then_explained_is_not_understood_in_the_report() -> None:
    report = report_of(independent("e1", 1, session="sess-1"), independent("e2", 25, session="sess-2"), explained("e3", 49))
    assert report.understood == () and [d.concept_id for d in report.articulated] == ["c-modus-ponens"]


# --- sessions and minutes (LRN-I4 c) -------------------------------------------------------------------------------------------


def test_sessions_completed_and_whole_active_minutes_are_counted_from_the_session_facts() -> None:
    report = report_of(session_fact("close-1", seconds=540), session_fact("close-2", hours=1, completed=False, seconds=125),
                       session_fact("close-3", hours=2, seconds=59))
    assert report.sessions_completed == 2 and report.active_minutes == 12  # 724 s: whole minutes, never rounded up


def test_the_minutes_are_summed_before_they_are_floored() -> None:
    report = report_of(session_fact("close-1", seconds=59), session_fact("close-2", hours=1, seconds=59))
    assert report.active_minutes == 1  # 118 s, not 0 + 0


def test_a_session_with_no_active_time_counts_as_a_session_and_adds_no_minutes() -> None:
    report = report_of(session_fact("close-1", seconds=0), session_fact("close-2", hours=1, completed=False, seconds=0))
    assert (report.sessions_completed, report.active_minutes) == (1, 0)


def test_the_period_limits_the_sessions_and_minutes_to_its_days_inclusive() -> None:
    facts = [session_fact("close-1", hours=0, seconds=600), session_fact("close-2", hours=24, seconds=600),
             session_fact("close-3", hours=48, seconds=600), session_fact("close-4", hours=72, seconds=600)]  # Jan 18, 19, 20, 21
    whole = report_of(*facts)
    assert (whole.sessions_completed, whole.active_minutes, whole.period) == (4, 40, None)
    window = report_of(*facts, period=ReportPeriod(JAN19, JAN20))
    assert (window.sessions_completed, window.active_minutes) == (2, 20) and window.period == ReportPeriod(JAN19, JAN20)
    single = report_of(*facts, period=ReportPeriod(JAN20, JAN20))
    assert (single.sessions_completed, single.active_minutes) == (1, 10)
    assert report_of(*facts, period=ReportPeriod(date(2027, 2, 1), date(2027, 2, 2))).sessions_completed == 0


def test_the_period_does_not_limit_the_concept_lists() -> None:
    records = [supported("evt-1", 0), supported("evt-2", 30, concept="c-calm")]
    window = report_of(*records, period=ReportPeriod(JAN19, JAN19))
    assert [(d.concept_id, d.day) for d in window.met] == [("c-modus-ponens", JAN18), ("c-calm", JAN19)]  # cumulative, each with its date


# --- cut-off, idempotence, as_of ------------------------------------------------------------------------------------------------


def test_the_cut_off_is_the_version_of_the_snapshot_rendered() -> None:
    state = progress_of(supported("evt-1"), session_fact("close-1"), independent("evt-2", 1))
    state, report = state.render_report()
    assert report.cut_off == 3 and report.learner_id == LEARNER and state.reports == (report,)


def test_rendering_the_same_cut_off_and_period_twice_stores_one_report() -> None:
    state, first = progress_of(independent("evt-1")).render_report()
    again, second = state.render_report()
    assert again is state and second == first and len(again.reports) == 1
    more, third = state.render_report(ReportPeriod(JAN18, JAN18))  # another period: another report
    assert len(more.reports) == 2 and third.period == ReportPeriod(JAN18, JAN18)
    later, fourth = state.apply_evidence(independent("evt-2", 1))[0].render_report()  # another cut-off: another report
    assert fourth.cut_off == 2 and len(later.reports) == 2


def test_rendering_does_not_change_the_evidence_or_the_concepts() -> None:
    state = progress_of(supported("evt-1"), independent("evt-2", 1))
    rendered, _ = state.render_report()
    assert dataclasses.replace(rendered, reports=()) == state


def test_a_report_rendered_as_of_an_earlier_version_states_what_the_evidence_showed_then() -> None:
    state = progress_of(independent("evt-1", 1, session="sess-1"), session_fact("close-1"), independent("evt-3", 2, concept="c-fallacy"),
                        independent("evt-2", 25, session="sess-2"))
    now_report = state.render_report()[1]
    then_report = state.render_report(as_of=2)[1]
    assert now_report.understood == ("c-modus-ponens",) and now_report.cut_off == 4
    assert then_report.cut_off == 2 and then_report.understood == () and [d.concept_id for d in then_report.articulated] == ["c-modus-ponens"]
    assert then_report.sessions_completed == 1 and then_report == state.as_of(2).render_report()[1]


def test_rendering_as_of_a_version_the_learner_has_not_reached_is_refused() -> None:
    with pytest.raises(ValueError, match="^as_of is a version this learner has reached$"):
        progress_of(independent("evt-1")).render_report(as_of=5)


def test_a_report_is_the_same_whatever_the_arrival_order_of_the_evidence() -> None:
    records = [supported("evt-1", 0), independent("evt-2", 1), independent("evt-3", 25, session="sess-2"),
               unverified("evt-4", 26, concept="c-calm")]
    forward = progress_of(*records).render_report()[1]
    backward = progress_of(*reversed(records)).render_report()[1]
    assert dataclasses.replace(backward, cut_off=forward.cut_off) == forward


# --- validation ----------------------------------------------------------------------------------------------------------------


@pytest.mark.parametrize("name", ["cut_off", "sessions_completed", "active_minutes"])
@pytest.mark.parametrize("bad", [-1, True, 1.5, "1", None])
def test_the_counts_of_a_report_are_non_negative_integers(name: str, bad: object) -> None:
    values = dict(learner_id=LEARNER, cut_off=0, period=None, met=(), articulated=(), understood=(), sessions_completed=0, active_minutes=0)
    values[name] = bad
    with pytest.raises(ValueError, match=f"^{name} is a non-negative integer$"):
        ProgressReport(**values)  # type: ignore[arg-type]


def test_a_report_names_its_learner_with_a_short_identifier() -> None:
    with pytest.raises(ValueError, match="^a learner id is a short identifier$"):
        ProgressReport("has space", 0, None, (), (), (), 0, 0)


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
