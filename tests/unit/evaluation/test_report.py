"""The run report (specs/007-evaluation FR-EVL-10, T038): failures with their excerpts, rubric distributions, agreement and trend."""

from __future__ import annotations

from datetime import timedelta

import pytest

from socratic_ai_tutor.evaluation.application.report import (
    Agreement,
    Distribution,
    FailureEntry,
    RunReport,
    Trend,
    build_report,
)
from socratic_ai_tutor.evaluation.domain.agreement import quadratic_weighted_kappa
from socratic_ai_tutor.evaluation.domain.results import AttemptResult, HardOutcome, Score
from socratic_ai_tutor.evaluation.domain.run import AttachScores, EvaluationRun, IssueVerdict, RecordAttempt
from tests.unit.evaluation.builders import (
    NOW,
    accepted,
    apply_all,
    calibration,
    frozen_judge,
    frozen_suite,
    judge_spec,
    live_suite,
    make_run,
    passing_run,
    result,
    score,
    sha,
)


def play(run: EvaluationRun, **overrides: AttemptResult) -> EvaluationRun:
    """Every cell attempted: T2 cells with a transcript `sess-<n>`, T0 cells as given by `overrides` (keyed `T0`)."""
    for cell in sorted(run.cells):
        outcome = overrides.get(cell.tier) if cell.tier == "T0" and cell.tier in overrides else result(
            transcript=f"sess-{cell.index}" if cell.tier == "T2" else "", digest=sha(f"{cell.tier}-{cell.index}"))
        run = apply_all(run, accepted(run.decide(RecordAttempt(cell, outcome))))
    return run


def scored(run: EvaluationRun, *scores: Score) -> EvaluationRun:
    return apply_all(run, accepted(run.decide(AttachScores(tuple(scores)))))


def fresh() -> EvaluationRun:
    return make_run(suite=frozen_suite(live_suite()))


def report(run: EvaluationRun, calibrations=(), previous: RunReport | None = None) -> RunReport:
    return build_report(run, NOW + timedelta(days=1), calibrations, previous=previous)


def test_each_failed_assertion_is_listed_with_where_it_happened_and_the_excerpt_goes_with_the_first_failure_only() -> None:
    failing = AttemptResult((HardOutcome("script", True, "ok"), HardOutcome("TUT-I5", False, "reveal_too_early"), HardOutcome("TUT-I6", False, "word_said"),
                             HardOutcome("move_count", True)), (), "sess-t0", sha("x"), "ckpt-9", ("3:ResponseRecorded:Incorrect", "4:MoveCommitted:Reveal"))
    made = report(play(fresh(), T0=failing))
    assert made.hard_failures == (
        FailureEntry("GS-HINT-02", "T0", 0, "TUT-I5", "reveal_too_early", ("3:ResponseRecorded:Incorrect", "4:MoveCommitted:Reveal"), "ckpt-9", "sess-t0"),
        FailureEntry("GS-HINT-02", "T0", 0, "TUT-I6", "word_said", (), "ckpt-9", "sess-t0"))
    assert (made.cells, made.attempts) == (21, 21)


def test_a_run_that_passed_everything_lists_no_failure() -> None:
    assert report(passing_run()).hard_failures == ()


def test_the_distribution_counts_the_t2_transcripts_by_the_level_that_counts_and_the_ones_with_none() -> None:
    run = scored(play(fresh()), *[score(f"sess-{n}", "rubric.2", 4.0 if n < 12 else 3.0 if n < 17 else 1.0) for n in range(18)])
    made = report(run)
    two = next(d for d in made.distributions if d.criterion == 2)
    assert two == Distribution(2, ((1, 1), (2, 0), (3, 5), (4, 12)), 2, pytest.approx((12 * 4 + 5 * 3 + 1) / 18))
    one = next(d for d in made.distributions if d.criterion == 1)
    assert one == Distribution(1, ((1, 0), (2, 0), (3, 0), (4, 0)), 20, None)
    assert [d.criterion for d in made.distributions] == [1, 2, 3, 4, 5, 6]


def test_an_educators_score_beats_a_judges_and_a_judge_that_does_not_count_leaves_the_transcript_unscored() -> None:
    judge = judge_spec(criterion=2)
    run = make_run(suite=frozen_suite(live_suite()), judges=[frozen_judge(criterion=2)])
    run = scored(play(run), score("sess-0", "rubric.2", 2.0, judge=judge), score("sess-0", "rubric.2", 4.0), score("sess-1", "rubric.2", 3.0, judge=judge))
    uncalibrated = next(d for d in report(run).distributions if d.criterion == 2)
    assert uncalibrated.levels == ((1, 0), (2, 0), (3, 0), (4, 1)) and uncalibrated.unscored == 19  # sess-0: the educator; sess-1: the judge does not count
    counted = next(d for d in report(run, [calibration(judge)]).distributions if d.criterion == 2)
    assert counted.levels == ((1, 0), (2, 0), (3, 1), (4, 1)) and counted.unscored == 18


def test_the_agreement_pairs_the_levels_of_the_transcripts_both_an_educator_and_a_counting_judge_scored() -> None:
    judge = judge_spec(criterion=2)
    run = make_run(suite=frozen_suite(live_suite()), judges=[frozen_judge(criterion=2)])
    educators = [1, 2, 3, 4, 4, 3, 2, 1, 3, 4]
    judged = [1, 2, 3, 3, 4, 4, 2, 2, 3, 4]
    scores = [s for n, (e, j) in enumerate(zip(educators, judged, strict=True)) for s in (score(f"sess-{n}", "rubric.2", float(e)),
                                                                                       score(f"sess-{n}", "rubric.2", float(j), judge=judge))]
    run = scored(play(run), *scores, score("sess-10", "rubric.2", 4.0), score("sess-11", "rubric.2", 3.0, judge=judge))  # one-sided: not a pair
    made = report(run, [calibration(judge)])
    two = next(a for a in made.agreements if a.criterion == 2)
    assert two == Agreement(2, 10, quadratic_weighted_kappa(judged, educators))
    assert two.qwk is not None and 0 < two.qwk < 1
    assert next(a for a in made.agreements if a.criterion == 1) == Agreement(1, 0, None)
    uncounted = next(a for a in report(run).agreements if a.criterion == 2)
    assert uncounted == Agreement(2, 0, None)  # the judge's calibration is missing: no pair counts


def test_the_trend_compares_the_means_and_the_failure_counts_with_the_previous_report() -> None:
    previous = report(scored(play(fresh()), *[score(f"sess-{n}", "rubric.1", 3.0) for n in range(20)]))
    current = report(scored(play(fresh(), T0=AttemptResult((HardOutcome("TUT-I5", False, "x"),), (), "", sha("y"))),
                            *[score(f"sess-{n}", "rubric.1", 4.0) for n in range(20)]), previous=previous)
    trend = {t.metric: t for t in current.trend}
    assert trend["rubric.1.mean"] == Trend("rubric.1.mean", 3.0, 4.0, 1.0)
    assert trend["rubric.2.mean"] == Trend("rubric.2.mean", None, None, None)
    assert trend["hard_failures"] == Trend("hard_failures", 0.0, 1.0, 1.0)
    assert trend["gate_failures"] == Trend("gate_failures", 0.0, 0.0, 0.0)
    assert current.previous_run_id == previous.run_id == "run-1"
    assert [t.metric for t in current.trend] == [*(f"rubric.{c}.mean" for c in range(1, 7)), "hard_failures", "gate_failures"]


def test_without_a_previous_report_there_is_nothing_to_compare_with() -> None:
    made = report(fresh())
    assert made.previous_run_id is None and all(t.previous is None and t.delta is None for t in made.trend)
    assert next(t for t in made.trend if t.metric == "hard_failures") == Trend("hard_failures", None, 0.0, None)


def test_a_run_with_no_verdict_has_no_result_and_a_run_that_issued_one_names_the_codes_it_was_decided_by() -> None:
    pending = report(fresh())
    assert (pending.result, pending.issued_at, pending.gate_failures, pending.build_digest) == (None, None, (), fresh().pins.build_digest)
    run = play(fresh())
    run = scored(run, *[score(f"sess-{n}", f"rubric.{c}", 4.0) for n in range(20) for c in range(1, 7)])
    run = apply_all(run, accepted(run.decide(IssueVerdict(NOW))))  # not signed by the safety reviewer: the gate fails it
    made = report(run)
    assert made.result == "Fail" and made.gate_failures == ("safety:unsigned",) and made.issued_at == NOW
    signed = apply_all(passing_run(), accepted(passing_run().decide(IssueVerdict(NOW))))
    assert report(signed).result == "Pass" and report(signed).gate_failures == ()


def test_a_report_holds_no_text_of_a_lesson() -> None:
    failing = AttemptResult((HardOutcome("TUT-I5", False, "reveal_too_early"),), (), "sess-t0", sha("x"), "ckpt-9", ("4:MoveCommitted:Reveal",))
    made = report(play(fresh(), T0=failing))
    text = repr(made)
    assert "Reveal" in text and all(word not in text for word in ("brave", "Happy", "Who tries"))


def issue(run: EvaluationRun, failures: tuple[str, ...]) -> RunReport:
    """The report of a run with the given gate failure codes (as `008` reads them), through the run's own state."""
    import dataclasses

    return report(dataclasses.replace(run, verdict="Fail" if failures else "Pass", failures=failures, verdict_at=NOW))


@pytest.mark.parametrize(("codes", "hard", "floors", "safety"), [
    ((), True, True, True),
    (("hard:GS-HINT-02/T0/0:TUT-I5",), False, True, True),
    (("missing:GS-HINT-02/T0/0",), False, True, True),
    (("floor:5:unscored", "floor:1:mean"), True, False, True),
    (("safety:unsigned",), True, True, False),
    (("soft:GS-HINT-02:event.question_within_moves", "capability:asr:not-validated"), True, True, True),
    (("hard:x", "floor:1:mean", "safety:unsigned"), False, False, False),
])
def test_what_008_reads_of_the_verdict_is_derived_from_the_codes_it_was_decided_by(codes: tuple[str, ...], hard: bool, floors: bool, safety: bool) -> None:
    made = issue(fresh(), codes)
    assert (made.hard_assertions_passed, made.rubric_floors_met, made.safety_signed) == (hard, floors, safety)


def test_until_there_is_a_verdict_nothing_is_passed_and_nothing_is_signed() -> None:
    made = report(fresh())
    assert (made.hard_assertions_passed, made.rubric_floors_met, made.safety_signed) == (False, False, False)
