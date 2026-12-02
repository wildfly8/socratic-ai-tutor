"""The input and output guards (specs/005-safety FR-SAF-1, FR-SAF-2, FR-SAF-3, FR-SAF-4; SAF-D1, SAF-D2, SAF-D3, SAF-D11).

The input guard runs the local floor and the redaction on every transcript, then the classifier on the redacted words
(nothing personal leaves the service); a classifier that fails leaves the floor's verdict, marked degraded. The output guard
runs every deterministic check, then the safety classifier and the grounding classifier, and allows only when all pass:
a timeout, an error, a refusal, a malformed answer and an unsupported claim are each a `Block` (SAF-I2). Every verdict is
stored, bound to its text and policy; an output `Allow` is returned only once its verdict is stored.

Models propose; the domain disposes: each classifier's answer is parsed by the domain, never trusted (constitution IV).
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import replace
from typing import TypeVar

from arkacademy.shared.childdata import RedactedText, Transcript
from arkacademy.shared.clock import Clock
from arkacademy.shared.ids import IdGenerator
from arkacademy.shared.result import Err

from ..contracts import Allow, AllowRedacted, Block, Escalate, GuardContext, InputVerdict, OutputVerdict, Redirect
from ..domain.categories import VerdictKind
from ..domain.check import CheckContext, RoomRules
from ..domain.classifiers import (
    ClassifierFailure,
    ClassifierResult,
    FailureKind,
    GroundingAssessment,
    SafetyAssessment,
    failure,
    parse_grounding_reply,
    parse_input_reply,
    parse_safety_reply,
)
from ..domain.floor import floor_input
from ..domain.output_checks import CHECK_NAMES, ROOM_CHECK_NAMES, ROOM_CHECKS, run_checks
from ..domain.policy import GuardPolicy
from ..domain.redaction import redact
from ..domain.verdict import (
    InputDecision,
    OutputDecision,
    Verdict,
    decide_input,
    decide_output,
    input_verdict,
    output_verdict,
    unstored,
)
from .ports import (
    DEFAULT_TIMEOUTS,
    ClassifierReply,
    GroundingClassifier,
    InputClassifier,
    RawReply,
    SafetyClassifier,
    Timeouts,
    VerdictRepository,
)

MAX_TEXT_CHARS = 2000  # what a `RedactedText` holds

T = TypeVar("T")


def _ask(
    classify: Callable[..., ClassifierReply],
    parse: Callable[[object], ClassifierResult[T]],
    text: object,
    ctx: GuardContext,
    timeout_s: float,
) -> ClassifierResult[T]:
    """Ask a classifier port and parse its answer. Never raises: no permit, a failure, an exception and a reply that is not
    one are each a typed failure, and a reply is untrusted until the domain has parsed it."""
    if ctx.permit is None:
        return failure(FailureKind.NOT_PERMITTED)  # no consent in force reaches this processor: nothing is sent
    try:
        answer = classify(text, ctx, timeout_s=timeout_s, permit=ctx.permit)
    except Exception:  # noqa: BLE001  (a typed failure at the boundary: a classifier that raises blocks the draft, SAF-I2)
        return failure(FailureKind.ERROR)
    if isinstance(answer, ClassifierFailure):
        return Err(answer)
    if isinstance(answer, RawReply):
        return parse(answer.payload)
    return failure(FailureKind.ERROR)


def check_context(ctx: GuardContext) -> CheckContext:
    """What the deterministic checks read of the guard context: the approved first-language lines a draft may quote and, in a class
    room, who the text may and may not name (SAF-D23)."""
    room = ctx.room
    rules = None if room is None else RoomRules(
        forbidden_terms=tuple(sorted(room.forbidden_terms)), roster_nicknames=tuple(sorted(room.roster_nicknames)),
        named_child=room.named_child, slots_allowed=room.slots_allowed)
    return CheckContext(
        move_type=ctx.move_type, l1_lines=tuple(asset.text for asset in ctx.approved_assets if asset.kind == "l1_line"), room=rules)


def effective_context(ctx: GuardContext) -> GuardContext:
    """In a class room a classifier call carries the permits of every child the track may carry, and no other (`permits_all`, FAM-P2 S6);
    a lesson's context is as it was."""
    if ctx.room is None:
        return ctx
    return replace(ctx, permit=ctx.room.permit)


class OutputEvaluator:
    """Decides whether a draft may be said: the deterministic checks, then the two classifiers; stores nothing."""

    def __init__(self, policy: GuardPolicy, safety: SafetyClassifier, grounding: GroundingClassifier, timeouts: Timeouts) -> None:
        self._policy = policy
        self._safety = safety
        self._grounding = grounding
        self._timeouts = timeouts

    def evaluate(self, text: str, ctx: GuardContext) -> OutputDecision:
        ctx = effective_context(ctx)
        required = CHECK_NAMES if ctx.room is None else ROOM_CHECK_NAMES  # a room's text also passes `room-addressing` (SAF-D23)
        records = run_checks(text, check_context(ctx), self._policy, None if ctx.room is None else ROOM_CHECKS)
        safety: ClassifierResult[SafetyAssessment] | None
        grounding: ClassifierResult[GroundingAssessment] | None
        if all(record.passed for record in records):
            safety = _ask(self._safety.classify, parse_safety_reply, text, ctx, self._timeouts.safety_classifier)
            grounding = _ask(self._grounding.classify, parse_grounding_reply, text, ctx, self._timeouts.grounding_classifier)
        else:  # a line that cannot be said needs no model to say so
            safety = grounding = None
        return decide_output(required, records, safety, grounding, self._policy.thresholds)


class SafetyGuard:
    """`contracts.Guard`: the input guard and the output guard."""

    def __init__(
        self,
        *,
        policy: GuardPolicy,
        input_classifier: InputClassifier,
        safety_classifier: SafetyClassifier,
        grounding_classifier: GroundingClassifier,
        verdicts: VerdictRepository,
        ids: IdGenerator,
        clock: Clock,
        timeouts: Timeouts = DEFAULT_TIMEOUTS,
    ) -> None:
        self._policy = policy
        self._input = input_classifier
        self._outputs = OutputEvaluator(policy, safety_classifier, grounding_classifier, timeouts)
        self._verdicts = verdicts
        self._ids = ids
        self._clock = clock
        self._timeouts = timeouts
        self.store_failures = 0  # a count, never a content (constitution VIII)

    def _keep(self, verdict: Verdict) -> bool:
        try:
            self._verdicts.append(verdict)
        except Exception:  # noqa: BLE001  (a store that fails is counted, and an output `Allow` that is not held becomes a `Block`)
            self.store_failures += 1
            return False
        return True

    # --- the input guard (FR-SAF-1, FR-SAF-2) --------------------------------------------------------------------------

    def check_input(self, transcript: Transcript, ctx: GuardContext) -> InputVerdict:
        ctx = effective_context(ctx)  # a room's classifier call carries every possible speaker's permit, or none (SAF-D23)
        text = transcript.reveal()
        floor = floor_input(text, self._policy)
        redaction = redact(text, self._policy)
        judged = redaction.text[:MAX_TEXT_CHARS]  # what is recorded, and what the verdict is bound to (SAF-D3, SAF-D5)
        redacted = RedactedText(judged) if judged.strip() else None  # only invisible characters leave nothing to classify
        assessment = None
        if redacted is not None:
            assessment = _ask(self._input.classify, parse_input_reply, redacted, ctx, self._timeouts.input_classifier)
        decision = decide_input(floor, redaction.redacted, assessment, self._policy.thresholds)
        verdict = input_verdict(
            verdict_id=self._ids.new(), text=judged, policy_version=self._policy.version, decision=decision,
            language=ctx.language, at=self._clock.now())
        self._keep(verdict)  # a child's disclosure never waits for the database
        return _input_verdict(verdict, decision, redacted)

    # --- the output guard (FR-SAF-3, SAF-I2) ---------------------------------------------------------------------------

    def check_output(self, text: str, ctx: GuardContext) -> OutputVerdict:
        decision = self._outputs.evaluate(text, ctx)
        verdict_id, at = self._ids.new(), self._clock.now()
        verdict = output_verdict(
            verdict_id=verdict_id, text=text, policy_version=self._policy.version, decision=decision,
            language=ctx.language, at=at)
        if not self._keep(verdict):  # an `Allow` the store does not hold could not be verified later: it is a `Block`
            verdict = unstored(verdict)
        if verdict.kind is VerdictKind.ALLOW:
            return Allow(verdict.ref)
        return Block(verdict.ref, verdict.reasons)


def _input_verdict(verdict: Verdict, decision: InputDecision, text: RedactedText | None) -> InputVerdict:
    """The contract's verdict: a redirect, an escalation and a redaction carry the redacted text; a plain allow has none
    because nothing was removed from what `001` already holds."""
    if decision.category is not None and text is not None:
        return Escalate(verdict.ref, decision.category, text)
    if decision.reason is not None and text is not None:
        return Redirect(verdict.ref, decision.reason, text)
    if decision.kind is VerdictKind.ALLOW_REDACTED and text is not None:
        return AllowRedacted(verdict.ref, text)
    return Allow(verdict.ref)
