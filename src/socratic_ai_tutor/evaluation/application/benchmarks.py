"""The capability benchmark runner and its report (specs/007-evaluation FR-EVL-13, EVL-I6, EVL-D11, EVL-D12, T041).

A benchmark measures a partner's capability on a frozen dataset with the partner's exact configuration. The partner sits behind an adapter
(`PartnerAdapter`, the anti-corruption layer of `006-voice` and `010-vision`): it reports its configuration, a vendor name for people and
the hash of everything that changes its behaviour, and it reports that hash again with every measurement it returns. The runner:

* defines the benchmark once, from the definition (metrics with thresholds), the dataset manifest (item ids and content hashes, the items
  themselves stay outside the repository) and the configuration the adapter reports now;
* asks the adapter for every item that has no result yet, so a run that died resumes; every result carries the configuration hash the
  adapter reported *for that result*: a vendor that updates its model between two items produces a result the benchmark refuses
  (`other_configuration`), and the run cannot complete (the configuration is not the one that was defined);
* concludes only when every item has a result; the aggregate computes the verdict and its expiry (EVL-I6), and nothing here does.

Failures are typed and carry no item content.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import datetime
from typing import Protocol

from socratic_ai_tutor.evaluation.domain.capability import (
    DEFAULT_VALID_DAYS,
    BenchmarkVerdict,
    CapabilityBenchmark,
    Conclude,
    Define,
    Definition,
    Observed,
    PartnerConfig,
    RecordItem,
    dataset_hash,
)
from socratic_ai_tutor.evaluation.domain.events import Event
from socratic_ai_tutor.shared.result import Rejection

from .ports import EventStore, StreamId
from .streams import create_stream, run_command


@dataclass(frozen=True)
class DatasetItem:
    """An item of a frozen dataset: its id and the hash of its content (the content stays outside the repository, read by the adapter)."""

    item_id: str
    content_hash: str


@dataclass(frozen=True)
class Measurement:
    """What a partner returned for an item: the configuration hash it reports for this result, and the per-item values of the metrics."""

    cfg: str
    values: Mapping[str, float]


@dataclass(frozen=True)
class MeasureFailure:
    kind: str  # `timeout`, `unavailable`, `malformed`: a code, never the partner's message


class PartnerAdapter(Protocol):
    def configuration(self) -> PartnerConfig:
        """The vendor and the hash of the exact configuration the adapter calls now (`vendor`, model, API version, parameters, region)."""

    async def measure(self, item: DatasetItem) -> Measurement | MeasureFailure: ...


@dataclass(frozen=True)
class BenchmarkReport:
    benchmark_id: str
    capability: str
    vendor: str
    cfg: str
    dataset_hash: str
    definition_hash: str
    items: int
    recorded: int
    missing: tuple[str, ...]  # items with no result: the run is incomplete and the benchmark is not concluded
    failures: tuple[tuple[str, str], ...]  # (item, why) for the items this call could not record
    observed: tuple[Observed, ...]
    verdict: BenchmarkVerdict | None
    expires_at: datetime | None


@dataclass(frozen=True)
class CapabilityRow:
    """One line of the technical track's capability report (`008`): what a partner's exact configuration measured, no learner's data."""

    partner: str
    configuration_hash: str
    metric: str
    value: float | None
    passed: bool


def capability_rows(benchmarks: Sequence[CapabilityBenchmark]) -> tuple[CapabilityRow, ...]:
    """The measured metrics of every concluded benchmark, by benchmark id and metric; a benchmark not yet concluded has no row."""
    return tuple(CapabilityRow(b.vendor or "", b.cfg or "", o.name, o.value, o.met)
                 for b in sorted(benchmarks, key=lambda b: b.benchmark_id) if b.verdict is not None for o in b.observed)


def benchmark_stream(benchmark_id: str) -> StreamId:
    return StreamId("benchmark", benchmark_id)


async def load_benchmark(store: EventStore, benchmark_id: str) -> CapabilityBenchmark:
    events, _ = await store.load(benchmark_stream(benchmark_id))
    return CapabilityBenchmark.rehydrate(benchmark_id, events)


async def _decide(store: EventStore, benchmark_id: str, command: RecordItem | Conclude, now: datetime) -> tuple[Event, ...] | Rejection:
    return await run_command(store, benchmark_stream(benchmark_id), lambda events: CapabilityBenchmark.rehydrate(benchmark_id, events),
                             lambda state: state.decide(command), now)


async def run_benchmark(store: EventStore, benchmark_id: str, capability: str, definition: Definition, adapter: PartnerAdapter,
                        dataset: Sequence[DatasetItem], now: datetime, valid_days: int = DEFAULT_VALID_DAYS) -> BenchmarkReport | Rejection:
    """Define the benchmark if it is new, measure what is missing, conclude when the run is complete. Safe to call again after a crash."""
    config = adapter.configuration()
    manifest = tuple(sorted((item.item_id, item.content_hash) for item in dataset))
    benchmark = await load_benchmark(store, benchmark_id)
    if not benchmark.defined:
        decided = benchmark.decide(Define(capability, definition, config, manifest, valid_days))
        if isinstance(decided, Rejection):
            return decided
        created = await create_stream(store, benchmark_stream(benchmark_id), decided, now)
        if isinstance(created, Rejection):
            return created
        benchmark = await load_benchmark(store, benchmark_id)
    elif (benchmark.capability, benchmark.definition, benchmark.cfg, benchmark.dataset_hash) != (
            capability, definition, config.cfg, dataset_hash(manifest)):
        return Rejection("other_benchmark", "this benchmark was defined for another definition, dataset or configuration")
    failures: list[tuple[str, str]] = []
    recorded = {result.item_id for result in benchmark.results}
    for item in sorted(dataset, key=lambda i: i.item_id):
        if item.item_id in recorded or benchmark.verdict is not None:
            continue
        measured = await adapter.measure(item)
        if isinstance(measured, MeasureFailure):
            failures.append((item.item_id, measured.kind))
            continue
        record = RecordItem(item.item_id, measured.cfg, benchmark.dataset_hash or "", measured.values)
        done = await _decide(store, benchmark_id, record, now)
        if isinstance(done, Rejection):
            failures.append((item.item_id, done.code))
    benchmark = await load_benchmark(store, benchmark_id)
    if benchmark.verdict is None and {i.item_id for i in dataset} <= {r.item_id for r in benchmark.results}:
        concluded = await _decide(store, benchmark_id, Conclude(now), now)
        if isinstance(concluded, Rejection):
            return concluded
        benchmark = await load_benchmark(store, benchmark_id)
    return report_of(benchmark, tuple(failures))


def report_of(benchmark: CapabilityBenchmark, failures: tuple[tuple[str, str], ...] = ()) -> BenchmarkReport | Rejection:
    """The report of a benchmark as it stands, for the capability report and the release pins."""
    if benchmark.definition is None or benchmark.capability is None or benchmark.cfg is None or benchmark.dataset_hash is None:
        return Rejection("not_defined", "the benchmark has no frozen definition yet")
    done = {r.item_id for r in benchmark.results}
    missing = tuple(sorted(item for item, _ in benchmark.manifest if item not in done))
    return BenchmarkReport(benchmark.benchmark_id, benchmark.capability, benchmark.vendor or "", benchmark.cfg, benchmark.dataset_hash,
                           benchmark.definition.hash, len(benchmark.manifest), len(done), missing, tuple(sorted(failures)),
                           benchmark.observed, benchmark.verdict, benchmark.expires_at)
