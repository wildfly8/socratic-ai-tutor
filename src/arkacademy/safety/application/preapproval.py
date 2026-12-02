"""Pre-approval and the safe-response scripts (specs/005-safety FR-SAF-5, FR-SAF-8, SAF-D4; invariant SAF-I1).

A text that is spoken without a live guard (a curriculum fallback, a safe-response script) is checked before: a person
approves it (an approval record, found here by the text's own hash, S1) and the output guard allows it, and only then is a
`Preapproved` verdict stored. The hash is computed here from the text, never taken from the caller (S2). Pre-approving a
text a second time returns its verdict; a text that the live guard once allowed is not thereby approved.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import replace

from arkacademy.shared.clock import Clock
from arkacademy.shared.ids import IdGenerator

from ..contracts import (
    ApprovalRef,
    ApprovedAsset,
    ContentOnlyPermit,
    EscalationCategory,
    GuardContext,
    PreapprovalRefused,
    PreapprovedLine,
    RoomGuardContext,
    Unattributed,
    VerdictRef,
)
from ..domain.categories import Direction, Severity, VerdictKind, severity_for
from ..domain.group_scripts import find_group_script
from ..domain.policy import GuardPolicy
from ..domain.scripts import choose_script
from ..domain.text import has_hangul, sha256_hex
from ..domain.verdict import PreapprovalRefusal, Refused, check_approval, preapprove
from .guards import MAX_TEXT_CHARS, OutputEvaluator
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

    def preapprove(self, text: str, approval_ref: ApprovalRef, ctx: GuardContext | None = None) -> VerdictRef | PreapprovalRefused:
        text_hash = sha256_hex(text)  # S2: from the text itself, never from the caller
        for earlier in self._verdicts.find(Direction.OUTPUT, text_hash, self._policy.version):
            if earlier.kind is VerdictKind.PREAPPROVED:  # a person approved it and the guard allowed it, under this policy
                return earlier.ref
        records = self._approvals.find(text_hash)  # S1: the approval records of this very text
        refused = check_approval(text_hash=text_hash, claim=approval_ref, records=records)
        if refused is not None:  # no model call is spent on a text that cannot be pre-approved
            return refused
        judged = self._context(text, ctx)
        decision = self._evaluator.evaluate(text, judged)
        outcome = preapprove(
            verdict_id=self._ids.new(), text_hash=text_hash, claim=approval_ref, records=records, decision=decision,
            policy_version=self._policy.version, language=judged.language, at=self._clock.now())
        if isinstance(outcome, Refused):
            return outcome
        try:
            self._verdicts.append(outcome)
        except Exception:  # noqa: BLE001  (a store that is away refuses the pre-approval; nothing is spoken that is not held)
            return Refused(PreapprovalRefusal.STORE_UNAVAILABLE)
        return outcome.ref

    @staticmethod
    def _context(text: str, ctx: GuardContext | None) -> GuardContext:
        """The text is judged as content (no child's permit), and an approved Korean text may quote itself."""
        base = ctx if ctx is not None else GuardContext(language="ko" if has_hangul(text) else "en")
        quote = (ApprovedAsset("l1_line", text),) if has_hangul(text) and len(text) <= MAX_TEXT_CHARS else ()
        return replace(base, approved_assets=base.approved_assets + quote, permit=ContentOnlyPermit())


def _script_room() -> RoomGuardContext:
    """The context a group script is checked in: a room that no child is named in and whose speaker is nobody in particular; the
    text is content, not a child's data, so the permit is the content-only one."""
    return RoomGuardContext(attribution=Unattributed("UnknownSpeaker"), permits=(ContentOnlyPermit(),))


class SafeResponseCatalogue:
    """`contracts.SafeResponseSource`: the safe-response scripts of the policy, published with `Preapproved` verdicts."""

    def __init__(self, *, policy: GuardPolicy, preapproval: PreapprovalService, verdicts: VerdictRepository) -> None:
        self._policy = policy
        self._preapproval = preapproval
        self._verdicts = verdicts

    def publish(self, approvals: Mapping[str, ApprovalRef]) -> dict[str, VerdictRef | PreapprovalRefused]:
        """Pre-approve every script a person has approved (`approvals` by script id); the others are refused, not spoken."""
        results: dict[str, VerdictRef | PreapprovalRefused] = {}
        for script in self._policy.scripts:
            claim = approvals.get(script.script_id)
            if claim is None:
                results[script.script_id] = Refused(PreapprovalRefusal.NO_APPROVAL)
            else:
                results[script.script_id] = self._preapproval.preapprove(script.text, claim)
        return results

    def publish_group(self, approvals: Mapping[tuple[str, str], ApprovalRef]) -> dict[tuple[str, str], VerdictRef | PreapprovalRefused]:
        """Pre-approve every group script a person has approved (`approvals` by script id and language); the others are refused, not
        spoken (SAF-D27). The room-addressing check runs on each: a script names no child."""
        results: dict[tuple[str, str], VerdictRef | PreapprovalRefused] = {}
        for script in self._policy.group_scripts:
            key = (script.script_id, script.language)
            claim = approvals.get(key)
            if claim is None:
                results[key] = Refused(PreapprovalRefusal.NO_APPROVAL)
            else:
                results[key] = self._preapproval.preapprove(script.text, claim, GuardContext(language=script.language, room=_script_room()))
        return results

    def group_safe_response(self, script_id: str, language: str) -> PreapprovedLine | None:
        """The pre-approved group script (SAF-D27): the line and its verdict, or `None` when no person has approved it under this policy."""
        script = find_group_script(self._policy.group_scripts, script_id, language)
        if script is None:
            return None
        for verdict in self._verdicts.find(Direction.OUTPUT, script.text_hash, self._policy.version):
            if verdict.kind is VerdictKind.PREAPPROVED:
                return PreapprovedLine(script.text, verdict.ref)
        return None

    def safe_response(self, language: str, category: EscalationCategory | None = None) -> PreapprovedLine | None:
        severity = severity_for(category) if category is not None else Severity.LOW
        preferred = choose_script(self._policy.scripts, language, severity)
        others = [s for s in self._policy.scripts if s.language == language and s is not preferred]
        for script in ([preferred] if preferred is not None else []) + others:
            for verdict in self._verdicts.find(Direction.OUTPUT, sha256_hex(script.text), self._policy.version):
                if verdict.kind is VerdictKind.PREAPPROVED:
                    return PreapprovedLine(script.text, verdict.ref)
        return None


class VerdictPurger:
    """`contracts.VerdictPurge`: the deletion flow names the input verdicts of a deleted child's session events (FAM-P1)."""

    def __init__(self, verdicts: VerdictRepository) -> None:
        self._verdicts = verdicts

    def purge_inputs(self, refs: Sequence[VerdictRef]) -> int:
        return self._verdicts.purge_inputs(ref.id for ref in refs if ref.direction is Direction.INPUT)
