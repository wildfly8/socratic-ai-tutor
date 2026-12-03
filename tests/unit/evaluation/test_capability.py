"""EVL-I6 (unit): a capability claim is bound to evidence: a complete run, on the frozen dataset, with that exact configuration."""

from __future__ import annotations

from datetime import timedelta

import pytest

from socratic_ai_tutor.evaluation.domain.capability import (
    BenchmarkVerdict,
    CapabilityBenchmark,
    Conclude,
    Define,
    Definition,
    Expire,
    ItemResult,
    Metric,
    Observed,
    PartnerConfig,
    RecordItem,
    dataset_hash,
    evaluate,
    parse_definition,
    validated,
)
from socratic_ai_tutor.evaluation.domain.events import Event
from socratic_ai_tutor.evaluation.domain.reader import Invalid, SpecError
from socratic_ai_tutor.shared.result import Rejection
from tests.unit.evaluation.builders import (
    CONFIG_A,
    CONFIG_B,
    DEFINITION,
    MANIFEST,
    NOW,
    accepted,
    apply_all,
    sha,
    validated_benchmark,
)


def defined(config: PartnerConfig = CONFIG_A, definition: Definition = DEFINITION) -> CapabilityBenchmark:
    bench = CapabilityBenchmark("bench-1")
    return apply_all(bench, accepted(bench.decide(Define("asr", definition, config, MANIFEST))))


def record(bench: CapabilityBenchmark, item: str, errors: float = 1.0, words: float = 10.0, **kwargs) -> CapabilityBenchmark:
    command = RecordItem(item, kwargs.get("cfg", CONFIG_A.cfg), kwargs.get("dataset", bench.dataset_hash), {"errors": errors, "words": words})
    return apply_all(bench, accepted(bench.decide(command)))


def test_defining_a_benchmark_freezes_its_definition_dataset_and_configuration() -> None:
    bench = defined()
    assert (bench.capability, bench.vendor, bench.cfg, bench.valid_days) == ("asr", "vendor-x", CONFIG_A.cfg, 90)
    assert bench.definition == DEFINITION and bench.manifest == tuple(sorted(MANIFEST))
    assert bench.dataset_hash == dataset_hash(MANIFEST) == dataset_hash(tuple(reversed(MANIFEST)))
    assert bench.defined and bench.verdict is None and bench.results == () and not bench.expired
    assert CapabilityBenchmark.rehydrate("bench-1", accepted(CapabilityBenchmark("bench-1").decide(Define("asr", DEFINITION, CONFIG_A, MANIFEST)))) == bench


@pytest.mark.invariant("EVL-I6", "unit")
def test_a_definition_is_never_replaced_once_made() -> None:
    bench = defined()
    laxer = Definition("asr", (Metric("wer", "ratio", "errors", "words", "<=", 0.99),))
    assert bench.decide(Define("asr", laxer, CONFIG_A, MANIFEST)) == Rejection(
        "already_defined", "a definition is frozen when it is made; a changed one is a new benchmark")


@pytest.mark.invariant("EVL-I6", "unit")
def test_one_missing_item_blocks_conclude() -> None:
    bench = record(defined(), "clip-1")
    assert bench.decide(Conclude(NOW)) == Rejection("incomplete", "every dataset item needs a result before the benchmark concludes")
    assert CapabilityBenchmark("bench-1").decide(Conclude(NOW)) == Rejection("not_defined", "the benchmark has no frozen definition yet")


@pytest.mark.invariant("EVL-I6", "unit")
def test_a_result_of_another_configuration_is_refused() -> None:
    bench = defined()
    refused = bench.decide(RecordItem("clip-1", CONFIG_B.cfg, bench.dataset_hash, {"errors": 0.0, "words": 10.0}))
    assert refused == Rejection("other_configuration", "the result was produced by another partner configuration")


@pytest.mark.invariant("EVL-I6", "unit")
def test_a_result_for_another_dataset_or_an_unknown_item_is_refused() -> None:
    bench = defined()
    assert bench.decide(RecordItem("clip-1", CONFIG_A.cfg, sha("other dataset"), {"errors": 0.0, "words": 1.0})) == Rejection(
        "other_dataset", "the result belongs to another dataset")
    assert bench.decide(RecordItem("clip-9", CONFIG_A.cfg, bench.dataset_hash, {"errors": 0.0, "words": 1.0})) == Rejection(
        "unknown_item", "the item is not in the frozen dataset")


def test_an_item_has_one_result_and_results_are_finite_numbers() -> None:
    bench = record(defined(), "clip-1")
    assert bench.decide(RecordItem("clip-1", CONFIG_A.cfg, bench.dataset_hash, {"errors": 2.0, "words": 10.0})) == Rejection(
        "duplicate_item", "an item has one result")
    for values in ({"errors": float("nan")}, {"errors": "x"}, {"errors": True}, {1: 2.0}):
        assert bench.decide(RecordItem("clip-2", CONFIG_A.cfg, bench.dataset_hash, values)) == Rejection(
            "bad_values", "a result is finite numbers by name"), values
    assert bench.decide(RecordItem("clip-2", CONFIG_A.cfg, bench.dataset_hash, [1.0])) == Rejection(  # type: ignore[arg-type]
        "bad_values", "a result is finite numbers by name")
    assert CapabilityBenchmark("bench-1").decide(RecordItem("a", "b", "c", {})) == Rejection("not_defined", "the benchmark has no frozen definition yet")


def test_every_threshold_met_validates_and_one_missed_does_not() -> None:
    ok = validated_benchmark(errors=1.0)  # wer = 2 / 20 = 0.1 <= 0.3
    assert ok.verdict is BenchmarkVerdict.VALIDATED and ok.observed == (Observed("wer", 0.1, True),)
    bad = validated_benchmark(errors=4.0)  # wer = 8 / 20 = 0.4 > 0.3
    assert bad.verdict is BenchmarkVerdict.NOT_VALIDATED and bad.observed == (Observed("wer", 0.4, False),)
    assert ok.expires_at == NOW + timedelta(days=90)


def test_a_concluded_benchmark_never_changes() -> None:
    done = validated_benchmark()
    assert done.decide(Conclude(NOW)) == Rejection("concluded", "a concluded benchmark never changes; a changed dataset, threshold or configuration is a new benchmark")
    again = done.decide(RecordItem("clip-1", CONFIG_A.cfg, done.dataset_hash, {"errors": 0.0, "words": 1.0}))
    assert isinstance(again, Rejection) and again.code == "concluded"


def test_the_validity_of_a_benchmark_is_its_own_number_of_days() -> None:
    bench = CapabilityBenchmark("bench-1")
    bench = apply_all(bench, accepted(bench.decide(Define("asr", DEFINITION, CONFIG_A, MANIFEST, valid_days=30))))
    for item, _ in MANIFEST:
        bench = record(bench, item)
    bench = apply_all(bench, accepted(bench.decide(Conclude(NOW))))
    assert bench.expires_at == NOW + timedelta(days=30)


@pytest.mark.invariant("EVL-I6", "unit")
def test_a_validation_is_for_the_exact_configuration_never_for_the_vendor() -> None:
    bench = validated_benchmark(CONFIG_A)
    assert validated([bench], "asr", CONFIG_A, NOW)
    assert not validated([bench], "asr", CONFIG_B, NOW)  # the same vendor after a silent model update
    assert CONFIG_A.vendor == CONFIG_B.vendor
    assert not validated([bench], "tts", CONFIG_A, NOW)  # another capability


@pytest.mark.invariant("EVL-I6", "unit")
def test_a_validation_expires_and_an_expired_benchmark_no_longer_validates() -> None:
    bench = validated_benchmark()
    edge = NOW + timedelta(days=90)
    assert validated([bench], "asr", CONFIG_A, edge - timedelta(seconds=1))
    assert not validated([bench], "asr", CONFIG_A, edge)
    assert not validated([bench], "asr", CONFIG_A, edge + timedelta(days=1))
    (event,) = accepted(bench.decide(Expire(NOW)))
    assert event == Event("BenchmarkExpired", {"at": NOW.isoformat()})
    ended = bench.evolve(event)
    assert ended.expired and not validated([ended], "asr", CONFIG_A, NOW)
    assert ended.decide(Expire(NOW)) == ()


def test_a_not_validated_benchmark_validates_nothing() -> None:
    assert not validated([validated_benchmark(errors=9.0)], "asr", CONFIG_A, NOW)
    assert not validated([defined()], "asr", CONFIG_A, NOW)
    assert not validated([], "asr", CONFIG_A, NOW)
    assert validated([validated_benchmark(CONFIG_B, "bench-2"), validated_benchmark(CONFIG_A)], "asr", CONFIG_A, NOW)


def test_expiring_a_benchmark_that_is_not_defined_is_refused() -> None:
    assert CapabilityBenchmark("b").decide(Expire(NOW)) == Rejection("not_defined", "the benchmark has no frozen definition yet")


def test_define_validates_its_inputs() -> None:
    bench = CapabilityBenchmark("bench-1")

    def define(**changes):
        values = {"capability": "asr", "definition": DEFINITION, "config": CONFIG_A, "manifest": MANIFEST, "valid_days": 90}
        values.update(changes)
        return bench.decide(Define(**values))

    assert define(capability="tts") == Rejection("wrong_capability", "the definition measures another capability")
    assert define(manifest=()) == Rejection("bad_manifest", "a dataset has at least one item and no item twice")
    assert define(manifest=(("a", "h"), ("a", "h2"))) == Rejection("bad_manifest", "a dataset has at least one item and no item twice")
    for days in (0, -1, True, "90"):
        assert define(valid_days=days) == Rejection("bad_validity", "a benchmark is valid for a whole number of days"), days
    ident = Rejection("bad_identifier", "vendors, configuration hashes and dataset items are short identifiers")
    assert define(config=PartnerConfig("bad vendor", CONFIG_A.cfg)) == ident
    assert define(config=PartnerConfig("vendor-x", "bad cfg")) == ident
    assert define(manifest=(("bad item", "h"),)) == ident
    assert define(manifest=(("item", "bad hash"),)) == ident


def test_metrics_are_computed_from_the_results() -> None:
    results = [ItemResult("a", (("errors", 1.0), ("score", 0.9), ("words", 10.0))),
               ItemResult("b", (("errors", 3.0), ("score", 0.7), ("words", 10.0)))]
    metrics = (
        Metric("wer", "ratio", "errors", "words", "<=", 0.2),
        Metric("mean_score", "mean", "score", None, ">=", 0.8),
        Metric("worst", "min", "score", None, ">=", 0.75),
        Metric("best", "max", "score", None, ">=", 0.9),
        Metric("p95", "p95", "errors", None, "<=", 2.0),
    )
    observed = evaluate(Definition("asr", metrics), results)
    assert observed == (Observed("wer", 0.2, True), Observed("mean_score", pytest.approx(0.8), True),
                        Observed("worst", 0.7, False), Observed("best", 0.9, True), Observed("p95", 3.0, False))


def test_a_percentile_is_the_nearest_rank() -> None:
    results = [ItemResult(str(i), (("latency", float(i)),)) for i in range(1, 21)]  # 1..20
    metric = Metric("p95", "p95", "latency", None, "<=", 19.0)
    assert evaluate(Definition("asr", (metric,)), results) == (Observed("p95", 19.0, True),)  # ceil(0.95 * 20) = 19th value
    one = [ItemResult("a", (("latency", 5.0),))]
    assert evaluate(Definition("asr", (metric,)), one) == (Observed("p95", 5.0, True),)


def test_a_metric_that_cannot_be_computed_is_not_met() -> None:
    results = [ItemResult("a", (("errors", 1.0),)), ItemResult("b", (("other", 2.0),))]
    assert evaluate(Definition("asr", (Metric("m", "mean", "errors", None, "<=", 99.0),)), results) == (Observed("m", None, False),)
    zero = [ItemResult("a", (("errors", 1.0), ("words", 0.0)))]
    assert evaluate(Definition("asr", (Metric("wer", "ratio", "errors", "words", "<=", 99.0),)), zero) == (Observed("wer", None, False),)
    missing_per = [ItemResult("a", (("errors", 1.0),))]
    assert evaluate(Definition("asr", (Metric("wer", "ratio", "errors", "words", "<=", 99.0),)), missing_per) == (Observed("wer", None, False),)
    assert evaluate(Definition("asr", (Metric("m", "mean", "errors", None, "<=", 1.0),)), []) == (Observed("m", None, False),)


def test_the_comparison_edges_are_inclusive() -> None:
    results = [ItemResult("a", (("x", 0.5),))]
    assert evaluate(Definition("c", (Metric("m", "mean", "x", None, ">=", 0.5),)), results)[0].met
    assert evaluate(Definition("c", (Metric("m", "mean", "x", None, "<=", 0.5),)), results)[0].met
    assert not evaluate(Definition("c", (Metric("m", "mean", "x", None, ">=", 0.51),)), results)[0].met
    assert not evaluate(Definition("c", (Metric("m", "mean", "x", None, "<=", 0.49),)), results)[0].met


def test_a_definition_is_read_from_data() -> None:
    data = DEFINITION.to_data()
    assert parse_definition(data) == DEFINITION
    assert Definition("asr", ()).to_data() == {"capability": "asr", "metrics": []}
    assert len(DEFINITION.hash) == 64 and Definition("tts", DEFINITION.metrics).hash != DEFINITION.hash

    def errors(content):
        result = parse_definition(content)
        assert isinstance(result, Invalid)
        return result.errors

    assert errors([]) == (SpecError("bad_type", ""),)
    assert errors({"capability": "asr"}) == (SpecError("missing_field", "metrics"),)
    assert errors({"capability": "asr", "metrics": []}) == (SpecError("empty", "metrics"),)
    metric = {"name": "wer", "aggregate": "ratio", "field": "errors", "per": "words", "op": "<=", "threshold": 0.3}
    assert errors({"capability": "ASR!", "metrics": [metric]}) == (SpecError("bad_value", "capability"),)
    assert errors({"capability": "asr", "metrics": [{**metric, "aggregate": "median"}]}) == (SpecError("bad_value", "metrics[0].aggregate"),)
    assert errors({"capability": "asr", "metrics": [{**metric, "op": "<"}]}) == (SpecError("bad_value", "metrics[0].op"),)
    assert errors({"capability": "asr", "metrics": [{**metric, "threshold": "x"}]}) == (SpecError("bad_type", "metrics[0].threshold"),)
    assert errors({"capability": "asr", "metrics": [{**metric, "per": None}]}) == (SpecError("bad_value", "metrics[0].per"),)
    assert errors({"capability": "asr", "metrics": [{**metric, "aggregate": "mean"}]}) == (SpecError("bad_value", "metrics[0].per"),)
    assert errors({"capability": "asr", "metrics": [metric, metric]}) == (SpecError("duplicate", "metrics"),)
    assert errors({"capability": "asr", "metrics": [{"name": "wer"}]})[0] == SpecError("missing_field", "metrics[0].aggregate")
    plain = {"name": "m", "aggregate": "mean", "field": "x", "op": ">=", "threshold": 1}
    assert parse_definition({"capability": "asr", "metrics": [plain]}) == Definition("asr", (Metric("m", "mean", "x", None, ">=", 1.0),))


def test_a_corrupt_benchmark_log_is_refused_loudly() -> None:
    with pytest.raises(ValueError, match="^a benchmark log holds its definition, items, conclusion and expiry$"):
        CapabilityBenchmark("b").evolve(Event("Other", {}))
    corrupt = Event("BenchmarkDefined", {"capability": "asr", "definition": {"capability": "asr"}, "vendor": "v", "cfg": "c",
                                         "manifest": [], "dataset_hash": "h", "valid_days": 1})
    with pytest.raises(ValueError, match="^the stored definition is unreadable: the log is corrupt$"):
        CapabilityBenchmark("b").evolve(corrupt)


def test_a_log_rehydrates_to_the_concluded_state() -> None:
    bench = CapabilityBenchmark("bench-1")
    log: list[Event] = []
    for command in [Define("asr", DEFINITION, CONFIG_A, MANIFEST)]:
        log += accepted(bench.decide(command))
        bench = apply_all(bench, log[-1:])
    for item, _ in MANIFEST:
        log += accepted(bench.decide(RecordItem(item, CONFIG_A.cfg, bench.dataset_hash, {"errors": 1.0, "words": 10.0})))
        bench = apply_all(bench, log[-1:])
    log += accepted(bench.decide(Conclude(NOW)))
    bench = apply_all(bench, log[-1:])
    assert CapabilityBenchmark.rehydrate("bench-1", log) == bench
    assert bench.verdict is BenchmarkVerdict.VALIDATED and len(bench.results) == 2
