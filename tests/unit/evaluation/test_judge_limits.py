"""The limits of the judge configuration's decoder and of the calibration log (specs/007-evaluation EVL-I4): every bound on both sides, the
code and the words of every refusal, and what an expiry keeps."""

from __future__ import annotations

import dataclasses
import math
from datetime import timedelta
from typing import Any

import pytest

from socratic_ai_tutor.evaluation.domain.events import Event
from socratic_ai_tutor.evaluation.domain.judge import (
    Calibration,
    CalibrationLog,
    EligibilityPolicy,
    ExpireCalibrations,
    JudgeConfigSpec,
    RecordCalibration,
    parse_judge_config,
)
from socratic_ai_tutor.evaluation.domain.reader import Invalid, SpecError
from socratic_ai_tutor.shared.result import Rejection
from tests.unit.evaluation.builders import NOW, accepted, apply_all, judge_content, judge_spec, sha


def content(**changes: Any) -> dict[str, Any]:
    data = {**judge_content(), **changes}
    return {k: v for k, v in data.items() if v is not ...}


def errors(data: Any) -> list[SpecError]:
    refused = parse_judge_config(data)
    assert isinstance(refused, Invalid), refused
    return list(refused.errors)


# --- the configuration ------------------------------------------------------------------------------------------------------------


def test_each_key_a_configuration_lacks_is_named_alone_and_nothing_else_is_said() -> None:
    for key in ("model", "prompt_hash", "rubric_version", "criterion", "k"):
        assert errors(content(**{key: ...})) == [SpecError("missing_field", key)], key
    assert errors({}) == [SpecError("missing_field", k) for k in ("model", "prompt_hash", "rubric_version", "criterion", "k")]
    assert errors(None) == [SpecError("bad_type", "")]
    assert errors(content(extra=1)) == [SpecError("unknown_field", "")]


def test_the_ends_of_every_range_of_a_configuration_are_allowed() -> None:
    low = parse_judge_config(content(model="m", rubric_version="v", criterion=1, k=1))
    high = parse_judge_config(content(model="Abc-xyz_0.9:v1/x" + "z" * 64, rubric_version="r" * 20, criterion=6, k=15))
    assert low == JudgeConfigSpec("m", judge_spec().prompt_hash, "v", 1, 1)
    assert high == JudgeConfigSpec("Abc-xyz_0.9:v1/x" + "z" * 64, judge_spec().prompt_hash, "r" * 20, 6, 15)
    assert isinstance(high, JudgeConfigSpec) and len(high.model) == 80


@pytest.mark.parametrize(("changes", "expected"), [
    ({"model": "m" * 81}, [SpecError("too_long", "model")]),
    ({"model": ""}, [SpecError("empty", "model")]),
    ({"model": "bad model"}, [SpecError("bad_value", "model")]),
    ({"model": "bad@model"}, [SpecError("bad_value", "model")]),
    ({"model": "modèle"}, [SpecError("bad_value", "model")]),
    ({"model": 3}, [SpecError("bad_type", "model")]),
    ({"prompt_hash": "a" * 63}, [SpecError("bad_value", "prompt_hash")]),
    ({"prompt_hash": "a" * 65}, [SpecError("bad_value", "prompt_hash")]),
    ({"prompt_hash": "A" * 64}, [SpecError("bad_value", "prompt_hash")]),
    ({"prompt_hash": "g" * 64}, [SpecError("bad_value", "prompt_hash")]),
    ({"prompt_hash": 5}, [SpecError("bad_type", "prompt_hash")]),
    ({"rubric_version": "r" * 21}, [SpecError("too_long", "rubric_version")]),
    ({"rubric_version": " "}, [SpecError("empty", "rubric_version")]),
    ({"rubric_version": 1.1}, [SpecError("bad_type", "rubric_version")]),
    ({"criterion": 0}, [SpecError("bad_value", "criterion")]),
    ({"criterion": 7}, [SpecError("bad_value", "criterion")]),
    ({"criterion": "1"}, [SpecError("bad_type", "criterion")]),
    ({"criterion": 2.0}, [SpecError("bad_type", "criterion")]),
    ({"criterion": True}, [SpecError("bad_type", "criterion")]),
    ({"k": 0}, [SpecError("bad_value", "k")]),
    ({"k": 16}, [SpecError("bad_value", "k")]),
    ({"k": 3.0}, [SpecError("bad_type", "k")]),
    ({"k": False}, [SpecError("bad_type", "k")]),
])
def test_each_field_of_a_configuration_is_checked_and_named_by_its_path(changes: dict[str, Any], expected: list[SpecError]) -> None:
    assert errors(content(**changes)) == expected


def test_every_bad_field_is_reported_in_the_order_of_the_fields() -> None:
    assert errors(content(model="bad model", prompt_hash="x", rubric_version="", criterion=9, k=99)) == [
        SpecError("bad_value", "model"), SpecError("bad_value", "prompt_hash"), SpecError("empty", "rubric_version"),
        SpecError("bad_value", "criterion"), SpecError("bad_value", "k")]


# --- the calibration log ----------------------------------------------------------------------------------------------------------

SPEC = judge_spec(criterion=2)


def record(**changes: Any) -> RecordCalibration:
    values: dict[str, Any] = {"set_hash": sha("set"), "n": 120, "qwk": 0.7, "failure_recall": 0.97, "now": NOW}
    values.update(changes)
    return RecordCalibration(SPEC, **values)


def logged() -> CalibrationLog:
    return CalibrationLog(SPEC.hash)


def test_a_calibration_is_measured_on_at_least_one_item() -> None:
    assert accepted(logged().decide(record(n=1))) != ()
    for bad in (0, -1, True, 1.0, "3", None):
        assert logged().decide(record(n=bad)) == Rejection("bad_count", "a calibration is measured on at least one item"), bad


def test_a_kappa_lies_in_minus_one_to_one_and_is_a_finite_number() -> None:
    for good in (-1.0, 1.0, 0.0, 1, -1):
        assert accepted(logged().decide(record(qwk=good))) != (), good
    for bad in (-1.0001, 1.0001, math.nan, math.inf, -math.inf, True, "0.5", None):
        assert logged().decide(record(qwk=bad)) == Rejection("bad_kappa", "kappa lies in [-1, 1]"), bad


def test_a_recall_lies_in_zero_to_one_or_is_not_measured() -> None:
    for good in (None, 0.0, 1.0, 0.5, 1):
        assert accepted(logged().decide(record(failure_recall=good))) != (), good
    for bad in (-0.0001, 1.0001, math.nan, math.inf, True, "1"):
        assert logged().decide(record(failure_recall=bad)) == Rejection("bad_recall", "recall lies in [0, 1] or is not measured"), bad


def test_the_set_is_named_by_a_short_identifier_and_the_configuration_by_its_own_hash() -> None:
    assert accepted(logged().decide(record(set_hash="s" * 100))) != ()
    for bad in ("", "s" * 101, "a b", "a/b", None, 5):
        assert logged().decide(record(set_hash=bad)) == Rejection("bad_set", "the labelled set is named by its hash"), bad
    other = CalibrationLog(judge_spec(criterion=3).hash)
    assert other.decide(record()) == Rejection("wrong_configuration", "a calibration is recorded under its own configuration's hash")


def test_what_is_recorded_is_the_measurement_with_the_policys_validity_and_the_same_measurement_again_is_nothing_new() -> None:
    policy = EligibilityPolicy(validity_days=7)
    (event,) = accepted(logged().decide(record(n=1, qwk=1, failure_recall=1, policy=policy)))
    assert event.type == "CalibrationRecorded"
    assert Calibration.from_data(event.data) == Calibration(SPEC.hash, 2, sha("set"), 1, 1.0, 1.0, NOW, NOW + timedelta(days=7))
    assert isinstance(event.data["qwk"], float) and isinstance(event.data["failure_recall"], float)
    state = apply_all(logged(), [event])
    assert state.entries == (Calibration(SPEC.hash, 2, sha("set"), 1, 1.0, 1.0, NOW, NOW + timedelta(days=7)),)
    assert state.decide(record(n=1, qwk=1, failure_recall=1, policy=policy)) == ()
    assert state.decide(record(n=1, qwk=1, failure_recall=1, policy=EligibilityPolicy(validity_days=8))) != ()  # a different expiry is a different entry
    none = accepted(logged().decide(record(failure_recall=None)))[0]
    assert none.data["failure_recall"] is None


@pytest.mark.parametrize("reason", ["drift", "superseded", "a_b", "x1", "D", "_a_", "9"])
def test_an_expiry_reason_is_a_short_code_of_letters_digits_and_underscores(reason: str) -> None:
    assert isinstance(logged().decide(ExpireCalibrations(reason, NOW)), tuple)


@pytest.mark.parametrize("reason", ["", "_", "__", "a b", "a-b", "drift!", " ", "a.b"])
def test_an_expiry_reason_that_is_not_a_code_is_refused(reason: str) -> None:
    assert logged().decide(ExpireCalibrations(reason, NOW)) == Rejection("bad_reason", "an expiry reason is a short code")


def test_an_expiry_ends_every_calibration_early_and_keeps_everything_else_of_each() -> None:
    first = apply_all(logged(), accepted(logged().decide(record())))
    second = apply_all(first, accepted(first.decide(record(set_hash=sha("another"), n=150, qwk=0.8, failure_recall=None, now=NOW + timedelta(days=1)))))
    before = second.entries
    assert len(before) == 2 and not any(entry.expired for entry in before)
    (event,) = accepted(second.decide(ExpireCalibrations("drift", NOW + timedelta(days=2))))
    assert event.type == "CalibrationsExpired"
    assert event.data == {"config_hash": SPEC.hash, "reason": "drift", "at": (NOW + timedelta(days=2)).isoformat()}
    after = apply_all(second, [event])
    assert after.config_hash == SPEC.hash
    assert after.entries == tuple(dataclasses.replace(entry, expired=True) for entry in before)
    assert after.decide(ExpireCalibrations("drift", NOW)) == ()  # nothing left to expire
    assert logged().decide(ExpireCalibrations("drift", NOW)) == ()  # and nothing to begin with


def test_a_log_holds_only_recordings_and_expiries() -> None:
    with pytest.raises(ValueError, match="recordings and expiries"):
        logged().evolve(Event("SomethingElse", {}))


def test_the_policy_decides_each_threshold_at_its_own_boundary() -> None:
    policy = EligibilityPolicy(min_n=10, min_qwk=0.5, min_failure_recall=0.9, failure_criteria=(2,))
    base: dict[str, Any] = dict(config_hash="h", criterion=1, set_hash="s", n=10, qwk=0.5, failure_recall=None, recorded_at=NOW, expires_at=NOW + timedelta(days=1))
    assert Calibration(**base).meets(policy)
    assert not Calibration(**{**base, "n": 9}).meets(policy)
    assert not Calibration(**{**base, "qwk": 0.4999}).meets(policy)
    gating = {**base, "criterion": 2}
    assert not Calibration(**{**gating, "failure_recall": None}).meets(policy)
    assert not Calibration(**{**gating, "failure_recall": 0.8999}).meets(policy)
    assert Calibration(**{**gating, "failure_recall": 0.9}).meets(policy)
    assert Calibration(**{**base, "failure_recall": 0.1}).meets(policy)  # a criterion that is not a failure criterion has no recall to meet
