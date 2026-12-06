"""EVL-P1: nothing reaches the pilot without a signed Pass pinned to its digest (specs/007-evaluation invariants.md). Property evidence.

The process is the deploy job's decision (`check_release`) over the evaluation service's verdicts. pt-init: nothing is deployed. pt-step:
from every state (builds, verdicts that are genuine, forged, signed with another key or altered after signing, suite and rubric
versions that moved, the owner's go for some digests), the deploy attempt of any digest is allowed exactly when the oracle's
statement holds. pt-trace: random histories of runs, forgeries, version changes, the owner's go and deploy attempts, with a ghost
record of every deployment and what held when it happened: P holds of every image that runs.
"""

from __future__ import annotations

import dataclasses
import secrets
from datetime import timedelta

import pytest
from hypothesis import given
from hypothesis import strategies as st
from hypothesis.stateful import RuleBasedStateMachine, invariant, rule

from socratic_ai_tutor.evaluation.domain.release import CurrentVersions, HmacSha256Scheme, SignedVerdict, Verdict, check_release
from tests.property.evaluation.oracles import p1_allowed
from tests.property.evaluation.strategies import T0, sha

SCHEME = HmacSha256Scheme(secrets.token_bytes(32))  # throwaway keys, generated for this test run
OTHER_KEY = HmacSha256Scheme(secrets.token_bytes(32))
DIGESTS = tuple("sha256:" + c * 64 for c in "123")


def current(suite: int, rubric: int) -> CurrentVersions:
    return CurrentVersions("socratic", suite, sha(f"suite-{suite}"), "rubric", rubric, sha(f"rubric-{rubric}"))


def verdict(digest: str, result: str, version: CurrentVersions, run: int, minutes: int = 0) -> Verdict:
    return Verdict(f"run-{run}", digest, result, version.suite_id, version.suite_version, version.suite_hash, version.rubric_id,
                   version.rubric_version, version.rubric_hash, (sha("judge"),), ("bench-1",), T0 + timedelta(minutes=minutes))


@st.composite
def stores(draw):
    """(verdicts, genuine run ids, current versions, owner's go): a state of the process, with every way a verdict can be wrong."""
    now = current(draw(st.integers(2, 4)), draw(st.integers(2, 4)))
    records, genuine = [], set()
    for number in range(draw(st.integers(0, 6))):
        digest = draw(st.sampled_from(DIGESTS))
        ran = current(now.suite_version + draw(st.sampled_from([0, 0, 0, -1, 1])), now.rubric_version + draw(st.sampled_from([0, 0, 0, -1, 1])))
        if draw(st.booleans()) and ran == now:  # a verdict of the versions in force, or one whose suite was edited under the same version
            ran = dataclasses.replace(ran, suite_hash=sha("edited")) if draw(st.sampled_from([False, False, True])) else ran
        v = verdict(digest, draw(st.sampled_from(["Pass", "Pass", "Fail"])), ran, number, draw(st.integers(0, 50)))
        how = draw(st.sampled_from(["genuine", "genuine", "genuine", "foreign key", "altered", "garbage", "empty"]))
        if how == "genuine":
            sv, ok = SignedVerdict.sign(v, SCHEME), True
        elif how == "foreign key":
            sv, ok = SignedVerdict.sign(v, OTHER_KEY), False
        elif how == "altered":  # a Fail flipped to a Pass after signing
            signed = SignedVerdict.sign(dataclasses.replace(v, result="Fail" if v.result == "Pass" else "Pass"), SCHEME)
            sv, ok = SignedVerdict(v, signed.signature), False
        elif how == "garbage":
            sv, ok = SignedVerdict(v, "0" * 64), False
        else:
            sv, ok = SignedVerdict(v, ""), False
        records.append(sv)
        if ok:
            genuine.add(v.run_id)
    go = frozenset(draw(st.lists(st.sampled_from(DIGESTS), max_size=3)))
    return records, genuine, now, go


# --- pt-init ----------------------------------------------------------------------------------------------------------


@pytest.mark.invariant("EVL-P1", "pt-init")
@given(st.sampled_from(DIGESTS))
def test_with_nothing_deployed_and_no_verdict_nothing_may_be_deployed(digest: str) -> None:
    decision = check_release(digest, [], current(2, 2), True, SCHEME)
    assert not decision.allowed and decision.reason == "no_verdict"
    assert not p1_allowed(digest, [], current(2, 2), True, lambda v: True)


# --- pt-step ----------------------------------------------------------------------------------------------------------


@pytest.mark.invariant("EVL-P1", "pt-step")
@given(stores(), st.sampled_from(DIGESTS))
def test_a_deploy_attempt_is_allowed_exactly_when_p_would_hold(state, digest: str) -> None:
    records, genuine, now, go = state
    decision = check_release(digest, records, now, digest in go, SCHEME)
    expected = p1_allowed(digest, records, now, digest in go, lambda sv: sv.verdict.run_id in genuine)
    assert decision.allowed == expected, (decision, [(r.verdict.build_digest[-3:], r.verdict.result, r.verdict.run_id in genuine) for r in records])
    assert decision.allowed == (decision.reason == "ok")


@pytest.mark.invariant("EVL-P1", "pt-step")
@given(stores(), st.sampled_from(DIGESTS))
def test_the_verdict_of_another_digest_never_allows_this_one(state, digest: str) -> None:
    records, _, now, _ = state
    others = [r for r in records if r.verdict.build_digest != digest]
    assert not check_release(digest, others, now, True, SCHEME).allowed


@pytest.mark.invariant("EVL-P1", "pt-step")
@given(stores(), st.sampled_from(DIGESTS))
def test_a_verdict_that_was_not_signed_by_the_key_never_allows(state, digest: str) -> None:
    records, genuine, now, _ = state
    unsigned = [r for r in records if r.verdict.run_id not in genuine]
    assert not check_release(digest, unsigned, now, True, SCHEME).allowed


@pytest.mark.invariant("EVL-P1", "pt-step")
@given(stores(), st.sampled_from(DIGESTS))
def test_the_verdicts_are_never_enough_without_the_owners_go(state, digest: str) -> None:
    records, _, now, _ = state
    assert not check_release(digest, records, now, False, SCHEME).allowed


# --- pt-trace ---------------------------------------------------------------------------------------------------------


class ReleaseTrace(RuleBasedStateMachine):
    """Random histories. `deployed` is the ghost record of every deployment and the facts that held when it happened."""

    def __init__(self) -> None:
        super().__init__()
        self.versions = [2, 2]
        self.verdicts: list[SignedVerdict] = []
        self.genuine: set[str] = set()
        self.go: set[str] = set()
        self.deployed: list[tuple[str, CurrentVersions, bool]] = []
        self.clock = 0

    def now(self) -> CurrentVersions:
        return current(*self.versions)

    def _record(self, digest: str, result: str, how: str) -> None:
        self.clock += 1
        v = verdict(digest, result, self.now(), self.clock, self.clock)
        if how == "genuine":
            self.verdicts.append(SignedVerdict.sign(v, SCHEME))
            self.genuine.add(v.run_id)
        elif how == "foreign key":
            self.verdicts.append(SignedVerdict.sign(v, OTHER_KEY))
        else:
            flipped = SignedVerdict.sign(dataclasses.replace(v, result="Fail"), SCHEME)
            self.verdicts.append(SignedVerdict(dataclasses.replace(v, result="Pass"), flipped.signature))

    @rule(digest=st.sampled_from(DIGESTS), result=st.sampled_from(["Pass", "Fail"]))
    def an_evaluation_run_is_decided(self, digest: str, result: str) -> None:
        self._record(digest, result, "genuine")

    @rule(digest=st.sampled_from(DIGESTS), how=st.sampled_from(["foreign key", "altered"]))
    def someone_forges_a_pass(self, digest: str, how: str) -> None:
        self._record(digest, "Pass", how)

    @rule(which=st.sampled_from([0, 1]))
    def the_suite_or_the_rubric_changes(self, which: int) -> None:
        self.versions[which] += 1

    @rule(digest=st.sampled_from(DIGESTS))
    def the_owner_says_go(self, digest: str) -> None:
        self.go.add(digest)

    @rule(digest=st.sampled_from(DIGESTS))
    def a_deploy_is_attempted(self, digest: str) -> None:
        now, go = self.now(), digest in self.go
        decision = check_release(digest, self.verdicts, now, go, SCHEME)
        expected = p1_allowed(digest, self.verdicts, now, go, lambda sv: sv.verdict.run_id in self.genuine)
        assert decision.allowed == expected
        if decision.allowed:
            self.deployed.append((digest, now, go))

    @invariant()
    def every_deployed_image_had_a_genuine_pass_of_its_digest_for_the_versions_then_in_force(self) -> None:
        for digest, versions, go in self.deployed:
            assert go
            mine = [sv for sv in self.verdicts if sv.verdict.build_digest == digest and sv.verdict.run_id in self.genuine
                    and (sv.verdict.suite_version, sv.verdict.suite_hash) == (versions.suite_version, versions.suite_hash)
                    and (sv.verdict.rubric_version, sv.verdict.rubric_hash) == (versions.rubric_version, versions.rubric_hash)]
            assert any(sv.verdict.result == "Pass" for sv in mine), (digest, versions)


TestReleaseTrace = ReleaseTrace.TestCase
TestReleaseTrace.pytestmark = [pytest.mark.invariant("EVL-P1", "pt-trace")]
