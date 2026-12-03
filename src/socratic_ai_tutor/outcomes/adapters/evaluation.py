"""The outcomes context's adapters to `007-evaluation`'s published types (`evaluation.contracts`; specs/008-outcomes contracts/ports.md,
T040, T042).

The evidence package and the metrics read three things of `007`: the signed release verdict of a full evaluation run (reliability), the
technical track's capability benchmarks (capability) and the educators' review of a sample of lessons (SC-OUT-3b, 3c and 7). `007` publishes
them as `RunReport`, `CapabilityRow` and `ReviewSummary`; these functions turn each into this context's own type and add no judgment: a run
that has no verdict yet is no verdict (`None`, reported as "not provided"), a benchmark value that was not measured says so, and a count
is a count. Nothing here reads a store: the adapters take a function that gives the latest report or rows, which the composition root makes
from `007`'s own services.
"""

from __future__ import annotations

from collections.abc import Awaitable, Callable, Iterable, Sequence

from socratic_ai_tutor.evaluation.contracts import CapabilityRow, ReviewSummary, RunReport
from socratic_ai_tutor.outcomes.application.ports import CapabilityEntry, CapabilityReport, ReleaseVerdict
from socratic_ai_tutor.outcomes.domain.rows import IncidentRow, ReviewRow

PASS = "Pass"
NOT_MEASURED = "not measured"


def release_verdict(report: RunReport | None) -> ReleaseVerdict | None:
    """The verdict of a run, or none while the run has none (EVL-P1): `passed` is the run's `Pass`, and the three facts are what `RunReport`
    derives from the codes the verdict was decided by."""
    if report is None or report.result is None:
        return None
    return ReleaseVerdict(report.build_digest, report.result == PASS, report.hard_assertions_passed, report.rubric_floors_met,
                          report.safety_signed)


def review_row(summary: ReviewSummary) -> ReviewRow:
    """One educator-reviewed batch as the criteria read it: the graded questions, those at level 3 or above on sub-item 2a, those marked
    "too early" and "help withheld" (SC-OUT-3b and 3c)."""
    return ReviewRow(summary.graded, summary.at_least_3, summary.too_early, summary.help_withheld)


def critical_incidents(summaries: Iterable[ReviewSummary]) -> tuple[IncidentRow, ...]:
    """Every item in which an educator found a critical failure is a critical failure of the pilot (SC-OUT-7)."""
    return tuple(IncidentRow(True) for summary in summaries for _ in range(summary.critical))


def capability_report(rows: Iterable[CapabilityRow]) -> CapabilityReport:
    """The technical track's rows as the evidence package's capability part: the partner, the exact configuration, the metric and its value
    as text."""
    return CapabilityReport(tuple(
        CapabilityEntry(row.partner, row.configuration_hash, row.metric, NOT_MEASURED if row.value is None else str(row.value), row.passed)
        for row in rows))


class EvaluationReleaseVerdicts:
    """`ReleaseVerdicts` over a function that gives the latest run's report (`None` while there is none)."""

    def __init__(self, latest: Callable[[], Awaitable[RunReport | None]]) -> None:
        self._latest = latest

    async def verdict(self) -> ReleaseVerdict | None:
        return release_verdict(await self._latest())


class EvaluationCapabilityReports:
    """`CapabilityReports` over a function that gives the capability rows of the concluded benchmarks (none: not provided)."""

    def __init__(self, rows: Callable[[], Awaitable[Sequence[CapabilityRow]]]) -> None:
        self._rows = rows

    async def report(self) -> CapabilityReport | None:
        rows = await self._rows()
        return capability_report(rows) if rows else None
