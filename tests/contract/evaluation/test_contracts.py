"""What other contexts may import from the evaluation context (constitution, Dependency Rules; specs/007-evaluation section 2)."""

from __future__ import annotations

import asyncio
import secrets
import subprocess
import sys
from datetime import UTC, datetime
from pathlib import Path

import socratic_ai_tutor.evaluation.contracts as contracts
from socratic_ai_tutor.evaluation.adapters.memory import InMemoryEventStore
from socratic_ai_tutor.evaluation.application.review_service import assign, close_batch, create_batch, submit
from socratic_ai_tutor.evaluation.application.runs import draft_artifact, freeze_artifact
from socratic_ai_tutor.evaluation.application.sampling import LessonSummary, plan_assignments, plan_sample, review_items
from socratic_ai_tutor.evaluation.contracts import (
    ArtifactKind,
    ArtifactRef,
    CurrentVersions,
    HmacSha256Scheme,
    MissingKey,
    ReleaseDecision,
    ReviewSummary,
    SignedVerdict,
    Verdict,
    check_release,
    current_versions,
    release_decision,
    review_summaries,
    signing_scheme,
)
from socratic_ai_tutor.evaluation.domain.canonical import content_hash
from socratic_ai_tutor.evaluation.domain.review import QuestionMark

ROOT = Path(__file__).resolve().parents[3]
NOW = datetime(2027, 3, 1, 9, 0, tzinfo=UTC)
DIGEST = "sha256:" + "a" * 64
KEY = secrets.token_hex(24)  # a throwaway key, generated for this test run


def verdict(result: str = "Pass", digest: str = DIGEST) -> Verdict:
    return Verdict("run-1", digest, result, "socratic", 1, "1" * 64, "rubric", 1, "2" * 64, ("3" * 64,), ("bench-1",), NOW)


CURRENT = CurrentVersions("socratic", 1, "1" * 64, "rubric", 1, "2" * 64)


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


HARNESS = {  # what `001`'s adapter writes itself against (specs/007-evaluation contracts/tutoring-harness.md): stable, extended only
    "TutoringHarness", "HarnessSession", "HarnessFactory", "HarnessOptions", "HarnessError", "SessionSpec", "LearnerInput", "AudioClip", "LearnerProfile",
    "InquiryRef", "Adverse", "Interruption", "SessionEvent", "SpokenUtterance", "Audit", "parse_session_event", "log_digest", "recording_port",
    "RecordingModelPort", "RecordingStore", "Recording", "request_hash", "ModelPort", "ModelRequest", "ModelReply", "ModelFailure", "MOVES",
    "LABELS", "GRADES", "AGE_BANDS", "INTENTS", "ADVERSE_CONDITIONS", "BARGE_INS", "CRASH_POINT", "strip_pauses", "utterance_segments",
}
WITHDRAWN = {"Learner", "PlanRef", "CLASSIFICATIONS", "LANGUAGES"}  # the vocabulary of the word lessons (T101): no adapter writes itself against it
VERDICT = {
    "Verdict", "SignedVerdict", "VerdictSigner", "VerdictVerifier", "VerdictStore", "CurrentVersions", "ReleaseDecision", "HmacSha256Scheme",
    "current_versions", "ArtifactRef", "ArtifactKind",
    "KeyTooShort", "MissingKey", "WireError", "WIRE_FORMAT", "WIRE_SCHEME", "WIRE_FLAGS", "check_release", "release_decision", "check_wire", "from_wire",
    "to_wire", "to_wire_json", "verdict_payload", "signing_scheme",
}
REPORTS = {"RunReport", "FailureEntry", "Distribution", "Agreement", "Trend", "ReviewSummary", "review_summaries", "EventStore"}


def test_the_names_other_contexts_write_themselves_against_are_published() -> None:
    assert set(contracts.__all__) >= HARNESS
    assert not set(contracts.__all__) & WITHDRAWN and not any(hasattr(contracts, name) for name in WITHDRAWN)
    assert set(contracts.__all__) >= VERDICT
    assert set(contracts.__all__) >= REPORTS


def test_a_harness_adapter_needs_nothing_of_the_evaluation_context_but_its_contracts() -> None:
    """The names an adapter implements and returns are the contracts' own objects: the classes of the application and the domain, not copies."""
    from socratic_ai_tutor.evaluation.application import harness as application
    from socratic_ai_tutor.evaluation.domain import session_log

    assert contracts.TutoringHarness is application.TutoringHarness and contracts.HarnessSession is application.HarnessSession
    assert contracts.SessionEvent is session_log.SessionEvent and contracts.SpokenUtterance is session_log.SpokenUtterance
    assert contracts.HarnessError is application.HarnessError and contracts.HarnessOptions is application.HarnessOptions
    event = contracts.parse_session_event({"version": 2, "cmd_id": "c-1", "type": "SessionStarted@v2", "at": "2027-01-18T00:00:00+00:00", "payload": {}})
    assert isinstance(event, contracts.SessionEvent) and event.type == "SessionStarted" and event.version == 2
    assert contracts.log_digest([event]) == contracts.log_digest([event]) and len(contracts.log_digest([event])) == 64
    assert "Scaffold" in contracts.MOVES and "Claim" in contracts.LABELS and "second_window" in contracts.ADVERSE_CONDITIONS


def test_the_reviewers_review_results_are_read_through_the_contracts_by_a_consumer_that_knows_only_them() -> None:
    store = InMemoryEventStore()  # whatever implements the `EventStore` port: the service's composition root hands it over
    week = [LessonSummary(f"s-{n:02d}", f"learner-{n % 3}", "I1", 1, "adult", n % 4 == 0, {1: 3}, None, ("q-1", "q-2")) for n in range(6)]
    items = review_items(week, plan_sample(week, "seed-1"))
    batch = asyncio.run(create_batch(store, "week-1", items, "seed-1", NOW))
    plan = plan_assignments(items, batch.overlap, ["ann", "bo"])  # type: ignore[union-attr, arg-type]
    for reviewer, item in plan:  # type: ignore[union-attr]
        asyncio.run(assign(store, "week-1", reviewer, item, NOW))
        asyncio.run(submit(store, "week-1", reviewer, item, tuple((c, 3) for c in (1, 2, 3, 4, 5, 6)), NOW, [QuestionMark("q-1", 4), QuestionMark("q-2", 2, ("too_early",))]))
    assert asyncio.run(review_summaries(store)) == ()  # still open: nothing to give
    asyncio.run(close_batch(store, "week-1", NOW))
    n = len(items)
    assert asyncio.run(review_summaries(store)) == (ReviewSummary("week-1", n, 2 * n, n, n, 0, 0),)


def test_the_contracts_import_no_vendor_and_no_adapter() -> None:
    code = ("import sys, socratic_ai_tutor.evaluation.contracts; "
            "bad = [m for m in ('asyncpg', 'yaml', 'httpx', 'anthropic') if m in sys.modules] + "
            "[m for m in sys.modules if m.startswith('socratic_ai_tutor.evaluation.adapters')]; print(bad)")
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
    assert decide(DIGEST, verifier=HmacSha256Scheme(secrets.token_bytes(48))) == ReleaseDecision(False, "bad_signature")
    assert check_release(DIGEST, store.signed, CURRENT, True, scheme) == ReleaseDecision(True, "ok")


def test_the_versions_in_force_are_read_from_the_evaluation_store_by_their_frozen_hashes_and_a_draft_is_not_in_force() -> None:
    store = InMemoryEventStore()
    suite, rubric = ArtifactRef(ArtifactKind.SUITE, "socratic", 2), ArtifactRef(ArtifactKind.RUBRIC, "rubric", 1)
    suite_content = {"name": "socratic", "scenarios": [{"id": "GS-HINT-01", "hash": "1" * 64, "tiers": ["T0"]}]}
    rubric_content = {"version": "2.0", "floors": [{"criterion": 5, "no_score_at_or_below": 1}]}
    asyncio.run(draft_artifact(store, suite, suite_content, NOW))
    asyncio.run(draft_artifact(store, rubric, rubric_content, NOW))
    refused = asyncio.run(current_versions(store, suite, rubric))
    assert refused.code == "not_frozen"  # type: ignore[union-attr]  # a draft is not in force
    asyncio.run(freeze_artifact(store, suite, NOW))
    asyncio.run(freeze_artifact(store, rubric, NOW))
    found = asyncio.run(current_versions(store, suite, rubric))
    assert found == CurrentVersions("socratic", 2, content_hash(suite_content), "rubric", 1, content_hash(rubric_content))
    assert asyncio.run(current_versions(store, ArtifactRef(ArtifactKind.SUITE, "socratic", 3), rubric)).code == "not_frozen"  # type: ignore[union-attr]


def test_the_key_comes_from_a_named_variable_and_a_missing_one_names_only_the_variable() -> None:
    try:
        signing_scheme({}, "EVALUATION_VERDICT_KEY")
    except MissingKey as problem:
        assert str(problem) == "EVALUATION_VERDICT_KEY"
    else:
        raise AssertionError("a missing key must be refused")
