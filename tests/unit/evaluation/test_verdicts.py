"""Verdict signing and publication, and the release check the deploy job calls (specs/007-evaluation FR-EVL-9, EVL-D8, EVL-P1)."""

from __future__ import annotations

import secrets
from datetime import timedelta

import pytest

from socratic_ai_tutor.evaluation.adapters.memory import InMemoryEventStore, InMemoryVerdictStore
from socratic_ai_tutor.evaluation.application.runs import (
    attach_scores,
    draft_artifact,
    freeze_artifact,
    issue_verdict,
    load_run,
    sign_safety,
)
from socratic_ai_tutor.evaluation.application.verdicts import (
    MissingKey,
    current_versions,
    publish_verdict,
    release_decision,
    signing_scheme,
    verdict_of,
)
from socratic_ai_tutor.evaluation.domain.artifacts import ArtifactKind, ArtifactRef
from socratic_ai_tutor.evaluation.domain.release import CurrentVersions, HmacSha256Scheme, KeyTooShort, ReleaseDecision, SignedVerdict
from socratic_ai_tutor.evaluation.domain.results import Score
from socratic_ai_tutor.shared.result import Rejection
from tests.unit.evaluation.builders import DIGEST, rubric_content, suite_content
from tests.unit.evaluation.test_execution import (
    NOW,
    RUBRIC_REF,
    SUITE_REF,
    judged_store,
    run_,
)

KEY = secrets.token_hex(24)  # throwaway keys, generated for this test run
OTHER_KEY = secrets.token_hex(24)
LATER = NOW + timedelta(hours=2)


def scheme(key: str = KEY) -> HmacSha256Scheme:
    return signing_scheme({"EVALUATION_VERDICT_KEY": key}, "EVALUATION_VERDICT_KEY")


def played() -> InMemoryEventStore:
    """A run whose 20 T2 attempts have transcripts that the educators scored at level 4 on every criterion."""
    store = judged_store([])
    educators = [Score(f"s-{n:02d}", f"rubric.{c}", 4.0, "educator", None, "educators:week-1") for n in range(20) for c in range(1, 7)]
    assert not isinstance(run_(attach_scores(store, "run-1", educators, NOW)), Rejection)
    return store


def issued() -> InMemoryEventStore:
    store = played()
    assert not isinstance(run_(sign_safety(store, "run-1", "safety-lead", NOW)), Rejection)
    done = run_(issue_verdict(store, "run-1", LATER))
    assert not isinstance(done, Rejection) and done.verdict == "Pass", done
    return store


def test_the_key_comes_from_the_named_environment_variable_and_a_missing_one_names_only_the_variable() -> None:
    assert scheme().sign(b"payload") == HmacSha256Scheme(KEY.encode()).sign(b"payload")
    for environ in ({}, {"EVALUATION_VERDICT_KEY": ""}, {"OTHER": KEY}):
        with pytest.raises(MissingKey) as caught:
            signing_scheme(environ, "EVALUATION_VERDICT_KEY")
        assert str(caught.value) == "EVALUATION_VERDICT_KEY" and caught.value.name == "EVALUATION_VERDICT_KEY"
    with pytest.raises(KeyTooShort) as short:
        signing_scheme({"EVALUATION_VERDICT_KEY": "short-secret-value"}, "EVALUATION_VERDICT_KEY")
    assert "short-secret-value" not in str(short.value) and "short-secret-value" not in repr(short.value)
    assert KEY not in repr(scheme()) and "hidden" in repr(scheme())


def test_a_run_that_has_not_issued_its_verdict_has_none_to_publish() -> None:
    store = played()
    assert verdict_of(run_(load_run(store, "run-1"))) is None
    verdicts = InMemoryVerdictStore()
    assert run_(publish_verdict(store, verdicts, scheme(), "run-1")) == Rejection("no_verdict_yet", "the run has not issued its verdict")
    assert run_(publish_verdict(store, verdicts, scheme(), "run-9")) == Rejection("unknown_stream", "there is no such run")
    assert run_(verdicts.for_digest(DIGEST)) == ()


def test_the_published_verdict_names_the_run_the_digest_the_suite_and_rubric_by_their_frozen_hashes_and_what_it_relied_on() -> None:
    store = issued()
    run = run_(load_run(store, "run-1"))
    verdicts = InMemoryVerdictStore()
    signed = run_(publish_verdict(store, verdicts, scheme(), "run-1"))
    assert isinstance(signed, SignedVerdict)
    v = signed.verdict
    assert (v.run_id, v.build_digest, v.result, v.issued_at) == ("run-1", DIGEST, "Pass", LATER)
    assert (v.suite_id, v.suite_version, v.suite_hash) == ("mini", 1, run.pins.suite.hash)
    assert (v.rubric_id, v.rubric_version, v.rubric_hash) == ("rubric", 1, run.pins.rubric.hash)
    assert v.judge_config_hashes == () and v.capability_benchmarks == ()
    assert signed.verifies(scheme()) and not signed.verifies(scheme(OTHER_KEY))
    assert run_(verdicts.for_digest(DIGEST)) == (signed,)


def test_publishing_the_same_verdict_again_changes_nothing_and_a_different_signature_for_the_run_is_a_conflict() -> None:
    store, verdicts = issued(), InMemoryVerdictStore()
    first = run_(publish_verdict(store, verdicts, scheme(), "run-1"))
    assert run_(publish_verdict(store, verdicts, scheme(), "run-1")) == first
    assert run_(publish_verdict(store, verdicts, scheme(OTHER_KEY), "run-1")) == Rejection(
        "verdict_conflict", "a different verdict is already published for the run")
    assert run_(verdicts.for_digest(DIGEST)) == (first,)


def test_the_versions_in_force_are_the_frozen_hashes_of_the_suite_and_the_rubric() -> None:
    store = issued()
    current = run_(current_versions(store, SUITE_REF, RUBRIC_REF))
    run = run_(load_run(store, "run-1"))
    assert current == CurrentVersions("mini", 1, run.pins.suite.hash, "rubric", 1, run.pins.rubric.hash)


def test_a_version_in_force_is_a_frozen_one() -> None:
    store = InMemoryEventStore()
    run_(draft_artifact(store, SUITE_REF, suite_content(), NOW))
    run_(draft_artifact(store, RUBRIC_REF, rubric_content(), NOW))
    assert run_(current_versions(store, SUITE_REF, RUBRIC_REF)) == Rejection("not_frozen", "the version in force is a frozen one")
    run_(freeze_artifact(store, SUITE_REF, NOW))
    assert isinstance(run_(current_versions(store, SUITE_REF, RUBRIC_REF)), Rejection)  # the rubric is still a draft
    run_(freeze_artifact(store, RUBRIC_REF, NOW))
    assert isinstance(run_(current_versions(store, SUITE_REF, RUBRIC_REF)), CurrentVersions)
    assert isinstance(run_(current_versions(store, ArtifactRef(ArtifactKind.SUITE, "none", 1), RUBRIC_REF)), Rejection)


def decide(store: InMemoryEventStore, verdicts: InMemoryVerdictStore, digest: str = DIGEST, owner_go: bool = True,
           verifier: HmacSha256Scheme | None = None, current: CurrentVersions | Rejection | None = None) -> ReleaseDecision:
    current = current or run_(current_versions(store, SUITE_REF, RUBRIC_REF))
    assert isinstance(current, CurrentVersions)
    return run_(release_decision(verdicts, digest, current, owner_go, verifier or scheme()))


def test_the_deploy_job_deploys_the_digest_whose_verdict_is_a_signed_pass_for_the_versions_in_force_and_the_owner_said_go() -> None:
    store, verdicts = issued(), InMemoryVerdictStore()
    assert decide(store, verdicts) == ReleaseDecision(False, "no_verdict")
    run_(publish_verdict(store, verdicts, scheme(), "run-1"))
    assert decide(store, verdicts) == ReleaseDecision(True, "ok")
    assert decide(store, verdicts, owner_go=False) == ReleaseDecision(False, "no_owner_go")
    assert decide(store, verdicts, digest="sha256:" + "e" * 64) == ReleaseDecision(False, "no_verdict")  # another build has no verdict
    assert decide(store, verdicts, verifier=scheme(OTHER_KEY)) == ReleaseDecision(False, "bad_signature")


def test_a_newer_suite_or_rubric_makes_the_verdict_stale() -> None:
    store, verdicts = issued(), InMemoryVerdictStore()
    run_(publish_verdict(store, verdicts, scheme(), "run-1"))
    current = run_(current_versions(store, SUITE_REF, RUBRIC_REF))
    assert isinstance(current, CurrentVersions)
    newer_suite = CurrentVersions(current.suite_id, current.suite_version + 1, "f" * 64, current.rubric_id, current.rubric_version, current.rubric_hash)
    newer_rubric = CurrentVersions(current.suite_id, current.suite_version, current.suite_hash, current.rubric_id, current.rubric_version + 1, "f" * 64)
    assert decide(store, verdicts, current=newer_suite) == ReleaseDecision(False, "stale_suite")
    assert decide(store, verdicts, current=newer_rubric) == ReleaseDecision(False, "stale_rubric")


def test_a_verdict_of_a_failing_run_never_releases() -> None:
    store = played()  # no safety signature: the gate fails the run
    done = run_(issue_verdict(store, "run-1", LATER))
    assert not isinstance(done, Rejection) and done.verdict == "Fail"
    verdicts = InMemoryVerdictStore()
    signed = run_(publish_verdict(store, verdicts, scheme(), "run-1"))
    assert isinstance(signed, SignedVerdict) and signed.verdict.result == "Fail"
    assert decide(store, verdicts) == ReleaseDecision(False, "not_pass")
