"""What other contexts may import from the evaluation context (constitution, Dependency Rules; specs/007-evaluation section 2)."""

from __future__ import annotations

import asyncio
import subprocess
import sys
from datetime import UTC, datetime
from pathlib import Path

import arkacademy.evaluation.contracts as contracts
from arkacademy.evaluation.contracts import (
    CurrentVersions,
    HmacSha256Scheme,
    MissingKey,
    ReleaseDecision,
    SignedVerdict,
    Verdict,
    check_release,
    release_decision,
    signing_scheme,
)

ROOT = Path(__file__).resolve().parents[3]
NOW = datetime(2027, 3, 1, 9, 0, tzinfo=UTC)
DIGEST = "sha256:" + "a" * 64
KEY = "q" * 48


def verdict(result: str = "Pass", digest: str = DIGEST) -> Verdict:
    return Verdict("run-1", digest, result, "mvp", 1, "1" * 64, "rubric", 1, "2" * 64, ("3" * 64,), ("bench-1",), NOW)


CURRENT = CurrentVersions("mvp", 1, "1" * 64, "rubric", 1, "2" * 64)


class Verdicts:
    """What the deploy job's storage offers: the verdicts of a digest."""

    def __init__(self, *signed: SignedVerdict) -> None:
        self.signed = signed

    async def publish(self, signed: SignedVerdict) -> None:
        self.signed += (signed,)

    async def for_digest(self, digest: str) -> tuple[SignedVerdict, ...]:
        return tuple(sv for sv in self.signed if sv.verdict.build_digest == digest)


def test_the_published_names_are_exactly_the_ones_listed_and_all_of_them_exist() -> None:
    assert len(set(contracts.__all__)) == len(contracts.__all__)  # each name once
    assert all(hasattr(contracts, name) for name in contracts.__all__)
    assert {"Verdict", "SignedVerdict", "check_release", "release_decision", "RunReport", "PartnerAdapter", "validated"} <= set(contracts.__all__)


def test_the_contracts_import_no_vendor_and_no_adapter() -> None:
    code = ("import sys, arkacademy.evaluation.contracts; "
            "bad = [m for m in ('asyncpg', 'yaml', 'httpx', 'anthropic') if m in sys.modules] + "
            "[m for m in sys.modules if m.startswith('arkacademy.evaluation.adapters')]; print(bad)")
    out = subprocess.run([sys.executable, "-c", code], cwd=ROOT, capture_output=True, text=True, check=True,
                         env={"PYTHONPATH": str(ROOT / "src"), "PATH": ""})
    assert out.stdout.strip() == "[]"


def test_a_deploy_job_that_knows_only_the_contracts_releases_a_signed_pass_for_its_digest_and_nothing_else() -> None:
    scheme = signing_scheme({"EVALUATION_VERDICT_KEY": KEY}, "EVALUATION_VERDICT_KEY")
    store = Verdicts(SignedVerdict.sign(verdict(), scheme))
    decide = lambda digest, go=True, verifier=scheme: asyncio.run(release_decision(store, digest, CURRENT, go, verifier))  # noqa: E731
    assert decide(DIGEST) == ReleaseDecision(True, "ok")
    assert decide("sha256:" + "b" * 64) == ReleaseDecision(False, "no_verdict")
    assert decide(DIGEST, go=False) == ReleaseDecision(False, "no_owner_go")
    assert decide(DIGEST, verifier=HmacSha256Scheme(b"x" * 48)) == ReleaseDecision(False, "bad_signature")
    assert check_release(DIGEST, store.signed, CURRENT, True, scheme) == ReleaseDecision(True, "ok")


def test_the_key_comes_from_a_named_variable_and_a_missing_one_names_only_the_variable() -> None:
    try:
        signing_scheme({}, "EVALUATION_VERDICT_KEY")
    except MissingKey as problem:
        assert str(problem) == "EVALUATION_VERDICT_KEY"
    else:
        raise AssertionError("a missing key must be refused")
