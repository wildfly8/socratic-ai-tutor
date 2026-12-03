"""EVL-I6 against PostgreSQL: an adapter reports the hash of its configuration, a benchmark is run through it, and a release pins the
validation of the configuration it deploys (specs/007-evaluation FR-EVL-13, EVL-I6, EVL-I3 S4). The partner is the speech adapter's own
configuration (a stand-in speech configuration with a `configuration_hash`; the real vendor is an open decision, 006 VOX-Q17) behind a scripted measurement: no network, no real audio. Skipped where
PostgreSQL 16 is not installed."""

from __future__ import annotations

import hashlib
import os
from dataclasses import dataclass
from datetime import timedelta

import pytest

from socratic_ai_tutor.evaluation.application.benchmarks import BenchmarkReport, DatasetItem, Measurement, load_benchmark, run_benchmark
from socratic_ai_tutor.evaluation.application.runs import issue_verdict
from socratic_ai_tutor.evaluation.domain.capability import BenchmarkVerdict, Definition, Metric, PartnerConfig, validated
from socratic_ai_tutor.evaluation.domain.results import CapabilityPin, CapabilityRequirement
from socratic_ai_tutor.shared.result import Rejection
from tests.integration.evaluation.pipeline_support import LATER, run, t2_run
from tests.integration.evaluation.test_pg_store import World
from tests.unit.evaluation.builders import NOW, sha

pytestmark = pytest.mark.skipif(os.environ.get("HYPOTHESIS_PROFILE") == "mutants",
                                reason="the mutation runs use the in-memory store; the PostgreSQL tests run in the normal suite")



@dataclass(frozen=True)
class SpeechConfig:
    """A stand-in for a speech adapter's configuration: the hash covers everything that changes what the adapter does."""

    region: str = "region-a"

    def configuration_hash(self) -> str:
        return hashlib.sha256(f"stand-in-speech:{self.region}".encode()).hexdigest()


BENCHED = SpeechConfig()
UPDATED = SpeechConfig(region="region-b")  # the deployed configuration after an unmeasured change
DEFINITION = Definition("asr", (Metric("wer", "ratio", "errors", "words", "<=", 0.3), Metric("clips", "min", "words", None, ">=", 3.0)))
DATASET = [DatasetItem(f"clip-{n}", sha(f"clip-{n}")) for n in range(1, 6)]


class SpeechAdapter:
    """The recognition adapter as the benchmark sees it: it reports the hash of its configuration, and again with every result."""

    def __init__(self, config: SpeechConfig) -> None:
        self.config = config
        self.calls = 0

    def configuration(self) -> PartnerConfig:
        return PartnerConfig("stand-in-speech", self.config.configuration_hash())

    async def measure(self, item: DatasetItem) -> Measurement:
        self.calls += 1
        return Measurement(self.config.configuration_hash(), {"errors": 2.0, "words": 12.0})


async def benchmarked(world: World) -> tuple[BenchmarkReport, CapabilityPin]:
    report = await run_benchmark(world.events, "bench-asr-1", "asr", DEFINITION, SpeechAdapter(BENCHED), DATASET, NOW)
    assert isinstance(report, BenchmarkReport)
    return report, CapabilityPin(report.capability, report.benchmark_id, report.dataset_hash, report.definition_hash)


def requirement(config: SpeechConfig) -> CapabilityRequirement:
    return CapabilityRequirement("asr", "stand-in-speech", config.configuration_hash())


@pytest.mark.invariant("EVL-I6", "integration")
def test_the_adapters_own_configuration_hash_binds_the_benchmark_and_the_same_vendor_after_a_change_is_not_validated(pg_database) -> None:
    async def scenario() -> None:
        world = await World(pg_database).migrate()
        adapter = SpeechAdapter(BENCHED)
        report = await run_benchmark(world.events, "bench-asr-1", "asr", DEFINITION, adapter, DATASET, NOW)
        assert isinstance(report, BenchmarkReport) and adapter.calls == 5
        assert (report.verdict, report.cfg, report.vendor, report.recorded, report.missing) == (
            BenchmarkVerdict.VALIDATED, BENCHED.configuration_hash(), "stand-in-speech", 5, ())
        benchmark = await load_benchmark(World(pg_database).events, "bench-asr-1")  # from PostgreSQL, in a new process
        assert validated([benchmark], "asr", PartnerConfig("stand-in-speech", BENCHED.configuration_hash()), NOW)
        assert not validated([benchmark], "asr", PartnerConfig("stand-in-speech", UPDATED.configuration_hash()), NOW)  # same vendor, other region
        assert not validated([benchmark], "asr", PartnerConfig("stand-in-speech", BENCHED.configuration_hash()), NOW + timedelta(days=91))
        again = SpeechAdapter(BENCHED)
        assert await run_benchmark(world.events, "bench-asr-1", "asr", DEFINITION, again, DATASET, NOW) == report and again.calls == 0
        assert await run_benchmark(world.events, "bench-asr-1", "asr", DEFINITION, SpeechAdapter(UPDATED), DATASET, NOW) == Rejection(
            "other_benchmark", "this benchmark was defined for another definition, dataset or configuration")

    run(scenario())


@pytest.mark.invariant("EVL-I6", "integration")
def test_a_release_pins_the_validation_of_the_configuration_it_deploys_and_every_other_case_fails_the_gate(pg_database) -> None:
    async def scenario() -> None:
        world = await World(pg_database).migrate()
        _, pin = await benchmarked(world)

        async def verdict(run_id: str, digest: str, required: CapabilityRequirement, pins: list[CapabilityPin], at=LATER) -> tuple[str, tuple[str, ...]]:
            await t2_run(world, run_id, digest, required=[required], capabilities=pins)
            done = await issue_verdict(world.events, run_id, at)
            assert not isinstance(done, Rejection)
            return done.verdict or "", done.failures

        assert await verdict("run-ok", "sha256:" + "1" * 64, requirement(BENCHED), [pin]) == ("Pass", ())
        assert await verdict("run-updated", "sha256:" + "2" * 64, requirement(UPDATED), [pin]) == ("Fail", ("capability:asr:not-validated",))
        assert await verdict("run-unpinned", "sha256:" + "3" * 64, requirement(BENCHED), []) == ("Fail", ("capability:asr:unpinned",))
        other_data = CapabilityPin(pin.capability, pin.benchmark_id, sha("another dataset"), pin.definition_hash)
        assert await verdict("run-dataset", "sha256:" + "4" * 64, requirement(BENCHED), [other_data]) == ("Fail", ("capability:asr:not-validated",))
        other_definition = CapabilityPin(pin.capability, pin.benchmark_id, pin.dataset_hash, sha("another definition"))
        assert await verdict("run-definition", "sha256:" + "5" * 64, requirement(BENCHED), [other_definition]) == (
            "Fail", ("capability:asr:not-validated",))
        late = NOW + timedelta(days=91)  # a benchmark is valid for ninety days
        assert await verdict("run-late", "sha256:" + "6" * 64, requirement(BENCHED), [pin], late) == ("Fail", ("capability:asr:not-validated",))

    run(scenario())


@pytest.mark.invariant("EVL-I6", "integration")
def test_a_benchmark_whose_thresholds_are_missed_never_validates_the_capability_for_a_release(pg_database) -> None:
    async def scenario() -> None:
        world = await World(pg_database).migrate()

        class Worse(SpeechAdapter):
            async def measure(self, item: DatasetItem) -> Measurement:
                return Measurement(self.config.configuration_hash(), {"errors": 8.0, "words": 12.0})

        report = await run_benchmark(world.events, "bench-asr-2", "asr", DEFINITION, Worse(BENCHED), DATASET, NOW)
        assert isinstance(report, BenchmarkReport) and report.verdict is BenchmarkVerdict.NOT_VALIDATED and report.observed[0].met is False
        pin = CapabilityPin("asr", report.benchmark_id, report.dataset_hash, report.definition_hash)
        await t2_run(world, "run-poor", "sha256:" + "7" * 64, required=[requirement(BENCHED)], capabilities=[pin])
        done = await issue_verdict(world.events, "run-poor", LATER)
        assert not isinstance(done, Rejection) and (done.verdict, done.failures) == ("Fail", ("capability:asr:not-validated",))

    run(scenario())
