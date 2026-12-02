"""The consent flow: what a guardian is shown, and the grant, the update, the revocation and the deletion (specs/004-family
FR-FAM-2, FR-FAM-8, FR-FAM-9; FAM-D2, FAM-D5, FAM-D11, FAM-D12).

A guardian's consent is granted only after the guardian was shown the current AI notice and the processors the scopes
need, and only with a verification that succeeded (FAM-D5): the verification is the one call here that leaves the
service, so it is made before any transaction opens and holds no lock. The gate decides in a transaction of its own;
nothing here writes a gate row except through `GateService.apply`.
"""

from __future__ import annotations

from dataclasses import dataclass

from arkacademy.family.application.gate_service import GateService
from arkacademy.family.application.ports import (
    ConsentRecord,
    ConsentRecords,
    Database,
    GuardianVerifier,
    NoticeCatalog,
    NotVerified,
    ReconsentRequests,
    UnknownChild,
    VerificationRequest,
)
from arkacademy.family.application.refusal import Refused
from arkacademy.family.contracts import ProcessorRegistry
from arkacademy.family.domain.child_gate import (
    GROUP_SESSION,
    RESEARCH,
    VISION,
    Command,
    GrantConsent,
    RequestDeletion,
    RevokeConsent,
    UpdateConsent,
)
from arkacademy.shared.clock import Clock
from arkacademy.shared.ids import is_valid_id
from arkacademy.shared.result import Rejection
from arkacademy.shared.scope import GuardianScope

PILOT_SCOPES = frozenset({"core", "audio", "research"})  # `vision` only where `010-vision`'s gate is open (FAM-D2)


@dataclass(frozen=True)
class ConsentPolicy:
    vision_gate_open: bool = False  # the owner's deploy decision, never the pilot build's (AGENTS.md)
    # FAM-D27: `group_session` is a scope of its own, offered on the consent screen (its words are drafts, FAM-Q13) and never
    # implied by another scope or by a default: a request carries exactly the scopes the guardian chose. A deployment that does not
    # run classes can turn the offer off.
    group_session_offered: bool = True

    @property
    def allowed_scopes(self) -> frozenset[str]:
        scopes = PILOT_SCOPES
        if self.vision_gate_open:
            scopes = scopes | {VISION}
        if self.group_session_offered:
            scopes = scopes | {GROUP_SESSION}
        return scopes


@dataclass(frozen=True)
class ConsentRequest:
    scopes: frozenset[str]
    accepted_disclosure: frozenset[str]  # the registry entry hashes the guardian was shown and accepted
    ai_notice_version: str  # the version of the AI notice the guardian was shown
    evidence_ref: str = ""  # the form the guardian signed (a grant needs it; an update does not)
    research_assent: bool = False  # the child's assent was asked for and given (FAM-D2)


@dataclass(frozen=True)
class ConsentDone:
    child_id: str
    epoch: int
    kind: str  # granted, updated, revoked or deleted


@dataclass(frozen=True)
class DisclosureItem:
    entry_hash: str
    processor: str
    legal_entity: str
    region: str
    purpose: str
    data_categories: tuple[str, ...]
    scopes: frozenset[str]


@dataclass(frozen=True)
class ConsentOffer:
    """What the consent screen shows (FR-FAM-8, FR-FAM-9): the current AI notice's version and every processor the scopes
    need. The words are the owner's and counsel's (FAM-Q3); this is their structure."""

    ai_notice_version: str
    required: frozenset[str]
    items: tuple[DisclosureItem, ...]


class ConsentService:
    def __init__(self, db: Database, gates: GateService, records: ConsentRecords, reconsents: ReconsentRequests,
                 verifier: GuardianVerifier, registry: ProcessorRegistry, notices: NoticeCatalog, clock: Clock,
                 policy: ConsentPolicy = ConsentPolicy()) -> None:
        self._db = db
        self._gates = gates
        self._records = records
        self._reconsents = reconsents
        self._verifier = verifier
        self._registry = registry
        self._notices = notices
        self._clock = clock
        self._policy = policy

    def offer(self, scopes: frozenset[str]) -> ConsentOffer:
        items = tuple(
            DisclosureItem(row.entry.hash, row.entry.processor, row.entry.legal_entity, row.entry.region,
                           row.entry.purpose, row.entry.data_categories, row.scopes)
            for row in self._registry.rows() if row.active and row.scopes & scopes)
        return ConsentOffer(self._notices.current_version(), self._registry.required_for(scopes), items)

    def grant(self, scope: GuardianScope, child_id: str, request: ConsentRequest) -> ConsentDone | Refused:
        refusal = self._shown_and_offered(scope, child_id, request)
        if refusal is not None:
            return refusal
        verified = self._verifier.verify(VerificationRequest(scope.guardian_id, child_id, request.evidence_ref, request.scopes))
        if isinstance(verified, NotVerified):
            return Refused("not-verified", verified.reason)
        try:
            command = GrantConsent(request.scopes, verified.vpc_ref, request.accepted_disclosure,
                                   self._registry.required_for(request.scopes))
        except ValueError:  # the verification answered with a reference that is no reference
            return Refused("not-verified", "invalid-reference")
        return self._decide(scope, child_id, command, "granted", request)

    def update(self, scope: GuardianScope, child_id: str, request: ConsentRequest) -> ConsentDone | Refused:
        """A scope change, or a re-consent to a disclosure that changed (FAM-D11): the consent epoch moves."""
        refusal = self._shown_and_offered(scope, child_id, request)
        if refusal is not None:
            return refusal
        command = UpdateConsent(request.scopes, request.accepted_disclosure, self._registry.required_for(request.scopes))
        return self._decide(scope, child_id, command, "updated", request)

    def revoke(self, scope: GuardianScope, child_id: str) -> ConsentDone | Refused:
        if not scope.covers(child_id):
            return Refused("not-your-child")
        return self._decide(scope, child_id, RevokeConsent(), "revoked", None)

    def delete(self, scope: GuardianScope, child_id: str) -> ConsentDone | Refused:
        """Closes the gate at once (`Deleted`, absorbing); the purge of every schema follows (`PurgeService`)."""
        if not scope.covers(child_id):
            return Refused("not-your-child")
        return self._decide(scope, child_id, RequestDeletion(), "deleted", None)

    def _shown_and_offered(self, scope: GuardianScope, child_id: str, request: ConsentRequest) -> Refused | None:
        if not scope.covers(child_id):
            return Refused("not-your-child")
        if not request.scopes <= self._policy.allowed_scopes:
            return Refused("scope-not-offered")
        if request.ai_notice_version != self._notices.current_version():
            return Refused("ai-notice-not-shown")
        if RESEARCH in request.scopes and not request.research_assent:
            return Refused("research-assent-required")
        if not all(is_valid_id(entry_hash) for entry_hash in request.accepted_disclosure):
            return Refused("invalid-request")  # a client sent what is not the hash of a processor entry
        return None

    def _decide(self, scope: GuardianScope, child_id: str, command: Command, kind: str,
                request: ConsentRequest | None) -> ConsentDone | Refused:
        with self._db.begin(scope=scope.learner(child_id)) as tx:  # the guardian covers the child (checked by every caller)
            try:
                outcome = self._gates.apply(tx, child_id, command)
            except UnknownChild:
                return Refused("unknown-child")
            if isinstance(outcome, Rejection):
                return Refused(outcome.code)
            self._records.append(tx, ConsentRecord(
                child_id, outcome.epoch, kind, scope.guardian_id, self._clock.now(), outcome.scopes, outcome.disclosure,
                outcome.vpc_ref, None if request is None else request.ai_notice_version,
                request is not None and request.research_assent))
            self._reconsents.delete(tx, child_id)  # whatever was asked of the guardian is answered, or moot
        return ConsentDone(child_id, outcome.epoch, kind)
