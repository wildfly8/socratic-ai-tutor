"""The consent flow: what the account holder is shown, and the grant, the update, the revocation and the deletion (specs/004-family
FR-FAM-2, FR-FAM-8, FR-FAM-9; FAM-D2, FAM-D5, FAM-D11, FAM-D12, FAM-D35).

Consent is the account holder's: a guardian's for a minor, the learner's own for an adult. It is granted only after the party
was shown the current AI notice and the processors the scopes need, and only with a verification that succeeded (FAM-D5): for a
minor the guardian verification adapter, for an adult the record of the learner's authenticated session. The verification is
the one call here that leaves the service, so it is made before any transaction opens and holds no lock. The gate decides in a
transaction of its own, and states who may consent (`party-not-allowed`); this service refuses a party of the wrong kind before
the verification is asked for, and checks for the revocation and the deletion, which carry no party, that the one who asks is
the account holder. Nothing here writes a gate row except through `GateService.apply`.
"""

from __future__ import annotations

from dataclasses import dataclass

from socratic_ai_tutor.family.application.gate_service import GateService
from socratic_ai_tutor.family.application.ports import (
    ConsentRecord,
    ConsentRecords,
    Database,
    GuardianVerifier,
    NoticeCatalog,
    NotVerified,
    ReconsentRequests,
    SelfConsentRequest,
    SelfConsentVerifier,
    UnknownLearner,
    VerificationRequest,
    Verified,
)
from socratic_ai_tutor.family.application.refusal import Refused
from socratic_ai_tutor.family.contracts import ProcessorRegistry
from socratic_ai_tutor.family.domain.band import AgeBand, PartyKind, holder_of
from socratic_ai_tutor.family.domain.learner_gate import (
    RESEARCH,
    VISION,
    Command,
    GrantConsent,
    Party,
    RequestDeletion,
    RevokeConsent,
    UpdateConsent,
)
from socratic_ai_tutor.shared.clock import Clock
from socratic_ai_tutor.shared.ids import is_valid_id
from socratic_ai_tutor.shared.result import Rejection
from socratic_ai_tutor.shared.scope import GuardianScope, LearnerScope

PILOT_SCOPES = frozenset({"core", "audio", "research"})  # `vision` only where `010-vision`'s gate is open (FAM-D2)


@dataclass(frozen=True)
class BandRules:
    """What the consent flow asks of one band (FAM-D2, FAM-D35): the scopes that may be offered, and whether a grant of `research` needs
    the learner's own assent besides the account holder's consent (a minor's guardian consents and the minor assents; an adult's
    consent is their own, and is the assent)."""

    scopes: frozenset[str]
    research_needs_assent: bool


@dataclass(frozen=True)
class ConsentPolicy:
    vision_gate_open: bool = False  # the owner's deploy decision, never the pilot build's (AGENTS.md)

    @property
    def allowed_scopes(self) -> frozenset[str]:
        return PILOT_SCOPES | {VISION} if self.vision_gate_open else PILOT_SCOPES

    def rules_for(self, band: AgeBand) -> BandRules:
        """The rules of a band. The scopes are the same for both until the owner's decisions say otherwise (FAM-Q12, FAM-Q13); the
        minor's assent is the one difference that FAM-D2 states."""
        return BandRules(self.allowed_scopes, research_needs_assent=band is AgeBand.MINOR)


@dataclass(frozen=True)
class ConsentRequest:
    scopes: frozenset[str]
    accepted_disclosure: frozenset[str]  # the registry entry hashes the account holder was shown and accepted
    ai_notice_version: str  # the version of the AI notice the account holder was shown
    evidence_ref: str = ""  # a grant needs it, an update does not: a minor's guardian's evidence, or the adult's authenticated session
    research_assent: bool = False  # a minor's own assent to `research` was asked for and given (FAM-D2); an adult's consent is their own


@dataclass(frozen=True)
class ConsentDone:
    learner_id: str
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
    retention: str = ""  # how long the processor keeps it, in the registry's words; empty while the registry states none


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
                 policy: ConsentPolicy = ConsentPolicy(), *, self_verifier: SelfConsentVerifier | None = None) -> None:
        self._db = db
        self._gates = gates
        self._records = records
        self._reconsents = reconsents
        self._verifier = verifier
        self._self_verifier = self_verifier  # an adult's consent is refused while there is none (fail closed)
        self._registry = registry
        self._notices = notices
        self._clock = clock
        self._policy = policy

    def offer(self, scopes: frozenset[str]) -> ConsentOffer:
        items = tuple(
            DisclosureItem(row.entry.hash, row.entry.processor, row.entry.legal_entity, row.entry.region,
                           row.entry.purpose, row.entry.data_categories, row.scopes, row.entry.retention)
            for row in self._registry.rows() if row.active and row.scopes & scopes)
        return ConsentOffer(self._notices.current_version(), self._registry.required_for(scopes), items)

    def grant(self, party: Party, learner_id: str, request: ConsentRequest) -> ConsentDone | Refused:
        """The account holder's consent: a guardian's for a minor, the learner's own for an adult."""
        refusal = self._shown_and_offered(party, learner_id, request)
        if refusal is not None:
            return refusal
        verified = self._verify(party, learner_id, request)
        if isinstance(verified, NotVerified):
            return Refused("not-verified", verified.reason)
        try:
            command = GrantConsent(request.scopes, verified.vpc_ref, request.accepted_disclosure,
                                   self._registry.required_for(request.scopes), party)
        except ValueError:  # the verification answered with a reference that is no reference
            return Refused("not-verified", "invalid-reference")
        return self._decide(party, learner_id, command, "granted", request)

    def update(self, party: Party, learner_id: str, request: ConsentRequest) -> ConsentDone | Refused:
        """A scope change, or a re-consent to a disclosure that changed (FAM-D11): the consent epoch moves."""
        refusal = self._shown_and_offered(party, learner_id, request)
        if refusal is not None:
            return refusal
        command = UpdateConsent(request.scopes, request.accepted_disclosure, self._registry.required_for(request.scopes), party)
        return self._decide(party, learner_id, command, "updated", request)

    def revoke(self, party: Party, learner_id: str) -> ConsentDone | Refused:
        """Withdraws the consent. Asked by the account holder only (FAM-D35): a minor cannot revoke their own (FAM-Q16)."""
        refusal = self._is_the_holder(party, learner_id)
        if refusal is not None:
            return refusal
        return self._decide(party, learner_id, RevokeConsent(), "revoked", None)

    def delete(self, party: Party, learner_id: str) -> ConsentDone | Refused:
        """Closes the gate at once (`Deleted`, absorbing); the purge of every schema follows (`PurgeService`). Asked by the
        account holder only."""
        refusal = self._is_the_holder(party, learner_id)
        if refusal is not None:
            return refusal
        return self._decide(party, learner_id, RequestDeletion(), "deleted", None)

    def _verify(self, party: Party, learner_id: str, request: ConsentRequest) -> Verified | NotVerified:
        if isinstance(party, GuardianScope):
            return self._verifier.verify(VerificationRequest(party.guardian_id, learner_id, request.evidence_ref, request.scopes))
        if self._self_verifier is None:
            return NotVerified("no-self-verification")
        return self._self_verifier.verify(SelfConsentRequest(learner_id, request.evidence_ref, request.scopes))

    def _is_the_holder(self, party: Party, learner_id: str) -> Refused | None:
        """The party is in a relation to the learner and is the kind that holds the account: a guardian for a minor, the learner
        for an adult. The service checks it where the gate's command has no party to check (revocation, deletion) and, early,
        where it saves a verification that the gate would refuse afterwards."""
        held = self._band_held_by(party, learner_id)
        return held if isinstance(held, Refused) else None

    def _band_held_by(self, party: Party, learner_id: str) -> AgeBand | Refused:
        """The learner's band when the party holds their account, else the refusal."""
        if isinstance(party, GuardianScope):
            if not party.covers(learner_id):
                return Refused("not-your-learner")
        elif party.learner_id != learner_id:
            return Refused("not-your-learner")
        with self._db.begin(scope=_learner_of(party, learner_id)) as tx:
            band = self._gates.band_of(tx, learner_id)
        if band is None:
            return Refused("unknown-learner")
        if _kind_of(party) is not holder_of(band):
            return Refused("party-not-allowed")
        return band

    def _shown_and_offered(self, party: Party, learner_id: str, request: ConsentRequest) -> Refused | None:
        band = self._band_held_by(party, learner_id)
        if isinstance(band, Refused):
            return band
        rules = self._policy.rules_for(band)
        if not request.scopes <= rules.scopes:
            return Refused("scope-not-offered")
        if request.ai_notice_version != self._notices.current_version():
            return Refused("ai-notice-not-shown")
        if RESEARCH in request.scopes and rules.research_needs_assent and not request.research_assent:
            return Refused("research-assent-required")
        if not all(is_valid_id(entry_hash) for entry_hash in request.accepted_disclosure):
            return Refused("invalid-request")  # a client sent what is not the hash of a processor entry
        return None

    def _decide(self, party: Party, learner_id: str, command: Command, kind: str,
                request: ConsentRequest | None) -> ConsentDone | Refused:
        # the party is the learner or covers them (checked by every caller)
        with self._db.begin(scope=_learner_of(party, learner_id)) as tx:
            try:
                outcome = self._gates.apply(tx, learner_id, command)
            except UnknownLearner:
                return Refused("unknown-learner")
            if isinstance(outcome, Rejection):
                return Refused(outcome.code)
            self._records.append(tx, ConsentRecord(
                learner_id, outcome.epoch, kind, _kind_of(party).value, _id_of(party), self._clock.now(), outcome.scopes,
                outcome.disclosure, outcome.vpc_ref, None if request is None else request.ai_notice_version,
                request is not None and (request.research_assent or (isinstance(party, LearnerScope) and RESEARCH in request.scopes))))
            self._reconsents.delete(tx, learner_id)  # whatever was asked of the account holder is answered, or moot
        return ConsentDone(learner_id, outcome.epoch, kind)


def _kind_of(party: Party) -> PartyKind:
    return PartyKind.GUARDIAN if isinstance(party, GuardianScope) else PartyKind.SELF


def _id_of(party: Party) -> str:
    return party.guardian_id if isinstance(party, GuardianScope) else party.learner_id


def _learner_of(party: Party, learner_id: str) -> LearnerScope:
    """The scope of the transaction about this learner: the learner's own, or the guardian's narrowed to them."""
    return party.learner(learner_id) if isinstance(party, GuardianScope) else party
