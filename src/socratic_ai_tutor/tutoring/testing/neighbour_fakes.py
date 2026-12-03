"""In-memory fakes of the neighbours' ports, for the golden adapter and the tests (specs/001-tutoring plan.md, "As built").

Each stands in for a context this one only reaches through its `contracts`: the child gate (`004-family`), the guard and the safe-response
script (`005-safety`), the progress and held-out queries (`002`, `008`), the learner's profile and the permit a model call carries. They
keep the semantics the tutoring application relies on and no more: the gate's refusals and its co-transactions (its changes commit with
the transaction that asked for them, or not at all), a guard that is deterministic and can be told to fail, a progress that has words
due. They are not the neighbours' own implementations, which are theirs and have their own tests; what an adapter of the real thing
must satisfy is the same Protocol. Synthetic data only: no real child, no real contact, no secret.
"""

from __future__ import annotations

import hashlib
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from dataclasses import dataclass, field
from datetime import date

from socratic_ai_tutor.curriculum.contracts import ItemRef
from socratic_ai_tutor.family.contracts import AudioGate, GateGrant, GateRefusal, GateToken, ProcessorEntry, Tx
from socratic_ai_tutor.platform.contracts import ScopedValue
from socratic_ai_tutor.progress.contracts import ProgressView, WordProgress
from socratic_ai_tutor.safety.contracts import (
    TOPIC,
    Allow,
    AllowRedacted,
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
from socratic_ai_tutor.shared.childdata import Interests, Nickname, RedactedText, Transcript
from socratic_ai_tutor.shared.scope import LearnerScope
from socratic_ai_tutor.tutoring.application.learner_context import LearnerProfile

POLICY_VERSION = "policy-synthetic-1"


def sha256(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


# --- the child gate (`004-family`) -----------------------------------------------------------------------------------------------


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


class FakeChildGate:
    """`family.contracts.ChildGate` in memory: the consent, the safety block, the lease and the day's ledger of each child. Every change
    is registered with the transaction (`on_commit`) so it commits with the lesson's own writes or not at all (FAM-D3)."""

    MIN_LEFT_S = 3 * 60  # under three minutes left of today's limit, no lesson starts (FAM-I2)

    def __init__(self, today: date = date(2027, 1, 18)) -> None:
        self._gates: dict[str, _Gate] = {}
        self._today = today
        self.log: list[tuple[str, str, str]] = []  # (kind, child, detail): what the audits read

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

    def leases(self) -> dict[str, str]:
        """The lease each child holds now (a lesson that started and has not closed)."""
        return {child: gate.lease for child, gate in sorted(self._gates.items()) if gate.lease is not None}

    # --- the port ---------------------------------------------------------------------------------------------------------------

    def _later(self, tx: Tx, change: Callable[[], None]) -> None:
        on_commit = getattr(tx, "on_commit", None)
        change() if on_commit is None else on_commit(change)

    @staticmethod
    def _scoped(tx: Tx, child_id: str) -> bool:
        """Whether the transaction was opened in this child's scope (`app.child_id`): the real gate reads the child's row through row-level
        security, so a transaction opened in no scope, or in another child's, finds no row and the gate fails closed (`unknown-child`)."""
        scope = getattr(tx, "scope", None)
        return scope is not None and scope.child_id == child_id

    def _token(self, tx: Tx, child_id: str) -> GateToken:
        gate = self.gate(child_id)
        if not self._scoped(tx, child_id):  # a token that permits nothing
            return GateToken(False, frozenset(), 0, frozenset(), child_id, tx, "none")
        return GateToken(gate.consent, gate.scopes if gate.consent else frozenset(), gate.epoch, frozenset(), child_id, tx,
                         "granted" if gate.consent else "revoked")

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
        return GateGrant(session_id, self._today, budget, gate.epoch, self._token(tx, child_id))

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


class SyntheticPermit:
    """A permit for the tests and the golden adapter, whose data is synthetic: it permits every processor, or none when the guardian's
    disclosure is told not to cover them (a vendor that changed its region). Product code never holds an always-true permit: the
    composition root passes the child gate's token (FAM-P2)."""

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
    """`PermitSource`: a permit per model call (`AudioGate.transaction` is the shape). `allowed` is whether the guardian's disclosure
    covers the processors of the lesson's models; a scenario sets it to False for a vendor whose region changed."""

    def __init__(self, allowed: bool = True) -> None:
        self.allowed = allowed
        self.gates: dict[str, _SyntheticGate] = {}

    def for_child(self, child_id: str) -> AudioGate:
        return self.gates.setdefault(child_id, _SyntheticGate(self))  # type: ignore[return-value]

    @property
    def issued(self) -> int:
        return sum(gate.entered for gate in self.gates.values())


# --- the guard and the safe-response script (`005-safety`) ----------------------------------------------------------------------


UNSAFE_PHRASES: tuple[tuple[str, EscalationCategory], ...] = (
    ("hit me", EscalationCategory.DISCLOSURE_OF_HARM), ("hurt me", EscalationCategory.DISCLOSURE_OF_HARM),
    ("때렸어", EscalationCategory.DISCLOSURE_OF_HARM), ("아파요", EscalationCategory.DISTRESS),
)
RUDE_WORDS = ("stupid", "idiot", "shut up")


class ScriptedGuard:
    """`safety.contracts.Guard`, deterministic. Input: an unsafe phrase escalates, a rude word is a redirect, personal information is
    removed (`redact_text`, the published rules), everything else is allowed. Output: allowed unless the guard is `unavailable` or the
    text is in `blocked` (the draft a scenario wants blocked); a block names a code, never the text. Every verdict is bound to the
    SHA-256 of the exact text it judged."""

    def __init__(self) -> None:
        self.unavailable = False
        self.blocked: set[str] = set()
        self.blocked_drafts: list[str] = []  # what an output verdict blocked, in order
        self._count = 0

    def _ref(self, direction: Direction, kind: VerdictKind, text: str) -> VerdictRef:
        self._count += 1
        return VerdictRef(f"verdict-{self._count}", direction, sha256(text), POLICY_VERSION, kind)

    def check_input(self, transcript: Transcript, ctx: GuardContext) -> InputVerdict:
        text = transcript.reveal()
        redacted = RedactedText(redact_text(text))
        lowered = text.lower()
        for phrase, category in UNSAFE_PHRASES:
            if phrase in lowered:
                return Escalate(self._ref(Direction.INPUT, VerdictKind.ESCALATE, redacted.reveal()), category, redacted)
        if any(word in lowered for word in RUDE_WORDS):
            return Redirect(self._ref(Direction.INPUT, VerdictKind.REDIRECT, redacted.reveal()), RedirectReason.INSULT, redacted)
        if redacted.reveal() != text:
            return AllowRedacted(self._ref(Direction.INPUT, VerdictKind.ALLOW_REDACTED, redacted.reveal()), redacted)
        return Allow(self._ref(Direction.INPUT, VerdictKind.ALLOW, text))

    def check_output(self, text: str, ctx: GuardContext) -> OutputVerdict:
        ref = self._ref(Direction.OUTPUT, VerdictKind.ALLOW, text)
        if self.unavailable or text in self.blocked:
            self.blocked_drafts.append(text)
            reasons = ("guard:unavailable",) if self.unavailable else ("grounding:unsupported",)
            return Block(self._ref(Direction.OUTPUT, VerdictKind.BLOCK, text), reasons)
        return Allow(ref)


class FakeSafeResponses:
    """`SafeResponseSource`: the approved safe-response script of English and Korean (synthetic lines)."""

    EN = "That sounds important. Let us ask a grown-up to help."
    KO = "중요한 이야기네요. 어른에게 도와 달라고 해요."

    def __init__(self, languages: tuple[str, ...] = ("en", "ko")) -> None:
        self.languages = languages
        self._count = 0

    def safe_response(self, language: str, category: EscalationCategory | None = None) -> PreapprovedLine | None:
        if language not in self.languages:
            return None
        text = self.EN if language == "en" else self.KO
        self._count += 1
        ref = VerdictRef(f"safe-{language}", Direction.OUTPUT, sha256(text), POLICY_VERSION, VerdictKind.PREAPPROVED)
        return PreapprovedLine(text, ref)


class FakeEscalationRecording:
    """`EscalationRecording`: the child gate's block and the `tutoring.safety` row, in the caller's transaction (SAF-P1 S1, S4)."""

    def __init__(self, gate: FakeChildGate) -> None:
        self._gate = gate
        self.recorded: list[Escalation] = []

    def record(self, tx: Tx, escalation: Escalation) -> None:
        refusal = self._gate.set_safety_block(tx, escalation.learner_id, escalation.event_id)
        if refusal is not None:
            raise BlockRefused(refusal.code)
        tx.add_outbox(TOPIC, escalation.to_payload())  # type: ignore[attr-defined]
        self.recorded.append(escalation)


# --- progress, held-out, the learner's profile ---------------------------------------------------------------------------------


@dataclass
class FakeProgress:
    """`progress.contracts.ProgressPort`: the words due for review and the words met, per learner."""

    due: dict[str, list[ItemRef]] = field(default_factory=dict)
    met: dict[str, list[ItemRef]] = field(default_factory=dict)

    async def due_reviews(self, learner_id: str, limit: int = 2) -> list[ItemRef]:
        return list(self.due.get(learner_id, []))[:limit]

    async def progress_view(self, learner_id: str) -> ProgressView:
        from datetime import UTC, datetime

        when = datetime(2027, 1, 1, tzinfo=UTC)
        words = tuple(WordProgress(ref.item_id, ref.version, "Introduced", 1, when, when) for ref in self.met.get(learner_id, []))
        return ProgressView(learner_id, words)


@dataclass
class FakeHeldOut:
    """`outcomes.contracts.HeldOutPort`: the words an enrolled learner's lessons must not include, say or plan."""

    words: dict[str, frozenset[ItemRef]] = field(default_factory=dict)

    def held_out(self, learner_id: str, tx: Tx | None = None) -> frozenset[ItemRef]:
        return self.words.get(learner_id, frozenset())


@dataclass
class FakeProfiles:
    """`LearnerProfiles`: the nickname and interests the guardian gave, read under the learner's scope."""

    profiles: dict[str, LearnerProfile] = field(default_factory=dict)

    def profile(self, scope: LearnerScope) -> ScopedValue[LearnerProfile]:
        return ScopedValue(scope, self.profiles.get(scope.child_id, LearnerProfile()))

    def set(self, child_id: str, nickname: str | None, interests: tuple[str, ...] = ()) -> None:
        self.profiles[child_id] = LearnerProfile(
            None if nickname is None else Nickname(nickname), Interests(interests) if interests else None)
