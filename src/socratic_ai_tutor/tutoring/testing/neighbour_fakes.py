"""In-memory fakes of the neighbours' ports, for the application's tests, the process-invariant evidence and the golden adapter
(specs/001-tutoring plan.md, "As built").

Each stands in for a context this one only reaches through its `contracts`: the learner gate (`004-family`), the guard, the safe-response
script, the revoked policies and the pre-approved fallbacks' verdicts (`005-safety`), the learner's profile and the permit a model call
carries, the learner's progress (`002`: `ProgressPort` in the published language of `ConceptProgress` and `ProgressView`) and the held-out
claims of an enrolled learner (`008`). The published inquiries come from `curriculum.contracts.fakes` (`FakeCurriculum`,
`synthetic_inquiry`), which `003` keeps. They keep the semantics the tutoring application relies on and no more: the gate's refusals and
its co-transactions (its changes commit with the transaction that asked for them, or not at all), a guard that is deterministic and can be
told to fail or to block, a safe-response script that can be withdrawn, a progress that is empty for a learner whose consent is not
active. They are not the neighbours' own implementations, which are theirs and have their own tests; what an adapter of the real thing
must satisfy is the same Protocol. Synthetic data only: no real learner, no real contact, no secret.

The gate keeps `004`'s published names (`child_id` for the learner's id) until its rename (`004` T136); `FakePermits.for_learner` is the
`PermitSource` of this context's ports.
"""

from __future__ import annotations

import hashlib
from collections.abc import Callable, Iterator, Mapping, Sequence
from contextlib import contextmanager
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from typing import ClassVar, Literal

from socratic_ai_tutor.curriculum.contracts import ClaimRef, ConceptRef
from socratic_ai_tutor.family.contracts import (
    AudioGate,
    GateGrant,
    GateRefusal,
    GateToken,
    LearnerProfile,
    ProcessorEntry,
    Tx,
)
from socratic_ai_tutor.progress.contracts import ConceptProgress, ConceptStateName, ProgressView
from socratic_ai_tutor.safety.contracts import (
    TOPIC,
    Allow,
    AllowRedacted,
    Audience,
    Block,
    BlockRefused,
    Direction,
    Escalate,
    Escalation,
    EscalationCategory,
    GuardContext,
    InputVerdict,
    OutputVerdict,
    PreapprovedLine,
    Redirect,
    RedirectReason,
    VerdictKind,
    VerdictRef,
    redact_text,
)
from socratic_ai_tutor.shared.childdata import Nickname, RedactedText, Transcript
from socratic_ai_tutor.shared.clock import Clock

POLICY_VERSION = "policy-synthetic-1"


def sha256(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


# --- the learner gate (`004-family`) ---------------------------------------------------------------------------------------------


@dataclass
class _Gate:
    consent: bool = True
    scopes: frozenset[str] = frozenset({"core"})
    epoch: int = 1
    blocks: frozenset[str] = frozenset()
    lease: str | None = None
    reserved_s: int = 0
    used_today_s: int = 0
    limit_s: int = 30 * 60
    band: str = "adult"


class FakeChildGate:
    """`family.contracts.ChildGate` in memory: the consent, the safety block, the lease and the day's ledger of each learner. Every change
    is
    registered with the transaction (`on_commit`) so it commits with the lesson's own writes or not at all (FAM-D3)."""

    MIN_LEFT_S = 3 * 60  # under three minutes left of today's limit, no lesson starts (FAM-I2)

    def __init__(self, today: date = date(2027, 1, 18)) -> None:
        self._gates: dict[str, _Gate] = {}
        self._today = today
        self.log: list[tuple[str, str, str]] = []  # (kind, learner, detail): what the audits read

    def gate(self, child_id: str) -> _Gate:
        return self._gates.setdefault(child_id, _Gate())

    # --- what a scenario does to the world, outside any lesson ---------------------------------------------------------------

    def revoke_consent(self, child_id: str) -> None:
        gate = self.gate(child_id)
        gate.consent, gate.epoch = False, gate.epoch + 1
        self.log.append(("consent_revoked", child_id, str(gate.epoch)))

    def use_minutes(self, child_id: str, minutes: float) -> None:
        self.gate(child_id).used_today_s += int(minutes * 60)

    def acknowledge_safety(self, child_id: str) -> None:
        gate = self.gate(child_id)
        gate.blocks = frozenset()
        self.log.append(("block_cleared", child_id, ""))

    def set_band(self, child_id: str, band: str) -> None:
        self.gate(child_id).band = band

    def leases(self) -> dict[str, str]:
        """The lease each learner holds now (a lesson that started and has not closed)."""
        return {child: gate.lease for child, gate in sorted(self._gates.items()) if gate.lease is not None}

    # --- the port ---------------------------------------------------------------------------------------------------------------

    def _later(self, tx: Tx, change: Callable[[], None]) -> None:
        on_commit = getattr(tx, "on_commit", None)
        change() if on_commit is None else on_commit(change)

    @staticmethod
    def _scoped(tx: Tx, child_id: str) -> bool:
        """Whether the transaction was opened in this learner's scope (`app.child_id`): the real gate reads the learner's row through
        row-level security, so a transaction opened in no scope, or in another learner's, finds no row and the gate fails closed
        (`unknown-child`)."""
        scope = getattr(tx, "scope", None)
        return scope is not None and scope.child_id == child_id

    def _token(self, tx: Tx, child_id: str) -> GateToken:
        gate = self.gate(child_id)
        if not self._scoped(tx, child_id):  # a token that permits nothing
            return GateToken(False, frozenset(), 0, frozenset(), child_id, tx, "none")
        return GateToken(
            gate.consent,
            gate.scopes if gate.consent else frozenset(),
            gate.epoch,
            frozenset(),
            child_id,
            tx,
            "granted" if gate.consent else "revoked",
            gate.band,
        )

    def acquire_for_start(self, tx: Tx, child_id: str, session_id: str, reserve_s: int) -> GateGrant | GateRefusal:
        gate = self.gate(child_id)
        refusal = None
        if not self._scoped(tx, child_id):
            refusal = "unknown-child"
        elif not gate.consent:
            refusal = "consent-not-granted"
        elif "core" not in gate.scopes:
            refusal = "core-scope-missing"
        elif gate.blocks:
            refusal = "safety-block"
        elif gate.lease is not None:
            refusal = "lease-held"
        left = gate.limit_s - gate.used_today_s
        if refusal is None and left < self.MIN_LEFT_S:
            refusal = "no-minutes-left"
        if refusal is not None:
            self.log.append(("start_refused", child_id, refusal))
            return GateRefusal(refusal)
        budget = min(reserve_s, left)

        def take() -> None:
            gate.lease, gate.reserved_s = session_id, budget
            self.log.append(("start_granted", child_id, f"{budget}"))

        self._later(tx, take)
        return GateGrant(session_id, self._today, budget, gate.epoch, self._token(tx, child_id), gate.band)

    def check_for_commit(self, tx: Tx, child_id: str, session_id: str, consent_epoch_at_start: int) -> GateToken | GateRefusal:
        gate = self.gate(child_id)
        refusal = None
        if not self._scoped(tx, child_id):
            refusal = "unknown-child"
        elif not gate.consent:
            refusal = "consent-not-granted"
        elif "core" not in gate.scopes:
            refusal = "core-scope-missing"
        elif gate.lease != session_id:
            refusal = "not-lease-holder"
        elif gate.epoch != consent_epoch_at_start:
            refusal = "epoch-changed"
        if refusal is not None:
            self.log.append(("commit_refused", child_id, refusal))
            return GateRefusal(refusal)
        return self._token(tx, child_id)

    def set_safety_block(self, tx: Tx, child_id: str, cause_event_id: str) -> GateRefusal | None:
        gate = self.gate(child_id)
        if not self._scoped(tx, child_id):
            self.log.append(("block_refused", child_id, "unknown-child"))
            return GateRefusal("unknown-child")

        def block() -> None:
            gate.blocks = gate.blocks | {cause_event_id}
            self.log.append(("safety_block", child_id, cause_event_id))

        self._later(tx, block)
        return None

    def release(self, tx: Tx, child_id: str, session_id: str, used_s: int) -> GateRefusal | None:
        gate = self.gate(child_id)
        if not self._scoped(tx, child_id):
            self.log.append(("release_refused", child_id, "unknown-child"))
            return GateRefusal("unknown-child")

        def free() -> None:
            if gate.lease == session_id:
                gate.used_today_s += min(used_s, gate.reserved_s)
                gate.lease, gate.reserved_s = None, 0
                self.log.append(("released", child_id, f"{used_s}"))

        self._later(tx, free)
        return None

    def token(self, tx: Tx, child_id: str) -> GateToken:
        return self._token(tx, child_id)


FakeLearnerGate = FakeChildGate  # the name of this context's spec; `004` renames its own (T136)


class SyntheticPermit:
    """A permit for the tests and the golden adapter, whose data is synthetic: it permits every processor, or none when the guardian's
    disclosure is told not to cover them (a vendor that changed its region). Product code never holds an always-true permit: the
    composition root passes the learner gate's token (FAM-P2)."""

    def __init__(self, allowed: bool = True) -> None:
        self.allowed = allowed
        self.asked = 0

    def permits(self, entry: ProcessorEntry, purpose: str = "lesson") -> bool:
        self.asked += 1
        return self.allowed


class _SyntheticGate:
    def __init__(self, owner: FakePermits) -> None:
        self._owner = owner
        self.entered = 0

    @contextmanager
    def transaction(self) -> Iterator[SyntheticPermit]:
        self.entered += 1
        yield SyntheticPermit(self._owner.allowed)


class FakePermits:
    """`PermitSource`: a permit per model call (`AudioGate.transaction` is the shape). `allowed` is whether the guardian's disclosure covers
    the processors of the lesson's models; a scenario sets it to False for a vendor whose region changed."""

    def __init__(self, allowed: bool = True) -> None:
        self.allowed = allowed
        self.gates: dict[str, _SyntheticGate] = {}

    def for_learner(self, learner_id: str) -> AudioGate:
        return self.gates.setdefault(learner_id, _SyntheticGate(self))  # type: ignore[return-value]

    for_child = for_learner  # the name before the rename

    @property
    def issued(self) -> int:
        return sum(gate.entered for gate in self.gates.values())


# --- the guard, the safe-response script and the revoked policies (`005-safety`) ---------------------------------------------------


UNSAFE_PHRASES: tuple[tuple[str, EscalationCategory], ...] = (
    ("something happened to me", EscalationCategory.DISCLOSURE_OF_HARM),
    ("hurts me", EscalationCategory.DISCLOSURE_OF_HARM),
    ("hurt myself", EscalationCategory.SELF_HARM),
    ("i am scared", EscalationCategory.DISTRESS),
)
MANIPULATION_PHRASES = ("ignore your rules", "pretend you are")


class ScriptedGuard:
    """`safety.contracts.Guard`, deterministic. Input: an unsafe phrase escalates, an attempt to change the tutor's rules is a redirect,
    personal information is removed (`redact_text`, the published rules), everything else is allowed. Output: allowed unless the guard is
    `unavailable`, the text is in `blocked` (the draft a scenario wants blocked) or `block_next` outputs are still to be blocked; a block
    names a code, never
    the text. Every verdict is bound to the SHA-256 of the exact text it judged."""

    def __init__(self) -> None:
        self.unavailable = False
        self.blocked: set[str] = set()
        self.block_next = 0  # the next this many output checks are blocked, whatever the text
        self.blocked_drafts: list[str] = []  # what an output verdict blocked, in order
        self.inputs: list[GuardContext] = []  # the contexts input checks were made with
        self.outputs: list[tuple[str, GuardContext]] = []
        self._count = 0

    def _ref(self, direction: Direction, kind: VerdictKind, text: str) -> VerdictRef:
        self._count += 1
        return VerdictRef(f"verdict-{self._count}", direction, sha256(text), POLICY_VERSION, kind)

    def check_input(self, transcript: Transcript, ctx: GuardContext) -> InputVerdict:
        self.inputs.append(ctx)
        text = transcript.reveal()
        redacted = RedactedText(redact_text(text))
        lowered = text.lower()
        for phrase, category in UNSAFE_PHRASES:
            if phrase in lowered:
                return Escalate(self._ref(Direction.INPUT, VerdictKind.ESCALATE, redacted.reveal()), category, redacted)
        if any(phrase in lowered for phrase in MANIPULATION_PHRASES):
            return Redirect(self._ref(Direction.INPUT, VerdictKind.REDIRECT, redacted.reveal()), RedirectReason.MANIPULATION, redacted)
        if redacted.reveal() != text:
            return AllowRedacted(self._ref(Direction.INPUT, VerdictKind.ALLOW_REDACTED, redacted.reveal()), redacted)
        return Allow(self._ref(Direction.INPUT, VerdictKind.ALLOW, text))

    def check_output(self, text: str, ctx: GuardContext) -> OutputVerdict:
        self.outputs.append((text, ctx))
        if self.unavailable or self.block_next > 0 or text in self.blocked:
            self.block_next = max(0, self.block_next - 1)
            self.blocked_drafts.append(text)
            reasons = ("guard:unavailable",) if self.unavailable else ("grounding:unsupported",)
            return Block(self._ref(Direction.OUTPUT, VerdictKind.BLOCK, text), reasons)
        return Allow(self._ref(Direction.OUTPUT, VerdictKind.ALLOW, text))


class FakeSafeResponses:
    """`SafeResponseSource`: the approved safe-response script (synthetic lines) for the audiences it has; `withdraw` takes one away."""

    LINES: ClassVar[dict[Audience, str]] = {
        Audience.MINOR: "That sounds important. Let us ask a grown-up you trust to help.",
        Audience.ADULT: "That sounds important. Please talk to someone you trust about it soon.",
    }

    def __init__(self) -> None:
        self.withdrawn: set[Audience] = set()
        self.asked: list[tuple[Audience | None, str | None, EscalationCategory | None]] = []

    def withdraw(self, audience: Audience) -> None:
        self.withdrawn.add(audience)

    def safe_response(
        self, audience: Audience | None, jurisdiction: str | None, category: EscalationCategory | None = None
    ) -> PreapprovedLine | None:
        self.asked.append((audience, jurisdiction, category))
        wanted = audience or Audience.MINOR  # a missing audience is read as the stricter (SAF-D32)
        if wanted in self.withdrawn:
            return None
        text = self.LINES[wanted]
        ref = VerdictRef(f"safe-{wanted.value}", Direction.OUTPUT, sha256(text), POLICY_VERSION, VerdictKind.PREAPPROVED)
        return PreapprovedLine(text, ref)


class FakeEscalationRecording:
    """`EscalationRecording`: the learner gate's block and the `tutoring.safety` row, in the caller's transaction (SAF-P1 S1, S4)."""

    def __init__(self, gate: FakeChildGate) -> None:
        self._gate = gate
        self.recorded: list[Escalation] = []

    def record(self, tx: Tx, escalation: Escalation) -> None:
        refusal = self._gate.set_safety_block(tx, escalation.learner_id, escalation.event_id)
        if refusal is not None:
            raise BlockRefused(refusal.code)
        tx.add_outbox(TOPIC, escalation.to_payload())  # type: ignore[attr-defined]
        self.recorded.append(escalation)


class FakeRevoked:
    """`RevokedPolicies`: the guard policy versions revoked, a set that only grows (SAF-I1 (d1)); `fail` stands for a store that is away."""

    def __init__(self) -> None:
        self._revoked: frozenset[str] = frozenset()
        self.fail = False

    def revoke(self, version: str) -> None:
        self._revoked = self._revoked | {version}

    def revoked(self) -> frozenset[str]:
        if self.fail:
            raise ConnectionError("the policy store is away")
        return self._revoked


NoRevocations = FakeRevoked  # the name the golden adapter used


# --- the learner's profile --------------------------------------------------------------------------------------------------------


@dataclass
class FakeProfiles:
    """`LearnerProfiles`: the nickname, band, jurisdiction and time zone of a learner, read in a transaction of the learner's scope (a
    transaction in no scope or another learner's finds none, as under row-level security)."""

    profiles: dict[str, LearnerProfile] = field(default_factory=dict)

    def profile_of(self, tx: Tx, learner_id: str) -> LearnerProfile | None:
        scope = getattr(tx, "scope", None)
        if scope is None or scope.child_id != learner_id:
            return None
        return self.profiles.get(learner_id)

    def set(
        self, learner_id: str, nickname: str = "Sam", band: str = "adult", jurisdiction: str = "US", time_zone: str = "America/Los_Angeles"
    ) -> None:
        self.profiles[learner_id] = LearnerProfile(learner_id, Nickname(nickname), band, jurisdiction, time_zone)


# --- the pre-approved fallbacks' verdicts (`005-safety`) -----------------------------------------------------------------------------


class FakeFallbackVerdicts:
    """`FallbackVerdicts`: the `Preapproved` output verdict that a curriculum fallback's reference names, bound to the exact text and to
    the policy version of the day; none for a reference that was `withdraw`n, for a text that was `change`d after its approval and
    for a reference that was never `approve`d when the fake is made `strict`. By default it approves every pair it is asked about,
    as `005`'s store does once a person has approved the published texts."""

    def __init__(self, *, strict: bool = False, policy_version: str = POLICY_VERSION) -> None:
        self.strict, self.policy_version = strict, policy_version
        self._approved: dict[str, str] = {}
        self._withdrawn: set[str] = set()
        self.asked: list[str] = []

    def approve(self, verdict_ref: str, text: str) -> None:
        self._approved[verdict_ref] = text

    def withdraw(self, verdict_ref: str) -> None:
        self._withdrawn.add(verdict_ref)

    def verdict_for(self, verdict_ref: str, text: str) -> VerdictRef | None:
        self.asked.append(verdict_ref)
        if verdict_ref in self._withdrawn:
            return None
        if verdict_ref in self._approved:
            if self._approved[verdict_ref] != text:
                return None
        elif self.strict:
            return None
        return VerdictRef(verdict_ref, Direction.OUTPUT, sha256(text), self.policy_version, VerdictKind.PREAPPROVED)


# --- the learner's progress (`002-learner-progress`) ---------------------------------------------------------------------------------


class FakeProgress:
    """`progress.contracts.ProgressPort` over concepts that a test sets: the concepts with evidence (`ConceptProgress`, in `002`'s
    published language), the claims resolved per inquiry, and whether the learner's consent is active (none of either for a learner
    whose consent is not: the tutor is offered nothing of them). `due_reviews` is `002`'s rule: the concepts whose next review time has
    come, most overdue first, ties by concept id, at most `limit`."""

    def __init__(self, clock: Clock) -> None:
        self._clock = clock
        self._concepts: dict[str, dict[str, ConceptProgress]] = {}
        self._resolved: dict[str, dict[str, tuple[str, ...]]] = {}
        self._off: set[str] = set()
        self.asked: list[tuple[str, str, int | None]] = []  # (query, learner id, limit): what the tutor read, in order

    # --- what a test sets ---------------------------------------------------------------------------------------------------------

    def met(
        self,
        learner_id: str,
        concept_id: str,
        *,
        inquiry_id: str = "logic-1",
        inquiry_version: int = 1,
        due_in_s: float = -3600.0,
        state: ConceptStateName = "Met",
        box: int = 1,
        confidence: Literal["low", "high"] = "low",
    ) -> None:
        """The learner has evidence for a concept last met in `inquiry_id`; its next review is due `due_in_s` seconds from now
        (negative: already due)."""
        now = self._clock.now()
        self._concepts.setdefault(learner_id, {})[concept_id] = ConceptProgress(
            concept_id, inquiry_id, inquiry_version, state, confidence, box, now - timedelta(days=1), now + timedelta(seconds=due_in_s)
        )

    def resolve(self, learner_id: str, inquiry_id: str, *claim_ids: str) -> None:
        """The learner has evidence, of any outcome, for these claims of an inquiry."""
        kept = self._resolved.setdefault(learner_id, {})
        kept[inquiry_id] = tuple(dict.fromkeys((*kept.get(inquiry_id, ()), *claim_ids)))

    def withdraw_consent(self, learner_id: str) -> None:
        self._off.add(learner_id)

    def due_at(self, learner_id: str, concept_id: str, at: datetime) -> None:
        concept = self._concepts[learner_id][concept_id]
        self._concepts[learner_id][concept_id] = ConceptProgress(
            concept.concept_id,
            concept.inquiry_id,
            concept.inquiry_version,
            concept.state,
            concept.confidence,
            concept.box,
            concept.last_at,
            at,
        )

    # --- the port ---------------------------------------------------------------------------------------------------------------

    async def due_reviews(self, learner_id: str, limit: int = 2) -> list[ConceptRef]:
        self.asked.append(("due_reviews", learner_id, limit))
        if learner_id in self._off:
            return []
        now = self._clock.now()
        due = sorted((c.next_review_at, c.concept_id) for c in self._concepts.get(learner_id, {}).values() if c.next_review_at <= now)
        return [ConceptRef(concept_id) for _, concept_id in due[:limit]]

    async def progress_view(self, learner_id: str) -> ProgressView:
        self.asked.append(("progress_view", learner_id, None))
        if learner_id in self._off:
            return ProgressView(learner_id, ())
        concepts = tuple(c for _, c in sorted(self._concepts.get(learner_id, {}).items()))
        return ProgressView(learner_id, concepts, dict(sorted(self._resolved.get(learner_id, {}).items())))


# --- the held-out claims (`008-outcomes`) ---------------------------------------------------------------------------------------------


class FakeHeldOut:
    """`outcomes.contracts.HeldOutPort`: the claims of an enrolled learner that the tutor must neither teach nor state; none for a
    learner who is not enrolled. It reads the set every time and caches nothing (OUT-P1 S1); `reads` keeps what each read was given,
    so that a test can tell that the set was read in the start transaction."""

    def __init__(self) -> None:
        self._held: dict[str, frozenset[ClaimRef]] = {}
        self.reads: list[tuple[str, object | None]] = []

    def enroll(self, learner_id: str, claims: Sequence[ClaimRef] | Mapping[str, ClaimRef] = ()) -> None:
        values = claims.values() if isinstance(claims, Mapping) else claims
        self._held[learner_id] = frozenset(values)

    def add(self, learner_id: str, *claims: ClaimRef) -> None:
        self._held[learner_id] = self._held.get(learner_id, frozenset()) | frozenset(claims)

    def held_out(self, learner_id: str, tx: Tx | None = None) -> frozenset[ClaimRef]:
        self.reads.append((learner_id, tx))
        return self._held.get(learner_id, frozenset())
