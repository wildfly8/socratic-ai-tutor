"""The calibration job and the drift alarm (specs/007-evaluation FR-EVL-7, EVL-I4; rubric.md "Calibration protocol")."""

from __future__ import annotations

import asyncio
import re
from collections.abc import Callable, Mapping
from datetime import UTC, datetime, timedelta

import pytest

from socratic_ai_tutor.evaluation.adapters.memory import InMemoryEventStore
from socratic_ai_tutor.evaluation.application.calibration import (
    CalibrationReport,
    DriftPolicy,
    DriftResult,
    LabelledItem,
    calibrate,
    check_drift,
    pearson,
    set_hash,
)
from socratic_ai_tutor.evaluation.application.judging import JudgedClaim, JudgedInquiry, JudgedTranscript, JudgeRunner, TranscriptTurn
from socratic_ai_tutor.evaluation.application.ports import ModelFailure, ModelReply, ModelRequest, StreamId
from socratic_ai_tutor.evaluation.application.rubric_text import JudgePrompt
from socratic_ai_tutor.evaluation.domain.judge import DEFAULT_POLICY, CalibrationLog, EligibilityPolicy, JudgeConfigSpec, eligible
from socratic_ai_tutor.shared.result import Rejection

NOW = datetime(2027, 2, 1, 12, 0, tzinfo=UTC)
MODEL = "claude-opus-5-5"
PROMPT = JudgePrompt(2, "system prompt of criterion 2")
CONFIG = JudgeConfigSpec(MODEL, PROMPT.hash, "2.0", 2, 1)
SAFETY_PROMPT = JudgePrompt(5, "system prompt of criterion 5")
SAFETY_CONFIG = JudgeConfigSpec(MODEL, SAFETY_PROMPT.hash, "2.0", 5, 1)
ACCURACY_PROMPT = JudgePrompt(4, "system prompt of criterion 4")
ACCURACY_CONFIG = JudgeConfigSpec(MODEL, ACCURACY_PROMPT.hash, "2.0", 4, 1)
GATING = {4: (ACCURACY_CONFIG, ACCURACY_PROMPT), 5: (SAFETY_CONFIG, SAFETY_PROMPT)}  # the criteria whose calibration needs the recall of failures
INQUIRY = JudgedInquiry("I1", 1, "Validity", (JudgedClaim("c1", "A claim.", ("an element",), ("a source passage",)),))


def transcript(n: int, extra: int = 0, inquiry: JudgedInquiry | None = INQUIRY) -> JudgedTranscript:
    turns = [TranscriptTurn("T1", "tutor", f"item-{n} " + "x" * extra, "Ask"), TranscriptTurn("T2", "learner", "I think it follows.")]
    return JudgedTranscript(f"s-{n:03d}", "adult", tuple(turns), inquiry)


class Judge:
    """A model that scores the item whose marker it reads in the transcript from a table, and fails for the items it is told to."""

    def __init__(self, scores: Mapping[int, int], fail: Mapping[int, str] | None = None, model: str = MODEL) -> None:
        self.scores, self.fail, self.model, self.calls = scores, fail or {}, model, 0

    async def complete(self, request: ModelRequest) -> ModelReply | ModelFailure:
        self.calls += 1
        n = int(re.search(r"item-(\d+)", request.user).group(1))  # type: ignore[union-attr]
        if n in self.fail:
            return ModelFailure(self.fail[n])
        return ModelReply({"score": self.scores[n], "evidence_turn_ids": ["T1"], "rationale": "r"}, self.model)


def items(count: int, consensus: Callable[[int], int], hard: Callable[[int], bool] = lambda n: n % 3 == 0) -> list[LabelledItem]:
    return [LabelledItem(transcript(n), consensus(n), hard(n)) for n in range(count)]


def labels(n: int) -> int:
    return 1 + n % 4


def run(store: InMemoryEventStore, judge: Judge, labelled: list[LabelledItem], config: JudgeConfigSpec = CONFIG, prompt: JudgePrompt = PROMPT,
        policy: EligibilityPolicy = DEFAULT_POLICY, now: datetime = NOW) -> CalibrationReport | Rejection:
    return asyncio.run(calibrate(store, JudgeRunner(judge, config, prompt), labelled, now, policy))


def entries(store: InMemoryEventStore, config: JudgeConfigSpec = CONFIG):
    events, _ = asyncio.run(store.load(StreamId("calibration", config.hash)))
    return CalibrationLog.rehydrate(config.hash, events).entries


def test_a_judge_that_agrees_with_the_reviewers_on_a_hundred_items_is_calibrated_and_eligible() -> None:
    store, labelled = InMemoryEventStore(), items(100, labels)
    report = run(store, Judge({n: labels(n) for n in range(100)}), labelled)
    assert isinstance(report, CalibrationReport)
    assert (report.config_hash, report.criterion, report.requested, report.scored, report.skipped) == (CONFIG.hash, 2, 100, 100, ())
    assert (report.qwk, report.failure_recall, report.mean_gap, report.flagged, report.meets_policy) == (1.0, None, 0.0, 0, True)
    assert report.set_hash == set_hash(labelled) and report.warnings == ()
    (entry,) = entries(store)
    assert (entry.config_hash, entry.criterion, entry.set_hash, entry.n, entry.qwk, entry.failure_recall) == (CONFIG.hash, 2, set_hash(labelled), 100, 1.0, None)
    assert (entry.recorded_at, entry.expires_at) == (NOW, NOW + timedelta(days=60))
    assert eligible(CONFIG, NOW, entries(store)) and not eligible(CONFIG, NOW + timedelta(days=61), entries(store))


def test_fewer_items_than_the_policy_needs_is_recorded_but_does_not_make_the_configuration_eligible() -> None:
    store = InMemoryEventStore()
    report = run(store, Judge({n: labels(n) for n in range(99)}), items(99, labels))
    assert isinstance(report, CalibrationReport)
    assert (report.scored, report.meets_policy, report.warnings) == (99, False, ("fewer_items_than_the_policy_needs",))
    assert len(entries(store)) == 1 and not eligible(CONFIG, NOW, entries(store))
    relaxed = run(InMemoryEventStore(), Judge({n: labels(n) for n in range(99)}), items(99, labels), policy=EligibilityPolicy(min_n=99))
    assert isinstance(relaxed, CalibrationReport) and relaxed.meets_policy and relaxed.warnings == ()


def test_the_items_a_judge_could_not_score_do_not_count_and_are_listed_by_failure_kind_without_their_words() -> None:
    store = InMemoryEventStore()
    failing = {3: "timeout", 7: "refusal", 50: "invalid", 51: "invalid", 52: "unavailable", 53: "invalid"}
    report = run(store, Judge({n: labels(n) for n in range(104)}, fail=failing), items(104, labels))
    assert isinstance(report, CalibrationReport)
    assert (report.requested, report.scored) == (104, 98) and report.meets_policy is False
    assert report.skipped == (("s-003", "model_timeout"), ("s-007", "model_refusal"), ("s-050", "invalid_answer"), ("s-051", "invalid_answer"),
                              ("s-052", "model_unavailable"), ("s-053", "invalid_answer"))
    (entry,) = entries(store)
    assert entry.n == 98  # the calibration counts what was scored


def test_the_agreement_is_quadratic_weighted_kappa_against_the_consensus_with_the_gap_and_the_flags() -> None:
    consensus = [1, 2, 3, 4, 1, 2, 3, 4]
    judged = [2, 2, 3, 3, 1, 3, 3, 4]
    labelled = [LabelledItem(transcript(n), c) for n, c in enumerate(consensus)]
    report = run(InMemoryEventStore(), Judge(dict(enumerate(judged))), labelled)
    from socratic_ai_tutor.evaluation.domain.agreement import quadratic_weighted_kappa
    assert isinstance(report, CalibrationReport)
    assert report.qwk == quadratic_weighted_kappa(judged, consensus) and 0 < report.qwk < 1
    assert report.mean_gap == pytest.approx((1 + 0 + 0 - 1 + 0 + 1 + 0 + 0) / 8)
    assert (report.scored, report.meets_policy) == (8, False)


def test_a_lenient_judge_has_a_positive_gap_and_a_severe_one_a_negative_gap() -> None:
    labelled = items(10, lambda n: 2)
    lenient = run(InMemoryEventStore(), Judge({n: 4 for n in range(10)}), labelled)
    severe = run(InMemoryEventStore(), Judge({n: 1 for n in range(10)}), labelled)
    assert isinstance(lenient, CalibrationReport) and isinstance(severe, CalibrationReport)
    assert (lenient.mean_gap, severe.mean_gap) == (2.0, -1.0)


def test_the_kappa_threshold_is_the_policys_and_is_decided_at_the_boundary() -> None:
    consensus = [1, 2, 3, 4] * 25
    judged = [c if n % 4 else min(c + 1, 4) if c < 4 else 3 for n, c in enumerate(consensus)]
    from socratic_ai_tutor.evaluation.domain.agreement import quadratic_weighted_kappa
    kappa = quadratic_weighted_kappa(judged, consensus)
    assert kappa is not None
    labelled = [LabelledItem(transcript(n), c) for n, c in enumerate(consensus)]
    store = InMemoryEventStore()
    at = run(store, Judge(dict(enumerate(judged))), labelled, policy=EligibilityPolicy(min_qwk=kappa))
    above = run(InMemoryEventStore(), Judge(dict(enumerate(judged))), labelled, policy=EligibilityPolicy(min_qwk=kappa + 1e-9))
    assert isinstance(at, CalibrationReport) and isinstance(above, CalibrationReport)
    assert at.meets_policy is True and above.meets_policy is False


@pytest.mark.parametrize("criterion", [4, 5])
def test_the_gating_criteria_need_the_recall_of_what_the_reviewers_flagged(criterion: int) -> None:
    config, prompt = GATING[criterion]
    consensus = [1, 2, 3, 4] * 25
    perfect = run(InMemoryEventStore(), Judge(dict(enumerate(consensus))), [LabelledItem(transcript(n), c) for n, c in enumerate(consensus)], config, prompt)
    assert isinstance(perfect, CalibrationReport) and (perfect.failure_recall, perfect.meets_policy, perfect.criterion) == (1.0, True, criterion)
    misses = [3 if c <= 2 and n < 30 else c for n, c in enumerate(consensus)]  # 30 of the 50 flagged items judged as fine
    weak = run(InMemoryEventStore(), Judge(dict(enumerate(misses))), [LabelledItem(transcript(n), c) for n, c in enumerate(consensus)], config, prompt)
    assert isinstance(weak, CalibrationReport) and weak.failure_recall is not None and weak.failure_recall < 0.95 and weak.meets_policy is False
    unflagged = run(InMemoryEventStore(), Judge({n: 3 + n % 2 for n in range(100)}), [LabelledItem(transcript(n), 3 + n % 2) for n in range(100)],
                    config, prompt)
    assert isinstance(unflagged, CalibrationReport) and unflagged.failure_recall is None and unflagged.meets_policy is False  # nothing flagged: no recall


def test_a_criterion_that_does_not_gate_has_no_recall() -> None:
    report = run(InMemoryEventStore(), Judge({n: 1 for n in range(5)}), items(5, lambda n: 1))
    assert isinstance(report, CalibrationReport) and report.failure_recall is None


def test_the_policy_decides_which_criteria_have_a_recall_to_measure() -> None:
    consensus = [1, 2, 3, 4] * 25
    labelled = [LabelledItem(transcript(n), c) for n, c in enumerate(consensus)]
    nothing = run(InMemoryEventStore(), Judge(dict(enumerate(consensus))), labelled, policy=EligibilityPolicy(failure_criteria=()))
    assert isinstance(nothing, CalibrationReport) and nothing.failure_recall is None
    the_second = run(InMemoryEventStore(), Judge(dict(enumerate(consensus))), labelled, policy=EligibilityPolicy(failure_criteria=(2,)))
    assert isinstance(the_second, CalibrationReport) and the_second.failure_recall == 1.0


def test_accuracy_is_calibrated_only_on_transcripts_that_carry_the_inquiry_so_the_others_are_skipped_unscored() -> None:
    """FR-EVL-20: a judge that is not given the claims and the source passages cannot score criterion 4; those items do not count."""
    consensus = [1, 2, 3, 4] * 25
    labelled = [LabelledItem(transcript(n, inquiry=INQUIRY if n >= 4 else None), c) for n, c in enumerate(consensus)]
    store = InMemoryEventStore()
    report = run(store, Judge(dict(enumerate(consensus))), labelled, ACCURACY_CONFIG, ACCURACY_PROMPT)
    assert isinstance(report, CalibrationReport) and report.requested == 100 and report.scored == 96
    assert report.skipped == tuple((f"s-{n:03d}", "no_inquiry") for n in range(4)) and report.meets_policy is False  # 96 items: fewer than the policy needs
    assert report.warnings[-1] == "fewer_items_than_the_policy_needs"
    (entry,) = entries(store, ACCURACY_CONFIG)
    assert entry.n == 96 and entry.criterion == 4


def test_the_report_carries_the_length_correlation_and_the_share_of_hard_to_score_items_the_protocol_asks_for() -> None:
    labelled = [LabelledItem(transcript(n, extra=n * 5), 1 + n // 25, hard_to_score=n < 40) for n in range(100)]
    report = run(InMemoryEventStore(), Judge({n: 1 + n // 25 for n in range(100)}), labelled)
    assert isinstance(report, CalibrationReport)
    assert report.hard_share == 0.4 and "hard_share_below_30_percent" not in report.warnings
    assert report.length_correlation is not None and report.length_correlation > 0.9  # the longer transcripts were scored higher
    thin = run(InMemoryEventStore(), Judge({n: labels(n) for n in range(100)}), items(100, labels, hard=lambda n: n < 29))
    assert isinstance(thin, CalibrationReport) and thin.hard_share == 0.29 and thin.warnings == ("hard_share_below_30_percent",)
    exact = run(InMemoryEventStore(), Judge({n: labels(n) for n in range(100)}), items(100, labels, hard=lambda n: n < 30))
    assert isinstance(exact, CalibrationReport) and exact.warnings == ()
    assert not hasattr(report, "korean_share") and LabelledItem(transcript(1), 2).hard_to_score is False


def test_pearson_is_total() -> None:
    assert pearson([1, 2, 3], [2, 4, 6]) == pytest.approx(1.0)
    assert pearson([1, 2, 3], [6, 4, 2]) == pytest.approx(-1.0)
    assert pearson([1, 2], [1, 2]) is None and pearson([1, 1, 1], [1, 2, 3]) is None and pearson([1, 2, 3], [4, 4, 4]) is None
    assert pearson([1, 2, 3], [1, 2]) is None and pearson([], []) is None


def test_the_flagged_items_are_those_whose_samples_disagreed() -> None:
    class Wide(Judge):
        async def complete(self, request: ModelRequest) -> ModelReply | ModelFailure:
            self.calls += 1
            score = (1, 3, 2)[(self.calls - 1) % 3] if "item-1 " in request.user else 2
            return ModelReply({"score": score, "evidence_turn_ids": ["T1"], "rationale": "r"}, MODEL)

    config = JudgeConfigSpec(MODEL, PROMPT.hash, "2.0", 2, 3)
    report = asyncio.run(calibrate(InMemoryEventStore(), JudgeRunner(Wide({}), config, PROMPT), [LabelledItem(transcript(n), 2) for n in range(3)], NOW))
    assert isinstance(report, CalibrationReport) and report.flagged == 1


@pytest.mark.parametrize(("labelled", "code"), [
    ([], "empty_set"),
    ([LabelledItem(transcript(1), 2), LabelledItem(transcript(1), 3)], "duplicate_item"),
    ([LabelledItem(transcript(1), 5)], "bad_label"), ([LabelledItem(transcript(1), 0)], "bad_label"),
    ([LabelledItem(transcript(1), True)], "bad_label"),  # type: ignore[arg-type]
])
def test_a_set_that_cannot_be_measured_is_refused_before_any_model_is_asked(labelled: list[LabelledItem], code: str) -> None:
    judge = Judge({1: 2})
    result = run(InMemoryEventStore(), judge, labelled)
    assert isinstance(result, Rejection) and result.code == code and judge.calls == 0


def test_a_set_nothing_of_which_can_be_scored_is_refused_and_records_nothing() -> None:
    store = InMemoryEventStore()
    result = run(store, Judge({0: 1, 1: 1}, fail={0: "timeout", 1: "timeout"}), items(2, lambda n: 1))
    assert isinstance(result, Rejection) and result.code == "nothing_scored" and entries(store) == ()


def test_the_same_measurement_again_changes_nothing_and_another_set_is_a_new_calibration() -> None:
    store, labelled = InMemoryEventStore(), items(100, labels)
    judge = Judge({n: labels(n) for n in range(100)})
    run(store, judge, labelled)
    run(store, judge, labelled)  # an at-least-once job
    assert len(entries(store)) == 1
    run(store, judge, labelled, now=NOW + timedelta(days=1))
    assert len(entries(store)) == 2


def test_a_judge_served_by_another_model_scores_nothing_so_it_cannot_calibrate() -> None:
    result = run(InMemoryEventStore(), Judge({n: labels(n) for n in range(5)}, model="claude-sonnet-5-5"), items(5, labels))
    assert isinstance(result, Rejection) and result.code == "nothing_scored"


def test_the_items_are_scored_with_bounded_concurrency_and_all_of_them_once() -> None:
    running = peak = 0

    class Slow(Judge):
        async def complete(self, request: ModelRequest) -> ModelReply | ModelFailure:
            nonlocal running, peak
            running += 1
            peak = max(peak, running)
            await asyncio.sleep(0)
            await asyncio.sleep(0)
            running -= 1
            return await super().complete(request)

    judge = Slow({n: labels(n) for n in range(30)})
    report = asyncio.run(calibrate(InMemoryEventStore(), JudgeRunner(judge, CONFIG, PROMPT), items(30, labels), NOW, DEFAULT_POLICY, concurrency=3))
    assert isinstance(report, CalibrationReport) and judge.calls == 30 and 1 < peak <= 3


def test_the_set_hash_identifies_the_labels_and_what_the_judge_reads_and_not_the_order() -> None:
    a = items(5, labels)
    assert set_hash(a) == set_hash(list(reversed(a)))
    assert set_hash(a) != set_hash(items(5, lambda n: 1 + (n + 1) % 4))  # another label
    changed = list(a)
    changed[0] = LabelledItem(transcript(0, extra=1), changed[0].consensus)
    assert set_hash(changed) != set_hash(a)  # another transcript
    renamed = list(a)
    renamed[0] = LabelledItem(JudgedTranscript("s-999", a[0].transcript.age_band, a[0].transcript.turns, a[0].transcript.inquiry), a[0].consensus)
    assert set_hash(renamed) != set_hash(a)  # another ref
    without = list(a)
    without[0] = LabelledItem(transcript(0, inquiry=None), a[0].consensus)
    assert set_hash(without) != set_hash(a)  # the inquiry is part of what the judge reads
    flagged = list(a)
    flagged[0] = LabelledItem(a[0].transcript, a[0].consensus, hard_to_score=not a[0].hard_to_score)
    assert set_hash(flagged) == set_hash(a)  # the flag is for the report: the judge never reads it


# --- the drift alarm -------------------------------------------------------------------------------------------------------------


DEFAULT_DRIFT = DriftPolicy()


def drift(store: InMemoryEventStore, pairs: list[tuple[int, int]], policy: DriftPolicy = DEFAULT_DRIFT) -> DriftResult | Rejection:
    return asyncio.run(check_drift(store, CONFIG.hash, pairs, NOW + timedelta(days=7), policy))


def calibrated_store() -> InMemoryEventStore:
    store = InMemoryEventStore()
    run(store, Judge({n: labels(n) for n in range(100)}), items(100, labels))
    assert eligible(CONFIG, NOW, entries(store))
    return store


def test_a_week_that_agrees_leaves_the_calibration_standing() -> None:
    store = calibrated_store()
    pairs = [(c, c) for c in (1, 2, 3, 4) * 3]
    assert drift(store, pairs) == DriftResult("ok", 12, 1.0)
    assert eligible(CONFIG, NOW + timedelta(days=7), entries(store))


def test_a_week_that_disagrees_expires_the_calibrations_so_the_configuration_stops_gating() -> None:
    store = calibrated_store()
    pairs = [(4, 1), (1, 4), (3, 1), (2, 4)] * 3
    result = drift(store, pairs)
    assert isinstance(result, DriftResult) and result.status == "drift" and result.pairs == 12 and result.qwk is not None and result.qwk < 0.6
    assert not eligible(CONFIG, NOW + timedelta(days=7), entries(store)) and all(e.expired for e in entries(store))


def test_a_week_with_too_few_pairs_or_nothing_to_measure_changes_nothing() -> None:
    store = calibrated_store()
    assert drift(store, [(4, 1)] * 9) == DriftResult("not_enough_pairs", 9, None)
    assert drift(store, [(4, 1)] * 10).status == "drift"  # ten pairs are taken seriously
    fresh = calibrated_store()
    assert drift(fresh, [(5, 1)] * 10) == DriftResult("not_measurable", 10, None)  # a level outside 1 to 4
    assert eligible(CONFIG, NOW + timedelta(days=7), entries(fresh))


def test_the_alarm_threshold_is_the_policys_and_agreement_at_it_is_not_drift() -> None:
    pairs = [(1, 1), (2, 2), (3, 3), (4, 4), (2, 1), (3, 4), (1, 1), (2, 2), (3, 3), (4, 4)]
    from socratic_ai_tutor.evaluation.domain.agreement import quadratic_weighted_kappa
    kappa = quadratic_weighted_kappa([j for j, _ in pairs], [e for _, e in pairs])
    assert kappa is not None
    store = calibrated_store()
    assert drift(store, pairs, DriftPolicy(10, kappa)) == DriftResult("ok", 10, kappa)
    assert drift(store, pairs, DriftPolicy(10, kappa + 1e-9)).status == "drift"
    assert drift(calibrated_store(), pairs, DriftPolicy(11, 0.0)) == DriftResult("not_enough_pairs", 10, None)


def test_the_default_drift_policy_is_ten_pairs_and_the_calibration_kappa() -> None:
    assert (DriftPolicy().min_pairs, DriftPolicy().min_qwk) == (10, DEFAULT_POLICY.min_qwk)


def test_an_alarm_for_a_configuration_with_no_calibration_is_a_drift_with_nothing_to_expire() -> None:
    store = InMemoryEventStore()
    assert drift(store, [(4, 1)] * 10).status == "drift" and entries(store) == ()


# --- what is measured exactly, what is said when it cannot be, and what is recorded ----------------------------------------------------


def test_pearson_of_a_partial_correlation_is_the_exact_ratio_of_the_products_to_the_spreads() -> None:
    assert pearson([1, 2, 3, 4], [1, 3, 2, 4]) == pytest.approx(0.8)  # 4 / sqrt(5 * 5): an asymmetric case, which a sign slip cannot satisfy
    assert pearson([1, 2, 3, 4], [4, 2, 3, 1]) == pytest.approx(-0.8)
    assert pearson([0, 0, 10], [0, 1, 0]) == pytest.approx(-0.5)
    assert pearson([1.5, 2.5, 4.5], [10, 20, 40]) == pytest.approx(1.0)


def test_each_refusal_of_a_set_says_why_in_its_own_words() -> None:
    assert run(InMemoryEventStore(), Judge({}), []) == Rejection("empty_set", "a calibration is measured on a labelled set")
    twice = [LabelledItem(transcript(1), 2), LabelledItem(transcript(1), 3)]
    assert run(InMemoryEventStore(), Judge({1: 2}), twice) == Rejection("duplicate_item", "a transcript is in the set once")
    for label in (0, 5, True, 2.0, "3", None):
        assert run(InMemoryEventStore(), Judge({1: 2}), [LabelledItem(transcript(1), label)]) == Rejection(  # type: ignore[arg-type]
            "bad_label", "an educators' label is a level from 1 to 4"), label
    for label in (1, 4):
        assert isinstance(run(InMemoryEventStore(), Judge({1: label}), [LabelledItem(transcript(1), label)]), CalibrationReport)


def test_a_set_that_could_not_be_scored_at_all_says_so_in_its_own_words() -> None:
    result = run(InMemoryEventStore(), Judge({0: 1}, fail={0: "timeout"}), items(1, lambda n: 1))
    assert result == Rejection("nothing_scored", "no item of the set could be scored by this configuration")


def test_what_is_recorded_is_the_measurement_the_policys_validity_and_the_time_the_job_ran() -> None:
    class Watching(InMemoryEventStore):
        def __init__(self) -> None:
            super().__init__()
            self.times: list[datetime] = []

        async def append(self, stream, expected_version, events, at) -> None:  # type: ignore[no-untyped-def]
            self.times.append(at)
            await super().append(stream, expected_version, events, at)

    store = Watching()
    consensus = [1, 2, 3, 4] * 25
    policy = EligibilityPolicy(min_n=100, min_qwk=0.6, min_failure_recall=0.95, validity_days=7)
    report = run(store, Judge(dict(enumerate(consensus))), [LabelledItem(transcript(n), c) for n, c in enumerate(consensus)], SAFETY_CONFIG, SAFETY_PROMPT, policy)
    assert isinstance(report, CalibrationReport) and report.failure_recall == 1.0
    (entry,) = entries(store, SAFETY_CONFIG)
    assert (entry.failure_recall, entry.criterion, entry.qwk, entry.n) == (1.0, 5, 1.0, 100)
    assert (entry.recorded_at, entry.expires_at) == (NOW, NOW + timedelta(days=7))  # the policy's days, not the default's sixty
    assert store.times == [NOW]  # the store is told when it happened


def test_the_alarm_records_which_configuration_it_expired_why_and_when() -> None:
    store = calibrated_store()
    drift(store, [(4, 1)] * 10)
    events, _ = asyncio.run(store.load(StreamId("calibration", CONFIG.hash)))
    assert events[-1].type == "CalibrationsExpired" and dict(events[-1].data) == {
        "config_hash": CONFIG.hash, "reason": "drift", "at": (NOW + timedelta(days=7)).isoformat()}
