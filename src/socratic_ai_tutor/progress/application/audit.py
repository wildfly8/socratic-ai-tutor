"""The two nightly audits (specs/002-learner-progress SC-LRN-2, SC-LRN-4; tasks T090, T091).

`audit_outbox` compares the evidence events that `001-tutoring` published with the `processed_events` rows: every one is applied
or dropped for a recorded reason, or it is reported missing. `audit_reports` re-renders every stored report from the evidence and
session facts of its own cut-off and reports those that differ (100 % must be identical).
"""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass

from .ports import Handled, ProcessedRecord, ProgressStore


@dataclass(frozen=True)
class OutboxAudit:
    published: int
    missing: tuple[str, ...]  # event ids that were published and neither applied nor dropped for a recorded reason

    @property
    def ok(self) -> bool:
        return not self.missing


def audit_outbox(published: Iterable[str], processed: Iterable[ProcessedRecord]) -> OutboxAudit:
    accounted = {r.event_id for r in processed
                 if r.handled in (Handled.APPLIED, Handled.DUPLICATE, Handled.CONFLICT) or (r.handled is Handled.DROPPED and r.reason)}
    ids = set(published)
    return OutboxAudit(len(ids), tuple(sorted(ids - accounted)))


@dataclass(frozen=True)
class ReportAudit:
    checked: int
    mismatched: tuple[tuple[str, int], ...]  # (learner id, cut-off) of each report that does not re-render identically

    @property
    def ok(self) -> bool:
        return not self.mismatched


async def audit_reports(store: ProgressStore) -> ReportAudit:
    checked, mismatched = 0, []
    for learner_id in await store.learner_ids():
        async with store.begin(learner_id, read_only=True) as tx:
            progress = await tx.load()
        for report in progress.reports:
            checked += 1
            # a cut-off the learner never reached cannot be re-rendered: it differs
            identical = report.cut_off <= progress.version and progress.render_report(report.period, report.cut_off)[1] == report
            if not identical:
                mismatched.append((learner_id, report.cut_off))
    return ReportAudit(checked, tuple(mismatched))
