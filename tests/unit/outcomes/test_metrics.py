"""The outcome metrics as pure functions: each endpoint that the rule judges, on small rows whose answers are worked by hand, with their boundaries;
the descriptive dashboard; and unit economics (SC-OUT-9, OUT-D13). The willingness-to-pay measures, the share of starts from a learner's screen and
the price questions are withdrawn (OUT-D12, 2026-12-03). Synthetic rows only: a day is a number counted from the learner's own enrollment day."""

from __future__ import annotations

import dataclasses
from datetime import date
from fractions import Fraction as F

from socratic_ai_tutor.outcomes.domain import cost as C
from socratic_ai_tutor.outcomes.domain import metrics as M
from socratic_ai_tutor.outcomes.domain import protocol as P
from socratic_ai_tutor.outcomes.domain.decision import Observation
from socratic_ai_tutor.outcomes.domain.rows import (
    CostRow,
    EndKind,
    EnrollmentRow,
    IncidentRow,
    LessonRow,
    OfferRow,
    ReviewRow,
    SnapshotTables,
    SurveyRow,
)
from socratic_ai_tutor.outcomes.domain.schedule import TEACHING_DAYS, DayWindow, ScheduleRules
from socratic_ai_tutor.outcomes.domain.snapshot import Snapshot
from tests.property.outcomes.strategies import at, synthetic_content

TEACHING = DayWindow(1, 14)  # days 1 to 14 from the learner's own enrollment day
DAY1 = 1  # the first day of the teaching window


def lesson(kind: str = "completed", key: str = "p-1", day: int = DAY1, **changes) -> LessonRow:
    base = dict(participant_key=key, day=day, end_kind=EndKind(kind), paused=False, resumed_within_7_days=False, resumes=0, resume_mismatches=0,
                independent=0, unverified=0, supported=0, explained=0, invariants_ok=True)
    return LessonRow(**{**base, **changes})


def survey(key="p-1", instrument="end", **changes) -> SurveyRow:
    base = dict(participant_key=key, instrument_id=instrument, satisfaction=None, would_continue=None, recommend=None, outside_exposure=None)
    return SurveyRow(**{**base, **changes})


def enrolled(*keys: str, status: str = "completed") -> list[EnrollmentRow]:
    return [EnrollmentRow(key, "A", "typical", status) for key in keys]


# --- SC-OUT-1 to SC-OUT-3, SC-OUT-5, SC-OUT-10 ------------------------------------------------------------------------------------


def test_a_share_without_a_denominator_is_none_and_never_zero() -> None:
    assert M.share(0, 0) is None and M.share(0, 3) == F(0) and M.share(3, 4) == F(3, 4)


def test_completion_counts_completed_over_completed_stopped_timed_out_and_abandoned() -> None:
    rows = [lesson("completed")] * 7 + [lesson("learner_stopped"), lesson("time_budget"), lesson("abandoned")]
    assert M.completion(rows) == F(7, 10)
    reported_separately = [lesson("consent"), lesson("safety"), lesson("guardian"), lesson("protocol"), lesson("open")]
    assert M.completion(rows + reported_separately) == F(7, 10)  # in neither part
    assert M.completion(reported_separately) is None and M.completion([]) is None
    assert M.completion([lesson("completed")]) == F(1) and M.completion([lesson("abandoned")]) == F(0)
    assert M.COUNTED_AGAINST_COMPLETION == (EndKind.LEARNER_STOPPED, EndKind.TIME_BUDGET, EndKind.ABANDONED)


def test_resume_fidelity_is_the_resumes_that_matched_over_all_resumes() -> None:
    rows = [lesson(resumes=2, resume_mismatches=0), lesson(resumes=1, resume_mismatches=1), lesson()]
    assert M.resume_fidelity(rows) == F(2, 3)
    assert M.resume_fidelity([lesson(resumes=3)]) == F(1) and M.resume_fidelity([lesson()]) is None
    assert M.resume_fidelity([lesson(resumes=2, resume_mismatches=2)]) == F(0)


def test_the_resumption_rate_is_paused_lessons_resumed_within_seven_days() -> None:
    rows = [lesson(paused=True, resumed_within_7_days=True), lesson(paused=True), lesson(paused=True), lesson(resumed_within_7_days=True), lesson()]
    assert M.resume_rate(rows) == F(1, 3)  # the lessons that were never paused are not in it
    assert M.resume_rate([lesson()]) is None


def test_invariant_adherence_is_the_lessons_whose_log_held_the_hint_and_concealment_invariants() -> None:
    assert M.invariant_adherence([lesson(), lesson(), lesson(invariants_ok=False), lesson()]) == F(3, 4)
    assert M.invariant_adherence([]) is None and M.invariant_adherence([lesson()]) == F(1) and M.invariant_adherence([lesson(invariants_ok=False)]) == F(0)


def test_the_review_shares_are_over_the_graded_questions_of_the_whole_sample() -> None:
    batches = [ReviewRow(graded=60, rubric_2a_at_least_3=54, premature_reveals=3, withheld_help=1), ReviewRow(40, 31, 2, 4)]
    assert M.review_shares(batches) == (F(85, 100), F(5, 100), F(5, 100))
    assert M.review_shares([]) == (None, None, None) and M.review_shares([ReviewRow(0, 0, 0, 0)]) == (None, None, None)


def test_a_learner_returns_with_sessions_on_three_distinct_days_of_their_own_teaching_window() -> None:
    rows = [lesson(key="p-1", day=d) for d in (1, 6, 14)] + [lesson(key="p-2", day=d) for d in (1, 1, 2)] + [lesson(key="p-3", day=d) for d in (1, 2, 15)]
    rows += [lesson(key="p-4", day=d) for d in (0, 1, 2)]  # a session on the enrollment day is before the window: two days only
    rows += [lesson(key="p-9", day=d) for d in (1, 2, 3)]  # not enrolled: not in the denominator
    assert M.return_rate(rows, enrolled("p-1", "p-2", "p-3", "p-4", "p-5"), TEACHING) == F(1, 5)  # only p-1; p-5 never came
    assert M.return_rate(rows, [], TEACHING) is None
    edge = [lesson(key="p-1", day=d) for d in (1, 2, 14)]
    assert M.return_rate(edge, enrolled("p-1"), TEACHING) == F(1) and M.return_rate([lesson(key="p-1", day=d) for d in (1, 2, 15)], enrolled("p-1"), TEACHING) == F(0)
    assert M.return_rate([lesson(key="p-1", day=d) for d in (0, 1, 2)], enrolled("p-1"), TEACHING) == F(0)  # day 0 is not a teaching day


def test_the_return_window_is_each_learners_own_and_not_a_calendar() -> None:
    assert M.RETURN_DAYS == 3 and TEACHING_DAYS == 14 and ScheduleRules().teaching == TEACHING
    longer = DayWindow(1, 20)
    assert M.return_rate([lesson(day=d) for d in (1, 2, 20)], enrolled("p-1"), longer) == F(1)  # the window is an argument: the protocol's own


def test_independent_articulation_is_the_independent_share_of_the_articulated_questions_of_completed_sessions() -> None:
    rows = [lesson(independent=3, unverified=1, supported=0), lesson(independent=1, unverified=1, supported=2),
            lesson("learner_stopped", independent=9, unverified=0, supported=0)]  # a session that did not complete is not in it
    assert M.independent_articulation(rows) == F(4, 8)
    assert M.independent_articulation([lesson(independent=0, unverified=2, supported=0)]) == F(0)
    assert M.independent_articulation([lesson(independent=0, explained=3)]) is None  # nothing was articulated: no number
    assert M.independent_articulation([]) is None and M.independent_articulation([lesson("abandoned", independent=1)]) is None


def test_the_explained_share_is_beside_it_and_counts_the_questions_the_tutor_stated() -> None:
    rows = [lesson(independent=2, unverified=1, supported=1, explained=1), lesson(independent=1, explained=3),
            lesson("time_budget", explained=9)]
    assert M.explained_share(rows) == F(4, 9)  # 4 explained of 4 + 5 resolved
    assert M.explained_share([lesson(explained=0, independent=2)]) == F(0)
    assert M.explained_share([lesson()]) is None and M.explained_share([]) is None


# --- the survey: SC-OUT-6 ------------------------------------------------------------------------------------------------------------


def test_satisfaction_would_continue_and_the_net_promoter_score_use_the_end_survey_only() -> None:
    rows = [survey("p-1", satisfaction=5, would_continue=True, recommend=10), survey("p-2", satisfaction=4, would_continue=True, recommend=9),
            survey("p-3", satisfaction=3, would_continue=False, recommend=7), survey("p-4", satisfaction=4, would_continue=True, recommend=6),
            survey("p-1", "week1", satisfaction=1, would_continue=False, recommend=0)]
    assert M.satisfaction_mean(rows) == F(4) and M.would_continue(rows) == F(3, 4)
    assert M.net_promoter(rows) == F(25)  # 2 promoters, 1 passive, 1 detractor of 4: +25 points
    assert M.satisfaction_mean([survey(satisfaction=None)]) is None and M.would_continue([survey()]) is None and M.net_promoter([]) is None


def test_the_net_promoter_score_counts_nine_and_ten_as_promoters_and_zero_to_six_as_detractors() -> None:
    def score(*values: int) -> F | None:
        return M.net_promoter([survey(f"p-{i}", recommend=v) for i, v in enumerate(values)])

    assert score(9) == F(100) and score(10) == F(100) and score(8) == F(0) and score(7) == F(0) and score(6) == F(-100) and score(0) == F(-100)
    assert score(10, 6) == F(0) and score(10, 10, 10, 6) == F(50) and score(9, 8, 7, 6, 5) == F(-20)


def test_no_measure_reads_a_price_an_offer_or_a_screen_of_a_learner() -> None:
    for name in ("stated_price_acceptance", "willingness_to_pay", "learner_initiated_share", "independent_use"):
        assert not hasattr(M, name), name  # withdrawn with the earlier partner strategy (OUT-D12) and the guardian's help (OUT-D14)
    fields = {f.name for f in dataclasses.fields(SurveyRow)}
    assert fields == {"participant_key", "instrument_id", "satisfaction", "would_continue", "recommend", "outside_exposure"}  # no price among them


# --- SC-OUT-7, SC-OUT-8 --------------------------------------------------------------------------------------------------------------


def test_critical_failures_are_counted() -> None:
    assert M.critical_failures([IncidentRow(True), IncidentRow(False), IncidentRow(True)]) == 2 and M.critical_failures([]) == 0


def test_the_latency_p95_is_the_nearest_rank_of_the_sorted_turns() -> None:
    assert M.latency_p95(range(1, 21)) == 19  # 20 turns: rank ceil(0.95 * 20) = 19
    assert M.latency_p95(range(1, 22)) == 20  # 21 turns: rank 20
    assert M.latency_p95(range(1, 101)) == 95 and M.latency_p95([700]) == 700 and M.latency_p95([3000, 100, 2000]) == 3000
    assert M.latency_p95([]) is None
    assert M.latency_p95([5, 1, 4, 2, 3] * 4) == 5  # unsorted, with repeats


# --- compute and the dashboard ---------------------------------------------------------------------------------------------------------


CONTENT = synthetic_content()  # the teaching window is days 1 to 14; the target monthly price is 1 000 cents


def tables() -> SnapshotTables:
    p1 = [lesson("completed", "p-1", d, independent=1) for d in (1, 2, 3)]
    p2 = [lesson("learner_stopped", "p-2", 1), lesson("completed", "p-2", 2, independent=1, unverified=1, explained=1)]
    return SnapshotTables(
        enrollments=tuple(enrolled("p-1", "p-2")), lessons=tuple(p1 + p2), latencies_ms=(500, 1000, 2000), incidents=(IncidentRow(False),),
        reviews=(ReviewRow(20, 18, 1, 0),), surveys=(survey("p-1", satisfaction=5, would_continue=True, recommend=10),),
        offers=(OfferRow("p-1", "accepted", True),),
        costs=(CostRow("lesson", "model-vendor", "model", 2_500_000, date(2027, 1, 20)), CostRow("lesson", "x", "marketing", 9_000_000, date(2027, 1, 20))))


def test_compute_gives_every_endpoint_but_the_learning_ones_from_the_snapshot() -> None:
    snapshot = Snapshot.build("a" * 64, at(), tables())
    numbers = M.compute(snapshot, CONTENT)
    assert set(numbers) == {"SC-OUT-1", "SC-OUT-2a", "SC-OUT-2b", "SC-OUT-3a", "SC-OUT-3b", "SC-OUT-3c1", "SC-OUT-3c2", "SC-OUT-5", "SC-OUT-6a",
                            "SC-OUT-6b", "SC-OUT-6c", "SC-OUT-7", "SC-OUT-8", "SC-OUT-9", "SC-OUT-10"}
    assert set(P.RULE_ENDPOINTS) <= set(numbers)  # the metrics measure every endpoint that the rule judges (and the analysis the learning one)
    value = {key: found.value for key, found in numbers.items()}
    assert (value["SC-OUT-1"], value["SC-OUT-3a"], value["SC-OUT-3b"], value["SC-OUT-3c1"], value["SC-OUT-3c2"]) == (F(4, 5), F(1), F(9, 10), F(1, 20), F(0))
    assert (value["SC-OUT-5"], value["SC-OUT-6a"], value["SC-OUT-6b"], value["SC-OUT-6c"]) == (F(1, 2), F(5), F(1), F(100))
    assert (value["SC-OUT-7"], value["SC-OUT-8"], value["SC-OUT-10"]) == (F(0), F(2000), F(4, 5))
    assert value["SC-OUT-2a"] is None and value["SC-OUT-2b"] is None  # no resumes, no paused lessons: no number, not zero
    assert value["SC-OUT-9"] == F(1_250_000, 1000 * 10_000) == F(1, 8)  # $1.25 a learner-month of the $10 target price
    assert all(isinstance(found, Observation) and found.lower is None and found.upper is None for found in numbers.values())
    assert not {"SC-OUT-5b", "SC-OUT-11", "SC-OUT-11b"} & set(numbers)  # withdrawn (OUT-D12)


def test_the_offers_of_the_snapshot_are_dormant_and_no_number_reads_them() -> None:
    with_offers = Snapshot.build("a" * 64, at(), tables())
    without = Snapshot.build("a" * 64, at(), dataclasses.replace(tables(), offers=()))
    assert with_offers.hash != without.hash and M.compute(with_offers, CONTENT) == M.compute(without, CONTENT)


def test_with_no_data_every_number_is_missing_except_the_count_of_critical_failures() -> None:
    numbers = M.compute(Snapshot.build("a" * 64, at(), SnapshotTables()), CONTENT)
    assert numbers["SC-OUT-7"].value == F(0)
    assert [key for key, found in numbers.items() if found.value is not None] == ["SC-OUT-7"]


def test_the_cost_endpoint_needs_the_owners_price() -> None:
    unpriced = dataclasses.replace(CONTENT, target_monthly_price_cents=None)
    assert M.compute(Snapshot.build("a" * 64, at(), tables()), unpriced)["SC-OUT-9"].value is None  # a share of nothing is no number


def test_the_dashboard_shows_the_descriptive_metrics_and_reads_nothing_else() -> None:
    view = M.dashboard(tables(), CONTENT)
    assert view == M.Dashboard(lessons=5, completion=F(4, 5), resume_rate=None, return_rate=F(1, 2), independent_articulation=F(4, 5),
                               explained_share=F(1, 6), latency_p95_ms=2000, critical_failures=0,
                               cost_per_active_learner_month_micro_usd=F(1_250_000), cost_share_of_price=F(1, 8))
    without = dataclasses.replace(tables(), assessments=(), surveys=(), offers=(), reviews=())  # what the dashboard must not depend on
    assert M.dashboard(without, CONTENT) == view
    assert M.dashboard(SnapshotTables(), CONTENT) == M.Dashboard(0, None, None, None, None, None, None, 0, None, None)


def test_the_dashboard_shows_the_resumption_rate_of_the_paused_lessons() -> None:
    rows = (lesson(paused=True, resumed_within_7_days=True, resumes=1), lesson(paused=True), lesson(paused=True, resumed_within_7_days=True, resumes=1), lesson())
    assert M.dashboard(SnapshotTables(enrollments=tuple(enrolled("p-1")), lessons=rows), CONTENT).resume_rate == F(2, 3)


# --- unit economics (SC-OUT-9, OUT-D13) ------------------------------------------------------------------------------------------------


def test_an_active_learner_month_is_a_learner_with_a_completed_lesson_in_a_block_of_thirty_days() -> None:
    rows = [lesson("completed", "p-1", 1), lesson("completed", "p-1", 30), lesson("completed", "p-1", 31), lesson("learner_stopped", "p-2", 6),
            lesson("completed", "p-3", 60), lesson("completed", "p-3", 61)]
    assert C.active_learner_months(rows, DAY1) == 4  # p-1: blocks 0 and 1 (day 30 closes block 0); p-3: blocks 1 and 2; p-2 completed nothing
    assert C.active_learner_months([], DAY1) == 0
    assert C.active_learner_months([lesson("completed", "p-1", d) for d in range(1, 31)], DAY1) == 1  # many lessons, one month


def test_a_session_on_the_enrollment_day_is_in_the_first_block_and_not_in_one_of_its_own() -> None:
    assert C.active_learner_months([lesson("completed", "p-1", 0), lesson("completed", "p-1", 1)], DAY1) == 1
    assert C.active_learner_months([lesson("completed", "p-1", 0)], DAY1) == 1
    assert C.active_learner_months([lesson("completed", "p-1", 0), lesson("completed", "p-1", 31)], DAY1) == 2  # day 31 is the second block


def test_the_cost_per_active_learner_month_counts_the_products_own_categories_only() -> None:
    rows = [lesson("completed", "p-1", 1), lesson("completed", "p-2", 2), lesson("completed", "p-2", 3), lesson("abandoned", "p-3", 2)]
    lines = [CostRow("lesson", "m", "model", 1_000_000, date(2027, 1, 18)), CostRow("lesson", "s", "speech", 500_000, date(2027, 1, 18)),
             CostRow("platform", "i", "infrastructure", 500_000, date(2027, 1, 18)), CostRow("sales", "x", "marketing", 3_000_000, date(2027, 1, 18))]
    result = C.unit_cost(lines, rows, DAY1, 12_500)
    assert result == C.UnitCost(attributable_micro_usd=2_000_000, excluded_micro_usd=3_000_000, active_learner_months=2, completed_lessons=3,
                                per_learner_month_micro_usd=F(1_000_000), per_completed_lesson_micro_usd=F(2_000_000, 3),
                                share_of_price=F(1_000_000, 125_000_000))
    assert result.share_of_price == F(8, 1000)  # 0.8 % of the monthly price
    assert sorted(C.ATTRIBUTABLE) == ["infrastructure", "model", "speech"]


def test_a_cost_with_nothing_to_divide_by_is_none() -> None:
    day = date(2027, 1, 18)
    assert C.unit_cost([CostRow("l", "m", "model", 1, day)], [lesson("abandoned")], DAY1, 12_500) is None  # no active learner-month
    assert C.unit_cost([CostRow("l", "m", "model", 1, day)], [lesson("completed")], DAY1, 0) is None  # no price to be a share of
    assert C.unit_cost([CostRow("l", "m", "model", 1, day)], [lesson("completed")], DAY1, None) is None  # the owner has not defined it (OUT-Q4)
    only_excluded = C.unit_cost([CostRow("l", "m", "marketing", 5, day)], [lesson("completed")], DAY1, 100)
    assert only_excluded is not None
    assert only_excluded.attributable_micro_usd == 0 and only_excluded.excluded_micro_usd == 5 and only_excluded.share_of_price == F(0)
    once = C.unit_cost(iter([CostRow("l", "m", "model", 10_000, day)]), iter([lesson("completed")]), DAY1, 1)
    assert once is not None and once.share_of_price == F(1)  # one-shot iterables are fine


def test_the_units_of_the_cost_are_micro_dollars_a_cent_is_ten_thousand_and_a_month_is_thirty_days() -> None:
    assert C.MICRO_USD_PER_CENT == 10_000 and C.MONTH_DAYS == 30
    assert F(1, 1) * 100 * C.MICRO_USD_PER_CENT == 1_000_000  # one dollar
