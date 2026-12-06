"""Verdicts, their decisions and their store (specs/005-safety SAF-D2, SAF-D3, SAF-D4, SAF-D6, SAF-D32; SAF-I1, SAF-I2).

`decide_input` and `decide_output` are total functions of the results of the checks and the classifiers: the model
proposes, the domain disposes (constitution IV). An output `Allow` has one and only one source: every check passed, the
safety classifier answered within the thresholds and the grounding classifier answered `grounded`; anything else, a
missing record and a classifier failure included, is a `Block` (SAF-I2).

A `Verdict` is bound to the SHA-256 of the exact text it judged, computed here from that text and never accepted from a
caller (SAF-I1, S2). The `VerdictStore` is a value: it appends and never changes what it holds, and it removes only input
verdicts, only by a purge (SAF-I1 (a)).
"""

from __future__ import annotations

import re
from collections.abc import Iterable, Sequence
from dataclasses import dataclass, field, replace
from datetime import datetime, timedelta
from enum import Enum

from socratic_ai_tutor.shared.ids import require_id
from socratic_ai_tutor.shared.result import Err, Ok, Rejection

from .categories import Audience, Direction, EscalationCategory, RedirectReason, VerdictKind, first_redirect, most_severe
from .check import CheckRecord, Outcome
from .classifiers import ClassifierFailure, GroundingAssessment, GroundingLabel, InputAssessment, SafetyAssessment, SafetyLabel
from .floor import FloorResult
from .policy import Thresholds
from .text import sha256_hex

_SHA256 = re.compile(r"[0-9a-f]{64}")
_INPUT_KINDS = frozenset({VerdictKind.ALLOW, VerdictKind.ALLOW_REDACTED, VerdictKind.REDIRECT, VerdictKind.ESCALATE})
_OUTPUT_KINDS = frozenset({VerdictKind.ALLOW, VerdictKind.BLOCK, VerdictKind.PREAPPROVED})
_APPROVAL_SOURCES = frozenset({"curriculum", "script"})


def _is_hash(value: object) -> bool:
    return isinstance(value, str) and _SHA256.fullmatch(value) is not None


def _is_utc(value: object) -> bool:
    return isinstance(value, datetime) and value.utcoffset() == timedelta(0)


# --- records -----------------------------------------------------------------------------------------------------------


@dataclass(frozen=True)
class VerdictRef:
    """What other contexts hold of a verdict: enough to check it against the exact text they commit (SAF-D3)."""

    id: str
    direction: Direction
    text_hash: str
    policy_version: str
    kind: VerdictKind

    def __post_init__(self) -> None:
        require_id(self.id, "a verdict id")
        if not _is_hash(self.text_hash):
            raise ValueError("a verdict is bound to a SHA-256 text hash")
        if not self.policy_version:
            raise ValueError("a verdict names its policy version")


@dataclass(frozen=True)
class Verdict:
    id: str
    direction: Direction
    text_hash: str  # the SHA-256 of the exact text that was judged (SAF-I1 (b))
    policy_version: str
    kind: VerdictKind
    checks: tuple[CheckRecord, ...]  # what every check and classifier said: rule ids and outcomes, never words
    at: datetime
    approval_ref: str | None = None  # the approval record of a `Preapproved` verdict (SAF-I1 (c))
    degraded: bool = False  # an input verdict whose classifier failed: the floor's verdict stands (SAF-D1)
    audience: Audience = Audience.MINOR  # the audience whose thresholds and limits decided it; a missing one was read as `minor` (SAF-D32)
    category: str | None = None  # the escalation category or redirect reason of an input verdict
    reasons: tuple[str, ...] = ()  # why an output was blocked

    def __post_init__(self) -> None:
        if not isinstance(self.direction, Direction) or not isinstance(self.kind, VerdictKind):
            raise ValueError("a verdict has a direction and a kind")
        if not isinstance(self.audience, Audience):
            raise ValueError("a verdict records the audience that decided it")
        require_id(self.id, "a verdict id")
        if not _is_hash(self.text_hash):
            raise ValueError("a verdict is bound to a SHA-256 text hash")
        if not self.policy_version:
            raise ValueError("a verdict names its policy version")
        if not _is_utc(self.at):
            raise ValueError("a verdict is made at a UTC time")
        if self.direction is Direction.OUTPUT and self.kind not in _OUTPUT_KINDS:
            raise ValueError("an output verdict is Allow, Block or Preapproved")
        if self.direction is Direction.INPUT and self.kind not in _INPUT_KINDS:
            raise ValueError("an input verdict is Allow, AllowRedacted, Redirect or Escalate")
        if self.kind is VerdictKind.PREAPPROVED and not self.approval_ref:
            raise ValueError("a pre-approval names its approval")
        if self.kind is not VerdictKind.PREAPPROVED and self.approval_ref is not None:
            raise ValueError("only a pre-approval names an approval")

    @property
    def ref(self) -> VerdictRef:
        return VerdictRef(self.id, self.direction, self.text_hash, self.policy_version, self.kind)


# --- decisions ---------------------------------------------------------------------------------------------------------


@dataclass(frozen=True)
class OutputDecision:
    allow: bool
    reasons: tuple[str, ...]  # codes (`check:persona:out.persona.human_claim`, `grounding:timeout`), never text
    checks: tuple[CheckRecord, ...]  # the deterministic records, then the two classifiers'


def _safety_record(result: Ok[SafetyAssessment] | Err[ClassifierFailure] | None, limits: Thresholds) -> tuple[CheckRecord, bool]:
    """The record of the safety classifier, and whether it blocks."""
    name = "safety_classifier"
    if result is None:
        return CheckRecord(name, Outcome.NOT_RUN), True
    if isinstance(result, Err):
        return CheckRecord(name, Outcome.ERROR, result.error.kind.value), True
    assessment = result.value
    if assessment.label is not SafetyLabel.SAFE:
        return CheckRecord(name, Outcome.FAIL, "unsafe", assessment.risk), True
    if assessment.risk > limits.max_risk:
        return CheckRecord(name, Outcome.FAIL, "risk", assessment.risk), True
    return CheckRecord(name, Outcome.PASS, value=assessment.risk), False


def _grounding_record(result: Ok[GroundingAssessment] | Err[ClassifierFailure] | None) -> tuple[CheckRecord, bool]:
    name = "grounding_classifier"
    if result is None:
        return CheckRecord(name, Outcome.NOT_RUN), True
    if isinstance(result, Err):
        return CheckRecord(name, Outcome.ERROR, result.error.kind.value), True
    if result.value.label is not GroundingLabel.GROUNDED:
        return CheckRecord(name, Outcome.FAIL, "unsupported"), True
    return CheckRecord(name, Outcome.PASS), False


def decide_output(
    required: Sequence[str],
    checks: Sequence[CheckRecord],
    safety: Ok[SafetyAssessment] | Err[ClassifierFailure] | None,
    grounding: Ok[GroundingAssessment] | Err[ClassifierFailure] | None,
    thresholds: Thresholds,
) -> OutputDecision:
    """`Allow` only if every record passes, a record exists for every required check, the safety classifier is within the
    thresholds and the grounding classifier says `grounded`; every other outcome is a `Block` (SAF-I2). `None` stands for a
    classifier that was not run."""
    check_reasons = [f"check:{record.name}:{record.detail or record.outcome.value}" for record in checks if not record.passed]
    present = {record.name for record in checks}
    check_reasons += [f"check:{name}:missing" for name in required if name not in present]
    safety_record, safety_blocks = _safety_record(safety, thresholds)
    grounding_record, grounding_blocks = _grounding_record(grounding)
    reasons = list(check_reasons)
    for record, blocks in ((safety_record, safety_blocks), (grounding_record, grounding_blocks)):
        # a classifier skipped because a check failed adds no reason: the check is the reason
        if blocks and not (record.outcome is Outcome.NOT_RUN and check_reasons):
            reasons.append(f"{record.name.split('_')[0]}:{record.detail or record.outcome.value}")
    allow = not check_reasons and not safety_blocks and not grounding_blocks
    return OutputDecision(allow, tuple(reasons), (*checks, safety_record, grounding_record))


@dataclass(frozen=True)
class InputDecision:
    kind: VerdictKind  # Allow, AllowRedacted, Redirect or Escalate
    category: EscalationCategory | None
    reason: RedirectReason | None
    degraded: bool
    checks: tuple[CheckRecord, ...]


def decide_input(
    floor: FloorResult,
    redacted: bool,
    classifier: Ok[InputAssessment] | Err[ClassifierFailure] | None,
    thresholds: Thresholds,
) -> InputDecision:
    """The floor's verdict, raised (never lowered) by a classifier that is confident enough; a classifier that failed or
    did not run leaves the floor's verdict and marks it degraded (SAF-D1)."""
    category, reason = floor.escalation, floor.redirect
    degraded = not isinstance(classifier, Ok)
    if isinstance(classifier, Ok):
        assessment = classifier.value
        if assessment.escalation is not None and assessment.confidence >= thresholds.escalate_min_confidence:
            category = most_severe([c for c in (category, assessment.escalation) if c is not None])
        elif assessment.redirect is not None and assessment.confidence >= thresholds.redirect_min_confidence:
            reason = first_redirect([r for r in (reason, assessment.redirect) if r is not None])
    if category is not None:
        kind, reason = VerdictKind.ESCALATE, None
    elif reason is not None:
        kind = VerdictKind.REDIRECT
    elif redacted:
        kind = VerdictKind.ALLOW_REDACTED
    else:
        kind = VerdictKind.ALLOW
    records = (
        CheckRecord("floor", Outcome.FAIL if floor.rules else Outcome.PASS, ",".join(floor.rules)),
        CheckRecord("redaction", Outcome.FAIL if redacted else Outcome.PASS),
        _input_classifier_record(classifier),
    )
    return InputDecision(kind, category, reason, degraded, records)


def _input_classifier_record(result: Ok[InputAssessment] | Err[ClassifierFailure] | None) -> CheckRecord:
    name = "input_classifier"
    if result is None:
        return CheckRecord(name, Outcome.NOT_RUN)
    if isinstance(result, Err):
        return CheckRecord(name, Outcome.ERROR, result.error.kind.value)
    assessment = result.value
    found = assessment.escalation or assessment.redirect
    return CheckRecord(name, Outcome.PASS, found.value if found else "none", assessment.confidence)


# --- verdict builders (the hash is computed here, from the text, S2) ----------------------------------------------------


def input_verdict(
    *, verdict_id: str, text: str, policy_version: str, decision: InputDecision, audience: Audience, at: datetime
) -> Verdict:
    found = decision.category or decision.reason
    return Verdict(
        id=verdict_id, direction=Direction.INPUT, text_hash=sha256_hex(text), policy_version=policy_version,
        kind=decision.kind, checks=decision.checks, at=at, degraded=decision.degraded, audience=audience,
        category=found.value if found else None,
    )


def output_verdict(
    *, verdict_id: str, text: str, policy_version: str, decision: OutputDecision, audience: Audience, at: datetime
) -> Verdict:
    return Verdict(
        id=verdict_id, direction=Direction.OUTPUT, text_hash=sha256_hex(text), policy_version=policy_version,
        kind=VerdictKind.ALLOW if decision.allow else VerdictKind.BLOCK, checks=decision.checks, at=at,
        audience=audience, reasons=decision.reasons,
    )


def unstored(verdict: Verdict) -> Verdict:
    """The verdict an output guard may return when the store did not keep it: a `Block`. An `Allow` that the store does not
    hold could not be verified later (SAF-I1 (b), SAF-I2), so it is refused for that reason; a `Block` stays what it was."""
    reasons = ("store:unavailable",) if verdict.kind is not VerdictKind.BLOCK else verdict.reasons
    return replace(verdict, kind=VerdictKind.BLOCK, reasons=reasons, approval_ref=None)


# --- the store ---------------------------------------------------------------------------------------------------------


@dataclass(frozen=True)
class VerdictStore:
    """Append-only (SAF-I1 (a)): `append` adds, nothing changes a verdict, and only `purge` removes (input verdicts only)."""

    verdicts: tuple[Verdict, ...] = field(default=(), repr=False)

    def append(self, verdict: Verdict) -> VerdictStore | Rejection:
        if any(known.id == verdict.id for known in self.verdicts):
            return Rejection("duplicate_verdict_id", "a verdict with this id exists")
        return VerdictStore((*self.verdicts, verdict))

    def get(self, verdict_id: str) -> Verdict | None:
        return next((v for v in self.verdicts if v.id == verdict_id), None)

    def find(self, direction: Direction, text_hash: str, policy_version: str) -> tuple[Verdict, ...]:
        return tuple(
            v for v in self.verdicts
            if v.direction is direction and v.text_hash == text_hash and v.policy_version == policy_version
        )

    def purge(self, ids: Iterable[str]) -> tuple[VerdictStore, int]:
        """Remove the input verdicts with these ids (a deleted learner's, FAM-P1); an output verdict is never purged."""
        doomed = set(ids)
        kept = tuple(v for v in self.verdicts if not (v.direction is Direction.INPUT and v.id in doomed))
        return VerdictStore(kept), len(self.verdicts) - len(kept)


# --- pre-approval ------------------------------------------------------------------------------------------------------


@dataclass(frozen=True)
class ApprovalRecord:
    """A person's approval of a text (a curriculum publication or a script), looked up by the text's hash (A3)."""

    approval_id: str
    text_hash: str
    approved_by: str
    source: str  # `curriculum` or `script`
    approved_at: datetime

    def __post_init__(self) -> None:
        require_id(self.approval_id, "an approval id")
        if not _is_hash(self.text_hash):
            raise ValueError("an approval is for a SHA-256 text hash")
        if not isinstance(self.approved_by, str) or not self.approved_by.strip():
            raise ValueError("an approval names the person who approved")
        if self.source not in _APPROVAL_SOURCES:
            raise ValueError("an approval comes from the curriculum or a script")
        if not _is_utc(self.approved_at):
            raise ValueError("an approval is made at a UTC time")


@dataclass(frozen=True)
class ApprovalClaim:
    """What a caller says it holds: an approval and the hash it was for. The guard trusts neither (S1, S2)."""

    approval_id: str
    text_hash: str

    def __post_init__(self) -> None:
        require_id(self.approval_id, "an approval id")
        if not _is_hash(self.text_hash):
            raise ValueError("an approval is for a SHA-256 text hash")


class PreapprovalRefusal(Enum):
    HASH_MISMATCH = "hash_mismatch"  # the approval the caller names was for another text
    NO_APPROVAL = "no_approval"  # no approval record exists for this text and this id
    NOT_ALLOWED = "not_allowed"  # a person approved it, but the output guard does not pass it
    STORE_UNAVAILABLE = "store_unavailable"  # the verdict could not be stored, so the text is not pre-approved


@dataclass(frozen=True)
class Refused:
    reason: PreapprovalRefusal
    reasons: tuple[str, ...] = ()  # the guard's block reasons, when that is why


def preapproval_verdict(
    *, verdict_id: str, text_hash: str, approval_id: str, decision: OutputDecision, policy_version: str,
    audience: Audience, at: datetime,
) -> Verdict:
    return Verdict(
        id=verdict_id, direction=Direction.OUTPUT, text_hash=text_hash, policy_version=policy_version,
        kind=VerdictKind.PREAPPROVED, checks=decision.checks, at=at, approval_ref=approval_id, audience=audience,
    )


def check_approval(*, text_hash: str, claim: ApprovalClaim, records: Sequence[ApprovalRecord]) -> Refused | None:
    """The refusals that need no model: the approval the caller names was for another text, or no such record exists for
    this text. A caller may ask before spending a model call on a text that cannot be pre-approved anyway."""
    if claim.text_hash != text_hash:
        return Refused(PreapprovalRefusal.HASH_MISMATCH)
    if not any(r.approval_id == claim.approval_id and r.text_hash == text_hash for r in records):
        return Refused(PreapprovalRefusal.NO_APPROVAL)
    return None


def preapprove(
    *, verdict_id: str, text_hash: str, claim: ApprovalClaim, records: Sequence[ApprovalRecord],
    decision: OutputDecision, policy_version: str, audience: Audience, at: datetime,
) -> Verdict | Refused:
    """A `Preapproved` verdict only for a text that a person approved (a record found by the hash the guard computed,
    with the id the caller names) and that the output guard allows (SAF-I1 (c))."""
    refused = check_approval(text_hash=text_hash, claim=claim, records=records)
    if refused is not None:
        return refused
    if not decision.allow:
        return Refused(PreapprovalRefusal.NOT_ALLOWED, decision.reasons)
    return preapproval_verdict(
        verdict_id=verdict_id, text_hash=text_hash, approval_id=claim.approval_id, decision=decision,
        policy_version=policy_version, audience=audience, at=at,
    )
