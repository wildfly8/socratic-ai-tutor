"""Entitlement: a learner's access to lessons as `pilot` or `paid`, recorded and never billed here (specs/004-family FR-FAM-10, FAM-D13).

The product holds no card or bank data and integrates no payment provider: a pilot entitlement comes from `008-outcomes`
(enrolment), a paid one from billing outside the product. This service records what they tell it.
"""

from __future__ import annotations

from socratic_ai_tutor.family.application.identity import learner_scope
from socratic_ai_tutor.family.application.ports import Database, EntitlementRows, GateRows
from socratic_ai_tutor.family.application.refusal import Refused
from socratic_ai_tutor.family.contracts import ENTITLEMENT_KINDS, Entitlement
from socratic_ai_tutor.family.domain.learner_gate import Consent
from socratic_ai_tutor.shared.clock import Clock


class EntitlementService:
    def __init__(self, db: Database, rows: EntitlementRows, gate_rows: GateRows, clock: Clock) -> None:
        self._db = db
        self._rows = rows
        self._gate_rows = gate_rows
        self._clock = clock

    def record(self, learner_id: str, kind: str) -> Entitlement | Refused:
        """Sets the learner's entitlement; recording the kind they already have changes nothing (a redelivered message)."""
        if kind not in ENTITLEMENT_KINDS:
            return Refused("unknown-kind")
        with self._db.begin(scope=learner_scope(learner_id)) as tx:
            gate = self._gate_rows.peek(tx, learner_id)
            if gate is None:
                return Refused("unknown-learner")
            if gate.consent is Consent.DELETED:
                return Refused("consent-deleted")
            current = self._rows.get(tx, learner_id)
            if current is not None and current.kind == kind:
                return current
            entitlement = Entitlement(learner_id, kind, self._clock.now())
            self._rows.put(tx, entitlement)
        return entitlement

    def entitlement_of(self, learner_id: str) -> Entitlement | None:
        with self._db.begin(scope=learner_scope(learner_id)) as tx:
            return self._rows.get(tx, learner_id)
