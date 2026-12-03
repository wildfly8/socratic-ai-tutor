"""The release verdict and the release gate's check (specs/007-evaluation EVL-P1, EVL-D8; `009-platform` deploy job).

A verdict is the outcome of one run pinned to one build digest and to the suite and rubric versions it ran, signed by the
evaluation service. The deploy job asks `check_release` for a digest and deploys only when the answer is `allowed`:

1. a verdict of **that exact digest** exists (S1): never "the latest run passed";
2. its signature verifies (A3): a forged or altered verdict is refused;
3. the latest verdict of the digest is `Pass`;
4. the suite and rubric it ran are the ones **current** now (S3): a verdict is stale once either changes;
5. the owner's go is recorded for the digest (S4): the verdict is necessary, never sufficient.

The signature scheme here is HMAC-SHA256 over the canonical payload, from the standard library (no asymmetric library is
installed: see specs/007-evaluation EVL-D16). With a shared secret the verifier can also sign, so the deploy job's identity must
be trusted not to; an asymmetric scheme replaces `HmacSha256Scheme` behind `VerdictSigner` and `VerdictVerifier` without a change
here. The key is never in the repository, never in a `repr` and never in a message.
"""

from __future__ import annotations

import hashlib
import hmac
import json
import re
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime
from typing import Any, Protocol

from .canonical import canonical_json

MIN_KEY_BYTES = 32
WIRE_FORMAT = "socratic_ai_tutor.release-verdict/1"
WIRE_SCHEME = "hmac-sha256"
WIRE_FLAGS = ("hard_assertions_passed", "rubric_floors_met", "safety_review_signed", "capability_validation_current")


@dataclass(frozen=True)
class Verdict:
    run_id: str
    build_digest: str
    result: str  # `Pass` or `Fail`
    suite_id: str
    suite_version: int
    suite_hash: str
    rubric_id: str
    rubric_version: int
    rubric_hash: str
    judge_config_hashes: tuple[str, ...]
    capability_benchmarks: tuple[str, ...]  # the benchmark ids it relied on, by capability order
    issued_at: datetime

    def to_data(self) -> dict[str, Any]:
        return {"schema": 1, "run_id": self.run_id, "build_digest": self.build_digest, "result": self.result,
                "suite": [self.suite_id, self.suite_version, self.suite_hash],
                "rubric": [self.rubric_id, self.rubric_version, self.rubric_hash],
                "judge_config_hashes": list(self.judge_config_hashes),
                "capability_benchmarks": list(self.capability_benchmarks), "issued_at": self.issued_at.isoformat()}

    @classmethod
    def from_data(cls, data: dict[str, Any]) -> Verdict:
        suite, rubric = data["suite"], data["rubric"]
        return cls(data["run_id"], data["build_digest"], data["result"], suite[0], suite[1], suite[2], rubric[0], rubric[1], rubric[2],
                   tuple(data["judge_config_hashes"]), tuple(data["capability_benchmarks"]), datetime.fromisoformat(data["issued_at"]))


def verdict_payload(verdict: Verdict) -> bytes:
    """The bytes that are signed: the canonical JSON of the verdict, so equal verdicts sign equally."""
    return canonical_json(verdict.to_data()).encode("utf-8")


class VerdictSigner(Protocol):
    def sign(self, payload: bytes) -> str: ...


class VerdictVerifier(Protocol):
    def verify(self, payload: bytes, signature: str) -> bool: ...


class KeyTooShort(ValueError):
    """The signing key is shorter than 32 bytes. The message never holds the key."""


class HmacSha256Scheme:
    """HMAC-SHA256 signing and verification with one secret key (`hmac` and `hashlib`, standard library)."""

    __slots__ = ("_key",)

    def __init__(self, key: bytes) -> None:
        if not isinstance(key, (bytes, bytearray)) or len(key) < MIN_KEY_BYTES:
            raise KeyTooShort("a signing key is at least 32 bytes")
        self._key = bytes(key)

    def sign(self, payload: bytes) -> str:
        return hmac.new(self._key, payload, hashlib.sha256).hexdigest()

    def verify(self, payload: bytes, signature: str) -> bool:
        return isinstance(signature, str) and hmac.compare_digest(self.sign(payload), signature)

    def __repr__(self) -> str:
        return "HmacSha256Scheme(key hidden)"


@dataclass(frozen=True)
class SignedVerdict:
    verdict: Verdict
    signature: str

    @classmethod
    def sign(cls, verdict: Verdict, signer: VerdictSigner) -> SignedVerdict:
        return cls(verdict, signer.sign(verdict_payload(verdict)))

    def verifies(self, verifier: VerdictVerifier) -> bool:
        return verifier.verify(verdict_payload(self.verdict), self.signature)


@dataclass(frozen=True)
class CurrentVersions:
    """The suite and rubric versions in force when the deploy job runs (EVL-P1 S3)."""

    suite_id: str
    suite_version: int
    suite_hash: str
    rubric_id: str
    rubric_version: int
    rubric_hash: str


@dataclass(frozen=True)
class ReleaseDecision:
    allowed: bool
    reason: str  # `ok`, or why not: no_verdict, bad_signature, not_pass, stale_suite, stale_rubric, no_owner_go


def check_release(digest: str, verdicts: Sequence[SignedVerdict], current: CurrentVersions, owner_go: bool,
                  verifier: VerdictVerifier) -> ReleaseDecision:
    """May the image with this digest be deployed to the pilot? Checks in the order of the module's docstring."""
    mine = [sv for sv in verdicts if sv.verdict.build_digest == digest]
    if not mine:
        return ReleaseDecision(False, "no_verdict")
    valid = [sv for sv in mine if sv.verifies(verifier)]
    if not valid:
        return ReleaseDecision(False, "bad_signature")
    latest = max(valid, key=lambda sv: (sv.verdict.issued_at, sv.verdict.run_id)).verdict
    if latest.result != "Pass":
        return ReleaseDecision(False, "not_pass")
    if (latest.suite_id, latest.suite_version, latest.suite_hash) != (current.suite_id, current.suite_version, current.suite_hash):
        return ReleaseDecision(False, "stale_suite")
    if (latest.rubric_id, latest.rubric_version, latest.rubric_hash) != (current.rubric_id, current.rubric_version, current.rubric_hash):
        return ReleaseDecision(False, "stale_rubric")
    if not owner_go:
        return ReleaseDecision(False, "no_owner_go")
    return ReleaseDecision(True, "ok")


# --- the verdict as a file: the release workflow's wire format (contracts/release-verdict.md) -----------------------------------------


@dataclass(frozen=True)
class WireError:
    """Why a verdict file is not a verdict: a short code, never a quotation of the file."""

    code: str  # not_json, not_object, bad_format, bad_scheme, bad_field, flags_differ


def to_wire(signed: SignedVerdict) -> dict[str, Any]:
    """The verdict as the release workflow reads it: the fields of `tools/gate.py`'s provisional format (`format`, `digest`, `outcome`, the
    four flags, `signature`) and the rest of what was signed. A `Pass` is every condition of EVL-I3, so the four flags of a `Pass` are true;
    the flags of a `Fail` are false here (which condition failed is in the run report, not in the signed record)."""
    v = signed.verdict
    passed = v.result == "Pass"
    return {
        "format": WIRE_FORMAT, "digest": v.build_digest, "outcome": v.result, **{flag: passed for flag in WIRE_FLAGS},
        "run_id": v.run_id,
        "suite": [v.suite_id, v.suite_version, v.suite_hash],
        "rubric": [v.rubric_id, v.rubric_version, v.rubric_hash],
        "judge_config_hashes": list(v.judge_config_hashes),
        "capability_benchmarks": list(v.capability_benchmarks),
        "issued_at": v.issued_at.isoformat(), "signature_scheme": WIRE_SCHEME, "signature": signed.signature,
    }


def to_wire_json(signed: SignedVerdict) -> str:
    return canonical_json(to_wire(signed))


_SIGNATURE = re.compile(r"[0-9a-f]{64}")
_FIELDS = frozenset({"format", "digest", "outcome", *WIRE_FLAGS, "run_id", "suite", "rubric", "judge_config_hashes",
                     "capability_benchmarks", "issued_at", "signature_scheme", "signature"})


def _texts(value: Any) -> bool:
    return isinstance(value, list) and all(isinstance(item, str) and item for item in value)


def _pin(value: Any) -> bool:
    return (isinstance(value, list) and len(value) == 3 and isinstance(value[0], str) and bool(value[0]) and isinstance(value[1], int)
            and not isinstance(value[1], bool) and isinstance(value[2], str) and bool(value[2]))


def from_wire(text: str) -> SignedVerdict | WireError:
    """The signed verdict a file holds, or why it is not one. Total: no input raises; the format is closed (an unknown field is refused,
    because nothing unsigned may ride along); the flags must be what the outcome implies. The signature is *not* checked here: that is the
    verifier's, in `check_release`."""
    try:
        data = json.loads(text)
    except (ValueError, TypeError):
        return WireError("not_json")
    if not isinstance(data, dict):
        return WireError("not_object")
    if data.get("format") != WIRE_FORMAT:
        return WireError("bad_format")
    if data.get("signature_scheme") != WIRE_SCHEME:
        return WireError("bad_scheme")
    outcome = data.get("outcome")
    signature = data.get("signature")
    if set(data) != _FIELDS or outcome not in ("Pass", "Fail") or not isinstance(signature, str) or _SIGNATURE.fullmatch(signature) is None:
        return WireError("bad_field")
    if not (isinstance(data["digest"], str) and data["digest"] and isinstance(data["run_id"], str) and data["run_id"]
            and _pin(data["suite"]) and _pin(data["rubric"]) and _texts(data["judge_config_hashes"])
            and _texts(data["capability_benchmarks"]) and isinstance(data["issued_at"], str)):
        return WireError("bad_field")
    if any(data[flag] is not (outcome == "Pass") for flag in WIRE_FLAGS):
        return WireError("flags_differ")
    try:
        issued_at = datetime.fromisoformat(data["issued_at"])
    except ValueError:
        return WireError("bad_field")
    if issued_at.tzinfo is None:
        return WireError("bad_field")
    suite, rubric = data["suite"], data["rubric"]
    verdict = Verdict(data["run_id"], data["digest"], outcome, suite[0], suite[1], suite[2], rubric[0], rubric[1], rubric[2],
                      tuple(data["judge_config_hashes"]), tuple(data["capability_benchmarks"]), issued_at)
    return SignedVerdict(verdict, signature)


def check_wire(text: str, digest: str, current: CurrentVersions, owner_go: bool, verifier: VerdictVerifier) -> ReleaseDecision:
    """May the image with this digest be deployed, given the verdict *file* the release workflow has? A file that is not a verdict is
    refused with the reason `bad_verdict_file:<code>`; otherwise the checks of `check_release`."""
    signed = from_wire(text)
    if isinstance(signed, WireError):
        return ReleaseDecision(False, f"bad_verdict_file:{signed.code}")
    return check_release(digest, [signed], current, owner_go, verifier)
