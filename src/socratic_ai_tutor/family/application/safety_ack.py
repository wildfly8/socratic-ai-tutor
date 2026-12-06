"""The account holder's acknowledgement of a safety block (specs/004-family FR-FAM-6, FAM-D7; invariant FAM-I3 (c)): a guardian of
the learner for a minor, the learner themselves for an adult, after reading the notice in the portal or on the settings screen."""

from __future__ import annotations

from dataclasses import dataclass

from socratic_ai_tutor.family.application.gate_service import GateService
from socratic_ai_tutor.family.application.ports import Database, UnknownLearner
from socratic_ai_tutor.family.application.refusal import Refused
from socratic_ai_tutor.family.domain.learner_gate import AcknowledgeSafety, Party
from socratic_ai_tutor.shared.result import Rejection
from socratic_ai_tutor.shared.scope import GuardianScope


@dataclass(frozen=True)
class Acknowledged:
    learner_id: str
    cause_event_id: str
    blocks_left: int  # a lesson can start only when none is left


class SafetyAckService:
    def __init__(self, db: Database, gates: GateService) -> None:
        self._db = db
        self._gates = gates

    def acknowledge(self, party: Party, learner_id: str, cause_event_id: str) -> Acknowledged | Refused:
        """Clears the one block that names this cause, and announces it to `005-safety` (`family.safety_ack`) with the party's
        kind and id, in the same transaction. The party read the notice before confirming; the gate decides that the party is the
        account holder (`party-not-allowed` otherwise)."""
        if isinstance(party, GuardianScope):
            if not party.covers(learner_id):
                return Refused("not-a-guardian-of-this-learner")
            scope = party.learner(learner_id)
        else:
            if party.learner_id != learner_id:
                return Refused("not-your-learner")
            scope = party
        with self._db.begin(scope=scope) as tx:
            try:
                outcome = self._gates.apply(tx, learner_id, AcknowledgeSafety(party, cause_event_id))
            except UnknownLearner:
                return Refused("unknown-learner")
            if isinstance(outcome, Rejection):
                return Refused(outcome.code)
        return Acknowledged(learner_id, cause_event_id, len(outcome.blocks))
