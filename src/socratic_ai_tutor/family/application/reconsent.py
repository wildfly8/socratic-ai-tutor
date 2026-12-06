"""A changed registry asks the account holders again (specs/004-family FR-FAM-8, FAM-D11, FAM-P2; scenario 8).

An entry that the registry gains, or a new entry that replaces a changed one, is in no account holder's disclosure, so no gate
token permits it and the adapter configured for it sends nothing (FAM-P2). This service finds the learners whose consent no
longer covers what their scopes need and asks their account holders to re-consent: a request that the portal shows to the
guardian of a minor and to an adult in their own settings screen, and a notice through a port that the owner connects to a
channel (SAF-Q4; the notifier resolves whom the channel reaches, as the learner's band says). Nothing here contacts anyone.
"""

from __future__ import annotations

from socratic_ai_tutor.family.application.identity import NOTIFIER_ROLE, learner_scope
from socratic_ai_tutor.family.application.ports import (
    Database,
    GateRows,
    GuardianNotifier,
    ReconsentRequest,
    ReconsentRequests,
)
from socratic_ai_tutor.family.contracts import ProcessorRegistry, Tx
from socratic_ai_tutor.family.domain.learner_gate import Consent
from socratic_ai_tutor.shared.clock import Clock


class ReconsentService:
    def __init__(self, db: Database, gate_rows: GateRows, registry: ProcessorRegistry, requests: ReconsentRequests,
                 notifier: GuardianNotifier, clock: Clock) -> None:
        self._db = db
        self._gate_rows = gate_rows
        self._registry = registry
        self._requests = requests
        self._notifier = notifier
        self._clock = clock

    def scan(self) -> tuple[ReconsentRequest, ...]:
        """Compares every consented learner's disclosure with what the registry now needs for their scopes. The account holder (a
        minor's guardian, an adult themselves) is asked once per change: a request that names the same entries as before is left
        alone, and a request that is no longer needed is withdrawn. Returns the requests that are open.

        The job lists the learners as the notifier, which reads across learners and writes nothing; each learner is then
        renewed in a transaction of its own, in that learner's scope, so that no write of the job reaches another learner's row
        (FAM-D18). A run that stops half way has renewed the learners it reached, and the next run goes on from the rest."""
        with self._db.begin(role=NOTIFIER_ROLE) as tx:
            learner_ids = self._gate_rows.learner_ids(tx)
        open_requests = []
        for learner_id in learner_ids:
            with self._db.begin(scope=learner_scope(learner_id)) as tx:
                request = self._renew(tx, learner_id)
            if request is not None:
                open_requests.append(request)
        return tuple(open_requests)

    def _renew(self, tx: Tx, learner_id: str) -> ReconsentRequest | None:
        gate = self._gate_rows.peek(tx, learner_id)
        if gate is None or gate.consent is not Consent.GRANTED:
            self._requests.delete(tx, learner_id)  # no consent, nothing to renew
            return None
        missing = self._registry.required_for(gate.scopes) - gate.disclosure
        if not missing:
            self._requests.delete(tx, learner_id)
            return None
        asked = self._requests.get(tx, learner_id)
        if asked is not None and asked.missing == missing:
            return asked
        self._notifier.ask_to_reconsent(learner_id, missing)
        request = ReconsentRequest(learner_id, missing, self._clock.now())
        self._requests.put(tx, request)
        return request
