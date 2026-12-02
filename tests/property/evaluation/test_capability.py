"""EVL-I6: capability claims are bound to evidence (specs/007-evaluation invariants.md). Property evidence.

J = P and S6.1 to S6.4. pt-init: with no benchmark nothing is validated. pt-step: from every benchmark state satisfying J (not yet
defined, partial runs, concluded either way, expired, near its expiry), every command (record a result of this or another
configuration or dataset, an unknown or repeated item, conclude, expire, define again with other thresholds) leads to a state that
satisfies J, no frozen field moves, and `validated` equals the oracle's statement for every capability and configuration, the
vendor's name being no key. pt-trace: random histories with configuration changes between runs.
"""

from __future__ import annotations

from datetime import timedelta

import pytest
from hypothesis import given
from hypothesis import strategies as st
from hypothesis.stateful import RuleBasedStateMachine, invariant, rule

from arkacademy.evaluation.domain.capability import (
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
    validated,
)
from tests.property.evaluation.oracles import i6_frozen, i6_p, i6_s, i6_thresholds_met, i6_validated
from tests.property.evaluation.strategies import CONFIGS, T0, sha

ITEMS = ("clip-1", "clip-2", "clip-3")
MANIFEST = tuple((item, sha(item)) for item in ITEMS)
THRESHOLDS = st.sampled_from([0.05, 0.3, 0.9])


def definition(threshold: float, capability: str = "asr") -> Definition:
    return Definition(capability, (Metric("wer", "ratio", "errors", "words", "<=", threshold),))


def values(errors: float) -> dict[str, float]:
    return {"errors": errors, "words": 10.0}


@st.composite
def benchmark_j_states(draw, capability: str = "asr") -> CapabilityBenchmark:
    """A state satisfying J, built directly: not yet defined; defined with some results; or concluded (complete, with the verdict
    the thresholds give), possibly expired and around its expiry."""
    kind = draw(st.sampled_from(["empty", "open", "concluded"]))
    if kind == "empty":
        return CapabilityBenchmark("bench-1")
    config = draw(st.sampled_from(CONFIGS))
    defn = definition(draw(THRESHOLDS), capability)
    manifest = MANIFEST[: draw(st.integers(1, 3))]
    base = CapabilityBenchmark("bench-1", capability, defn, config.vendor, config.cfg, manifest, dataset_hash(manifest), draw(st.sampled_from([30, 90])))
    count = len(manifest) if kind == "concluded" else draw(st.integers(0, len(manifest)))
    results = tuple(ItemResult(item, (("errors", float(draw(st.sampled_from([0, 1, 3, 6])))), ("words", 10.0))) for item, _ in manifest[:count])
    state = CapabilityBenchmark(**{**base.__dict__, "results": results})
    if kind == "open":
        return state
    met = i6_thresholds_met(state)
    verdict = BenchmarkVerdict.VALIDATED if met else BenchmarkVerdict.NOT_VALIDATED
    expires = T0 + timedelta(days=draw(st.sampled_from([-1, 0, 1, 30, 89])))
    return CapabilityBenchmark(**{**state.__dict__, "verdict": verdict, "observed": (Observed("wer", None, met),), "expires_at": expires,
                                  "expired": draw(st.sampled_from([False, False, True]))})


@st.composite
def benchmark_commands(draw, state: CapabilityBenchmark):
    kind = draw(st.sampled_from(["record", "record", "record_other", "conclude", "conclude", "expire", "define"]))
    now = T0 + timedelta(days=draw(st.sampled_from([0, 1, 30, 89, 91])))
    config = draw(st.sampled_from(CONFIGS))
    manifest = MANIFEST[: draw(st.integers(1, 3))]
    if kind == "define":
        return Define("asr", definition(draw(THRESHOLDS)), config, manifest, draw(st.sampled_from([30, 90])))
    if kind == "expire":
        return Expire(now)
    if kind == "conclude":
        return Conclude(now)
    own_cfg = state.cfg if state.cfg is not None else config.cfg
    own_dataset = state.dataset_hash if state.dataset_hash is not None else sha("none")
    item = draw(st.sampled_from([*list(ITEMS), "clip-9"]))
    if kind == "record":
        return RecordItem(item, own_cfg, own_dataset, values(float(draw(st.sampled_from([0, 1, 3, 6])))))
    return RecordItem(item, draw(st.sampled_from([c.cfg for c in CONFIGS] + [sha("other")])),
                      draw(st.sampled_from([own_dataset, sha("another dataset")])), values(0.0))


def step(state: CapabilityBenchmark, command) -> tuple[CapabilityBenchmark, bool]:
    decision = state.decide(command)
    if not isinstance(decision, tuple):
        return state, False
    for event in decision:
        state = state.evolve(event)
    return state, True


def check_validated(benchmarks: list[CapabilityBenchmark], now) -> None:
    """`validated` is the oracle's statement, for every capability and configuration; the vendor's name is not a key."""
    for capability in ("asr", "tts"):
        for config in CONFIGS:
            assert validated(benchmarks, capability, config, now) == i6_validated(benchmarks, capability, config.vendor, config.cfg, now), (capability, config)


# --- pt-init ----------------------------------------------------------------------------------------------------------


@pytest.mark.invariant("EVL-I6", "pt-init")
def test_with_no_benchmark_nothing_is_validated() -> None:
    empty = CapabilityBenchmark("bench-1")
    assert i6_p(empty) and i6_s(empty) and not empty.defined and empty.verdict is None
    check_validated([], T0)
    check_validated([empty], T0)


# --- pt-step ----------------------------------------------------------------------------------------------------------


@pytest.mark.invariant("EVL-I6", "pt-step")
@given(benchmark_j_states(), st.data())
def test_every_command_preserves_j6(state: CapabilityBenchmark, data) -> None:
    assert i6_p(state) and i6_s(state)  # the generator draws only J states
    command = data.draw(benchmark_commands(state))
    new, accepted = step(state, command)
    assert i6_p(new) and i6_s(new), (command, new.verdict)
    i6_frozen(state, new)
    if not accepted:
        assert new == state
    now = T0 + timedelta(days=data.draw(st.sampled_from([0, 1, 30, 89, 91])))
    check_validated([new], now)
    if isinstance(command, Conclude) and accepted:
        assert {r.item_id for r in state.results} == {item for item, _ in state.manifest}  # only a complete run concludes
    if isinstance(command, RecordItem) and accepted:
        assert command.cfg == state.cfg and command.dataset_hash == state.dataset_hash and len(new.results) == len(state.results) + 1


@pytest.mark.invariant("EVL-I6", "pt-step")
@given(benchmark_j_states(), st.data(), st.integers(1, 8))
def test_a_burst_of_commands_preserves_j6(state: CapabilityBenchmark, data, length: int) -> None:
    for _ in range(length):
        old = state
        state, _ = step(state, data.draw(benchmark_commands(state)))
        assert i6_p(state) and i6_s(state)
        i6_frozen(old, state)


@pytest.mark.invariant("EVL-I6", "pt-step")
@given(st.lists(benchmark_j_states(), min_size=1, max_size=3), st.sampled_from(CONFIGS), st.integers(-1, 95))
def test_validated_is_keyed_by_the_configuration_hash_over_several_benchmarks(benchmarks, config: PartnerConfig, days: int) -> None:
    check_validated(benchmarks, T0 + timedelta(days=days))
    for b in benchmarks:
        if b.cfg is not None and b.cfg != config.cfg and b.vendor == config.vendor:
            others = [x for x in benchmarks if x.cfg == config.cfg]
            assert validated([b], b.capability, config, T0) is False  # the same vendor's other configuration validates nothing here
            assert validated(benchmarks, b.capability, config, T0) == validated(others, b.capability, config, T0)


# --- pt-trace ---------------------------------------------------------------------------------------------------------


class CapabilityTrace(RuleBasedStateMachine):
    """Random histories. `frozen` is the ghost record of the definition and the dataset when the benchmark was defined."""

    def __init__(self) -> None:
        super().__init__()
        self.state = CapabilityBenchmark("bench-1")
        self.frozen: tuple | None = None
        self.now = T0

    def _step(self, command) -> None:
        old = self.state
        self.state, _ = step(old, command)
        i6_frozen(old, self.state)
        if self.state.defined and self.frozen is None:
            self.frozen = (self.state.definition, self.state.manifest, self.state.cfg, self.state.dataset_hash)

    @rule(threshold=THRESHOLDS, config=st.sampled_from(CONFIGS), size=st.integers(1, 3))
    def define(self, threshold: float, config: PartnerConfig, size: int) -> None:
        self._step(Define("asr", definition(threshold), config, MANIFEST[:size]))

    @rule(item=st.sampled_from(ITEMS), errors=st.sampled_from([0.0, 1.0, 3.0, 6.0]))
    def record(self, item: str, errors: float) -> None:
        if self.state.defined:
            self._step(RecordItem(item, self.state.cfg, self.state.dataset_hash, values(errors)))

    @rule(item=st.sampled_from(ITEMS), config=st.sampled_from(CONFIGS))
    def record_by_a_reconfigured_partner(self, item: str, config: PartnerConfig) -> None:
        if self.state.defined:
            self._step(RecordItem(item, config.cfg, self.state.dataset_hash, values(0.0)))

    @rule()
    def conclude(self) -> None:
        self._step(Conclude(self.now))

    @rule()
    def expire(self) -> None:
        self._step(Expire(self.now))

    @rule(days=st.sampled_from([1, 30, 60, 91]))
    def advance(self, days: int) -> None:
        self.now = self.now + timedelta(days=days)

    @invariant()
    def j6_holds(self) -> None:
        assert i6_p(self.state) and i6_s(self.state)

    @invariant()
    def validated_is_the_specs(self) -> None:
        check_validated([self.state], self.now)

    @invariant()
    def the_definition_is_what_it_was_when_defined(self) -> None:
        if self.frozen is not None:
            assert (self.state.definition, self.state.manifest, self.state.cfg, self.state.dataset_hash) == self.frozen


TestCapabilityTrace = CapabilityTrace.TestCase
TestCapabilityTrace.pytestmark = [pytest.mark.invariant("EVL-I6", "pt-trace")]


# --- S6.5 (EVL-2026-12-02): the coverage of a group benchmark -------------------------------------------------------------


def rooms_strategy() -> st.SearchStrategy[object]:
    from arkacademy.evaluation.domain.capability import RoomFacts
    return st.builds(RoomFacts, st.sampled_from(["own_device", "shared_mic"]), st.integers(1, 12), st.sampled_from([0.0, 0.1, 0.3, 0.5]),
                     st.sampled_from([("en",), ("ko",), ("en", "ko")]))


@pytest.mark.invariant("EVL-I6", "pt-step")
@given(st.lists(rooms_strategy(), min_size=3, max_size=3), rooms_strategy())
def test_a_room_is_validated_exactly_when_the_frozen_coverage_includes_it(dataset, room) -> None:
    from arkacademy.evaluation.domain.capability import RoomFacts  # noqa: F401
    rooms = tuple((item, facts) for (item, _), facts in zip(MANIFEST, dataset, strict=True))
    bench = CapabilityBenchmark("g")
    bench = bench.evolve(bench.decide(Define("asr", definition(0.3), CONFIGS[0], MANIFEST, rooms=rooms))[0])
    for item, _ in MANIFEST:
        bench = bench.evolve(bench.decide(RecordItem(item, CONFIGS[0].cfg, bench.dataset_hash, values(1.0)))[0])
    bench = bench.evolve(bench.decide(Conclude(T0))[0])
    oracle = (any(f.layout == room.layout for f in dataset) and room.speakers <= max(f.speakers for f in dataset)
              and room.overlap_share <= max(f.overlap_share for f in dataset)
              and set(room.languages) <= {lang for f in dataset for lang in f.languages})
    assert validated([bench], "asr", CONFIGS[0], T0, room) is oracle
    assert validated([bench], "asr", CONFIGS[0], T0) is True
