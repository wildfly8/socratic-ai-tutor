"""Capability benchmarks: the evidence behind a partner's claim (specs/007-evaluation EVL-I6, EVL-D11, EVL-D12).

A benchmark is bound to one capability, one frozen definition (metrics with thresholds), one frozen dataset manifest and one
partner configuration hash. It is `Validated` only by a complete run, one result per dataset item, every threshold met, and
only until it expires. `validated(benchmarks, capability, config, now)` answers by the configuration's hash and never by the
vendor's name: a vendor's silent model update is another configuration that no run measured (constitution X).

Pure: time comes in as an argument; the items stay outside the repository (only their ids and hashes are here).
"""

from __future__ import annotations

import math
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, replace
from datetime import datetime, timedelta
from enum import StrEnum
from typing import Any

from arkacademy.shared.ids import is_valid_id
from arkacademy.shared.result import Rejection

from .canonical import content_hash
from .events import Decision, Event
from .reader import Invalid, Reader, join

AGGREGATES = ("mean", "min", "max", "ratio", "p95")
OPERATORS = (">=", "<=")
DEFAULT_VALID_DAYS = 90  # EVL-D12


@dataclass(frozen=True)
class Metric:
    """One measured claim. `mean`, `min`, `max` and `p95` (nearest rank) read the per-item value `field`; `ratio` is the sum
    of `field` over the sum of `per` (word error rate, precision, recall)."""

    name: str
    aggregate: str
    field: str
    per: str | None
    op: str
    threshold: float

    def to_data(self) -> dict[str, Any]:
        return {"name": self.name, "aggregate": self.aggregate, "field": self.field, "per": self.per, "op": self.op,
                "threshold": self.threshold}


@dataclass(frozen=True)
class Definition:
    capability: str
    metrics: tuple[Metric, ...]

    def to_data(self) -> dict[str, Any]:
        return {"capability": self.capability, "metrics": [m.to_data() for m in self.metrics]}

    @property
    def hash(self) -> str:
        return content_hash(self.to_data())


_NAME = r"[a-z][a-z0-9_]{0,40}"
_CAPABILITY = r"[a-z][a-z0-9_-]{0,40}"  # `asr`, `group-diarization`


def parse_definition(content: Any) -> Definition | Invalid:
    reader = Reader()
    body = reader.obj(content, "", required=("capability", "metrics"))
    metrics: list[Metric] = []
    capability = None
    if body is not None:
        capability = reader.text(body.get("capability"), "capability", pattern=_CAPABILITY) if "capability" in body else None
        for index, raw in enumerate((reader.items(body["metrics"], "metrics", min_items=1, max_items=40) or [])
                                    if "metrics" in body else []):
            path = join("metrics", index)
            item = reader.obj(raw, path, required=("name", "aggregate", "field", "op", "threshold"), optional=("per",))
            if item is None or any(key not in item for key in ("name", "aggregate", "field", "op", "threshold")):
                continue
            name = reader.text(item["name"], join(path, "name"), pattern=_NAME)
            aggregate = reader.text(item["aggregate"], join(path, "aggregate"), choices=AGGREGATES)
            field = reader.text(item["field"], join(path, "field"), pattern=_NAME)
            per = reader.text(item["per"], join(path, "per"), pattern=_NAME) if item.get("per") is not None else None
            op = reader.text(item["op"], join(path, "op"), choices=OPERATORS)
            threshold = reader.real(item["threshold"], join(path, "threshold"))
            if (aggregate == "ratio") != (per is not None) and aggregate is not None:
                reader.fail("bad_value", join(path, "per"))  # a ratio has a denominator, no other aggregate has one
            elif name is not None and aggregate is not None and field is not None and op is not None and threshold is not None:
                metrics.append(Metric(name, aggregate, field, per, op, threshold))
        reader.unique([m.name for m in metrics], "metrics")
    return reader.invalid() or Definition(capability or "", tuple(metrics))


class BenchmarkVerdict(StrEnum):
    VALIDATED = "Validated"
    NOT_VALIDATED = "NotValidated"


@dataclass(frozen=True)
class PartnerConfig:
    """A partner's configuration as an adapter reports it on every call: the vendor's name (for people) and the hash of
    everything that changes its behaviour (vendor, model or API version the partner reports, parameters, region)."""

    vendor: str
    cfg: str


@dataclass(frozen=True)
class ItemResult:
    item_id: str
    values: tuple[tuple[str, float], ...]  # sorted by name


@dataclass(frozen=True)
class Observed:
    name: str
    value: float | None  # none: the metric cannot be computed from the results
    met: bool


def _percentile95(values: list[float]) -> float:
    ordered = sorted(values)
    return ordered[max(math.ceil(0.95 * len(ordered)), 1) - 1]


def evaluate(definition: Definition, results: Sequence[ItemResult]) -> tuple[Observed, ...]:
    """The value of every metric of the definition over the results, and whether its threshold is met."""
    rows = [dict(result.values) for result in results]
    observed: list[Observed] = []
    for metric in definition.metrics:
        column = [row[metric.field] for row in rows if metric.field in row]
        value: float | None = None
        if column and len(column) == len(rows):
            if metric.aggregate == "mean":
                value = math.fsum(column) / len(column)
            elif metric.aggregate == "min":
                value = min(column)
            elif metric.aggregate == "max":
                value = max(column)
            elif metric.aggregate == "p95":
                value = _percentile95(column)
            else:  # ratio
                per = [row[metric.per] for row in rows if metric.per in row] if metric.per is not None else []
                if len(per) == len(rows) and math.fsum(per) > 0:
                    value = math.fsum(column) / math.fsum(per)
        met = value is not None and (value >= metric.threshold if metric.op == ">=" else value <= metric.threshold)
        observed.append(Observed(metric.name, value, met))
    return tuple(observed)


# --- commands ---------------------------------------------------------------------------------------------------------


LAYOUTS = ("own_device", "shared_mic", "mixed")
GROUP_CAPABILITIES = ("group-attribution", "group-diarization", "group-echo", "group-floor")


@dataclass(frozen=True)
class RoomFacts:
    """What a room is, for a group capability (EVL-I6 S6.5): the layout of the microphones, the number of speakers, the share of speech
    that overlaps, the languages. An item of a group dataset has them; so does the room a build deploys."""

    layout: str
    speakers: int
    overlap_share: float
    languages: tuple[str, ...]

    def valid(self) -> bool:
        return (self.layout in LAYOUTS and isinstance(self.speakers, int) and not isinstance(self.speakers, bool) and self.speakers >= 1
                and _finite(self.overlap_share) and 0.0 <= self.overlap_share <= 1.0
                and bool(self.languages) and all(is_valid_id(x) for x in self.languages))

    def to_data(self) -> dict[str, Any]:
        return {"layout": self.layout, "speakers": self.speakers, "overlap_share": self.overlap_share, "languages": sorted(self.languages)}

    @classmethod
    def from_data(cls, data: Mapping[str, Any]) -> RoomFacts:
        return cls(data["layout"], data["speakers"], float(data["overlap_share"]), tuple(sorted(data["languages"])))


@dataclass(frozen=True)
class Coverage:
    """The rooms a dataset measured: every layout it held, the most speakers, the highest overlap share, every language."""

    layouts: tuple[str, ...]
    max_speakers: int
    max_overlap_share: float
    languages: tuple[str, ...]

    @classmethod
    def of(cls, rooms: Sequence[RoomFacts]) -> Coverage:
        return cls(tuple(sorted({r.layout for r in rooms})), max(r.speakers for r in rooms), max(r.overlap_share for r in rooms),
                   tuple(sorted({lang for r in rooms for lang in r.languages})))

    def covers(self, room: RoomFacts) -> bool:
        """`coverage ⊇ room`: the layout was measured (a mixed room needs both kinds, or a mixed one), the room is no larger, no more
        overlapped, and no language is new."""
        needed = {"own_device", "shared_mic"} if room.layout == "mixed" else {room.layout}
        layout_ok = needed <= set(self.layouts) or room.layout in self.layouts
        return (layout_ok and room.speakers <= self.max_speakers and room.overlap_share <= self.max_overlap_share
                and set(room.languages) <= set(self.languages))

    def to_data(self) -> dict[str, Any]:
        return {"layouts": list(self.layouts), "max_speakers": self.max_speakers, "max_overlap_share": self.max_overlap_share,
                "languages": list(self.languages)}

    @classmethod
    def from_data(cls, data: Mapping[str, Any]) -> Coverage:
        return cls(tuple(data["layouts"]), data["max_speakers"], float(data["max_overlap_share"]), tuple(data["languages"]))


@dataclass(frozen=True)
class Define:
    capability: str
    definition: Definition
    config: PartnerConfig
    manifest: tuple[tuple[str, str], ...]  # (item id, the item's content hash): the frozen dataset
    valid_days: int = DEFAULT_VALID_DAYS
    rooms: tuple[tuple[str, RoomFacts], ...] = ()  # (item id, its room facts): a group dataset's, one for every item (S6.5)


@dataclass(frozen=True)
class RecordItem:
    item_id: str
    cfg: str  # the configuration hash the adapter reported for this result
    dataset_hash: str
    values: Mapping[str, float]


@dataclass(frozen=True)
class Conclude:
    now: datetime


@dataclass(frozen=True)
class Expire:
    now: datetime


def dataset_hash(manifest: Sequence[tuple[str, str]]) -> str:
    return content_hash([[item, digest] for item, digest in sorted(manifest)])


def _finite(value: object) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value)


@dataclass(frozen=True)
class CapabilityBenchmark:
    benchmark_id: str
    capability: str | None = None  # none until `Define`
    definition: Definition | None = None
    vendor: str | None = None
    cfg: str | None = None
    manifest: tuple[tuple[str, str], ...] = ()
    dataset_hash: str | None = None
    valid_days: int = DEFAULT_VALID_DAYS
    results: tuple[ItemResult, ...] = ()
    verdict: BenchmarkVerdict | None = None
    observed: tuple[Observed, ...] = ()
    expires_at: datetime | None = None
    expired: bool = False
    coverage: Coverage | None = None  # none for a capability with no room (recognition, synthesis)

    @property
    def defined(self) -> bool:
        return self.definition is not None

    def valid_at(self, now: datetime) -> bool:
        """Validated, not expired, and before its expiry."""
        return (self.verdict is BenchmarkVerdict.VALIDATED and not self.expired and self.expires_at is not None
                and now < self.expires_at)

    # --- commands ---------------------------------------------------------------------------------------------------

    def decide(self, command: Define | RecordItem | Conclude | Expire) -> Decision:
        if isinstance(command, Define):
            return self._define(command)
        if not self.defined:
            return Rejection("not_defined", "the benchmark has no frozen definition yet")
        if isinstance(command, Expire):
            if self.expired:
                return ()
            return (Event("BenchmarkExpired", {"at": command.now.isoformat()}),)
        if self.verdict is not None:
            return Rejection("concluded", "a concluded benchmark never changes; "
                                          "a changed dataset, threshold or configuration is a new benchmark")
        if isinstance(command, RecordItem):
            return self._record(command)
        missing = {item for item, _ in self.manifest} - {r.item_id for r in self.results}
        if missing:
            return Rejection("incomplete", "every dataset item needs a result before the benchmark concludes")
        observed = evaluate(self.definition, self.results)  # type: ignore[arg-type]
        verdict = BenchmarkVerdict.VALIDATED if all(o.met for o in observed) else BenchmarkVerdict.NOT_VALIDATED
        return (Event("BenchmarkConcluded", {
            "verdict": verdict.value, "observed": [[o.name, o.value, o.met] for o in observed], "at": command.now.isoformat(),
            "expires_at": (command.now + timedelta(days=self.valid_days)).isoformat()}),)

    def _define(self, command: Define) -> Decision:
        if self.defined:
            return Rejection("already_defined", "a definition is frozen when it is made; a changed one is a new benchmark")
        pairs = all(isinstance(pair, tuple) and len(pair) == 2 for pair in command.manifest)  # an item and its hash
        parts = [command.config.vendor, command.config.cfg, *(x for pair in command.manifest for x in pair)]
        if not pairs or not all(is_valid_id(part) for part in parts):
            return Rejection("bad_identifier", "vendors, configuration hashes and dataset items are short identifiers")
        if command.capability != command.definition.capability:
            return Rejection("wrong_capability", "the definition measures another capability")
        if not command.manifest or len({item for item, _ in command.manifest}) != len(command.manifest):
            return Rejection("bad_manifest", "a dataset has at least one item and no item twice")
        if isinstance(command.valid_days, bool) or not isinstance(command.valid_days, int) or command.valid_days < 1:
            return Rejection("bad_validity", "a benchmark is valid for a whole number of days")
        manifest = sorted(command.manifest)
        coverage = None
        if command.rooms:
            facts = [r for _, r in command.rooms]
            if ({item for item, _ in command.rooms} != {item for item, _ in command.manifest} or len(command.rooms) != len(command.manifest)
                    or not all(isinstance(r, RoomFacts) and r.valid() for r in facts)):
                return Rejection("bad_rooms", "a group dataset gives the room facts of every item, once, and they are valid")
            coverage = Coverage.of(facts)
        return (Event("BenchmarkDefined", {
            "capability": command.capability, "definition": command.definition.to_data(), "vendor": command.config.vendor,
            "cfg": command.config.cfg, "manifest": [[item, digest] for item, digest in manifest],
            "dataset_hash": dataset_hash(manifest), "valid_days": command.valid_days,
            **({"coverage": coverage.to_data()} if coverage is not None else {})}),)

    def _record(self, command: RecordItem) -> Decision:
        if command.cfg != self.cfg:
            return Rejection("other_configuration", "the result was produced by another partner configuration")
        if command.dataset_hash != self.dataset_hash:
            return Rejection("other_dataset", "the result belongs to another dataset")
        if command.item_id not in {item for item, _ in self.manifest}:
            return Rejection("unknown_item", "the item is not in the frozen dataset")
        if any(r.item_id == command.item_id for r in self.results):
            return Rejection("duplicate_item", "an item has one result")
        if not isinstance(command.values, Mapping) or not all(isinstance(k, str) and _finite(v) for k, v in command.values.items()):
            return Rejection("bad_values", "a result is finite numbers by name")
        return (Event("ItemRecorded", {"item_id": command.item_id,
                                       "values": {k: float(v) for k, v in sorted(command.values.items())}}),)

    # --- events -----------------------------------------------------------------------------------------------------

    def evolve(self, event: Event) -> CapabilityBenchmark:
        data = event.data
        if event.type == "BenchmarkDefined":
            definition = parse_definition(data["definition"])
            if isinstance(definition, Invalid):
                raise ValueError("the stored definition is unreadable: the log is corrupt")
            return CapabilityBenchmark(
                self.benchmark_id, data["capability"], definition, data["vendor"], data["cfg"],
                tuple((item, digest) for item, digest in data["manifest"]), data["dataset_hash"], data["valid_days"],
                coverage=Coverage.from_data(data["coverage"]) if data.get("coverage") else None)
        if event.type == "ItemRecorded":
            result = ItemResult(data["item_id"], tuple(sorted((k, float(v)) for k, v in data["values"].items())))
            return replace(self, results=(*self.results, result))
        if event.type == "BenchmarkConcluded":
            return replace(self, verdict=BenchmarkVerdict(data["verdict"]),
                            observed=tuple(Observed(n, v, m) for n, v, m in data["observed"]),
                            expires_at=datetime.fromisoformat(data["expires_at"]))
        if event.type == "BenchmarkExpired":
            return replace(self, expired=True)
        raise ValueError("a benchmark log holds its definition, items, conclusion and expiry")

    @classmethod
    def rehydrate(cls, benchmark_id: str, events: Sequence[Event]) -> CapabilityBenchmark:
        state = cls(benchmark_id)
        for event in events:
            state = state.evolve(event)
        return state


def validated(benchmarks: Sequence[CapabilityBenchmark], capability: str, config: PartnerConfig, now: datetime,
              room: RoomFacts | None = None) -> bool:
    """EVL-I6 (c): some benchmark of this capability and this exact configuration hash is validated and current at `now`; for a deployed
    `room`, one whose frozen coverage also includes it (S6.5): a benchmark with no coverage covers no room."""
    return any(b.capability == capability and b.cfg == config.cfg and b.valid_at(now)
               and (room is None or (b.coverage is not None and b.coverage.covers(room))) for b in benchmarks)
