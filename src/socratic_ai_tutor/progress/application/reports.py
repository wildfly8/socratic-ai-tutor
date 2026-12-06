"""The learner's report (specs/002-learner-progress FR-LRN-6, FR-LRN-7, LRN-D6, LRN-D7, LRN-D16; invariant LRN-I4).

`render` is the weekly job: in one write transaction it renders a report of the learner's progress as it stands and keeps it (a
report is an immutable snapshot, stored once per cut-off and period). `view` and `text` are what the learner's screen and, for a
minor, the guardian portal serve: the current progress as a report, computed in a read-only transaction, never stored, and only for
a learner in the requester's scope (PLT-P2): the learner themself, or the guardian of a minor. The text is a fixed template over the
typed fields (`templates.py`), for the learner or the guardian; no model is called anywhere on this path. A learner whose consent is
not active is served an empty report (FAM-I3, FAM-P1).
"""

from __future__ import annotations

from socratic_ai_tutor.curriculum.contracts import ConceptLabels
from socratic_ai_tutor.progress.contracts import Audience, DatedConcept, ReportPeriodView, ReportView
from socratic_ai_tutor.progress.domain.progress import LearnerProgress
from socratic_ai_tutor.progress.domain.report import ProgressReport, ReportPeriod
from socratic_ai_tutor.shared.learnerdata import Nickname
from socratic_ai_tutor.shared.scope import GuardianScope, LearnerScope, ScopeError

from .ports import ProgressUnitOfWork, drop_reason
from .templates import render_text


def to_view(report: ProgressReport) -> ReportView:
    return ReportView(
        learner_id=report.learner_id,
        cut_off=report.cut_off,
        period=None if report.period is None else ReportPeriodView(report.period.start, report.period.end),
        met=tuple(DatedConcept(d.concept_id, d.day) for d in report.met),
        articulated=tuple(DatedConcept(d.concept_id, d.day) for d in report.articulated),
        understood=report.understood,
        sessions_completed=report.sessions_completed,
        active_minutes=report.active_minutes,
    )


def _period(view: ReportPeriodView | None) -> ReportPeriod | None:
    return None if view is None else ReportPeriod(view.start, view.end)


def _in_scope(scope: LearnerScope | GuardianScope, learner_id: str) -> str:
    """The learner's id, once the scope covers them: the learner themself, or the guardian of a minor in their scope."""
    if isinstance(scope, GuardianScope):
        return scope.learner(learner_id).learner_id
    if isinstance(scope, LearnerScope) and scope.learner_id == learner_id:
        return learner_id
    raise ScopeError("the learner is not in this scope")


class ReportService:
    def __init__(self, uow: ProgressUnitOfWork, labels: ConceptLabels) -> None:
        self._uow = uow
        self._labels = labels

    async def render(self, learner_id: str, period: ReportPeriodView | None = None) -> ReportView | None:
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

    async def view(self, scope: LearnerScope | GuardianScope, learner_id: str, period: ReportPeriodView | None = None) -> ReportView:
        learner = _in_scope(scope, learner_id)
        async with self._uow.begin(learner, read_only=True) as tx:
            progress = LearnerProgress(learner) if drop_reason(tx.token) is not None else await tx.load()
        return to_view(progress.render_report(_period(period))[1])

    async def text(self, scope: LearnerScope | GuardianScope, learner_id: str, audience: Audience,
                   period: ReportPeriodView | None = None, name: Nickname | None = None) -> str:
        view = await self.view(scope, learner_id, period)
        stated = {d.concept_id for d in view.met + view.articulated} | set(view.understood)
        labels = await self._labels.labels(sorted(stated))
        return render_text(view, audience, labels, name)
