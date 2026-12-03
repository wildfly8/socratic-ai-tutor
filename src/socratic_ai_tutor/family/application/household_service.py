"""Guardians, children and the scopes that let a guardian act for a child (specs/004-family FR-FAM-1, FAM-D1).

The authentication of a guardian (an account, a password, a mobile identity) is the portal's and the platform's: the
methods here take the guardian id that was authenticated, or the scope issued for it. This service is the issuer of
those scopes (`ScopeIssuer`) and of the guardians' contacts (`GuardianContacts`).
"""

from __future__ import annotations

from socratic_ai_tutor.family.application.identity import NOTIFIER_ROLE, learner_scope, sign_in_scope
from socratic_ai_tutor.family.application.ports import Database, GateRows, HouseholdRows
from socratic_ai_tutor.family.application.refusal import Refused
from socratic_ai_tutor.family.contracts import GuardianContactRecord
from socratic_ai_tutor.family.domain.child_gate import ChildGate, Consent
from socratic_ai_tutor.family.domain.household import ChildProfile, Guardian, Household
from socratic_ai_tutor.shared.childdata import GuardianContact, Interests, Nickname
from socratic_ai_tutor.shared.ids import IdGenerator
from socratic_ai_tutor.shared.result import Rejection
from socratic_ai_tutor.shared.scope import GuardianScope, LearnerScope, ScopeError

# The fixed list of interests a child profile may hold (FR-FAM-1). The educators decide it (FAM-Q5): until they do, these
# neutral topics stand in, and the list is configuration, not code.
DEFAULT_INTERESTS = frozenset({"animals", "colors", "music", "numbers", "shapes", "sports", "stories", "vehicles"})


class HouseholdService:
    def __init__(self, db: Database, households: HouseholdRows, gate_rows: GateRows, ids: IdGenerator,
                 offered_interests: frozenset[str] = DEFAULT_INTERESTS) -> None:
        self._db = db
        self._households = households
        self._gate_rows = gate_rows
        self._ids = ids
        self._offered = offered_interests

    def create_household(self, contact: GuardianContact, channel: str) -> Household:
        """A guardian signs up: a household with them in it."""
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

    def add_child(self, scope: GuardianScope, nickname: Nickname, age_band: int, interests: Interests) -> ChildProfile | Refused:
        """A pseudonymous profile, and its gate (a second transaction: a child without a gate has no consent and no lesson)."""
        profile = ChildProfile(self._ids.new(), nickname, age_band, interests)
        with self._db.begin(scope=scope) as tx:
            household = self._households.of_guardian(tx, scope.guardian_id)
            if household is None:
                return Refused("unknown-guardian")
            outcome = household.add_child(profile, self._offered)
            if isinstance(outcome, Rejection):
                return Refused(outcome.code)
            self._households.put(tx, outcome)
        with self._db.begin(scope=learner_scope(profile.child_id)) as tx:  # the new child's own scope: the gate is theirs
            self._gate_rows.create(tx, ChildGate(profile.child_id))
        return profile

    def update_child(self, scope: GuardianScope, profile: ChildProfile) -> ChildProfile | Refused:
        if not scope.covers(profile.child_id):
            return Refused("not-your-child")
        with self._db.begin(scope=scope) as tx:
            household = self._households.of_child(tx, profile.child_id)
            if household is None:
                return Refused("unknown-child")
            outcome = household.update_child(profile, self._offered)
            if isinstance(outcome, Rejection):
                return Refused(outcome.code)
            self._households.put(tx, outcome)
        return profile

    def child(self, scope: GuardianScope, child_id: str) -> ChildProfile | Refused:
        if not scope.covers(child_id):
            return Refused("not-your-child")
        with self._db.begin(scope=scope) as tx:
            household = self._households.of_child(tx, child_id)
        profile = None if household is None else household.child(child_id)
        return Refused("unknown-child") if profile is None else profile

    # --- ScopeIssuer ---------------------------------------------------------------------------------------------------

    def guardian_scope(self, guardian_id: str) -> GuardianScope:
        with self._db.begin(scope=sign_in_scope(guardian_id)) as tx:  # the authenticated guardian's own id, before the household is read
            household = self._households.of_guardian(tx, guardian_id)
        if household is None:
            raise ScopeError("the guardian is not known")
        scope = household.scope_of(guardian_id)
        assert isinstance(scope, GuardianScope)  # the guardian is in the household that was found by their id
        return scope

    def learner_scope(self, child_id: str) -> LearnerScope:
        with self._db.begin(scope=learner_scope(child_id)) as tx:  # a child's scope sees the child's own profile and no household
            known = self._households.has_child(tx, child_id)
        if not known:
            raise ScopeError("the child is not known")
        return LearnerScope(child_id)

    # --- GuardianContacts ---------------------------------------------------------------------------------------------

    def contacts_for(self, child_id: str) -> tuple[GuardianContactRecord, ...]:
        with self._db.begin(role=NOTIFIER_ROLE) as tx:  # the notifier reads across households; it writes nothing
            household = self._households.of_child(tx, child_id)
            consent = self._gate_rows.consent_of(tx, child_id)  # the status only: not the ledger, not the log
        if household is None or consent is None or consent is Consent.DELETED:
            return ()
        return tuple(GuardianContactRecord(g.guardian_id, g.channel, g.contact) for g in household.guardians)
