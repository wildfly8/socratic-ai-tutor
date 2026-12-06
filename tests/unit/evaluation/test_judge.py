"""EVL-I4 (unit): judge eligibility is tied to the exact configuration; the calibration log."""

from __future__ import annotations

from dataclasses import replace
from datetime import timedelta

import pytest

from socratic_ai_tutor.evaluation.domain.events import Event
from socratic_ai_tutor.evaluation.domain.judge import (
    DEFAULT_POLICY,
    Calibration,
    CalibrationLog,
    EligibilityPolicy,
    ExpireCalibrations,
    JudgeConfigSpec,
    RecordCalibration,
    eligible,
    parse_judge_config,
)
from socratic_ai_tutor.evaluation.domain.reader import Invalid, SpecError
from socratic_ai_tutor.shared.result import Rejection
from tests.unit.evaluation.builders import NOW, accepted, apply_all, calibration, judge_content, judge_spec, sha


def test_a_configuration_is_identified_by_the_hash_of_its_five_fields() -> None:
    spec = judge_spec(criterion=2)
    assert spec.hash == judge_spec(criterion=2).hash
    assert len(spec.hash) == 64
    for changed in (judge_spec(criterion=3), judge_spec(criterion=2, k=5), judge_spec(criterion=2, model="other-model"),
                    judge_spec(criterion=2, prompt="prompt-2"), judge_spec(criterion=2, rubric_version="1.2")):
        assert changed.hash != spec.hash


@pytest.mark.invariant("EVL-I4", "unit")
def test_changing_k_makes_a_calibrated_configuration_ineligible() -> None:
    calibrated = judge_spec(criterion=1, k=3)
    calibrations = [calibration(calibrated)]
    assert eligible(calibrated, NOW, calibrations)
    assert not eligible(judge_spec(criterion=1, k=5), NOW, calibrations)


@pytest.mark.invariant("EVL-I4", "unit")
def test_editing_the_prompt_makes_the_configuration_ineligible_though_the_criterion_is_calibrated() -> None:
    calibrated = judge_spec(criterion=1)
    assert not eligible(judge_spec(criterion=1, prompt="edited prompt"), NOW, [calibration(calibrated)])


@pytest.mark.invariant("EVL-I4", "unit")
def test_a_changed_model_or_rubric_version_is_a_different_configuration() -> None:
    calibrated = judge_spec(criterion=4)
    calibrations = [calibration(calibrated)]
    assert not eligible(judge_spec(criterion=4, model="another"), NOW, calibrations)
    assert not eligible(judge_spec(criterion=4, rubric_version="2.1"), NOW, calibrations)


@pytest.mark.invariant("EVL-I4", "unit")
def test_a_calibration_is_current_before_its_expiry_and_not_at_or_after_it() -> None:
    spec = judge_spec(criterion=1)
    calibrations = [calibration(spec)]
    expiry = NOW + timedelta(days=60)
    assert eligible(spec, expiry - timedelta(seconds=1), calibrations)
    assert not eligible(spec, expiry, calibrations)
    assert not eligible(spec, expiry + timedelta(days=1), calibrations)


@pytest.mark.invariant("EVL-I4", "unit")
def test_a_calibration_ended_by_a_drift_alarm_no_longer_counts() -> None:
    spec = judge_spec(criterion=1)
    assert not eligible(spec, NOW, [calibration(spec, expired=True)])


@pytest.mark.invariant("EVL-I4", "unit")
def test_the_thresholds_are_the_policys_and_their_edges_are_inclusive() -> None:
    spec = judge_spec(criterion=1)
    assert eligible(spec, NOW, [calibration(spec, n=100, qwk=0.6)])
    assert not eligible(spec, NOW, [calibration(spec, n=99)])
    assert not eligible(spec, NOW, [calibration(spec, qwk=0.5999)])
    strict = EligibilityPolicy(min_n=200, min_qwk=0.8)
    assert not eligible(spec, NOW, [calibration(spec, n=150, qwk=0.9)], strict)
    assert not eligible(spec, NOW, [calibration(spec, n=250, qwk=0.7)], strict)
    assert eligible(spec, NOW, [calibration(spec, n=250, qwk=0.9)], strict)
    assert EligibilityPolicy(100, 0.6, 0.95, (4, 5), 60) == DEFAULT_POLICY


@pytest.mark.invariant("EVL-I4", "unit")
@pytest.mark.parametrize("criterion", [4, 5])
def test_the_gating_criteria_also_need_recall_of_failures(criterion: int) -> None:
    """Accuracy against the source essay (4) and safety (5): the failure-recall condition applies to both (rubric.md, calibration step 3)."""
    spec = judge_spec(criterion=criterion)
    assert eligible(spec, NOW, [calibration(spec, recall=0.95)])
    assert not eligible(spec, NOW, [calibration(spec, recall=0.9499)])
    assert not eligible(spec, NOW, [calibration(spec, recall=None)])  # no reviewer-flagged failure in the set: not measured


@pytest.mark.invariant("EVL-I4", "unit")
@pytest.mark.parametrize("criterion", [1, 2, 3, 6])
def test_the_other_criteria_need_no_recall_of_failures(criterion: int) -> None:
    other = judge_spec(criterion=criterion)
    assert eligible(other, NOW, [calibration(other, recall=0.1)])  # recall is asked of the gating criteria only
    assert eligible(other, NOW, [calibration(other, recall=None)])


@pytest.mark.invariant("EVL-I4", "unit")
def test_a_calibration_of_another_configuration_does_not_count_even_for_the_same_criterion() -> None:
    a, b = judge_spec(criterion=3), judge_spec(criterion=3, prompt="the other prompt")
    assert not eligible(b, NOW, [calibration(a)])
    assert eligible(b, NOW, [calibration(a), calibration(b)])
    assert not eligible(a, NOW, [])


def test_the_policy_decides_the_failure_criteria_and_the_validity() -> None:
    spec = judge_spec(criterion=2)
    policy = EligibilityPolicy(failure_criteria=(2,))
    assert not eligible(spec, NOW, [calibration(spec, recall=None)], policy)
    assert eligible(judge_spec(criterion=5), NOW, [calibration(judge_spec(criterion=5), recall=None)], policy)  # the set is the policy's own
    assert EligibilityPolicy(validity_days=30).validity_days == 30


def test_a_judge_configuration_is_read_from_exactly_its_five_fields() -> None:
    assert parse_judge_config(judge_content(criterion=2)) == judge_spec(criterion=2)
    errors = parse_judge_config({**judge_content(), "note": "x"})
    assert isinstance(errors, Invalid) and errors.errors == (SpecError("unknown_field", ""),)
    missing = parse_judge_config({"model": "m"})
    assert isinstance(missing, Invalid) and {e.path for e in missing.errors} == {"prompt_hash", "rubric_version", "criterion", "k"}
    for field, value in (("model", "bad model!"), ("prompt_hash", "xyz"), ("rubric_version", ""), ("criterion", 7), ("k", 0), ("k", 16),
                         ("criterion", True)):
        bad = parse_judge_config({**judge_content(), field: value})
        assert isinstance(bad, Invalid) and bad.errors[0].path == field, field
    assert isinstance(parse_judge_config([]), Invalid)


# --- the calibration log ----------------------------------------------------------------------------------------------


def record(spec: JudgeConfigSpec, **kwargs) -> RecordCalibration:
    values = {"set_hash": sha("set"), "n": 120, "qwk": 0.7, "failure_recall": 0.97, "now": NOW}
    values.update(kwargs)
    return RecordCalibration(spec, **values)


def test_recording_a_calibration_stores_the_measurement_with_its_expiry() -> None:
    spec = judge_spec(criterion=5)
    log = CalibrationLog(spec.hash)
    (event,) = accepted(log.decide(record(spec)))
    log = log.evolve(event)
    (entry,) = log.entries
    assert entry == Calibration(spec.hash, 5, sha("set"), 120, 0.7, 0.97, NOW, NOW + timedelta(days=60))
    assert event.type == "CalibrationRecorded" and eligible(spec, NOW, log.entries)
    assert CalibrationLog.rehydrate(spec.hash, [event]) == log


def test_the_validity_is_the_policys() -> None:
    spec = judge_spec(criterion=1)
    log = CalibrationLog(spec.hash)
    log = apply_all(log, accepted(log.decide(record(spec, policy=EligibilityPolicy(validity_days=10)))))
    assert log.entries[0].expires_at == NOW + timedelta(days=10)


def test_the_same_measurement_twice_is_one_entry_and_a_new_set_is_a_second() -> None:
    spec = judge_spec(criterion=1)
    log = CalibrationLog(spec.hash)
    log = apply_all(log, accepted(log.decide(record(spec))))
    assert log.decide(record(spec)) == ()
    log = apply_all(log, accepted(log.decide(record(spec, set_hash=sha("another set")))))
    assert len(log.entries) == 2


def test_a_calibration_is_recorded_under_its_own_hash_and_with_sane_numbers() -> None:
    spec, other = judge_spec(criterion=1), judge_spec(criterion=1, k=5)
    log = CalibrationLog(spec.hash)
    assert log.decide(record(other)) == Rejection("wrong_configuration", "a calibration is recorded under its own configuration's hash")
    assert log.decide(record(spec, n=0)) == Rejection("bad_count", "a calibration is measured on at least one item")
    assert log.decide(record(spec, n=True)) == Rejection("bad_count", "a calibration is measured on at least one item")
    for qwk in (1.1, -1.1, float("nan"), float("inf"), "0.7", True):
        assert log.decide(record(spec, qwk=qwk)) == Rejection("bad_kappa", "kappa lies in [-1, 1]"), qwk
    for recall in (1.1, -0.1, float("nan"), "x"):
        assert log.decide(record(spec, failure_recall=recall)) == Rejection("bad_recall", "recall lies in [0, 1] or is not measured"), recall
    assert log.decide(record(spec, set_hash="bad hash")) == Rejection("bad_set", "the labelled set is named by its hash")
    assert isinstance(log.decide(record(spec, qwk=-1.0, failure_recall=0.0)), tuple)
    assert isinstance(log.decide(record(spec, qwk=1, failure_recall=1)), tuple)


def test_expiring_the_calibrations_ends_them_all_and_is_idempotent() -> None:
    spec = judge_spec(criterion=1)
    log = CalibrationLog(spec.hash)
    log = apply_all(log, accepted(log.decide(record(spec))))
    log = apply_all(log, accepted(log.decide(record(spec, set_hash=sha("two")))))
    (event,) = accepted(log.decide(ExpireCalibrations("drift", NOW)))
    assert event == Event("CalibrationsExpired", {"config_hash": spec.hash, "reason": "drift", "at": NOW.isoformat()})
    ended = log.evolve(event)
    assert all(e.expired for e in ended.entries) and not eligible(spec, NOW, ended.entries)
    assert ended.decide(ExpireCalibrations("drift", NOW)) == ()
    assert CalibrationLog(spec.hash).decide(ExpireCalibrations("drift", NOW)) == ()  # nothing to end
    assert log.decide(ExpireCalibrations("not a code!", NOW)) == Rejection("bad_reason", "an expiry reason is a short code")
    assert log.decide(ExpireCalibrations("", NOW)) == Rejection("bad_reason", "an expiry reason is a short code")
    recalibrated = apply_all(ended, accepted(ended.decide(record(spec, set_hash=sha("fresh")))))
    assert eligible(spec, NOW, recalibrated.entries)  # a new measurement after the alarm counts again


def test_a_calibration_log_refuses_foreign_events() -> None:
    with pytest.raises(ValueError, match="^a calibration log holds recordings and expiries$"):
        CalibrationLog("h").evolve(Event("Other", {}))


def test_a_calibration_round_trips_through_its_data() -> None:
    entry = calibration(judge_spec(criterion=5))
    assert Calibration.from_data(entry.to_data()) == entry
    assert replace(entry, expired=True).expired
