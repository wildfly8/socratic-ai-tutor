"""The revocation of a guard policy version and its published reads (specs/005-safety SAF-D31, T091; invariant SAF-I1 (d)). Synthetic data."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta, timezone

import pytest

from socratic_ai_tutor.safety import contracts
from socratic_ai_tutor.safety.adapters.memory import InMemoryRevocations, InMemoryVerdicts
from socratic_ai_tutor.safety.application.guards import SafetyGuard
from socratic_ai_tutor.safety.application.ports import StoreError
from socratic_ai_tutor.safety.application.revocations import PolicyRevocations, PreapprovedFallbacks
from socratic_ai_tutor.safety.contracts import Allow, Block, FallbackVerdicts, RevokedPolicies
from socratic_ai_tutor.safety.domain.categories import Direction, VerdictKind
from socratic_ai_tutor.safety.domain.revocation import REVOKED, UNREADABLE, Revocation, RevocationLog, accepted, unreadable, withdrawn
from socratic_ai_tutor.safety.domain.text import sha256_hex
from socratic_ai_tutor.safety.domain.verdict import Verdict
from tests.integration.safety.harness import ScriptedClassifier, context, grounded, hears, new_clock, new_ids, safe
from tests.property.safety.strategies import NOW, POLICY, passing_records

pytestmark = pytest.mark.invariant("SAF-I1", "unit")
AT = datetime(2027, 1, 18, 17, 0, tzinfo=UTC)
LINE = "Great job!"


def preapproved(verdict_id: str = "fb-1", text: str = LINE, version: str = "pol-old") -> Verdict:
    return Verdict(verdict_id, Direction.OUTPUT, sha256_hex(text), version, VerdictKind.PREAPPROVED, passing_records(), NOW, approval_ref="appr-1")


class Broken:
    """A store that is away."""

    def all(self) -> tuple[Revocation, ...]:
        raise StoreError("away")

    def add(self, revocation: Revocation) -> bool:
        raise StoreError("away")

    def get(self, verdict_id: str) -> Verdict | None:
        raise StoreError("away")


# --- the domain -------------------------------------------------------------------------------------------------------------


def test_a_revocation_names_a_version_a_short_code_and_a_utc_time() -> None:
    assert Revocation("pol-1", "found_wrong", AT).version == "pol-1"
    tokyo = datetime(2027, 1, 19, 2, 0, tzinfo=timezone(timedelta(hours=9)))
    bad_version, bad_reason, bad_time = "^a policy version is a short text$", "^a reason is a short code$", "^a revocation is made at a UTC time$"
    for version, reason, at, message in (
            ("", "found_wrong", AT, bad_version), (" ", "found_wrong", AT, bad_version), ("p" * 101, "found_wrong", AT, bad_version),
            (None, "found_wrong", AT, bad_version), ("pol-1", "", AT, bad_reason), ("pol-1", "Found Wrong", AT, bad_reason),
            ("pol-1", "x" * 41, AT, bad_reason), ("pol-1", "found_wrong", AT.replace(tzinfo=None), bad_time),
            ("pol-1", "found_wrong", tokyo, bad_time), ("pol-1", "found_wrong", None, bad_time)):
        with pytest.raises(ValueError, match=message):
            Revocation(version, reason, at)  # type: ignore[arg-type]
    # the limits are inclusive: a version of 100 characters, a reason of 40, and a reason that uses every character a code may use
    assert Revocation("p" * 100, "r" * 40, AT).version == "p" * 100
    every = "abcdefghijklmnopqrstuvwxyz0123456789_"
    assert Revocation("pol-1", every, AT).reason == every


def test_the_log_only_grows_and_the_first_revocation_of_a_version_stands() -> None:
    first, again, other = Revocation("pol-1", "found_wrong", AT), Revocation("pol-1", "later_reason", AT + timedelta(hours=1)), Revocation("pol-2", "x", AT)
    log = RevocationLog().revoke(first)
    assert log.versions == {"pol-1"} and log.revoke(again) is log and log.entries == (first,)
    bigger = log.revoke(other)
    assert bigger.versions == {"pol-1", "pol-2"} and bigger.entries == (first, other)


def test_a_guard_of_a_revoked_version_blocks_and_a_guard_that_cannot_read_blocks_too() -> None:
    revoked = withdrawn("pol-1", frozenset({"pol-1"}))
    assert revoked is not None and revoked.allow is False and revoked.reasons == (REVOKED,) and revoked.checks == ()
    assert withdrawn("pol-1", frozenset({"pol-2"})) is None and withdrawn("pol-1", frozenset()) is None
    blind = unreadable()
    assert blind.allow is False and blind.reasons == (UNREADABLE,) and blind.checks == ()


def test_a_verdict_of_a_revoked_version_is_not_accepted_and_any_other_is() -> None:
    assert not accepted(preapproved(version="pol-old"), frozenset({"pol-old"}))
    assert accepted(preapproved(version="pol-old"), frozenset({"pol-other"})) and accepted(preapproved(), frozenset())


# --- the service and the store ----------------------------------------------------------------------------------------------


def test_revoking_is_idempotent_and_the_published_set_is_every_revoked_version() -> None:
    store = InMemoryRevocations()
    service = PolicyRevocations(store, new_clock())
    assert service.revoked() == frozenset()
    assert service.revoke("pol-1", "found_wrong") is True and service.revoke("pol-1", "another") is False
    assert service.revoke("pol-2", "found_wrong") is True
    assert service.revoked() == {"pol-1", "pol-2"} and [r.reason for r in store.all()] == ["found_wrong", "found_wrong"]
    assert store.all()[0].at == new_clock().now()
    for version, reason in (("", "found_wrong"), ("pol-3", "Not A Code")):
        with pytest.raises(ValueError):
            service.revoke(version, reason)
    assert service.revoked() == {"pol-1", "pol-2"}  # a malformed revocation revokes nothing


def test_a_store_that_is_away_raises_from_the_read_so_that_a_commit_cannot_proceed_on_an_empty_set() -> None:
    with pytest.raises(StoreError):
        PolicyRevocations(Broken(), new_clock()).revoked()  # type: ignore[arg-type]


def test_the_service_and_the_fallback_read_are_the_published_protocols() -> None:
    service = PolicyRevocations(InMemoryRevocations(), new_clock())
    reads: tuple[RevokedPolicies, FallbackVerdicts] = (service, PreapprovedFallbacks(InMemoryVerdicts(), service))
    assert reads[0].revoked() == frozenset() and reads[1].verdict_for("fb-1", LINE) is None
    assert contracts.RevokedPolicies is RevokedPolicies and contracts.FallbackVerdicts is FallbackVerdicts


# --- the fallback read -------------------------------------------------------------------------------------------------------


def fallback_rig(*verdicts: Verdict) -> tuple[PreapprovedFallbacks, PolicyRevocations]:
    repo = InMemoryVerdicts()
    for verdict in verdicts:
        repo.append(verdict)
    revocations = PolicyRevocations(InMemoryRevocations(), new_clock())
    return PreapprovedFallbacks(repo, revocations), revocations


def test_a_preapproved_verdict_is_given_bound_to_its_own_text_and_to_no_other() -> None:
    fallbacks, _ = fallback_rig(preapproved())
    ref = fallbacks.verdict_for("fb-1", LINE)
    assert ref == preapproved().ref and ref.kind is VerdictKind.PREAPPROVED  # type: ignore[union-attr]
    assert fallbacks.verdict_for("fb-1", LINE + " ") is None and fallbacks.verdict_for("fb-2", LINE) is None


@pytest.mark.parametrize("verdict", [
    Verdict("fb-1", Direction.OUTPUT, sha256_hex(LINE), "pol-old", VerdictKind.ALLOW, passing_records(), NOW),
    Verdict("fb-1", Direction.OUTPUT, sha256_hex(LINE), "pol-old", VerdictKind.BLOCK, (), NOW, reasons=("check:persona:r",)),
    Verdict("fb-1", Direction.INPUT, sha256_hex(LINE), "pol-old", VerdictKind.ALLOW, (), NOW)])
def test_a_verdict_that_is_not_a_preapproval_is_not_a_fallbacks(verdict: Verdict) -> None:
    fallbacks, _ = fallback_rig(verdict)
    assert fallbacks.verdict_for("fb-1", LINE) is None


def test_a_fallback_made_under_a_revoked_version_is_not_offered_and_one_of_another_version_still_is() -> None:
    fallbacks, revocations = fallback_rig(preapproved("fb-1", version="pol-old"), preapproved("fb-2", "Hello!", "pol-new"))
    assert fallbacks.verdict_for("fb-1", LINE) is not None
    revocations.revoke("pol-old", "found_wrong")
    assert fallbacks.verdict_for("fb-1", LINE) is None
    assert fallbacks.verdict_for("fb-2", "Hello!") is not None


def test_a_store_that_is_away_vouches_for_no_fallback() -> None:
    working = InMemoryVerdicts()
    working.append(preapproved())
    revocations = PolicyRevocations(InMemoryRevocations(), new_clock())
    assert PreapprovedFallbacks(Broken(), revocations).verdict_for("fb-1", LINE) is None  # type: ignore[arg-type]
    assert PreapprovedFallbacks(working, PolicyRevocations(Broken(), new_clock())).verdict_for("fb-1", LINE) is None  # type: ignore[arg-type]


# --- the guard ----------------------------------------------------------------------------------------------------------------


def guard(revocations: object) -> tuple[SafetyGuard, ScriptedClassifier, ScriptedClassifier, InMemoryVerdicts]:
    safety, grounding, repo = ScriptedClassifier(safe()), ScriptedClassifier(grounded()), InMemoryVerdicts()
    built = SafetyGuard(policy=POLICY, input_classifier=ScriptedClassifier(hears()), safety_classifier=safety, grounding_classifier=grounding,
                        verdicts=repo, ids=new_ids("g"), clock=new_clock(), revocations=revocations)  # type: ignore[arg-type]
    return built, safety, grounding, repo


def test_a_guard_of_a_revoked_version_blocks_every_draft_asks_no_model_and_records_the_block() -> None:
    revocations = PolicyRevocations(InMemoryRevocations(), new_clock())
    built, safety, grounding, repo = guard(revocations)
    assert isinstance(built.check_output(LINE, context()), Allow)
    revocations.revoke(POLICY.version, "found_wrong")
    calls = len(safety.calls) + len(grounding.calls)
    verdict = built.check_output(LINE, context())
    assert isinstance(verdict, Block) and verdict.reasons == (REVOKED,) and verdict.ref.policy_version == POLICY.version
    assert len(safety.calls) + len(grounding.calls) == calls and repo.get(verdict.ref.id).kind is VerdictKind.BLOCK  # type: ignore[union-attr]


def test_a_guard_of_another_version_is_not_stopped_by_a_revocation_of_a_different_one() -> None:
    revocations = PolicyRevocations(InMemoryRevocations(), new_clock())
    revocations.revoke("pol-somebody-else", "found_wrong")
    assert isinstance(guard(revocations)[0].check_output(LINE, context()), Allow)


def test_a_guard_that_cannot_read_the_revocations_blocks_and_one_with_none_is_as_before() -> None:
    verdict = guard(PolicyRevocations(Broken(), new_clock()))[0].check_output(LINE, context())  # type: ignore[arg-type]
    assert isinstance(verdict, Block) and verdict.reasons == (UNREADABLE,)
    assert isinstance(guard(None)[0].check_output(LINE, context()), Allow)


def test_the_input_guard_still_runs_under_a_revoked_version_distress_is_never_left_unheard() -> None:
    revocations = PolicyRevocations(InMemoryRevocations(), new_clock())
    revocations.revoke(POLICY.version, "found_wrong")
    from socratic_ai_tutor.shared.learnerdata import Transcript

    verdict = guard(revocations)[0].check_input(Transcript("I want to hurt myself"), context())
    assert type(verdict).__name__ == "Escalate"
