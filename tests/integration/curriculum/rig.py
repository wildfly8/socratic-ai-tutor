"""A rig for the application tests: the workflow, the reader and the retrieval service over the in-memory fakes."""

from __future__ import annotations

from dataclasses import dataclass, field

from socratic_ai_tutor.curriculum.adapters.memory import (
    CourseStore,
    FakePreapproval,
    InMemoryCatalog,
    InMemoryEducators,
    ListRetrievalLog,
)
from socratic_ai_tutor.curriculum.application.reader import CurriculumReader
from socratic_ai_tutor.curriculum.application.retrieval import RetrievalService
from socratic_ai_tutor.curriculum.application.workflow import PlanWorkflow
from socratic_ai_tutor.curriculum.contracts.types import PlanRef
from socratic_ai_tutor.curriculum.domain.content import Language
from socratic_ai_tutor.curriculum.domain.plan import PlanContent, PlanVersion
from socratic_ai_tutor.shared.clock import ManualClock
from socratic_ai_tutor.shared.result import Rejection
from tests.property.curriculum.builders import BILINGUAL, EDUCATOR, build_content


@dataclass
class Rig:
    catalog: InMemoryCatalog = field(default_factory=InMemoryCatalog)
    preapproval: FakePreapproval = field(default_factory=FakePreapproval)
    clock: ManualClock = field(default_factory=ManualClock)
    log: ListRetrievalLog = field(default_factory=ListRetrievalLog)

    def __post_init__(self) -> None:
        self.educators = InMemoryEducators({EDUCATOR: False, BILINGUAL: True})
        self.workflow = PlanWorkflow(self.catalog, self.preapproval, self.educators, self.clock)
        self.retrieval = RetrievalService(self.catalog, self.log)
        self.courses = CourseStore(self.catalog)
        self.reader = CurriculumReader(self.catalog, self.courses, self.retrieval)

    def approve_all(self, plan_id: str, version: int) -> None:
        """Every educator approval the plan needs, each by the educator whose reading it needs, then the verdicts."""
        state = self.catalog.get(plan_id, version)
        for asset in state.content.assets:
            who = BILINGUAL if asset.language is Language.KO else EDUCATOR
            ok = self.workflow.approve(plan_id, version, asset.asset_id, asset.content_hash, who)
            assert not isinstance(ok, Rejection), ok
        for item in state.content.items:
            who = BILINGUAL if item.has_korean_data else EDUCATOR
            ok = self.workflow.approve(plan_id, version, item.lexical_id, item.lexical_hash, who)
            assert not isinstance(ok, Rejection), ok
        report = self.workflow.preapprove(plan_id, version)
        assert not isinstance(report, Rejection) and report[1].refused == () and report[1].unapproved == (), report

    def publish_new(self, content: PlanContent | None = None, plan_id: str = "plan-1") -> PlanVersion:
        """A new draft taken through approval, pre-approval, submission and publication."""
        draft = self.workflow.create_draft(plan_id, content or build_content())
        assert not isinstance(draft, Rejection), draft
        self.approve_all(plan_id, draft.version)
        assert not isinstance(self.workflow.submit(plan_id, draft.version), Rejection)
        published = self.workflow.publish(plan_id, draft.version)
        assert not isinstance(published, Rejection), published
        return published

    def ref(self, state: PlanVersion) -> PlanRef:
        return PlanRef(state.plan_id, state.version, state.content_hash)
