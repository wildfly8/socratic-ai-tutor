"""The authoring and publication workflow of an inquiry (specs/003-curriculum CUR-D2, CUR-D7, FR-CUR-3, FR-CUR-4, CUR-D36).

Each method loads one inquiry version, asks the aggregate (`domain.inquiry.apply`) and stores the result; the aggregate decides, this
layer only carries the facts in (the reviewer directory, `005-safety`'s verdicts, the clock) and writes the outcome. Publication writes
the status and the retrieval index rows in one transaction, with the rows built from the frozen content of the version being published and
from nothing else (CUR-P1, S1).

An approval is recorded only through `approve`, and only for a reviewer the directory lists as a person (A4, CUR-D36): the drafting step
has no reviewer id and no path here, and the importer calls `create_draft` and `edit` only.
"""

from __future__ import annotations

from dataclasses import dataclass

from socratic_ai_tutor.shared.clock import Clock
from socratic_ai_tutor.shared.result import Rejection

from ..domain.canonical import sha256_hex
from ..domain.inquiry import (
    Approval,
    Approve,
    CreateDraft,
    Edit,
    Fork,
    Forked,
    InquiryContent,
    InquiryVersion,
    Preapproval,
    Preapprove,
    Publish,
    Reject,
    Retire,
    Submit,
    UnitAuthor,
    apply,
    forked_draft,
    index_rows,
)
from .ports import ApprovalRef, InquiryRepository, PreapprovalPort, Preapproved, ReviewerDirectory


@dataclass(frozen=True)
class PreapprovalReport:
    """What asking `005-safety` for verdicts did: the text ids recorded, refused, and still waiting for a reviewer's approval."""

    recorded: tuple[str, ...]
    refused: tuple[str, ...]
    unapproved: tuple[str, ...]


def approval_id(inquiry_id: str, version: int, unit_id: str, unit_hash: str) -> str:
    """The id of the approval a verdict request names: derived from the unit and its hash, so that the same approval is the same id."""
    return "cur-" + sha256_hex(f"{inquiry_id}:{version}:{unit_id}:{unit_hash}")[:32]


class InquiryWorkflow:
    def __init__(self, inquiries: InquiryRepository, preapproval: PreapprovalPort, reviewers: ReviewerDirectory, clock: Clock) -> None:
        self._inquiries = inquiries
        self._preapproval = preapproval
        self._reviewers = reviewers
        self._clock = clock

    def _load(self, inquiry_id: str, version: int) -> InquiryVersion | Rejection:
        state = self._inquiries.get(inquiry_id, version)
        return state if state is not None else Rejection("unknown_version", "that inquiry version does not exist")

    def _run(self, inquiry_id: str, version: int, command: Approve | Edit | Reject | Retire | Submit) -> InquiryVersion | Rejection:
        state = self._load(inquiry_id, version)
        if isinstance(state, Rejection):
            return state
        outcome = apply(state, command)
        if isinstance(outcome, Rejection):
            return outcome
        self._inquiries.save(outcome[0])
        return outcome[0]

    def create_draft(
        self, inquiry_id: str, content: InquiryContent, authorship: tuple[UnitAuthor, ...] | None = None,
    ) -> InquiryVersion | Rejection:
        """A new draft of `inquiry_id`, numbered after the last version (the importer's and the author's)."""
        number = max((state.version for state in self._inquiries.versions(inquiry_id)), default=0) + 1
        outcome = apply(None, CreateDraft(inquiry_id, number, content, authorship))
        if isinstance(outcome, Rejection):
            return outcome
        self._inquiries.save(outcome[0])
        return outcome[0]

    def edit(
        self, inquiry_id: str, version: int, content: InquiryContent, authorship: tuple[UnitAuthor, ...] | None = None,
    ) -> InquiryVersion | Rejection:
        return self._run(inquiry_id, version, Edit(content, authorship))

    def approve(self, inquiry_id: str, version: int, unit_id: str, unit_hash: str, reviewer_id: str) -> InquiryVersion | Rejection:
        """A reviewer's approval of one unit, bound to the hash the reviewer saw. The reviewer must be a person of the directory (A4)."""
        if not self._reviewers.is_reviewer(reviewer_id):
            return Rejection("unknown_reviewer", "that reviewer is not in the directory")
        try:
            approval = Approval(unit_id, unit_hash, reviewer_id, self._clock.now())
        except ValueError as problem:
            return Rejection("invalid_approval", str(problem))
        return self._run(inquiry_id, version, Approve(approval))

    def preapprove(self, inquiry_id: str, version: int) -> tuple[InquiryVersion, PreapprovalReport] | Rejection:
        """Ask `005-safety` to pre-approve every spoken text whose unit a reviewer has approved and that has no verdict yet (FR-CUR-3)."""
        state = self._load(inquiry_id, version)
        if isinstance(state, Rejection):
            return state
        recorded: list[str] = []
        refused: list[str] = []
        waiting: list[str] = []
        done = {preapproval.text_hash for preapproval in state.preapprovals}
        for item in state.content.text_items:
            text_hash = sha256_hex(item.text)
            if not item.preapproved or text_hash in done or not item.text.strip():
                continue
            unit = next(unit for unit in state.content.units if unit.unit_id == item.unit_id)
            signers = sorted(a.reviewer_id for a in state.approvals if a.unit_id == unit.unit_id and a.hash == unit.hash)
            if not signers:
                waiting.append(item.text_id)
                continue
            reference = ApprovalRef(approval_id(inquiry_id, version, unit.unit_id, unit.hash), text_hash)
            verdict = self._preapproval.preapprove(item.text, reference)
            if isinstance(verdict, Preapproved) and verdict.text_hash == text_hash:
                outcome = apply(state, Preapprove(Preapproval(text_hash, verdict.verdict_id)))
                if isinstance(outcome, Rejection):
                    return outcome
                state = outcome[0]
                done.add(text_hash)
                recorded.append(item.text_id)
            else:
                refused.append(item.text_id)
        self._inquiries.save(state)
        return state, PreapprovalReport(tuple(recorded), tuple(refused), tuple(waiting))

    def submit(self, inquiry_id: str, version: int) -> InquiryVersion | Rejection:
        return self._run(inquiry_id, version, Submit())

    def send_back(self, inquiry_id: str, version: int) -> InquiryVersion | Rejection:
        return self._run(inquiry_id, version, Reject())

    def retire(self, inquiry_id: str, version: int) -> InquiryVersion | Rejection:
        return self._run(inquiry_id, version, Retire())

    def fork(self, inquiry_id: str, version: int) -> InquiryVersion | Rejection:
        """A new draft that copies a published or retired version, with none of its approvals; the source is untouched (CUR-I3)."""
        state = self._load(inquiry_id, version)
        if isinstance(state, Rejection):
            return state
        number = max(other.version for other in self._inquiries.versions(inquiry_id)) + 1
        outcome = apply(state, Fork(number))
        if isinstance(outcome, Rejection):
            return outcome
        event = outcome[1][0]
        assert isinstance(event, Forked)
        draft = forked_draft(state, event)
        self._inquiries.save(draft)
        return draft

    def publish(self, inquiry_id: str, version: int) -> InquiryVersion | Rejection:
        """Publish a version in review: the checks of CUR-I2, then the status and the index rows in one transaction."""
        state = self._load(inquiry_id, version)
        if isinstance(state, Rejection):
            return state
        outcome = apply(state, Publish(self._clock.now()))
        if isinstance(outcome, Rejection):
            return outcome
        published = outcome[0]
        rows = index_rows(published.inquiry_id, published.version, published.content_hash, published.content)
        self._inquiries.commit_publication(published, rows)
        return published
