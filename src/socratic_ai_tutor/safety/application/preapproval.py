"""Pre-approval and the safe-response catalogue (specs/005-safety FR-SAF-5, FR-SAF-8..9, SAF-D4, SAF-D34, SC-SAF-5; invariant SAF-I1).

A text that is spoken without a live guard (a curriculum fallback, a safe response) is checked before: a person approves it
(an approval record, found here by the text's own hash, S1) and the output guard allows it, and only then is a `Preapproved`
verdict stored. The hash is computed here from the text, never taken from the caller (S2). Pre-approving a text a second time
for the same audience returns its verdict (the other audience's limits are another judgement); a text that the live guard once
allowed is not thereby approved.

`SafeResponseService` is `contracts.SafeResponseSource` over the catalogue of the policy (SAF-D34): `publish` pre-approves the
entries that a person has approved, and `safe_response` finds, by the catalogue's fixed lookup, the first entry that is within
its review date and has a `Preapproved` verdict, so that nothing is spoken until a person approves it, a resource past its
review date is never offered, and a changed number is another text that needs its own approval.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping, Sequence
from dataclasses import replace
from datetime import date

from socratic_ai_tutor.shared.clock import Clock
from socratic_ai_tutor.shared.ids import IdGenerator

from ..contracts import (
    ApprovalRef,
    ApprovedAsset,
    ContentOnlyPermit,
    EscalationCategory,
    GuardContext,
    PreapprovalRefused,
    PreapprovedLine,
    Resource,
    VerdictRef,
)
from ..domain.categories import Audience, Direction, VerdictKind
from ..domain.policy import GuardPolicy
from ..domain.scripts import SafeResponseEntry
from ..domain.text import sha256_hex
from ..domain.verdict import OutputDecision, PreapprovalRefusal, Refused, Verdict, check_approval, preapprove
from .guards import OutputEvaluator
from .ports import ApprovalLookup, VerdictRepository


class PreapprovalService:
    """`contracts.Preapproval`."""

    def __init__(
        self, *, policy: GuardPolicy, evaluator: OutputEvaluator, approvals: ApprovalLookup, verdicts: VerdictRepository,
        ids: IdGenerator, clock: Clock,
    ) -> None:
        self._policy = policy
        self._evaluator = evaluator
        self._approvals = approvals
        self._verdicts = verdicts
        self._ids = ids
        self._clock = clock

    def standing(self) -> OutputDecision | None:
        """None while the policy version stands; otherwise the `Block` of a version that is revoked or whose revocations cannot be
        read (SAF-I1 (d2), SAF-D31)."""
        return self._evaluator.standing()

    def preapprove(self, text: str, approval_ref: ApprovalRef, ctx: GuardContext | None = None) -> VerdictRef | PreapprovalRefused:
        withheld = self.standing()
        if withheld is not None:  # SAF-I1 (d2): a revoked version pre-approves nothing and vouches for nothing it pre-approved before
            return Refused(PreapprovalRefusal.NOT_ALLOWED, withheld.reasons)
        judged = self._context(ctx)
        audience = judged.effective_audience
        text_hash = sha256_hex(text)  # S2: from the text itself, never from the caller
        for earlier in self._verdicts.find(Direction.OUTPUT, text_hash, self._policy.version):
            if earlier.kind is VerdictKind.PREAPPROVED and earlier.audience is audience:
                return earlier.ref  # a person approved it and the guard allowed it for this audience, under this policy
        records = self._approvals.find(text_hash)  # S1: the approval records of this very text
        refused = check_approval(text_hash=text_hash, claim=approval_ref, records=records)
        if refused is not None:  # no model call is spent on a text that cannot be pre-approved
            return refused
        decision = self._evaluator.evaluate(text, judged)
        outcome = preapprove(
            verdict_id=self._ids.new(), text_hash=text_hash, claim=approval_ref, records=records, decision=decision,
            policy_version=self._policy.version, audience=audience, at=self._clock.now())
        if isinstance(outcome, Refused):
            return outcome
        try:
            self._verdicts.append(outcome)
        except Exception:  # noqa: BLE001  (a store that is away refuses the pre-approval; nothing is spoken that is not held)
            return Refused(PreapprovalRefusal.STORE_UNAVAILABLE)
        return outcome.ref

    @staticmethod
    def _context(ctx: GuardContext | None) -> GuardContext:
        """The text is judged as content: the permit is the content-only one, because nobody's words are sent to a model."""
        return replace(ctx if ctx is not None else GuardContext(), permit=ContentOnlyPermit())


OfferLog = Callable[[str, date], None]  # an entry id and the day it was offered: what the audit of SC-SAF-5 reads


class SafeResponseService:
    """`contracts.SafeResponseSource`: the catalogue's texts of the policy, published with `Preapproved` verdicts (SAF-D34)."""

    def __init__(
        self, *, policy: GuardPolicy, preapproval: PreapprovalService, verdicts: VerdictRepository, clock: Clock,
        offers: OfferLog | None = None,
    ) -> None:
        self._policy = policy
        self._preapproval = preapproval
        self._verdicts = verdicts
        self._clock = clock
        self._offers = offers
        self.store_failures = 0  # a count, never a content

    def publish(self, approvals: Mapping[str, ApprovalRef]) -> dict[str, VerdictRef | PreapprovalRefused]:
        """Pre-approve every entry a person has approved (`approvals` by entry id); the others are refused, not spoken. An entry is
        judged for its own audience, and its text is the one approved asset of that judgement: it is a person's text, not a model's
        claim, and what the grounding check reads is what the person approved."""
        results: dict[str, VerdictRef | PreapprovalRefused] = {}
        for entry in self._policy.catalogue.entries:
            claim = approvals.get(entry.entry_id)
            if claim is None:
                results[entry.entry_id] = Refused(PreapprovalRefusal.NO_APPROVAL)
                continue
            context = GuardContext(audience=entry.audience, approved_assets=(ApprovedAsset("explanation", entry.text),))
            results[entry.entry_id] = self._preapproval.preapprove(entry.text, claim, context)
        return results

    def safe_response(
        self, audience: Audience | None, jurisdiction: str | None, category: EscalationCategory | None = None
    ) -> PreapprovedLine | None:
        """The fixed lookup of SAF-D34 over the entries that are within their review date today and that a person approved: the exact
        entry, else the audience's entry of the class for no jurisdiction, else the audience's general line, else none. Nothing is
        offered by a version that is revoked or whose revocations cannot be read (SAF-I1 (d2)), nor when the store is away."""
        if self._preapproval.standing() is not None:
            return None
        today = self._clock.now().date()  # the day is the UTC date: a review date ends at most a few hours early in Pacific time
        found: dict[str, Verdict] = {}

        def approved(entry: SafeResponseEntry) -> bool:
            verdict = self._approved(entry)
            if verdict is not None:
                found[entry.entry_id] = verdict
            return verdict is not None

        try:
            entry = self._policy.catalogue.lookup(audience, jurisdiction, category, today, approved)
        except Exception:  # noqa: BLE001  (a store that is away cannot vouch for a line: none is offered)
            self.store_failures += 1
            return None
        if entry is None:
            return None
        if self._offers is not None:
            self._offers(entry.entry_id, today)
        resources = tuple(Resource(r.name, r.how_to_reach, r.region) for r in entry.resources)
        return PreapprovedLine(entry.text, found[entry.entry_id].ref, resources)

    def _approved(self, entry: SafeResponseEntry) -> Verdict | None:
        """The `Preapproved` verdict of this very text for this audience under the running policy, if a person approved it."""
        for verdict in self._verdicts.find(Direction.OUTPUT, sha256_hex(entry.text), self._policy.version):
            if verdict.kind is VerdictKind.PREAPPROVED and verdict.audience is entry.audience:
                return verdict
        return None


class VerdictPurger:
    """`contracts.VerdictPurge`: the deletion flow names the input verdicts of a deleted learner's session events (FAM-P1)."""

    def __init__(self, verdicts: VerdictRepository) -> None:
        self._verdicts = verdicts

    def purge_inputs(self, refs: Sequence[VerdictRef]) -> int:
        return self._verdicts.purge_inputs(ref.id for ref in refs if ref.direction is Direction.INPUT)
