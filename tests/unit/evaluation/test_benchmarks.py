"""The capability benchmark runner and its report (specs/007-evaluation FR-EVL-13, EVL-I6, EVL-D12, T041)."""

from __future__ import annotations

import asyncio
from datetime import timedelta
from typing import Any

import pytest

from socratic_ai_tutor.evaluation.adapters.memory import InMemoryEventStore
from socratic_ai_tutor.evaluation.application.benchmarks import (
    BenchmarkReport,
    DatasetItem,
    MeasureFailure,
    Measurement,
    load_benchmark,
    report_of,
    run_benchmark,
)
from socratic_ai_tutor.evaluation.application.ports import StreamId
from socratic_ai_tutor.evaluation.domain.capability import (
    BenchmarkVerdict,
    CapabilityBenchmark,
    Definition,
    Metric,
    Observed,
    PartnerConfig,
    validated,
)
from socratic_ai_tutor.shared.result import Rejection
from tests.unit.evaluation.builders import DEFINITION, NOW, sha

ITEMS = [DatasetItem(f"clip-{n}", sha(f"clip-{n}")) for n in (3, 1, 2)]


def good(item: str) -> dict[str, float]:
    return {"errors": 1.0, "words": 10.0}


class Adapter:
    """A partner behind its adapter: reports a configuration, measures from a table, fails where told, and may update itself mid-run."""

    def __init__(self, cfg: str = "cfg-a", values: Any = good, fail: dict[str, str] | None = None, switch_after: int | None = None) -> None:
        self.cfg, self.values, self.fail, self.switch_after, self.calls = cfg, values, fail or {}, switch_after, []

    def configuration(self) -> PartnerConfig:
        return PartnerConfig("vendor-x", self.cfg)

    async def measure(self, item: DatasetItem) -> Measurement | MeasureFailure:
        self.calls.append(item.item_id)
        if item.item_id in self.fail:
            return MeasureFailure(self.fail[item.item_id])
        cfg = "cfg-updated" if self.switch_after is not None and len(self.calls) > self.switch_after else self.cfg
        return Measurement(cfg, self.values(item.item_id))


def run(store: InMemoryEventStore, adapter: Adapter, items=ITEMS, definition: Definition = DEFINITION, capability: str = "asr", **kwargs: Any):
    return asyncio.run(run_benchmark(store, "bench-1", capability, definition, adapter, items, NOW, **kwargs))


def test_a_complete_run_on_the_frozen_dataset_with_the_exact_configuration_validates_the_capability() -> None:
    store, adapter = InMemoryEventStore(), Adapter()
    report = run(store, adapter)
    assert isinstance(report, BenchmarkReport)
    assert (report.benchmark_id, report.capability, report.vendor, report.cfg) == ("bench-1", "asr", "vendor-x", "cfg-a")
    assert (report.items, report.recorded, report.missing, report.failures) == (3, 3, (), ())
    assert (report.verdict, report.expires_at) == (BenchmarkVerdict.VALIDATED, NOW + timedelta(days=90))
    assert report.observed == (Observed("wer", pytest.approx(0.1), True),) and report.definition_hash == DEFINITION.hash
    assert adapter.calls == ["clip-1", "clip-2", "clip-3"]  # in item order, whatever order the dataset came in
    benchmark = asyncio.run(load_benchmark(store, "bench-1"))
    assert validated([benchmark], "asr", PartnerConfig("vendor-x", "cfg-a"), NOW)
    assert not validated([benchmark], "asr", PartnerConfig("vendor-x", "cfg-b"), NOW)  # the same vendor after a silent update is not measured
    assert not validated([benchmark], "asr", PartnerConfig("vendor-x", "cfg-a"), NOW + timedelta(days=90))


def test_a_benchmark_whose_thresholds_are_missed_is_concluded_and_not_validated() -> None:
    report = run(InMemoryEventStore(), Adapter(values=lambda item: {"errors": 5.0, "words": 10.0}))
    assert isinstance(report, BenchmarkReport) and report.verdict is BenchmarkVerdict.NOT_VALIDATED
    assert report.observed == (Observed("wer", 0.5, False),)


def test_the_validity_period_is_a_parameter_and_not_a_constant() -> None:
    report = run(InMemoryEventStore(), Adapter(), valid_days=30)
    assert isinstance(report, BenchmarkReport) and report.expires_at == NOW + timedelta(days=30)


def test_items_the_partner_failed_on_leave_the_run_incomplete_and_the_next_call_measures_only_those() -> None:
    store = InMemoryEventStore()
    first = run(store, Adapter(fail={"clip-1": "timeout", "clip-3": "unavailable"}))
    assert isinstance(first, BenchmarkReport)
    assert (first.recorded, first.missing, first.verdict, first.expires_at) == (1, ("clip-1", "clip-3"), None, None)
    assert first.failures == (("clip-1", "timeout"), ("clip-3", "unavailable"))
    second = Adapter()
    done = run(store, second)
    assert isinstance(done, BenchmarkReport) and second.calls == ["clip-1", "clip-3"]  # clip-2 is not measured twice
    assert (done.recorded, done.missing, done.verdict) == (3, (), BenchmarkVerdict.VALIDATED)


def test_a_concluded_benchmark_is_never_measured_again() -> None:
    store = InMemoryEventStore()
    first = run(store, Adapter())
    adapter = Adapter(values=lambda item: {"errors": 9.0, "words": 10.0})
    again = run(store, adapter)
    assert adapter.calls == [] and again == first
    events, version = asyncio.run(store.load(StreamId("benchmark", "bench-1")))
    assert version == len(events) == 1 + 3 + 1  # defined, three items, concluded


def test_a_partner_that_updates_itself_mid_run_produces_results_the_benchmark_refuses_and_the_run_cannot_complete() -> None:
    store = InMemoryEventStore()
    report = run(store, Adapter(switch_after=1))
    assert isinstance(report, BenchmarkReport)
    assert report.failures == (("clip-2", "other_configuration"), ("clip-3", "other_configuration"))
    assert (report.recorded, report.missing, report.verdict) == (1, ("clip-2", "clip-3"), None)
    benchmark = asyncio.run(load_benchmark(store, "bench-1"))
    assert not validated([benchmark], "asr", PartnerConfig("vendor-x", "cfg-a"), NOW)


def test_a_benchmark_is_continued_only_with_the_definition_the_dataset_and_the_configuration_it_was_defined_with() -> None:
    store = InMemoryEventStore()
    run(store, Adapter(fail={"clip-1": "timeout"}))
    expected = Rejection("other_benchmark", "this benchmark was defined for another definition, dataset or configuration")
    assert run(store, Adapter(cfg="cfg-b")) == expected  # the vendor updated between the two calls
    assert run(store, Adapter(), items=ITEMS[:2]) == expected  # another dataset
    stricter = Definition("asr", (Metric("wer", "ratio", "errors", "words", "<=", 0.05),))
    assert run(store, Adapter(), definition=stricter) == expected
    other = Definition("tts", DEFINITION.metrics)
    assert run(store, Adapter(), definition=other, capability="tts") == expected
    assert isinstance(run(store, Adapter()), BenchmarkReport)  # the same call as the first one carries on


@pytest.mark.parametrize(("items", "capability", "code"), [
    ([], "asr", "bad_manifest"), ([ITEMS[0], ITEMS[0]], "asr", "bad_manifest"), (ITEMS, "tts", "wrong_capability"),
])
def test_a_benchmark_that_cannot_be_defined_is_refused_and_leaves_nothing_behind(items: list[DatasetItem], capability: str, code: str) -> None:
    store, adapter = InMemoryEventStore(), Adapter()
    result = run(store, adapter, items=items, capability=capability)
    assert isinstance(result, Rejection) and result.code == code and adapter.calls == []
    assert asyncio.run(store.load(StreamId("benchmark", "bench-1")))[1] == 0


def test_a_zero_day_validity_is_refused() -> None:
    result = run(InMemoryEventStore(), Adapter(), valid_days=0)
    assert isinstance(result, Rejection) and result.code == "bad_validity"


def test_a_benchmark_that_was_never_defined_has_no_report() -> None:
    assert report_of(CapabilityBenchmark("bench-9")) == Rejection("not_defined", "the benchmark has no frozen definition yet")


def test_the_report_carries_the_dataset_and_definition_hashes_a_release_pins() -> None:
    from socratic_ai_tutor.evaluation.domain.capability import dataset_hash
    report = run(InMemoryEventStore(), Adapter())
    assert isinstance(report, BenchmarkReport)
    assert report.dataset_hash == dataset_hash([(i.item_id, i.content_hash) for i in ITEMS]) and report.definition_hash == DEFINITION.hash


def test_the_capability_rows_list_every_measured_metric_of_every_concluded_benchmark_for_the_outcomes_report() -> None:
    from socratic_ai_tutor.evaluation.application.benchmarks import CapabilityRow, capability_rows
    two_metrics = Definition("asr", (Metric("wer", "ratio", "errors", "words", "<=", 0.3), Metric("clips", "min", "words", None, ">=", 5.0)))
    a, b, c = InMemoryEventStore(), InMemoryEventStore(), InMemoryEventStore()
    asyncio.run(run_benchmark(a, "bench-a", "asr", two_metrics, Adapter("cfg-a"), ITEMS, NOW))
    asyncio.run(run_benchmark(b, "bench-b", "asr", DEFINITION, Adapter("cfg-b", values=lambda item: {"errors": 9.0, "words": 10.0}), ITEMS, NOW))
    asyncio.run(run_benchmark(c, "bench-c", "asr", DEFINITION, Adapter("cfg-c", fail={"clip-1": "timeout"}), ITEMS, NOW))  # not concluded
    benchmarks = [asyncio.run(load_benchmark(store, name)) for store, name in ((b, "bench-b"), (a, "bench-a"), (c, "bench-c"))]
    assert capability_rows(benchmarks) == (
        CapabilityRow("vendor-x", "cfg-a", "wer", pytest.approx(0.1), True), CapabilityRow("vendor-x", "cfg-a", "clips", 10.0, True),
        CapabilityRow("vendor-x", "cfg-b", "wer", 0.9, False))
    assert capability_rows([]) == ()
