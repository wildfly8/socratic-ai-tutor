"""The acceptance decision's use cases: freeze, issue, verify (specs/008-outcomes OUT-I5, OUT-D5, OUT-D9; T036).

The numbers of a decision are a pure function of the locked protocol and one frozen snapshot: the metrics of `domain/metrics.py` and the
pinned analysis' estimates (`AnalysisPort`), merged. The decision names the protocol, the snapshot and the digest of the code that computed
it; `issue` computes it from the snapshot it is *given the hash of*, read from the snapshot store and never from live data (the
counterexample to induction of OUT-I5 is an analysis that reads live tables), and `verify` recomputes it from those three references
and compares. Issuing is the owner's word (an argument here; nothing in this package makes one).
"""

from __future__ import annotations

from collections.abc import Mapping
from pathlib import Path
from typing import cast

from socratic_ai_tutor.outcomes.domain import canonical as canonical_module
from socratic_ai_tutor.outcomes.domain import cost as cost_module
from socratic_ai_tutor.outcomes.domain import decision as D
from socratic_ai_tutor.outcomes.domain import metrics as metrics_module
from socratic_ai_tutor.outcomes.domain import protocol as P
from socratic_ai_tutor.outcomes.domain import rows as rows_module
from socratic_ai_tutor.outcomes.domain.canonical import sha256_hex
from socratic_ai_tutor.outcomes.domain.owner import OwnerWord
from socratic_ai_tutor.outcomes.domain.snapshot import Snapshot
from socratic_ai_tutor.shared.clock import Clock
from socratic_ai_tutor.shared.result import Rejection

from .ports import PILOT_PROTOCOL_ID, AnalysisPort, OutcomesUnitOfWork, decision_stream, protocol_stream
from .snapshot import SnapshotExporter

CODE_MODULES = (canonical_module, cost_module, D, metrics_module, rows_module)


def code_digest() -> str:
    """The digest of the domain code that computes the numbers besides the pinned analysis (metrics, cost, the rule, the rows)."""
    return sha256_hex("".join(sha256_hex(Path(str(module.__file__)).read_text(encoding="utf-8")) for module in CODE_MODULES))


def merge_observations(measured: Mapping[str, D.Observation], learned: Mapping[str, D.Observation]) -> dict[str, D.Observation]:
    """The metrics' observations, completed by the analysis': an estimate with its interval, or an interval for a value the metrics hold."""
    merged = dict(measured)
    for endpoint_id, observation in learned.items():
        known = merged.get(endpoint_id)
        if known is not None and known.value is not None and observation.value is None:
            merged[endpoint_id] = D.Observation(known.value, observation.lower, observation.upper)
        else:
            merged[endpoint_id] = observation
    return merged


def pipeline(analysis: AnalysisPort) -> D.AnalysisFn:
    """The pure function that a decision is computed by: the domain metrics and the pinned analysis, with the digest of both."""
    def compute(request: D.AnalysisInput) -> D.AnalysisOutput:
        learned = analysis.run(request)
        measured = metrics_module.compute(request.snapshot, request.content)
        return D.AnalysisOutput(sha256_hex(f"{analysis.digest}:{code_digest()}"), merge_observations(measured, learned.observations))

    return compute


class DecisionService:
    def __init__(self, uow: OutcomesUnitOfWork, exporter: SnapshotExporter, analysis: AnalysisPort, clock: Clock, *,
                 protocol_id: str = PILOT_PROTOCOL_ID) -> None:
        self._uow, self._exporter, self._analysis, self._clock, self._protocol_id = uow, exporter, analysis, clock, protocol_id

    async def freeze(self) -> Snapshot | Rejection:
        """Freeze the data in a snapshot (idempotent: the same data gives the same snapshot)."""
        return await self._exporter.export()

    async def issue(self, snapshot_hash: str, word: OwnerWord | None) -> D.Decision | Rejection:
        async with self._uow.begin() as tx:
            protocol = P.fold(await tx.read(protocol_stream(self._protocol_id)))
            if protocol is None or protocol.locked_hash is None:
                return Rejection("protocol_not_locked", "a decision rests on the locked protocol")
            snapshot = await tx.snapshot(snapshot_hash)
            if snapshot is None:
                return Rejection("unknown_snapshot", "no snapshot has this name")
            stream = decision_stream(protocol.locked_hash)
            log = list(await tx.read(stream))
            outcome = D.decide(D.fold(log), D.Issue(protocol, snapshot, pipeline(self._analysis), word, self._clock.now()))
            if isinstance(outcome, Rejection):
                return outcome
            await tx.append(stream, outcome)
            # a repeat returns the decision that stands
            return outcome[0].decision if outcome else cast(D.Decision, D.fold(log).of(protocol.locked_hash))

    async def verify(self) -> bool | None:
        """OUT-I5 (b): recompute the decision from the protocol, the snapshot and the analysis it names; none if there is no decision."""
        async with self._uow.begin() as tx:
            protocol = P.fold(await tx.read(protocol_stream(self._protocol_id)))
            if protocol is None or protocol.locked_hash is None:
                return None
            decision = D.fold(await tx.read(decision_stream(protocol.locked_hash))).of(protocol.locked_hash)
            if decision is None:
                return None
            snapshot = await tx.snapshot(decision.snapshot_hash)
            return snapshot is not None and D.reproduces(decision, protocol, snapshot, pipeline(self._analysis))
