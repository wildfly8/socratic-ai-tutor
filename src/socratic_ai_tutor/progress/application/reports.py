"""Guardian reports (specs/002-learner-progress FR-LRN-6, FR-LRN-7, LRN-D6, LRN-D7; invariant LRN-I4).

`render` is the weekly job: in one write transaction it renders a report of the learner's progress as it stands and keeps it (a
report is an immutable snapshot, stored once per cut-off and period). `view` and `text` are what the parent portal serves a
guardian: the current progress as a report, computed in a read-only transaction, never stored, and only for a child in the
guardian's scope (PLT-P2). The text is a fixed template over the typed fields (`templates.py`); no model is called anywhere on
this path.
"""

from __future__ import annotations

from socratic_ai_tutor.curriculum.contracts import WordLabels
from socratic_ai_tutor.progress.contracts import DatedWord, GuardianReportView, Language, ReportPeriodView
from socratic_ai_tutor.progress.domain.report import GuardianReport, ReportPeriod
from socratic_ai_tutor.shared.childdata import Nickname
from socratic_ai_tutor.shared.scope import GuardianScope

from .ports import ProgressUnitOfWork, drop_reason
from .templates import render_text


def to_view(report: GuardianReport) -> GuardianReportView:
    return GuardianReportView(
        learner_id=report.learner_id,
        cut_off=report.cut_off,
        period=None if report.period is None else ReportPeriodView(report.period.start, report.period.end),
        met=tuple(DatedWord(d.item_id, d.day) for d in report.met),
        recalled=tuple(DatedWord(d.item_id, d.day) for d in report.recalled),
        mastered=report.mastered,
        lessons_completed=report.lessons_completed,
        active_minutes=report.active_minutes,
    )


def _period(view: ReportPeriodView | None) -> ReportPeriod | None:
    return None if view is None else ReportPeriod(view.start, view.end)


class ReportService:
    def __init__(self, uow: ProgressUnitOfWork, labels: WordLabels) -> None:
        self._uow = uow
        self._labels = labels

    async def render(self, learner_id: str, period: ReportPeriodView | None = None) -> GuardianReportView | None:
        """The weekly job: render and keep the report of this learner's progress now; none for a learner whose consent is not
        active (nothing is written for them, FAM-P1)."""
        async with self._uow.begin(learner_id) as tx:
            if drop_reason(tx.token) is not None:
                return None
            before = await tx.load()
            after, report = before.render_report(_period(period))
            if after is not before:
                await tx.save(after)
        return to_view(report)

    async def view(self, scope: GuardianScope, child_id: str, period: ReportPeriodView | None = None) -> GuardianReportView:
        learner = scope.learner(child_id)
        async with self._uow.begin(learner.child_id, read_only=True) as tx:
            progress = await tx.load()
        return to_view(progress.render_report(_period(period))[1])

    async def text(self, scope: GuardianScope, child_id: str, language: Language, period: ReportPeriodView | None = None,
                   child_name: Nickname | None = None) -> str:
        view = await self.view(scope, child_id, period)
        labels = await self._labels.labels(sorted({d.item_id for d in view.met}))
        return render_text(view, language, labels, child_name)
