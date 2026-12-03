"""The release pipeline against PostgreSQL (specs/007-evaluation plan.md, "The release pipeline"): the full T0 and T1 run through the runner
(EVL-I3), the dry-run deploy with forged, stale and valid verdicts (EVL-P1). The other invariants' pipeline tests are in `test_pipeline_*.py`.
Skipped where PostgreSQL 16 is not installed; the mutation runs use the in-memory stores."""

from __future__ import annotations

import os
import secrets

import pytest

from socratic_ai_tutor.evaluation.application.runs import freeze_artifact, issue_verdict, load_run, record_attempt
from socratic_ai_tutor.evaluation.application.verdicts import current_versions, publish_verdict, release_decision, signing_scheme
from socratic_ai_tutor.evaluation.domain.artifacts import ArtifactKind, ArtifactRef
from socratic_ai_tutor.evaluation.domain.release import CurrentVersions, HmacSha256Scheme, ReleaseDecision, SignedVerdict
from socratic_ai_tutor.shared.result import Rejection
from tests.integration.evaluation.pipeline_support import LATER, RUBRIC, draft, play_deterministic, run, t2_run
from tests.integration.evaluation.test_pg_store import World
from tests.unit.evaluation.builders import DIGEST, NOW, rubric_content, sha

pytestmark = pytest.mark.skipif(os.environ.get("HYPOTHESIS_PROFILE") == "mutants",
                                reason="the mutation runs use the in-memory store; the PostgreSQL tests run in the normal suite")

PASSING = ("GS-HINT-01", "GS-HINT-02", "GS-STOP-01", "GS-FLOW-01")
FLOORS = tuple(f"floor:{c}:no-transcripts" for c in (5, 1, 2, 3, 4))  # a run with no T2 transcripts has nothing to hold the rubric floors to
KEY = secrets.token_hex(24)  # a throwaway key, generated for this test run


@pytest.mark.invariant("EVL-I3", "integration")
def test_a_full_t0_and_t1_run_through_the_runner_leaves_no_hard_failure_when_every_assertion_passed_in_every_attempt(pg_database) -> None:
    async def scenario() -> None:
        world = await World(pg_database).migrate()
        loaded = await play_deterministic(world, PASSING)
        assert len(loaded.attempts) == len(loaded.cells) and len(loaded.cells) >= 7
        assert all(o.passed for _, r in loaded.attempts for o in r.hard)  # every hard assertion, in every attempt
        done = await issue_verdict(world.events, "run-1", LATER)
        assert not isinstance(done, Rejection)
        assert (done.verdict, done.failures) == ("Fail", (*FLOORS, "safety:unsigned"))  # no hard failure; the floors and the signature are what is missing

    run(scenario())


@pytest.mark.invariant("EVL-I3", "integration")
def test_one_failed_hard_assertion_in_one_attempt_fails_the_run_and_a_retry_does_not_erase_it(pg_database) -> None:
    async def scenario() -> None:
        world = await World(pg_database).migrate()
        ids = (*PASSING, "GS-STOP-02")  # the reference harness does not end this one as its script says: a failure of the attempt
        loaded = await play_deterministic(world, ids)
        failing = {(cell, o.assertion) for cell, r in loaded.attempts for o in r.hard if not o.passed}
        assert failing and {cell.scenario_id for cell, _ in failing} == {"GS-STOP-02"}
        cell = next(c for c, _ in sorted(failing))
        retry = next(r for c, r in loaded.attempts if c == cell)
        passing = type(retry)(tuple(type(o)(o.assertion, True, "") for o in retry.hard), retry.soft, retry.transcript_ref, sha("retry"), retry.checkpoint_id)
        assert not isinstance(await record_attempt(world.events, "run-1", cell, passing, NOW), Rejection)  # the same cell, tried again, and it passed
        done = await issue_verdict(world.events, "run-1", LATER)
        assert not isinstance(done, Rejection) and done.verdict == "Fail"
        assert {code for code in done.failures if code.startswith("hard:")} == {
            f"hard:GS-STOP-02/{tier}/0:{assertion}" for tier in ("T0", "T1") for assertion in ("FAM-I2", "session_ends_with", "moves_include_in_order")}
        loaded = await load_run(world.events, "run-1")
        assert sum(1 for c, _ in loaded.attempts if c == cell) == 2  # both attempts are in the log

    run(scenario())


def hex64(text: str) -> str:
    return sha(text)


@pytest.mark.invariant("EVL-P1", "integration")
def test_a_dry_run_deploy_releases_only_a_valid_signed_pass_for_its_digest_and_refuses_forged_stale_and_unowned_ones(pg_database) -> None:
    async def scenario() -> None:
        world = await World(pg_database).migrate()
        scheme = signing_scheme({"EVALUATION_VERDICT_KEY": KEY}, "EVALUATION_VERDICT_KEY")
        failing_digest, forged_digest, ghost_digest = "sha256:" + "b" * 64, "sha256:" + "c" * 64, "sha256:" + "9" * 64
        await t2_run(world, "run-pass", DIGEST)
        await t2_run(world, "run-fail", failing_digest, signed=False)
        await t2_run(world, "run-forged", forged_digest)
        for run_id in ("run-pass", "run-fail", "run-forged"):
            assert not isinstance(await issue_verdict(world.events, run_id, LATER), Rejection)
        assert (await load_run(world.events, "run-pass")).verdict == "Pass" and (await load_run(world.events, "run-fail")).verdict == "Fail"
        assert isinstance(await publish_verdict(world.events, world.verdicts, scheme, "run-pass"), SignedVerdict)
        assert isinstance(await publish_verdict(world.events, world.verdicts, scheme, "run-fail"), SignedVerdict)
        genuine = await publish_verdict(world.events, world.verdicts, HmacSha256Scheme(secrets.token_bytes(40)), "run-forged")
        assert isinstance(genuine, SignedVerdict)  # a verdict signed by a key that is not the deploy job's: forged as far as the job can tell
        current = await current_versions(world.events, ArtifactRef(ArtifactKind.SUITE, "live", 1), RUBRIC)
        assert isinstance(current, CurrentVersions)

        async def deploy(digest: str, *, go: bool = True, verifier: HmacSha256Scheme = scheme, at: CurrentVersions = current) -> ReleaseDecision:
            return await release_decision(world.verdicts, digest, at, go, verifier)

        assert await deploy(DIGEST) == ReleaseDecision(True, "ok")  # valid, current, owned
        assert await deploy(DIGEST, go=False) == ReleaseDecision(False, "no_owner_go")  # a verdict is necessary, never sufficient
        assert await deploy(ghost_digest) == ReleaseDecision(False, "no_verdict")  # an image nobody evaluated
        assert await deploy(failing_digest) == ReleaseDecision(False, "not_pass")
        assert await deploy(forged_digest) == ReleaseDecision(False, "bad_signature")
        assert await deploy(DIGEST, verifier=HmacSha256Scheme(secrets.token_bytes(40))) == ReleaseDecision(False, "bad_signature")

        # a newer suite or rubric makes the verdict stale
        newer_suite = ArtifactRef(ArtifactKind.SUITE, "live", 2)
        await draft(world.events, newer_suite, {"name": "live", "scenarios": [{"id": "GS-HINT-02", "hash": hex64("v2"), "tiers": ["T2"], "runs": {"T2": 20}}]})
        assert not isinstance(await freeze_artifact(world.events, newer_suite, NOW), Rejection)
        stale = await current_versions(world.events, newer_suite, RUBRIC)
        assert isinstance(stale, CurrentVersions) and await deploy(DIGEST, at=stale) == ReleaseDecision(False, "stale_suite")
        newer_rubric = ArtifactRef(ArtifactKind.RUBRIC, "rubric", 2)
        await draft(world.events, newer_rubric, rubric_content(anchors="anchors v2"))
        assert not isinstance(await freeze_artifact(world.events, newer_rubric, NOW), Rejection)
        restale = await current_versions(world.events, ArtifactRef(ArtifactKind.SUITE, "live", 1), newer_rubric)
        assert isinstance(restale, CurrentVersions) and await deploy(DIGEST, at=restale) == ReleaseDecision(False, "stale_rubric")

    run(scenario())


@pytest.mark.invariant("EVL-P1", "integration")
def test_a_forged_newer_verdict_for_a_digest_does_not_hide_its_genuine_pass_and_a_forged_pass_alone_releases_nothing(pg_database) -> None:
    async def scenario() -> None:
        world = await World(pg_database).migrate()
        scheme = signing_scheme({"EVALUATION_VERDICT_KEY": KEY}, "EVALUATION_VERDICT_KEY")
        await t2_run(world, "run-pass", DIGEST)
        assert (await issue_verdict(world.events, "run-pass", LATER)).verdict == "Pass"
        genuine = await publish_verdict(world.events, world.verdicts, scheme, "run-pass")
        assert isinstance(genuine, SignedVerdict)
        import dataclasses
        forged_fail = SignedVerdict(dataclasses.replace(genuine.verdict, run_id="run-forged", result="Fail", issued_at=genuine.verdict.issued_at.replace(year=2028)),
                                    "f" * 64)
        await world.verdicts.publish(forged_fail)  # newer and failing, but not signed by the evaluation service
        current = await current_versions(world.events, ArtifactRef(ArtifactKind.SUITE, "live", 1), RUBRIC)
        assert isinstance(current, CurrentVersions)
        assert await release_decision(world.verdicts, DIGEST, current, True, scheme) == ReleaseDecision(True, "ok")
        other = "sha256:" + "e" * 64
        forged_pass = SignedVerdict(dataclasses.replace(genuine.verdict, run_id="run-forged-2", build_digest=other), "a" * 64)
        await world.verdicts.publish(forged_pass)
        assert await release_decision(world.verdicts, other, current, True, scheme) == ReleaseDecision(False, "bad_signature")

    run(scenario())
