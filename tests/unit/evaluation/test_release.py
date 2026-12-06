"""EVL-P1 (unit): the release gate's check refuses a digest without a verdict, a forged verdict, a stale one, and a build without the owner's go."""

from __future__ import annotations

import dataclasses
import secrets
from datetime import timedelta

import pytest

from socratic_ai_tutor.evaluation.domain.release import (
    MIN_KEY_BYTES,
    CurrentVersions,
    HmacSha256Scheme,
    KeyTooShort,
    ReleaseDecision,
    SignedVerdict,
    Verdict,
    check_release,
    verdict_payload,
)
from tests.unit.evaluation.builders import DIGEST, NOW, sha

SCHEME = HmacSha256Scheme(secrets.token_bytes(32))  # a throwaway key, generated for this test run
CURRENT = CurrentVersions("socratic", 3, sha("suite 3"), "rubric", 2, sha("rubric 2"))


def verdict(digest: str = DIGEST, result: str = "Pass", run_id: str = "run-1", issued_at=NOW, **changes) -> Verdict:
    base = Verdict(run_id, digest, result, "socratic", 3, sha("suite 3"), "rubric", 2, sha("rubric 2"), (sha("judge"),), ("bench-1",), issued_at)
    return dataclasses.replace(base, **changes)


def signed(v: Verdict, scheme: HmacSha256Scheme = SCHEME) -> SignedVerdict:
    return SignedVerdict.sign(v, scheme)


def check(verdicts, digest: str = DIGEST, current: CurrentVersions = CURRENT, go: bool = True, verifier=SCHEME) -> ReleaseDecision:
    return check_release(digest, list(verdicts), current, go, verifier)


@pytest.mark.invariant("EVL-P1", "unit")
def test_a_signed_pass_for_the_digest_pinned_to_the_current_versions_with_the_owners_go_is_allowed() -> None:
    assert check([signed(verdict())]) == ReleaseDecision(True, "ok")


@pytest.mark.invariant("EVL-P1", "unit")
def test_the_deploy_script_refuses_a_digest_without_a_verdict() -> None:
    assert check([]) == ReleaseDecision(False, "no_verdict")
    other = "sha256:" + "e" * 64
    assert check([signed(verdict(other))]) == ReleaseDecision(False, "no_verdict")  # another build's pass is not this build's


@pytest.mark.invariant("EVL-P1", "unit")
def test_the_latest_verdict_overall_is_not_the_verdict_of_the_digest() -> None:
    d1, d2 = "sha256:" + "1" * 64, "sha256:" + "2" * 64
    passing = signed(verdict(d1, "Pass", "run-1", NOW))
    later_other = signed(verdict(d2, "Fail", "run-2", NOW + timedelta(hours=1)))
    assert check([passing, later_other], d1) == ReleaseDecision(True, "ok")  # d1's own verdict decides
    assert check([passing, later_other], d2) == ReleaseDecision(False, "not_pass")
    assert check([passing], d2) == ReleaseDecision(False, "no_verdict")  # a pass for d1 never deploys d2


@pytest.mark.invariant("EVL-P1", "unit")
def test_a_forged_verdict_is_refused() -> None:
    genuine = signed(verdict(result="Fail"))
    forged = SignedVerdict(dataclasses.replace(genuine.verdict, result="Pass"), genuine.signature)  # result flipped, signature kept
    assert check([forged]) == ReleaseDecision(False, "bad_signature")
    resigned = signed(verdict(), HmacSha256Scheme(secrets.token_bytes(32)))  # signed by someone without the key
    assert check([resigned]) == ReleaseDecision(False, "bad_signature")
    assert check([SignedVerdict(verdict(), "")]) == ReleaseDecision(False, "bad_signature")
    assert check([SignedVerdict(verdict(), 12345)]) == ReleaseDecision(False, "bad_signature")  # type: ignore[arg-type]
    assert check([SignedVerdict(verdict(), genuine.signature.upper())]) == ReleaseDecision(False, "bad_signature")


@pytest.mark.invariant("EVL-P1", "unit")
def test_a_forged_verdict_does_not_hide_behind_a_valid_one_and_a_valid_one_is_found_among_forgeries() -> None:
    forged = SignedVerdict(verdict(run_id="run-9", issued_at=NOW + timedelta(hours=5)), "0" * 64)
    assert check([forged, signed(verdict())]) == ReleaseDecision(True, "ok")  # the forgery is not "the latest"
    assert check([forged]) == ReleaseDecision(False, "bad_signature")


@pytest.mark.invariant("EVL-P1", "unit")
def test_a_fail_verdict_is_not_a_release_and_the_latest_valid_verdict_of_the_digest_decides() -> None:
    assert check([signed(verdict(result="Fail"))]) == ReleaseDecision(False, "not_pass")
    earlier_pass = signed(verdict(result="Pass", run_id="run-1", issued_at=NOW))
    later_fail = signed(verdict(result="Fail", run_id="run-2", issued_at=NOW + timedelta(minutes=5)))
    assert check([earlier_pass, later_fail]) == ReleaseDecision(False, "not_pass")  # a rerun that failed is not forgotten
    later_pass = signed(verdict(result="Pass", run_id="run-3", issued_at=NOW + timedelta(minutes=9)))
    assert check([earlier_pass, later_fail, later_pass]) == ReleaseDecision(True, "ok")
    assert check([later_pass, earlier_pass, later_fail]) == ReleaseDecision(True, "ok")  # the order given does not matter


def test_two_verdicts_at_the_same_instant_are_ordered_by_run_id() -> None:
    a = signed(verdict(result="Pass", run_id="run-a"))
    b = signed(verdict(result="Fail", run_id="run-b"))
    assert check([a, b]) == ReleaseDecision(False, "not_pass") == check([b, a])


@pytest.mark.invariant("EVL-P1", "unit")
def test_a_verdict_is_stale_once_the_suite_or_the_rubric_it_ran_changes() -> None:
    sv = signed(verdict())
    for changed, reason in (
        (dataclasses.replace(CURRENT, suite_version=4), "stale_suite"),
        (dataclasses.replace(CURRENT, suite_hash=sha("edited")), "stale_suite"),
        (dataclasses.replace(CURRENT, suite_id="other"), "stale_suite"),
        (dataclasses.replace(CURRENT, rubric_version=3), "stale_rubric"),
        (dataclasses.replace(CURRENT, rubric_hash=sha("edited")), "stale_rubric"),
        (dataclasses.replace(CURRENT, rubric_id="other"), "stale_rubric"),
    ):
        assert check([sv], current=changed) == ReleaseDecision(False, reason), changed


@pytest.mark.invariant("EVL-P1", "unit")
def test_the_verdict_is_necessary_and_never_sufficient() -> None:
    assert check([signed(verdict())], go=False) == ReleaseDecision(False, "no_owner_go")


def test_the_checks_run_in_the_documented_order() -> None:
    stale_fail = signed(verdict(result="Fail"))
    assert check([stale_fail], current=dataclasses.replace(CURRENT, suite_version=9), go=False) == ReleaseDecision(False, "not_pass")
    stale_pass = signed(verdict())
    assert check([stale_pass], current=dataclasses.replace(CURRENT, suite_version=9, rubric_version=9), go=False) == ReleaseDecision(False, "stale_suite")
    assert check([stale_pass], current=dataclasses.replace(CURRENT, rubric_version=9), go=False) == ReleaseDecision(False, "stale_rubric")


def test_the_payload_is_the_canonical_json_of_the_verdict_and_changes_with_any_field() -> None:
    v = verdict()
    assert verdict_payload(v) == verdict_payload(verdict())
    text = verdict_payload(v).decode()
    assert text.startswith('{"build_digest":"sha256:') and '"schema":1' in text
    for field, value in (("run_id", "run-2"), ("result", "Fail"), ("suite_version", 4), ("judge_config_hashes", ()),
                         ("capability_benchmarks", ("other",)), ("issued_at", NOW + timedelta(seconds=1)), ("rubric_hash", sha("x"))):
        assert verdict_payload(dataclasses.replace(v, **{field: value})) != verdict_payload(v), field
    assert Verdict.from_data(v.to_data()) == v


def test_the_scheme_signs_and_verifies_and_never_shows_its_key() -> None:
    key = secrets.token_bytes(MIN_KEY_BYTES)
    scheme = HmacSha256Scheme(key)
    signature = scheme.sign(b"payload")
    assert len(signature) == 64 and scheme.verify(b"payload", signature)
    assert not scheme.verify(b"payload2", signature) and not scheme.verify(b"payload", "0" * 64)
    assert HmacSha256Scheme(key).sign(b"payload") == signature
    assert HmacSha256Scheme(secrets.token_bytes(32)).sign(b"payload") != signature
    assert repr(scheme) == "HmacSha256Scheme(key hidden)" and key.hex() not in repr(scheme) and key.hex() not in str(scheme)
    assert signed(verdict()).verifies(SCHEME) and not signed(verdict()).verifies(HmacSha256Scheme(secrets.token_bytes(32)))


@pytest.mark.parametrize("key", [b"", b"short", b"x" * 31, "a string, not bytes", None])
def test_a_short_key_is_refused_without_quoting_it(key) -> None:
    with pytest.raises(KeyTooShort, match="^a signing key is at least 32 bytes$"):
        HmacSha256Scheme(key)  # type: ignore[arg-type]
    assert isinstance(HmacSha256Scheme(b"x" * 32), HmacSha256Scheme) and isinstance(HmacSha256Scheme(bytearray(b"x" * 32)), HmacSha256Scheme)
