"""The outcome metrics as pure functions: each of acceptance-criteria.md's SC-OUT-1 to SC-OUT-11 on small rows whose answers are worked by hand,
with their boundaries; the descriptive dashboard; and unit economics (SC-OUT-9, OUT-D13). Synthetic rows only."""

from __future__ import annotations

import dataclasses
from datetime import date, timedelta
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
from socratic_ai_tutor.outcomes.domain.snapshot import Snapshot
from tests.property.outcomes.strategies import at, synthetic_content

D0 = date(2027, 1, 18)  # the first day of the teaching window


def lesson(kind: str = "completed", key: str = "p-1", day: int = 0, **changes) -> LessonRow:
    base = dict(participant_key=key, local_day=D0 + timedelta(days=day), end_kind=EndKind(kind), child_initiated=True, paused=False,
                resumed_within_7_days=False, resumes=0, resume_mismatches=0, guardian_help=False, invariants_ok=True)
    return LessonRow(**{**base, **changes})


def survey(key="p-1", instrument="end", **changes) -> SurveyRow:
    base = dict(participant_key=key, instrument_id=instrument, satisfaction=None, would_continue=None, recommend=None, prices=None, outside_exposure=None)
    return SurveyRow(**{**base, **changes})


def enrolled(*keys: str, status: str = "completed") -> list[EnrollmentRow]:
    return [EnrollmentRow(key, "A", "typical", status) for key in keys]


# --- SC-OUT-1 to SC-OUT-3, SC-OUT-5, SC-OUT-10 ------------------------------------------------------------------------------------


def test_a_share_without_a_denominator_is_none_and_never_zero() -> None:
    assert M.share(0, 0) is None and M.share(0, 3) == F(0) and M.share(3, 4) == F(3, 4)


def test_completion_counts_completed_over_completed_stopped_timed_out_and_abandoned() -> None:
    rows = [lesson("completed")] * 7 + [lesson("child_stopped"), lesson("time_budget"), lesson("abandoned")]
    assert M.completion(rows) == F(7, 10)
    reported_separately = [lesson("consent"), lesson("safety"), lesson("guardian"), lesson("protocol"), lesson("open")]
    assert M.completion(rows + reported_separately) == F(7, 10)  # in neither part
    assert M.completion(reported_separately) is None and M.completion([]) is None
    assert M.completion([lesson("completed")]) == F(1) and M.completion([lesson("abandoned")]) == F(0)


def test_resume_fidelity_is_the_resumes_that_matched_over_all_resumes() -> None:
    rows = [lesson(resumes=2, resume_mismatches=0), lesson(resumes=1, resume_mismatches=1), lesson()]
    assert M.resume_fidelity(rows) == F(2, 3)
    assert M.resume_fidelity([lesson(resumes=3)]) == F(1) and M.resume_fidelity([lesson()]) is None


def test_the_resumption_rate_is_paused_lessons_resumed_within_seven_days() -> None:
    rows = [lesson(paused=True, resumed_within_7_days=True), lesson(paused=True), lesson(paused=True), lesson(resumed_within_7_days=True), lesson()]
    assert M.resume_rate(rows) == F(1, 3)  # the lessons that were never paused are not in it
    assert M.resume_rate([lesson()]) is None


def test_invariant_adherence_is_the_lessons_whose_log_held_the_hint_and_concealment_invariants() -> None:
    assert M.invariant_adherence([lesson(), lesson(), lesson(invariants_ok=False), lesson()]) == F(3, 4)
    assert M.invariant_adherence([]) is None and M.invariant_adherence([lesson()]) == F(1)


def test_the_review_shares_are_over_the_graded_questions_of_the_whole_sample() -> None:
    batches = [ReviewRow(graded=60, rubric_2a_at_least_3=54, premature_reveals=3, withheld_help=1), ReviewRow(40, 31, 2, 4)]
    assert M.review_shares(batches) == (F(85, 100), F(5, 100), F(5, 100))
    assert M.review_shares([]) == (None, None, None) and M.review_shares([ReviewRow(0, 0, 0, 0)]) == (None, None, None)


def test_a_child_returns_with_lessons_on_three_distinct_days_within_the_first_fourteen() -> None:
    rows = [lesson(key="p-1", day=d) for d in (0, 5, 13)] + [lesson(key="p-2", day=d) for d in (0, 0, 1)] + [lesson(key="p-3", day=d) for d in (0, 1, 14)]
    rows += [lesson(key="p-4", day=d) for d in (-1, 0, 1)]  # a lesson before the window does not count: two days
    rows += [lesson(key="p-9", day=d) for d in (0, 1, 2)]  # not enrolled: not in the denominator
    assert M.return_rate(rows, enrolled("p-1", "p-2", "p-3", "p-4", "p-5"), D0) == F(1, 5)  # only p-1; p-5 never came
    assert M.return_rate(rows, [], D0) is None
    window_edge = [lesson(key="p-1", day=d) for d in (0, 1, 13)]
    assert M.return_rate(window_edge, enrolled("p-1"), D0) == F(1) and M.return_rate([lesson(key="p-1", day=d) for d in (0, 1, 14)], enrolled("p-1"), D0) == F(0)


def test_child_initiated_starts_and_independent_use() -> None:
    rows = [lesson(child_initiated=True), lesson(child_initiated=False), lesson(child_initiated=True), lesson(child_initiated=True)]
    assert M.child_initiated_share(rows) == F(3, 4) and M.child_initiated_share([]) is None
    help_rows = [lesson("completed"), lesson("completed", guardian_help=True), lesson("child_stopped"), lesson("completed")]
    assert M.independent_use(help_rows) == F(2, 3)  # of the completed ones only
    assert M.independent_use([lesson("abandoned")]) is None


# --- the survey: SC-OUT-6, SC-OUT-11b ------------------------------------------------------------------------------------------------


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


def test_a_price_is_acceptable_when_it_is_strictly_between_too_cheap_and_too_expensive() -> None:
    target = 12500
    rows = [survey("p-1", prices=(2000, 5000, 15000, 30000)), survey("p-2", prices=(12500, 13000, 14000, 20000)), survey("p-3", prices=(2000, 5000, 9000, 12500)),
            survey("p-4", prices=(20000, 25000, 30000, 40000)), survey("p-5", prices=None), survey("p-6", "week1", prices=(1, 2, 3, 4))]
    assert M.stated_price_acceptance(rows, target) == F(1, 4)  # only p-1: the others are at an edge, below it or above it
    assert M.stated_price_acceptance([survey(prices=None)], target) is None


# --- SC-OUT-7, SC-OUT-8, SC-OUT-11 ---------------------------------------------------------------------------------------------------


def test_critical_failures_are_counted() -> None:
    assert M.critical_failures([IncidentRow(True), IncidentRow(False), IncidentRow(True)]) == 2 and M.critical_failures([]) == 0


def test_the_latency_p95_is_the_nearest_rank_of_the_sorted_turns() -> None:
    assert M.latency_p95(range(1, 21)) == 19  # 20 turns: rank ceil(0.95 * 20) = 19
    assert M.latency_p95(range(1, 22)) == 20  # 21 turns: rank 20
    assert M.latency_p95(range(1, 101)) == 95 and M.latency_p95([700]) == 700 and M.latency_p95([3000, 100, 2000]) == 3000
    assert M.latency_p95([]) is None
    assert M.latency_p95([5, 1, 4, 2, 3] * 4) == 5  # unsorted, with repeats


def test_willingness_to_pay_is_acceptances_within_the_window_over_completing_families() -> None:
    offers = [OfferRow("p-1", "accepted", True), OfferRow("p-2", "expired", False), OfferRow("p-3", "accepted", True), OfferRow("p-4", "declined", False)]
    families = enrolled("p-1", "p-2", "p-3", "p-4", "p-5") + enrolled("p-6", status="withdrawn")
    assert M.willingness_to_pay(offers, families) == F(2, 5)  # p-5 completed and was not offered (or did not answer); p-6 is not a completing family
    assert M.willingness_to_pay([], enrolled("p-1")) == F(0) and M.willingness_to_pay(offers, enrolled("p-1", status="withdrawn")) is None


# --- compute and the dashboard ---------------------------------------------------------------------------------------------------------


CONTENT = synthetic_content()


def tables() -> SnapshotTables:
    return SnapshotTables(
        enrollments=tuple(enrolled("p-1", "p-2")),
        lessons=tuple([lesson("completed", "p-1", d) for d in range(3)] + [lesson("child_stopped", "p-2", 0), lesson("completed", "p-2", 1, guardian_help=True)]),
        latencies_ms=(500, 1000, 2000), incidents=(IncidentRow(False),), reviews=(ReviewRow(20, 18, 1, 0),),
        surveys=(survey("p-1", satisfaction=5, would_continue=True, recommend=10, prices=(1000, 5000, 20000, 30000)),),
        offers=(OfferRow("p-1", "accepted", True),),
        costs=(CostRow("lesson", "model-vendor", "model", 2_500_000, date(2027, 1, 20)), CostRow("lesson", "x", "marketing", 9_000_000, date(2027, 1, 20))))


def test_compute_gives_every_endpoint_but_the_learning_ones_from_the_snapshot() -> None:
    snapshot = Snapshot.build("a" * 64, at(), tables())
    numbers = M.compute(snapshot, CONTENT)
    assert set(numbers) == {"SC-OUT-1", "SC-OUT-2a", "SC-OUT-2b", "SC-OUT-3a", "SC-OUT-3b", "SC-OUT-3c1", "SC-OUT-3c2", "SC-OUT-5", "SC-OUT-5b", "SC-OUT-6a",
                            "SC-OUT-6b", "SC-OUT-6c", "SC-OUT-7", "SC-OUT-8", "SC-OUT-9", "SC-OUT-10", "SC-OUT-11", "SC-OUT-11b"}
    assert set(P.RULE_ENDPOINTS) <= set(numbers)  # the metrics measure every endpoint that the rule judges (and the analysis the learning one)
    value = {key: found.value for key, found in numbers.items()}
    assert (value["SC-OUT-1"], value["SC-OUT-3a"], value["SC-OUT-3b"], value["SC-OUT-3c1"], value["SC-OUT-3c2"]) == (F(4, 5), F(1), F(9, 10), F(1, 20), F(0))
    assert (value["SC-OUT-5"], value["SC-OUT-5b"], value["SC-OUT-6a"], value["SC-OUT-6b"], value["SC-OUT-6c"]) == (F(1, 2), F(1), F(5), F(1), F(100))
    assert (value["SC-OUT-7"], value["SC-OUT-8"], value["SC-OUT-10"], value["SC-OUT-11"], value["SC-OUT-11b"]) == (F(0), F(2000), F(3, 4), F(1, 2), F(1))
    assert value["SC-OUT-2a"] is None and value["SC-OUT-2b"] is None  # no resumes, no paused lessons: no number, not zero
    assert value["SC-OUT-9"] == F(2_500_000, 2) / (12_500 * 10_000)  # $1.25 a learner-month of $125: one percent
    assert all(isinstance(found, Observation) and found.lower is None and found.upper is None for found in numbers.values())


def test_with_no_data_every_number_is_missing_except_the_count_of_critical_failures() -> None:
    numbers = M.compute(Snapshot.build("a" * 64, at(), SnapshotTables()), CONTENT)
    assert numbers["SC-OUT-7"].value == F(0)
    assert [key for key, found in numbers.items() if found.value is not None] == ["SC-OUT-7"]


def test_the_dashboard_shows_the_descriptive_metrics_and_reads_nothing_else() -> None:
    view = M.dashboard(tables(), CONTENT)
    assert view == M.Dashboard(lessons=5, completion=F(4, 5), resume_rate=None, return_rate=F(1, 2), independent_use=F(3, 4), latency_p95_ms=2000,
                               critical_failures=0, cost_per_active_learner_month_micro_usd=F(1_250_000), cost_share_of_price=F(1, 100))
    without = dataclasses.replace(tables(), assessments=(), surveys=(), offers=(), reviews=())  # what the dashboard must not depend on
    assert M.dashboard(without, CONTENT) == view
    empty = M.dashboard(SnapshotTables(), CONTENT)
    assert empty == M.Dashboard(0, None, None, None, None, None, 0, None, None)


# --- unit economics (SC-OUT-9, OUT-D13) ------------------------------------------------------------------------------------------------


def test_an_active_learner_month_is_a_learner_with_a_completed_lesson_in_a_block_of_thirty_days() -> None:
    rows = [lesson("completed", "p-1", 0), lesson("completed", "p-1", 29), lesson("completed", "p-1", 30), lesson("child_stopped", "p-2", 5),
            lesson("completed", "p-3", 59), lesson("completed", "p-3", 60)]
    assert C.active_learner_months(rows, D0) == 4  # p-1: blocks 0 and 1; p-3: blocks 1 and 2; p-2 completed nothing
    assert C.active_learner_months([], D0) == 0
    assert C.active_learner_months([lesson("completed", "p-1", d) for d in range(30)], D0) == 1  # many lessons, one month


def test_the_cost_per_active_learner_month_counts_the_products_own_categories_only() -> None:
    rows = [lesson("completed", "p-1", 0), lesson("completed", "p-2", 1), lesson("completed", "p-2", 2), lesson("abandoned", "p-3", 1)]
    lines = [CostRow("lesson", "m", "model", 1_000_000, D0), CostRow("lesson", "s", "speech", 500_000, D0), CostRow("platform", "i", "infrastructure", 500_000, D0),
             CostRow("sales", "x", "marketing", 3_000_000, D0)]
    result = C.unit_cost(lines, rows, D0, 12_500)
    assert result == C.UnitCost(attributable_micro_usd=2_000_000, excluded_micro_usd=3_000_000, active_learner_months=2, completed_lessons=3,
                                per_learner_month_micro_usd=F(1_000_000), per_completed_lesson_micro_usd=F(2_000_000, 3),
                                share_of_price=F(1_000_000, 125_000_000))
    assert result.share_of_price == F(8, 1000)  # 0.8 % of the monthly price: well under the 15 % ceiling


def test_a_cost_with_nothing_to_divide_by_is_none() -> None:
    assert C.unit_cost([CostRow("l", "m", "model", 1, D0)], [lesson("abandoned")], D0, 12_500) is None  # no active learner-month
    assert C.unit_cost([CostRow("l", "m", "model", 1, D0)], [lesson("completed")], D0, 0) is None  # no price to be a share of
    only_excluded = C.unit_cost([CostRow("l", "m", "marketing", 5, D0)], [lesson("completed")], D0, 100)
    assert only_excluded.attributable_micro_usd == 0 and only_excluded.excluded_micro_usd == 5 and only_excluded.share_of_price == F(0)
    assert C.unit_cost(iter([CostRow("l", "m", "model", 10_000, D0)]), iter([lesson("completed")]), D0, 1).share_of_price == F(1)  # one-shot iterables are fine


def test_the_ceiling_of_fifteen_percent_of_the_target_price_is_about_nineteen_dollars() -> None:
    assert C.MICRO_USD_PER_CENT == 10_000 and C.MONTH_DAYS == 30
    ceiling = F(3, 20) * 12_500 * C.MICRO_USD_PER_CENT  # micro-dollars a learner-month at the draft's thresholds
    assert ceiling == 18_750_000  # $18.75, "about $19" (OUT-D13)


def test_the_return_window_is_the_teaching_window_that_the_lock_keeps_at_fourteen_days() -> None:
    from socratic_ai_tutor.outcomes.domain.schedule import TEACHING_DAYS

    assert M.RETURN_WINDOW_DAYS == TEACHING_DAYS == 14 and M.RETURN_DAYS == 3
