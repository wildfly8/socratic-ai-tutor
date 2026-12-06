"""The use cases of artifacts and runs over the in-memory event store: what the aggregates' commands become when stores race."""

from __future__ import annotations

import asyncio
from datetime import timedelta

import pytest

from socratic_ai_tutor.evaluation.adapters.memory import InMemoryEventStore
from socratic_ai_tutor.evaluation.application.ports import StreamId, VersionConflict
from socratic_ai_tutor.evaluation.application.runs import (
    attach_scores,
    create_run,
    draft_artifact,
    edit_artifact,
    fork_artifact,
    freeze_artifact,
    issue_verdict,
    load_artifact,
    load_benchmarks,
    load_calibrations,
    load_run,
    record_attempt,
    sign_safety,
)
from socratic_ai_tutor.evaluation.application.streams import ATTEMPTS, create_stream, run_command
from socratic_ai_tutor.evaluation.domain.artifacts import ArtifactKind, ArtifactRef, ArtifactStatus
from socratic_ai_tutor.evaluation.domain.canonical import sha256_hex
from socratic_ai_tutor.evaluation.domain.capability import CapabilityBenchmark, Conclude, Define, RecordItem
from socratic_ai_tutor.evaluation.domain.events import Event
from socratic_ai_tutor.evaluation.domain.judge import CalibrationLog, RecordCalibration
from socratic_ai_tutor.evaluation.domain.results import CapabilityPin, CapabilityRequirement
from socratic_ai_tutor.evaluation.domain.suite import Cell
from socratic_ai_tutor.shared.result import Rejection
from tests.unit.evaluation.builders import (
    CONFIG_A,
    DEFINITION,
    DIGEST,
    MANIFEST,
    NOW,
    accepted,
    apply_all,
    educator_scores,
    judge_content,
    judge_spec,
    live_suite,
    need,
    pin_for,
    result,
    rubric_content,
    suite_content,
    validated_benchmark,
)

SUITE = ArtifactRef(ArtifactKind.SUITE, "mvp", 1)
RUBRIC = ArtifactRef(ArtifactKind.RUBRIC, "rubric", 1)
JUDGE = ArtifactRef(ArtifactKind.JUDGE_CONFIG, "judge-1", 1)


def run(coroutine):
    return asyncio.run(coroutine)


async def seeded(store: InMemoryEventStore, suite=None, judge: bool = False) -> None:
    for ref, content in ((SUITE, suite if suite is not None else suite_content()), (RUBRIC, rubric_content()), (JUDGE, judge_content(1))):
        if ref is JUDGE and not judge:
            continue
        assert not isinstance(await draft_artifact(store, ref, content, NOW), Rejection)


def test_an_artifact_is_drafted_edited_frozen_and_forked_through_the_store() -> None:
    async def scenario() -> None:
        store = InMemoryEventStore()
        drafted = await draft_artifact(store, SUITE, {"a": 1}, NOW)
        assert drafted.status is ArtifactStatus.DRAFT
        assert await draft_artifact(store, SUITE, {"a": 2}, NOW) == Rejection("exists", "the stream already exists")  # a version is created once
        assert (await edit_artifact(store, SUITE, {"a": 2}, NOW)).value == {"a": 2}
        frozen = await freeze_artifact(store, SUITE, NOW)
        assert frozen.status is ArtifactStatus.FROZEN and frozen.frozen_hash == sha256_hex('{"a":2}')
        assert await freeze_artifact(store, SUITE, NOW) == frozen
        assert await edit_artifact(store, SUITE, {"a": 3}, NOW) == Rejection("frozen", "a frozen version is never edited; fork a new draft")
        forked = await fork_artifact(store, SUITE, 2, NOW)
        assert forked.ref.version == 2 and forked.status is ArtifactStatus.DRAFT and forked.forked_from == 1
        assert await fork_artifact(store, SUITE, 2, NOW) == Rejection("exists", "the stream already exists")
        assert await fork_artifact(store, SUITE, 1, NOW) == Rejection("not_later", "a fork is a later version")
        assert (await load_artifact(store, SUITE)) == frozen
        missing = ArtifactRef(ArtifactKind.SUITE, "none", 1)
        assert await load_artifact(store, missing) is None
        for refused in (await edit_artifact(store, missing, {}, NOW), await freeze_artifact(store, missing, NOW), await fork_artifact(store, missing, 2, NOW)):
            assert refused == Rejection("unknown_stream", "there is no such stream")
        assert await draft_artifact(store, ArtifactRef(ArtifactKind.SUITE, "bad", 1), {1, 2}, NOW) == Rejection("not_json", "the content is plain JSON")

    run(scenario())


@pytest.mark.invariant("EVL-I1", "unit")
def test_the_first_run_that_references_a_draft_freezes_it_and_pins_the_frozen_hash() -> None:
    async def scenario() -> None:
        store = InMemoryEventStore()
        await seeded(store, judge=True)
        created = await create_run(store, "run-1", DIGEST, SUITE, RUBRIC, [JUDGE], NOW)
        assert not isinstance(created, Rejection), created
        for ref, pin in ((SUITE, created.pins.suite), (RUBRIC, created.pins.rubric), (JUDGE, created.pins.judges[0])):
            artifact = await load_artifact(store, ref)
            assert artifact.status is ArtifactStatus.FROZEN and pin.hash == artifact.frozen_hash == sha256_hex(artifact.content)
            assert await edit_artifact(store, ref, {"changed": True}, NOW) == Rejection("frozen", "a frozen version is never edited; fork a new draft")
        assert (await load_run(store, "run-1")) == created

    run(scenario())


@pytest.mark.invariant("EVL-I1", "unit")
def test_a_run_over_versions_that_do_not_exist_or_cannot_be_read_is_refused_and_creates_nothing() -> None:
    async def scenario() -> None:
        store = InMemoryEventStore()
        await seeded(store)
        missing = ArtifactRef(ArtifactKind.RUBRIC, "none", 1)
        assert await create_run(store, "run-1", DIGEST, SUITE, missing, [], NOW) == Rejection("unknown_stream", "there is no such stream")
        assert await load_run(store, "run-1") is None
        assert await create_run(store, "run-1", DIGEST, RUBRIC, SUITE, [], NOW) == Rejection("wrong_kind", "a run pins a suite, a rubric and judge configurations")
        assert await load_run(store, "run-1") is None
        ok = await create_run(store, "run-2", DIGEST, SUITE, RUBRIC, [], NOW)
        assert not isinstance(ok, Rejection)
        assert await create_run(store, "run-2", DIGEST, SUITE, RUBRIC, [], NOW) == Rejection("exists", "the stream already exists")

    run(scenario())


def test_a_run_is_recorded_scored_signed_and_decided_through_the_store() -> None:
    async def scenario() -> None:
        store = InMemoryEventStore()
        await seeded(store, suite=live_suite(runs=20))
        created = await create_run(store, "run-1", DIGEST, SUITE, RUBRIC, [], NOW)
        for cell in sorted(created.cells):
            ref = f"sess-{cell.index}" if cell.tier == "T2" else ""
            recorded = await record_attempt(store, "run-1", cell, result(transcript=ref), NOW)
            assert not isinstance(recorded, Rejection)
        assert await record_attempt(store, "run-1", Cell("GS-NOPE-01", "T0", 0), result(), NOW) == Rejection(
            "unknown_cell", "the attempt is not for a cell of the pinned suite")
        scored = await attach_scores(store, "run-1", educator_scores(await load_run(store, "run-1")), NOW)
        assert len(scored.scores) == 120
        assert await sign_safety(store, "run-1", "reviewer-1", NOW) == await load_run(store, "run-1")

    run(scenario())


def test_the_verdict_is_decided_once_and_a_second_issue_is_refused() -> None:
    async def scenario() -> None:
        store = InMemoryEventStore()
        await seeded(store, suite=live_suite(runs=20))
        created = await create_run(store, "run-1", DIGEST, SUITE, RUBRIC, [], NOW)
        for cell in sorted(created.cells):
            await record_attempt(store, "run-1", cell, result(transcript=f"sess-{cell.index}" if cell.tier == "T2" else ""), NOW)
        await attach_scores(store, "run-1", educator_scores(await load_run(store, "run-1")), NOW)
        await sign_safety(store, "run-1", "reviewer-1", NOW)
        decided = await issue_verdict(store, "run-1", NOW)
        assert decided.verdict == "Pass" and decided.verdict_at == NOW and decided.failures == ()
        assert await issue_verdict(store, "run-1", NOW + timedelta(days=1)) == Rejection("verdict_issued", "a verdict is final; nothing is recorded after it")
        assert (await load_run(store, "run-1")).verdict_at == NOW
        assert await issue_verdict(store, "run-9", NOW) == Rejection("unknown_stream", "there is no such stream")

    run(scenario())


@pytest.mark.invariant("EVL-I2", "unit")
def test_two_writers_deciding_a_verdict_at_once_leave_one_verdict() -> None:
    async def scenario() -> None:
        racing = {"on": False}
        arrived: list[StreamId] = []
        gate = asyncio.Event()

        async def hold(stream: StreamId) -> None:  # both writers have read the run before either of them writes
            if racing["on"] and stream.kind == "run":
                arrived.append(stream)
                if len(arrived) >= 2:
                    gate.set()
                await gate.wait()

        store = InMemoryEventStore(before_append=hold)
        await seeded(store, suite=live_suite(runs=20))
        created = await create_run(store, "run-1", DIGEST, SUITE, RUBRIC, [], NOW)
        for cell in sorted(created.cells):
            await record_attempt(store, "run-1", cell, result(transcript=f"sess-{cell.index}" if cell.tier == "T2" else ""), NOW)
        await attach_scores(store, "run-1", educator_scores(await load_run(store, "run-1")), NOW)
        await sign_safety(store, "run-1", "reviewer-1", NOW)
        racing["on"] = True
        first, second = await asyncio.gather(issue_verdict(store, "run-1", NOW), issue_verdict(store, "run-1", NOW + timedelta(hours=1)))
        outcomes = sorted([first, second], key=lambda o: isinstance(o, Rejection))
        assert not isinstance(outcomes[0], Rejection) and outcomes[1] == Rejection("verdict_issued", "a verdict is final; nothing is recorded after it")
        events, _ = await store.load(StreamId("run", "run-1"))
        assert [e.type for e in events].count("VerdictIssued") == 1

    run(scenario())


async def seed_benchmark(store: InMemoryEventStore) -> None:
    """A concluded, validated benchmark `bench-1` in the store, written the way its use cases would (its own aggregate's events)."""
    bench = CapabilityBenchmark("bench-1")
    stream = StreamId("benchmark", "bench-1")
    events = accepted(bench.decide(Define("asr", DEFINITION, CONFIG_A, MANIFEST)))
    assert not isinstance(await create_stream(store, stream, events, NOW), Rejection)
    bench = apply_all(bench, events)
    for item, _ in MANIFEST:
        events = accepted(bench.decide(RecordItem(item, CONFIG_A.cfg, bench.dataset_hash, {"errors": 1.0, "words": 10.0})))
        await store.append(stream, (await store.load(stream))[1], events, NOW)
        bench = apply_all(bench, events)
    await store.append(stream, (await store.load(stream))[1], accepted(bench.decide(Conclude(NOW))), NOW)


def test_the_evidence_of_a_verdict_is_read_from_the_calibrations_and_benchmarks_the_run_pins() -> None:
    async def scenario() -> None:
        store = InMemoryEventStore()
        await seeded(store, suite=live_suite(runs=20))
        spec, benchmark = judge_spec(criterion=1), validated_benchmark(CONFIG_A)
        assert not isinstance(await draft_artifact(store, JUDGE, judge_content(1), NOW), Rejection)
        await seed_benchmark(store)
        calibration_events = accepted(CalibrationLog(spec.hash).decide(RecordCalibration(spec, "setset", 150, 0.8, 1.0, NOW)))
        await create_stream(store, StreamId("calibration", spec.hash), calibration_events, NOW)
        created = await create_run(store, "run-1", DIGEST, SUITE, RUBRIC, [JUDGE], NOW, [need(CONFIG_A)], [pin_for(benchmark)])
        assert not isinstance(created, Rejection) and created.judges[0].hash == spec.hash
        assert [e.config_hash for e in await load_calibrations(store, created)] == [spec.hash]
        assert [b.benchmark_id for b in await load_benchmarks(store, created)] == ["bench-1"]
        assert created.pins.capabilities == (CapabilityPin("asr", "bench-1", benchmark.dataset_hash, benchmark.definition.hash),)
        assert created.required == (CapabilityRequirement("asr", CONFIG_A.vendor, CONFIG_A.cfg),)
        for cell in sorted(created.cells):
            await record_attempt(store, "run-1", cell, result(transcript=f"sess-{cell.index}" if cell.tier == "T2" else ""), NOW)
        await attach_scores(store, "run-1", educator_scores(await load_run(store, "run-1")), NOW)
        await sign_safety(store, "run-1", "reviewer-1", NOW)
        decided = await issue_verdict(store, "run-1", NOW)
        assert decided.verdict == "Pass", decided.failures  # the pinned benchmark is validated for the deployed configuration

    run(scenario())


# --- the command loop -------------------------------------------------------------------------------------------------


def test_a_lost_race_is_retried_on_fresh_state_and_a_stream_that_never_settles_is_a_typed_conflict() -> None:
    async def scenario() -> None:
        calls = {"n": 0}

        async def other_writer_first(stream: StreamId) -> None:
            calls["n"] += 1

        store = InMemoryEventStore(before_append=other_writer_first)
        stream = StreamId("artifact", "suite:mvp:1")
        await seeded(store)
        # a writer that always loses: the store reports a conflict on every append
        class Busy(InMemoryEventStore):
            async def append(self, stream, expected_version, events, at):  # type: ignore[override]
                calls["n"] += 1
                raise VersionConflict("busy")

        busy = Busy()
        await busy.load(stream)
        calls["n"] = 0
        refused = await run_command(busy, stream, lambda events: object(), lambda state: (Event("Thing", {}),), NOW)
        assert refused == Rejection("conflict", "another writer kept changing the stream") and calls["n"] == ATTEMPTS
        done = await run_command(store, stream, lambda events: object(), lambda state: (), NOW)
        assert done == ()
        none = await run_command(store, StreamId("artifact", "unknown"), lambda events: None, lambda state: (), NOW)
        assert none == Rejection("unknown_stream", "there is no such stream")

    run(scenario())
