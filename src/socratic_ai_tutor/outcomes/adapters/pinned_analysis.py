"""The adapter to the pinned analysis package `analysis/` (specs/008-outcomes OUT-D9, OUT-I5 S2; T036).

`AnalysisPort` over `analysis.run`: the snapshot's tables in their canonical JSON form, the protocol's analysis plan and the derived
seed go in; the estimates and intervals come out as exact fractions. The package is imported when it is first used, so that a
deployment that does not carry it fails there, loudly, and not at import. It is a pure function: the adapter holds no state and
reads nothing but its request.
"""

from __future__ import annotations

from fractions import Fraction
from typing import Any

from socratic_ai_tutor.outcomes.domain.canonical import to_jsonable
from socratic_ai_tutor.outcomes.domain.decision import AnalysisInput, AnalysisOutput, Observation


def _fraction(value: str | None) -> Fraction | None:
    return None if value is None else Fraction(value)


class PinnedAnalysis:
    @property
    def digest(self) -> str:
        import analysis

        return str(analysis.digest())

    def report(self, request: AnalysisInput) -> dict[str, Any]:
        """The analysis' whole result: the estimates, the commercial interval and the sensitivity analyses."""
        import analysis

        plan = {"estimator": request.content.analysis.estimator, "draws": request.content.analysis.draws,
                "interval_percent": request.content.analysis.interval_percent}
        return dict(analysis.run(to_jsonable(request.snapshot.tables), plan, request.seed))

    def run(self, request: AnalysisInput) -> AnalysisOutput:
        result = self.report(request)
        observations = {endpoint_id: Observation(_fraction(found["value"]), _fraction(found["lower"]), _fraction(found["upper"]))
                        for endpoint_id, found in result["estimates"].items()}
        for endpoint_id, found in result["commercial"].items():  # an interval for a share that the metrics hold
            observations[endpoint_id] = Observation(None, _fraction(found["lower"]), _fraction(found["upper"]))
        return AnalysisOutput(str(result["digest"]), observations)
