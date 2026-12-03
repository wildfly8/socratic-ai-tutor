"""The limits of the capability definition's decoder and of `Define` and `Conclude` (specs/007-evaluation EVL-I6, EVL-D12): each boundary on both sides, each path
named by the schema, and what a conclusion records."""

from __future__ import annotations

from datetime import timedelta
from typing import Any

import pytest

from socratic_ai_tutor.evaluation.domain.capability import (
    CapabilityBenchmark,
    Conclude,
    Define,
    Definition,
    ItemResult,
    Metric,
    Observed,
    PartnerConfig,
    RecordItem,
    evaluate,
    parse_definition,
)
from socratic_ai_tutor.evaluation.domain.reader import Invalid, SpecError
from socratic_ai_tutor.shared.result import Rejection
from tests.unit.evaluation.builders import CONFIG_A, DEFINITION, MANIFEST, NOW, accepted, apply_all

METRIC = {"name": "wer", "aggregate": "ratio", "field": "errors", "per": "words", "op": "<=", "threshold": 0.3}


def content(*metrics: dict[str, Any], capability: str = "asr") -> dict[str, Any]:
    return {"capability": capability, "metrics": list(metrics or [METRIC])}


def errors(data: Any) -> list[SpecError]:
    refused = parse_definition(data)
    assert isinstance(refused, Invalid), refused
    return list(refused.errors)


def with_metric(**changes: Any) -> dict[str, Any]:
    metric = {**METRIC, **changes}
    return {k: v for k, v in metric.items() if v is not ...}


def test_a_definition_is_read_into_its_metrics_and_a_capability() -> None:
    read = parse_definition(content(METRIC, {"name": "p95_latency", "aggregate": "p95", "field": "latency_ms", "op": "<=", "threshold": 1500}))
    assert read == Definition("asr", (Metric("wer", "ratio", "errors", "words", "<=", 0.3), Metric("p95_latency", "p95", "latency_ms", None, "<=", 1500.0)))
    assert parse_definition({"capability": "asr", "metrics": [{**METRIC, "per": None}]}) != Invalid(())  # an explicit null is no denominator


def test_the_capability_and_each_field_of_a_metric_are_asked_for_by_name() -> None:
    assert errors({"metrics": [METRIC]}) == [SpecError("missing_field", "capability")]
    assert errors({"capability": "asr"}) == [SpecError("missing_field", "metrics")]
    assert errors(content(with_metric(name=...))) == [SpecError("missing_field", "metrics[0].name")]
    for field in ("aggregate", "field", "op", "threshold"):
        assert errors(content(with_metric(**{field: ...}))) == [SpecError("missing_field", f"metrics[0].{field}")], field
    assert errors(None) == [SpecError("bad_type", "")] and errors([]) == [SpecError("bad_type", "")]
    assert errors({"capability": "asr", "metrics": "wer"}) == [SpecError("bad_type", "metrics")]


@pytest.mark.parametrize(("changes", "expected"), [
    ({"name": "Wer"}, [SpecError("bad_value", "metrics[0].name")]),
    ({"name": "1st"}, [SpecError("bad_value", "metrics[0].name")]),
    ({"name": "w" * 42}, [SpecError("bad_value", "metrics[0].name")]),
    ({"name": 3}, [SpecError("bad_type", "metrics[0].name")]),
    ({"field": "Errors"}, [SpecError("bad_value", "metrics[0].field")]),
    ({"field": "e" * 42}, [SpecError("bad_value", "metrics[0].field")]),
    ({"field": 3}, [SpecError("bad_type", "metrics[0].field")]),
    ({"aggregate": "median"}, [SpecError("bad_value", "metrics[0].aggregate")]),
    ({"op": "<"}, [SpecError("bad_value", "metrics[0].op")]),
    ({"op": "=="}, [SpecError("bad_value", "metrics[0].op")]),
    ({"threshold": "low"}, [SpecError("bad_type", "metrics[0].threshold")]),
    ({"threshold": True}, [SpecError("bad_type", "metrics[0].threshold")]),
    ({"threshold": float("inf")}, [SpecError("bad_value", "metrics[0].threshold")]),
    ({"aggregate": "mean"}, [SpecError("bad_value", "metrics[0].per")]),  # only a ratio has a denominator
    ({"per": ...}, [SpecError("bad_value", "metrics[0].per")]),  # and a ratio has one
    ({"aggregate": "mean", "per": "Words"}, [SpecError("bad_value", "metrics[0].per")]),  # one report for a denominator no aggregate wants
    # a ratio whose denominator cannot be read is reported twice: the reading, and that the ratio has none
    ({"per": "Words"}, [SpecError("bad_value", "metrics[0].per"), SpecError("bad_value", "metrics[0].per")]),
    ({"per": "w" * 42}, [SpecError("bad_value", "metrics[0].per"), SpecError("bad_value", "metrics[0].per")]),
    ({"per": 3}, [SpecError("bad_type", "metrics[0].per"), SpecError("bad_value", "metrics[0].per")]),
])
def test_each_field_of_a_metric_is_checked_and_named_by_its_path(changes: dict[str, Any], expected: list[SpecError]) -> None:
    assert errors(content(with_metric(**changes))) == expected


def test_the_longest_names_are_allowed_and_the_capability_has_its_own_path() -> None:
    assert isinstance(parse_definition(content(with_metric(name="n" * 41, field="f" * 41, per="p" * 41), capability="c" * 41)), Definition)
    assert errors(content(capability="Asr")) == [SpecError("bad_value", "capability")]
    assert errors(content(capability="c" * 42)) == [SpecError("bad_value", "capability")]
    assert errors(content(capability=3)) == [SpecError("bad_type", "capability")]


def test_a_definition_has_one_to_forty_metrics_each_named_once_and_each_malformed_one_is_reported() -> None:
    forty = [with_metric(name=f"metric_{n}") for n in range(40)]
    assert len(parse_definition({"capability": "asr", "metrics": forty}).metrics) == 40  # type: ignore[union-attr]
    assert errors({"capability": "asr", "metrics": [*forty, with_metric(name="metric_40")]}) == [SpecError("too_many", "metrics")]
    assert errors({"capability": "asr", "metrics": []}) == [SpecError("empty", "metrics")]
    assert errors(content(METRIC, METRIC)) == [SpecError("duplicate", "metrics")]
    assert errors(content(with_metric(name=...), with_metric(name=..., field=...))) == [
        SpecError("missing_field", "metrics[0].name"), SpecError("missing_field", "metrics[1].name"), SpecError("missing_field", "metrics[1].field")]
    assert errors(content(3, with_metric(op="<"))) == [SpecError("bad_type", "metrics[0]"), SpecError("bad_value", "metrics[1].op")]


def test_a_metric_is_read_only_when_every_part_of_it_is() -> None:
    refused = parse_definition(content(with_metric(name="Bad", aggregate="median", op="<", threshold="x")))
    assert isinstance(refused, Invalid) and [e.path for e in refused.errors] == [
        "metrics[0].name", "metrics[0].aggregate", "metrics[0].op", "metrics[0].threshold"]


# --- what evaluating a definition does with the numbers --------------------------------------------------------------------------------------


def test_a_ratio_needs_a_denominator_above_zero_however_small() -> None:
    metric = Metric("wer", "ratio", "errors", "words", "<=", 4.0)
    small = [ItemResult("a", (("errors", 1.0), ("words", 0.5)))]
    assert evaluate(Definition("asr", (metric,)), small) == (Observed("wer", 2.0, True),)  # a total of 0.5 words is a total above zero
    zero = [ItemResult("a", (("errors", 1.0), ("words", 0.0)))]
    assert evaluate(Definition("asr", (metric,)), zero) == (Observed("wer", None, False),)
    unit = [ItemResult("a", (("errors", 2.0), ("words", 1.0)))]
    assert evaluate(Definition("asr", (metric,)), unit) == (Observed("wer", 2.0, True),)


def test_a_metric_that_a_result_does_not_carry_cannot_be_computed_and_is_not_met() -> None:
    results = [ItemResult("a", (("errors", 1.0), ("words", 10.0))), ItemResult("b", (("errors", 1.0),))]  # no words in the second
    assert evaluate(Definition("asr", (Metric("wer", "ratio", "errors", "words", "<=", 9.0),)), results) == (Observed("wer", None, False),)
    assert evaluate(Definition("asr", (Metric("wer", "mean", "score", None, ">=", 0.0),)), results) == (Observed("wer", None, False),)
    assert evaluate(Definition("asr", (Metric("n", "mean", "errors", None, ">=", 0.0),)), []) == (Observed("n", None, False),)


# --- Define and Conclude -------------------------------------------------------------------------------------------------------------------


def define(**changes: Any) -> Any:
    values = {"capability": "asr", "definition": DEFINITION, "config": CONFIG_A, "manifest": MANIFEST, "valid_days": 90}
    values.update(changes)
    return CapabilityBenchmark("bench-1").decide(Define(**values))


def test_a_benchmark_is_valid_for_one_day_at_least() -> None:
    assert isinstance(define(valid_days=1), tuple) and isinstance(define(valid_days=3650), tuple)
    assert define(valid_days=0) == Rejection("bad_validity", "a benchmark is valid for a whole number of days")
    assert define(valid_days=-1) == Rejection("bad_validity", "a benchmark is valid for a whole number of days")


def test_the_identifiers_of_a_definition_are_each_checked_and_a_malformed_dataset_is_refused_not_crashed_on() -> None:
    ident = Rejection("bad_identifier", "vendors, configuration hashes and dataset items are short identifiers")
    assert define(config=PartnerConfig("v" * 101, "cfg")) == ident and define(config=PartnerConfig("vendor", "c" * 101)) == ident
    assert define(config=PartnerConfig("vendor", "")) == ident and define(config=PartnerConfig("", "cfg")) == ident
    assert define(manifest=(("a", "h"), ("b", ""))) == ident
    assert define(manifest=(("a", "h", "extra"),)) == ident
    assert define(manifest=("ab",)) == ident
    assert define(manifest=(["a", "h"],)) == ident  # an item and its hash are a tuple
    assert isinstance(define(manifest=(("a" * 100, "h" * 100),)), tuple)
    assert isinstance(define(config=PartnerConfig("v" * 100, "c" * 100)), tuple)


def test_a_conclusion_records_the_verdict_what_was_observed_when_and_until_when() -> None:
    bench = apply_all(CapabilityBenchmark("bench-1"), accepted(define()))
    for item, _ in MANIFEST:
        bench = apply_all(bench, accepted(bench.decide(RecordItem(item, CONFIG_A.cfg, bench.dataset_hash, {"errors": 1.0, "words": 10.0}))))
    events = accepted(bench.decide(Conclude(NOW)))
    (event,) = events
    assert event.type == "BenchmarkConcluded"
    assert dict(event.data) == {"verdict": "Validated", "observed": [["wer", 0.1, True]], "at": NOW.isoformat(),
                                "expires_at": (NOW + timedelta(days=90)).isoformat()}
