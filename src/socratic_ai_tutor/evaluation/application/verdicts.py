"""Verdict signing and publication, and the release check the deploy job calls (specs/007-evaluation FR-EVL-9, EVL-D8, EVL-P1).

When a run has issued its verdict, `publish_verdict` turns it into the signed record the deploy gate reads: the run, the build digest it is
pinned to, the suite and rubric versions it ran (with their hashes), the judge configurations and the capability benchmarks it relied on.
The signature is by a `VerdictSigner` built from a key that comes from a **named environment variable** (`signing_scheme`): the key is never
in the repository, never in a `repr`, never in a message; a missing or short key is a typed error that names the variable and nothing else.
`release_decision` is what the deploy job calls: it reads the verdicts of exactly the digest it is about to deploy and applies
`check_release` (EVL-P1): the verdict of that digest, a valid signature, `Pass`, the suite and rubric still current, the owner's go.
"""

from __future__ import annotations

from collections.abc import Mapping

from socratic_ai_tutor.evaluation.domain.artifacts import ArtifactRef
from socratic_ai_tutor.evaluation.domain.release import (
    CurrentVersions,
    HmacSha256Scheme,
    ReleaseDecision,
    SignedVerdict,
    Verdict,
    VerdictSigner,
    VerdictVerifier,
    check_release,
)
from socratic_ai_tutor.evaluation.domain.run import EvaluationRun
from socratic_ai_tutor.shared.result import Rejection

from .ports import EventStore, VerdictConflict, VerdictStore
from .runs import load_artifact, load_run


class MissingKey(Exception):
    """No signing key under this name in the environment. The message is the variable's name, never a value."""

    def __init__(self, name: str) -> None:
        super().__init__(name)
        self.name = name


def signing_scheme(environ: Mapping[str, str], name: str) -> HmacSha256Scheme:
    """The HMAC scheme keyed by the environment variable `name`; `MissingKey` if it is unset or empty, `KeyTooShort` if under 32 bytes."""
    value = environ.get(name)
    if not value:
        raise MissingKey(name)
    return HmacSha256Scheme(value.encode("utf-8"))


def verdict_of(run: EvaluationRun) -> Verdict | None:
    """The verdict a run issued, as the record the deploy gate reads; none while the run has not issued one."""
    if run.verdict is None or run.verdict_at is None:
        return None
    suite, rubric = run.pins.suite, run.pins.rubric
    return Verdict(run.run_id, run.pins.build_digest, run.verdict, suite.ref.artifact_id, suite.ref.version, suite.hash,
                   rubric.ref.artifact_id, rubric.ref.version, rubric.hash, tuple(j.hash for j in run.pins.judges),
                   tuple(c.benchmark_id for c in run.pins.capabilities), run.verdict_at)


async def publish_verdict(store: EventStore, verdicts: VerdictStore, signer: VerdictSigner, run_id: str) -> SignedVerdict | Rejection:
    """Sign the verdict a run issued and publish it (once: publishing the same record again changes nothing)."""
    run = await load_run(store, run_id)
    if run is None:
        return Rejection("unknown_stream", "there is no such run")
    verdict = verdict_of(run)
    if verdict is None:
        return Rejection("no_verdict_yet", "the run has not issued its verdict")
    signed = SignedVerdict.sign(verdict, signer)
    try:
        await verdicts.publish(signed)
    except VerdictConflict:
        return Rejection("verdict_conflict", "a different verdict is already published for the run")
    return signed


async def current_versions(store: EventStore, suite: ArtifactRef, rubric: ArtifactRef) -> CurrentVersions | Rejection:
    """The suite and rubric versions in force, by the hashes they were frozen under; a draft is not in force."""
    found = []
    for ref in (suite, rubric):
        artifact = await load_artifact(store, ref)
        if artifact is None or artifact.frozen_hash is None:
            return Rejection("not_frozen", "the version in force is a frozen one")
        found.append((ref.artifact_id, ref.version, artifact.frozen_hash))
    (suite_id, suite_version, suite_hash), (rubric_id, rubric_version, rubric_hash) = found
    return CurrentVersions(suite_id, suite_version, suite_hash, rubric_id, rubric_version, rubric_hash)


async def release_decision(verdicts: VerdictStore, digest: str, current: CurrentVersions, owner_go: bool,
                           verifier: VerdictVerifier) -> ReleaseDecision:
    """May the image with this digest be deployed to the pilot? Reads the verdicts of exactly this digest (EVL-P1 S1)."""
    return check_release(digest, await verdicts.for_digest(digest), current, owner_go, verifier)
