"""A guardian's acknowledgement of a safety block (specs/004-family FR-FAM-6, FAM-D7; invariant FAM-I3 (c))."""

from __future__ import annotations

from dataclasses import dataclass

from arkacademy.family.application.gate_service import GateService
from arkacademy.family.application.ports import Database, UnknownChild
from arkacademy.family.application.refusal import Refused
from arkacademy.family.domain.child_gate import AcknowledgeSafety
from arkacademy.shared.result import Rejection
from arkacademy.shared.scope import GuardianScope


@dataclass(frozen=True)
class Acknowledged:
    child_id: str
    cause_event_id: str
    blocks_left: int  # a lesson can start only when none is left


class SafetyAckService:
    def __init__(self, db: Database, gates: GateService) -> None:
        self._db = db
        self._gates = gates

    def acknowledge(self, scope: GuardianScope, child_id: str, cause_event_id: str) -> Acknowledged | Refused:
        """Clears the one block that names this cause, and announces it to `005-safety` (`family.safety_ack`) with the
        guardian's id, in the same transaction. The guardian read the notice in the portal before confirming."""
        if not scope.covers(child_id):
            return Refused("not-a-guardian-of-this-child")
        with self._db.begin(scope=scope.learner(child_id)) as tx:
            try:
                outcome = self._gates.apply(tx, child_id, AcknowledgeSafety(scope, cause_event_id))
            except UnknownChild:
                return Refused("unknown-child")
            if isinstance(outcome, Rejection):
                return Refused(outcome.code)
        return Acknowledged(child_id, cause_event_id, len(outcome.blocks))
