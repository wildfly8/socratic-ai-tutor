"""The verdict as a file: the wire format the release workflow reads (specs/007-evaluation contracts/release-verdict.md, EVL-P1; answers PLT-Q6)."""

from __future__ import annotations

import dataclasses
import json
import secrets
from datetime import timedelta
from typing import Any

import pytest

from socratic_ai_tutor.evaluation.domain.release import (
    WIRE_FLAGS,
    WIRE_FORMAT,
    WIRE_SCHEME,
    CurrentVersions,
    HmacSha256Scheme,
    ReleaseDecision,
    SignedVerdict,
    Verdict,
    WireError,
    check_wire,
    from_wire,
    to_wire,
    to_wire_json,
)
from tests.unit.evaluation.builders import DIGEST, NOW, sha

SCHEME = HmacSha256Scheme(secrets.token_bytes(32))  # a throwaway key, generated for this test run
CURRENT = CurrentVersions("socratic", 3, sha("suite 3"), "rubric", 2, sha("rubric 2"))


def verdict(result: str = "Pass", digest: str = DIGEST, **changes: Any) -> Verdict:
    base = Verdict("run-1", digest, result, "socratic", 3, sha("suite 3"), "rubric", 2, sha("rubric 2"), (sha("judge"),), ("bench-1",), NOW)
    return dataclasses.replace(base, **changes)


def signed(result: str = "Pass", **changes: Any) -> SignedVerdict:
    return SignedVerdict.sign(verdict(result, **changes), SCHEME)


def edited(**changes: Any) -> str:
    data = to_wire(signed())
    for key, value in changes.items():
        if value is ...:
            del data[key]
        else:
            data[key] = value
    return json.dumps(data)


def check(text: str, digest: str = DIGEST, go: bool = True, verifier: HmacSha256Scheme = SCHEME) -> ReleaseDecision:
    return check_wire(text, digest, CURRENT, go, verifier)


def test_the_format_keeps_the_fields_the_platforms_provisional_check_reads_and_names_its_scheme() -> None:
    assert WIRE_FORMAT == "socratic_ai_tutor.release-verdict/1" and WIRE_SCHEME == "hmac-sha256"
    assert WIRE_FLAGS == ("hard_assertions_passed", "rubric_floors_met", "safety_review_signed", "capability_validation_current")
    wire = to_wire(signed())
    assert {"format", "digest", "outcome", "signature", *WIRE_FLAGS} <= set(wire)
    assert (wire["format"], wire["digest"], wire["outcome"], wire["signature_scheme"]) == (WIRE_FORMAT, DIGEST, "Pass", "hmac-sha256")


def test_a_pass_has_every_flag_true_and_a_fail_every_flag_false_and_the_rest_of_what_was_signed_is_there() -> None:
    wire = to_wire(signed())
    assert all(wire[flag] is True for flag in WIRE_FLAGS)
    assert wire["run_id"] == "run-1" and wire["suite"] == ["socratic", 3, sha("suite 3")] and wire["rubric"] == ["rubric", 2, sha("rubric 2")]
    assert wire["judge_config_hashes"] == [sha("judge")] and wire["capability_benchmarks"] == ["bench-1"] and wire["issued_at"] == NOW.isoformat()
    assert wire["signature"] == signed().signature and set(wire) == {
        "format", "digest", "outcome", *WIRE_FLAGS, "run_id", "suite", "rubric", "judge_config_hashes", "capability_benchmarks", "issued_at",
        "signature_scheme", "signature"}
    failing = to_wire(signed("Fail"))
    assert failing["outcome"] == "Fail" and all(failing[flag] is False for flag in WIRE_FLAGS)


def test_the_file_is_canonical_json_so_the_same_verdict_is_the_same_bytes() -> None:
    text = to_wire_json(signed())
    assert text == to_wire_json(signed()) and json.loads(text) == to_wire(signed())
    assert " " not in text.replace(NOW.isoformat(), "") and text == json.dumps(json.loads(text), sort_keys=True, separators=(",", ":"))


@pytest.mark.parametrize("result", ["Pass", "Fail"])
def test_a_verdict_survives_the_file_unchanged(result: str) -> None:
    original = signed(result)
    assert from_wire(to_wire_json(original)) == original
    empty = signed(result, judge_config_hashes=(), capability_benchmarks=())
    assert from_wire(to_wire_json(empty)) == empty


def test_a_valid_file_for_the_digest_is_allowed_and_the_signature_is_the_verifiers_to_check() -> None:
    assert check(to_wire_json(signed())) == ReleaseDecision(True, "ok")
    assert check(to_wire_json(signed()), go=False) == ReleaseDecision(False, "no_owner_go")
    assert check(to_wire_json(signed()), digest="sha256:" + "e" * 64) == ReleaseDecision(False, "no_verdict")
    assert check(to_wire_json(signed()), verifier=HmacSha256Scheme(secrets.token_bytes(32))) == ReleaseDecision(False, "bad_signature")
    assert check(to_wire_json(signed("Fail"))) == ReleaseDecision(False, "not_pass")


def test_a_file_that_was_altered_after_it_was_signed_does_not_verify() -> None:
    fail = to_wire(signed("Fail"))
    forged = {**fail, "outcome": "Pass", **{flag: True for flag in WIRE_FLAGS}}  # a failing verdict turned into a pass, consistently
    assert from_wire(json.dumps(forged)) != WireError("flags_differ")
    assert check(json.dumps(forged)) == ReleaseDecision(False, "bad_signature")
    for change in ({"run_id": "run-2"}, {"suite": ["socratic", 4, sha("suite 3")]}, {"suite": ["socratic", 3, sha("other")]}, {"rubric": ["rubric", 2, sha("x")]},
                   {"judge_config_hashes": []}, {"capability_benchmarks": ["bench-2"]}, {"issued_at": (NOW + timedelta(seconds=1)).isoformat()}):
        assert check(edited(**change)) == ReleaseDecision(False, "bad_signature"), change
    assert check(edited(signature="0" * 64)) == ReleaseDecision(False, "bad_signature")


@pytest.mark.parametrize(("text", "code"), [
    ("", "not_json"), ("{", "not_json"), ("[1]", "not_object"), ("3", "not_object"), ("null", "not_object"), ('"x"', "not_object"),
    (edited(format="socratic_ai_tutor.release-verdict/2"), "bad_format"), (edited(format=...), "bad_format"),
    (edited(signature_scheme="rsa"), "bad_scheme"), (edited(signature_scheme=...), "bad_scheme"),
    (edited(extra="unsigned"), "bad_field"), (edited(run_id=...), "bad_field"), (edited(outcome="Maybe"), "bad_field"), (edited(outcome=...), "bad_field"),
    (edited(signature="XYZ"), "bad_field"), (edited(signature=3), "bad_field"), (edited(signature="A" * 64), "bad_field"),
    (edited(signature="0" * 63), "bad_field"), (edited(signature="0" * 65), "bad_field"),
    (edited(digest=""), "bad_field"), (edited(digest=7), "bad_field"), (edited(run_id=""), "bad_field"), (edited(run_id=7), "bad_field"),
    (edited(suite=["socratic", 3]), "bad_field"), (edited(suite=["socratic", "3", "h"]), "bad_field"), (edited(suite=["socratic", True, "h"]), "bad_field"),
    (edited(suite=["", 3, "h"]), "bad_field"), (edited(suite=["socratic", 3, ""]), "bad_field"), (edited(suite="socratic"), "bad_field"),
    (edited(rubric=["rubric", 2]), "bad_field"), (edited(judge_config_hashes="x"), "bad_field"), (edited(judge_config_hashes=[1]), "bad_field"),
    (edited(judge_config_hashes=[""]), "bad_field"), (edited(capability_benchmarks=[None]), "bad_field"), (edited(capability_benchmarks={}), "bad_field"),
    (edited(issued_at="yesterday"), "bad_field"), (edited(issued_at=5), "bad_field"), (edited(issued_at="2027-01-20T12:00:00"), "bad_field"),
    (edited(hard_assertions_passed=False), "flags_differ"), (edited(rubric_floors_met=1), "flags_differ"),
    (edited(safety_review_signed="true"), "flags_differ"), (edited(capability_validation_current=None), "flags_differ"),
    (edited(capability_validation_current=...), "bad_field"),
])
def test_a_file_that_is_not_a_well_formed_verdict_is_refused_with_a_code_and_never_quoted(text: str, code: str) -> None:
    assert from_wire(text) == WireError(code)
    assert check(text) == ReleaseDecision(False, f"bad_verdict_file:{code}")


def test_the_flags_of_a_fail_must_be_false_and_those_of_a_pass_true() -> None:
    fail = to_wire(signed("Fail"))
    assert from_wire(json.dumps({**fail, "safety_review_signed": True})) == WireError("flags_differ")
    assert isinstance(from_wire(json.dumps(fail)), SignedVerdict)


def test_a_signature_is_checked_only_by_a_verifier_and_a_file_with_a_well_formed_wrong_one_still_parses() -> None:
    parsed = from_wire(edited(signature="0" * 64))
    assert isinstance(parsed, SignedVerdict) and not parsed.verifies(SCHEME)


def test_a_file_that_is_not_text_is_not_json() -> None:
    assert from_wire(None) == WireError("not_json")  # type: ignore[arg-type]
