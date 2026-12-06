"""A rig for the application tests: the workflow, the reader, the retrieval service and the importer's stores over the in-memory adapters.

Everything is synthetic: the reviewers are `reviewer-1` and `reviewer-2`, the drafting step's own id (`drafter-model`) is deliberately not in the
directory (A4), and `005-safety` is the stand-in that pre-approves any text it is not told to refuse.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, field

from socratic_ai_tutor.curriculum.adapters.memory import (
    CourseStore,
    FakePreapproval,
    InMemoryCatalog,
    InMemoryReviewers,
    ListImportLog,
    ListRetrievalLog,
)
from socratic_ai_tutor.curriculum.application.published import inquiry_ref
from socratic_ai_tutor.curriculum.application.reader import CurriculumReader
from socratic_ai_tutor.curriculum.application.retrieval import RetrievalService
from socratic_ai_tutor.curriculum.application.workflow import InquiryWorkflow
from socratic_ai_tutor.curriculum.contracts.types import InquiryRef
from socratic_ai_tutor.curriculum.domain.inquiry import InquiryContent, InquiryVersion
from socratic_ai_tutor.shared.clock import ManualClock
from socratic_ai_tutor.shared.result import Rejection
from tests.property.curriculum.builders import DRAFTER, NOW, REVIEWER, SECOND_REVIEWER, build_content

INQUIRY = "inquiry-1"


@dataclass
class Rig:
    crash: Callable[[], None] | None = None  # runs between the index rows and the status of a publication: raise to simulate a crash
    refuse: frozenset[str] = frozenset()  # the texts `005`'s stand-in refuses to pre-approve
    catalog: InMemoryCatalog = field(init=False)
    preapproval: FakePreapproval = field(init=False)
    clock: ManualClock = field(init=False)
    log: ListRetrievalLog = field(init=False)
    import_log: ListImportLog = field(init=False)

    def __post_init__(self) -> None:
        self.catalog = InMemoryCatalog(before_status_write=self.crash)
        self.preapproval = FakePreapproval(self.refuse)
        self.clock = ManualClock(NOW)
        self.log = ListRetrievalLog()
        self.import_log = ListImportLog()
        self.reviewers = InMemoryReviewers([REVIEWER, SECOND_REVIEWER])
        self.workflow = InquiryWorkflow(self.catalog, self.preapproval, self.reviewers, self.clock)
        self.retrieval = RetrievalService(self.catalog, self.catalog, self.log)
        self.courses = CourseStore(self.catalog)
        self.reader = CurriculumReader(self.catalog, self.courses, self.retrieval)

    # --- steps a person takes -------------------------------------------------------------------------------------------------------

    def draft(self, content: InquiryContent | None = None, inquiry_id: str = INQUIRY) -> InquiryVersion:
        created = self.workflow.create_draft(inquiry_id, content or build_content())
        assert not isinstance(created, Rejection), created
        return created

    def approve_all(self, inquiry_id: str, version: int, reviewer: str = REVIEWER) -> InquiryVersion:
        """An approval of every unit at its current hash by `reviewer`, then the verdicts of `005` for every spoken text of an approved unit."""
        state = self.catalog.get(inquiry_id, version)
        assert state is not None
        for unit in state.content.units:
            outcome = self.workflow.approve(inquiry_id, version, unit.unit_id, unit.hash, reviewer)
            assert not isinstance(outcome, Rejection), outcome
        report = self.workflow.preapprove(inquiry_id, version)
        assert not isinstance(report, Rejection) and report[1].refused == () and report[1].unapproved == (), report
        return report[0]

    def publish_new(self, content: InquiryContent | None = None, inquiry_id: str = INQUIRY) -> InquiryVersion:
        """A new draft taken through approval, pre-approval, submission and publication."""
        draft = self.draft(content, inquiry_id)
        self.approve_all(inquiry_id, draft.version)
        submitted = self.workflow.submit(inquiry_id, draft.version)
        assert not isinstance(submitted, Rejection), submitted
        published = self.workflow.publish(inquiry_id, draft.version)
        assert not isinstance(published, Rejection), published
        return published

    def ref(self, state: InquiryVersion) -> InquiryRef:
        return inquiry_ref(state)


NOT_A_REVIEWER = DRAFTER  # the drafting step's id: never in the directory
