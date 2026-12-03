"""EVL-P1 (property): the verdict file round-trips and no single change to it is both accepted and different (specs/007-evaluation
contracts/release-verdict.md). The properties of the gate itself are in `test_release_gate.py`; this is the file the release workflow reads."""

from __future__ import annotations

import json
import secrets
from datetime import UTC, datetime, timedelta, timezone

import pytest
from hypothesis import assume, given
from hypothesis import strategies as st

from socratic_ai_tutor.evaluation.domain.release import (
    HmacSha256Scheme,
    SignedVerdict,
    Verdict,
    WireError,
    from_wire,
    to_wire,
    to_wire_json,
)

SCHEME = HmacSha256Scheme(secrets.token_bytes(32))
ids = st.text(alphabet="abcdefghijklmnopqrstuvwxyz0123456789-_:.", min_size=1, max_size=30)
hashes = st.text(alphabet="0123456789abcdef", min_size=64, max_size=64)
moments = st.datetimes(min_value=datetime(2026, 1, 1), max_value=datetime(2040, 1, 1), timezones=st.sampled_from([UTC, timezone(timedelta(hours=9))]))
verdicts = st.builds(Verdict, ids, st.builds(lambda h: f"sha256:{h}", hashes), st.sampled_from(["Pass", "Fail"]), ids, st.integers(0, 10_000), hashes, ids,
                     st.integers(0, 10_000), hashes, st.lists(hashes, max_size=4).map(tuple), st.lists(ids, max_size=4).map(tuple), moments)


@pytest.mark.invariant("EVL-P1", "pt-step")
@given(verdicts)
def test_every_signed_verdict_survives_its_file_and_still_verifies(v: Verdict) -> None:
    signed = SignedVerdict.sign(v, SCHEME)
    back = from_wire(to_wire_json(signed))
    assert back == signed and isinstance(back, SignedVerdict) and back.verifies(SCHEME)


@pytest.mark.invariant("EVL-P1", "pt-step")
@given(verdicts, st.sampled_from(["digest", "outcome", "run_id", "suite", "rubric", "judge_config_hashes", "capability_benchmarks", "issued_at"]), st.data())
def test_a_file_changed_in_any_signed_field_is_refused_or_no_longer_verifies(v: Verdict, field: str, data) -> None:
    wire = to_wire(SignedVerdict.sign(v, SCHEME))
    original = wire[field]
    replacement = {
        "digest": lambda: "sha256:" + data.draw(hashes), "outcome": lambda: "Fail" if original == "Pass" else "Pass", "run_id": lambda: data.draw(ids),
        "suite": lambda: [original[0], original[1] + 1, original[2]], "rubric": lambda: [original[0] + "x", original[1], original[2]],
        "judge_config_hashes": lambda: [*original, data.draw(hashes)], "capability_benchmarks": lambda: [*original, data.draw(ids)],
        "issued_at": lambda: (datetime.fromisoformat(original) + timedelta(seconds=data.draw(st.integers(1, 10_000)))).isoformat(),
    }[field]()
    assume(replacement != original)  # a draw that happens to equal the original changes nothing
    if field == "outcome":  # keep the flags consistent: the change must get past the format and be caught by the signature alone
        for flag in ("hard_assertions_passed", "rubric_floors_met", "safety_review_signed", "capability_validation_current"):
            wire[flag] = replacement == "Pass"
    wire[field] = replacement
    parsed = from_wire(json.dumps(wire))
    assert isinstance(parsed, WireError) or not parsed.verifies(SCHEME)


@pytest.mark.invariant("EVL-P1", "pt-step")
@given(st.text(max_size=200))
def test_no_text_makes_the_decoder_raise(text: str) -> None:
    assert isinstance(from_wire(text), WireError)  # almost never a verdict; always a typed answer
