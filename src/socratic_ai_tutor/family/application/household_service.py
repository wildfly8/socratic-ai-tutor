"""Accounts, learners and the scopes that let a party act for a learner (specs/004-family FR-FAM-1, FR-FAM-14; FAM-D1, FAM-D36).

An account is one of two shapes (FAM-D36): a minor's, held by at least one guardian, or an adult's, which holds the adult alone and
has no guardian. The authentication of a guardian or of a learner (an account, a password, a sign-in provider) is the portal's and
the platform's: the methods here take the id that was authenticated, or the scope issued for it. This service is the issuer of those
scopes (`ScopeIssuer`), of the learner's profile for the contexts that read it (`LearnerProfiles`) and of the notice contacts
(`NoticeContacts`). What a declaration of age, jurisdiction and time zone may be is `enrolment.py`'s; this service stores what
enrolment let through.
"""

from __future__ import annotations

from socratic_ai_tutor.family.application.identity import NOTIFIER_ROLE, learner_scope, sign_in_scope
from socratic_ai_tutor.family.application.ports import Database, GateRows, HouseholdRows
from socratic_ai_tutor.family.application.refusal import Refused
from socratic_ai_tutor.family.contracts import LearnerProfile as LearnerProfileView
from socratic_ai_tutor.family.contracts import NoticeRecipient, Tx
from socratic_ai_tutor.family.domain.band import AgeBand
from socratic_ai_tutor.family.domain.household import (
    Contact,
    Guardian,
    Household,
    Jurisdiction,
    LearnerProfile,
    TimeZone,
)
from socratic_ai_tutor.family.domain.learner_gate import DEFAULT_LIMITS, Consent, LearnerGate, LimitPolicy
from socratic_ai_tutor.shared.ids import IdGenerator
from socratic_ai_tutor.shared.learnerdata import GuardianContact, Nickname
from socratic_ai_tutor.shared.result import Rejection
from socratic_ai_tutor.shared.scope import GuardianScope, LearnerScope, ScopeError


class HouseholdService:
    def __init__(self, db: Database, households: HouseholdRows, gate_rows: GateRows, ids: IdGenerator,
                 limits: LimitPolicy = DEFAULT_LIMITS) -> None:
        self._db = db
        self._households = households
        self._gate_rows = gate_rows
        self._ids = ids
        self._limits = limits

    def create_household(self, contact: GuardianContact, channel: str) -> Household:
        """A guardian signs up: a household with them in it, which holds minors only."""
        household = Household(self._ids.new(), (Guardian(self._ids.new(), channel, contact),))
        with self._db.begin(scope=sign_in_scope(household.guardians[0].guardian_id)) as tx:  # the new guardian's own scope
            self._households.put(tx, household)
        return household

    def add_guardian(self, scope: GuardianScope, contact: GuardianContact, channel: str) -> Household | Refused:
        with self._db.begin(scope=scope) as tx:
            household = self._households.of_guardian(tx, scope.guardian_id)
            if household is None:
                return Refused("unknown-guardian")
            outcome = household.add_guardian(Guardian(self._ids.new(), channel, contact))
            if isinstance(outcome, Rejection):
                return Refused(outcome.code)
            self._households.put(tx, outcome)
        return outcome

    def add_learner(self, scope: GuardianScope, nickname: Nickname, jurisdiction: Jurisdiction,
                  time_zone: TimeZone) -> LearnerProfile | Refused:
        """A minor's pseudonymous profile in the guardian's household, and its gate (a second transaction: a learner without a
        gate has no consent and no lesson). The band is `minor`: a guardian's household holds minors only (FAM-D36)."""
        profile = LearnerProfile(self._ids.new(), nickname, AgeBand.MINOR, jurisdiction, time_zone)
        with self._db.begin(scope=scope) as tx:
            household = self._households.of_guardian(tx, scope.guardian_id)
            if household is None:
                return Refused("unknown-guardian")
            outcome = household.add_learner(profile)
            if isinstance(outcome, Rejection):
                return Refused(outcome.code)
            self._households.put(tx, outcome)
        with self._db.begin(scope=learner_scope(profile.learner_id)) as tx:  # the new learner's own scope: the gate is theirs
            self._gate_rows.create(tx, LearnerGate.new(profile.learner_id, AgeBand.MINOR, self._limits))
        return profile

    def open_adult_account(self, nickname: Nickname, jurisdiction: Jurisdiction, time_zone: TimeZone,
                           contact: Contact) -> LearnerProfile | Refused:
        """An adult's account: the adult alone and no guardian (FAM-D36). The account and the gate are the learner's own rows and
        are written together, in the learner's scope; the account's id is the learner's."""
        profile = LearnerProfile(self._ids.new(), nickname, AgeBand.ADULT, jurisdiction, time_zone, contact)
        household = Household.for_adult(profile.learner_id, profile)
        if isinstance(household, Rejection):  # not reachable: the profile was built as an adult's
            return Refused(household.code)
        with self._db.begin(scope=learner_scope(profile.learner_id)) as tx:
            self._households.put(tx, household)
            self._gate_rows.create(tx, LearnerGate.new(profile.learner_id, AgeBand.ADULT, self._limits))
        return profile

    def update_learner(self, scope: GuardianScope, profile: LearnerProfile) -> LearnerProfile | Refused:
        """A guardian changes a minor's nickname or time zone; the band and the jurisdiction are fixed (FAM-D36)."""
        if not scope.covers(profile.learner_id):
            return Refused("not-your-learner")
        with self._db.begin(scope=scope) as tx:
            household = self._households.of_learner(tx, profile.learner_id)
            if household is None:
                return Refused("unknown-learner")
            outcome = household.update_learner(profile)
            if isinstance(outcome, Rejection):
                return Refused(outcome.code)
            self._households.put(tx, outcome)
        return profile

    def update_own_profile(self, scope: LearnerScope, profile: LearnerProfile) -> LearnerProfile | Refused:
        """A learner changes their own nickname, time zone or (an adult's) contact in their own scope; a minor's profile is the
        guardian's to change (`update_learner`)."""
        if scope.learner_id != profile.learner_id:
            return Refused("not-your-learner")
        if profile.band is not AgeBand.ADULT:
            return Refused("party-not-allowed")
        with self._db.begin(scope=scope) as tx:
            household = self._households.of_learner(tx, profile.learner_id)
            if household is None:
                return Refused("unknown-learner")
            outcome = household.update_learner(profile)
            if isinstance(outcome, Rejection):
                return Refused(outcome.code)
            self._households.put(tx, outcome)
        return profile

    def learner(self, scope: GuardianScope, learner_id: str) -> LearnerProfile | Refused:
        if not scope.covers(learner_id):
            return Refused("not-your-learner")
        with self._db.begin(scope=scope) as tx:
            household = self._households.of_learner(tx, learner_id)
        profile = None if household is None else household.learner(learner_id)
        return Refused("unknown-learner") if profile is None else profile

    def own_profile(self, scope: LearnerScope) -> LearnerProfile | Refused:
        """The learner's own profile, read in their own scope."""
        with self._db.begin(scope=scope) as tx:
            profile = self._households.profile_of(tx, scope.learner_id)
        return Refused("unknown-learner") if profile is None else profile

    # --- ScopeIssuer ---------------------------------------------------------------------------------------------------

    def guardian_scope(self, guardian_id: str) -> GuardianScope:
        with self._db.begin(scope=sign_in_scope(guardian_id)) as tx:  # the authenticated guardian's own id, before the household is read
            household = self._households.of_guardian(tx, guardian_id)
        if household is None:
            raise ScopeError("the guardian is not known")
        scope = household.scope_of(guardian_id)
        assert isinstance(scope, GuardianScope)  # the guardian is in the household that was found by their id
        return scope

    def learner_scope(self, learner_id: str) -> LearnerScope:
        with self._db.begin(scope=learner_scope(learner_id)) as tx:  # a learner's scope sees the learner's own profile and no household
            known = self._households.has_learner(tx, learner_id)
        if not known:
            raise ScopeError("the learner is not known")
        return LearnerScope(learner_id)  # type: ignore[arg-type]

    # --- LearnerProfiles -----------------------------------------------------------------------------------------------

    def profile_of(self, tx: Tx, learner_id: str) -> LearnerProfileView | None:
        """The learner's band, jurisdiction and time zone for `001` and `002`, read in the caller's transaction and scope."""
        profile = self._households.profile_of(tx, learner_id)
        if profile is None:
            return None
        return LearnerProfileView(profile.learner_id, profile.nickname, profile.band.value, profile.jurisdiction.reveal(),
                                  profile.time_zone.reveal())

    # --- NoticeContacts ------------------------------------------------------------------------------------------------

    def contacts_for(self, learner_id: str) -> tuple[NoticeRecipient, ...]:
        """A minor's guardians. An adult's account names none: `005` notifies support only until the owner decides whether an adult
        may name a person to be told (FAM-Q17), and the adult reads the notice in the product."""
        with self._db.begin(role=NOTIFIER_ROLE) as tx:  # the notifier reads across households; it writes nothing
            household = self._households.of_learner(tx, learner_id)
            consent = self._gate_rows.consent_of(tx, learner_id)  # the status only: not the ledger, not the log
        if household is None or consent is None or consent is Consent.DELETED or household.is_adult_account:
            return ()
        return tuple(NoticeRecipient(g.guardian_id, g.channel, g.contact) for g in household.guardians)
