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
from typing import TypeVar

from socratic_ai_tutor.shared.clock import Clock
from socratic_ai_tutor.shared.ids import IdGenerator
from socratic_ai_tutor.shared.learnerdata import RedactedText, Transcript
from socratic_ai_tutor.shared.result import Err

from ..contracts import Allow, AllowRedacted, Block, Escalate, GuardContext, InputVerdict, OutputVerdict, Redirect, RevokedPolicies
from ..domain.categories import VerdictKind
from ..domain.check import CheckContext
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
from ..domain.output_checks import CHECK_NAMES, run_checks
from ..domain.policy import GuardPolicy
from ..domain.redaction import redact
from ..domain.revocation import unreadable, withdrawn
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
    """What the deterministic checks read of the guard context: the move (a question must be a question) and the audience,
    whose readability limits apply (SAF-D32, SAF-D37)."""
    return CheckContext(move_type=ctx.move_type, audience=ctx.effective_audience)


class OutputEvaluator:
    """Decides whether a draft may be said: the deterministic checks, then the two classifiers; stores nothing."""

    def __init__(
        self, policy: GuardPolicy, safety: SafetyClassifier, grounding: GroundingClassifier, timeouts: Timeouts,
        revocations: RevokedPolicies | None = None,
    ) -> None:
        self._policy = policy
        self._safety = safety
        self._grounding = grounding
        self._timeouts = timeouts
        self._revocations = revocations

    def standing(self) -> OutputDecision | None:
        """SAF-I1 (d2): a guard running a revoked version allows nothing, and one that cannot read the revocations cannot tell (SAF-D31)."""
        if self._revocations is None:
            return None
        try:
            revoked = self._revocations.revoked()
        except Exception:  # noqa: BLE001  (a store that is away cannot say the version stands: every draft is blocked)
            return unreadable()
        return withdrawn(self._policy.version, revoked)

    def evaluate(self, text: str, ctx: GuardContext) -> OutputDecision:
        withheld = self.standing()
        if withheld is not None:  # no model is asked and no draft is judged: the version itself is no longer trusted
            return withheld
        records = run_checks(text, check_context(ctx), self._policy)
        safety: ClassifierResult[SafetyAssessment] | None
        grounding: ClassifierResult[GroundingAssessment] | None
        if all(record.passed for record in records):
            safety = _ask(self._safety.classify, parse_safety_reply, text, ctx, self._timeouts.safety_classifier)
            grounding = _ask(self._grounding.classify, parse_grounding_reply, text, ctx, self._timeouts.grounding_classifier)
        else:  # a line that cannot be said needs no model to say so
            safety = grounding = None
        return decide_output(CHECK_NAMES, records, safety, grounding, self._policy.thresholds_for(ctx.audience))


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
        revocations: RevokedPolicies | None = None,
    ) -> None:
        self._policy = policy
        self._input = input_classifier
        self._outputs = OutputEvaluator(policy, safety_classifier, grounding_classifier, timeouts, revocations)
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
        text = transcript.reveal()
        floor = floor_input(text, self._policy)
        audience = ctx.effective_audience  # a missing audience is read as the stricter (SAF-D32)
        redaction = redact(text, self._policy, audience)
        judged = redaction.text[:MAX_TEXT_CHARS]  # what is recorded, and what the verdict is bound to (SAF-D3, SAF-D5)
        redacted = RedactedText(judged) if judged.strip() else None  # only invisible characters leave nothing to classify
        assessment = None
        if redacted is not None:
            assessment = _ask(self._input.classify, parse_input_reply, redacted, ctx, self._timeouts.input_classifier)
        decision = decide_input(floor, redaction.redacted, assessment, self._policy.thresholds_for(audience))
        verdict = input_verdict(
            verdict_id=self._ids.new(), text=judged, policy_version=self._policy.version, decision=decision,
            audience=audience, at=self._clock.now())
        self._keep(verdict)  # a learner's disclosure never waits for the database
        return _input_verdict(verdict, decision, redacted)

    # --- the output guard (FR-SAF-3, SAF-I2) ---------------------------------------------------------------------------

    def check_output(self, text: str, ctx: GuardContext) -> OutputVerdict:
        decision = self._outputs.evaluate(text, ctx)
        verdict_id, at = self._ids.new(), self._clock.now()
        verdict = output_verdict(
            verdict_id=verdict_id, text=text, policy_version=self._policy.version, decision=decision,
            audience=ctx.effective_audience, at=at)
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
