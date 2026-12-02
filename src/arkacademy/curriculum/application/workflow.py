"""The authoring and publication workflow of a lesson plan (specs/003-curriculum CUR-D2, CUR-D7, FR-CUR-3, FR-CUR-4).

Each method loads one plan version, asks the aggregate (`domain.plan.apply`) and stores the result; the aggregate decides,
this layer only carries the facts in (an educator's bilingual capacity, `005-safety`'s verdicts, the clock) and writes the
outcome. Publication writes the status and the retrieval index rows in one transaction, with the rows built from the frozen
content of the version being published and from nothing else (CUR-P1, S1).
"""

from __future__ import annotations

from dataclasses import dataclass

from arkacademy.shared.clock import Clock
from arkacademy.shared.result import Rejection

from ..contracts.group import slots_of
from ..domain.content import AssetKind, Usage
from ..domain.group import GroupPlanContent
from ..domain.plan import (
    Approval,
    Approve,
    CreateDraft,
    Edit,
    Fork,
    Forked,
    PlanContent,
    PlanVersion,
    Preapproval,
    Preapprove,
    Publish,
    Reject,
    Retire,
    Submit,
    apply,
    forked_draft,
    index_rows,
    item_fingerprint,
)
from .ports import ApprovalRef, EducatorDirectory, PlanRepository, PreapprovalPort, VerdictRef


@dataclass(frozen=True)
class PreapprovalReport:
    """What asking `005-safety` for verdicts did: asset ids recorded, refused, and still waiting for an educator."""

    recorded: tuple[str, ...]
    refused: tuple[str, ...]
    unapproved: tuple[str, ...]


class PlanWorkflow:
    def __init__(self, plans: PlanRepository, preapproval: PreapprovalPort, educators: EducatorDirectory, clock: Clock) -> None:
        self._plans = plans
        self._preapproval = preapproval
        self._educators = educators
        self._clock = clock

    def _load(self, plan_id: str, version: int) -> PlanVersion | Rejection:
        state = self._plans.get(plan_id, version)
        return state if state is not None else Rejection("unknown_version", "that plan version does not exist")

    def _run(self, plan_id: str, version: int, command) -> PlanVersion | Rejection:
        state = self._load(plan_id, version)
        if isinstance(state, Rejection):
            return state
        outcome = apply(state, command)
        if isinstance(outcome, Rejection):
            return outcome
        self._plans.save(outcome[0])
        return outcome[0]

    def create_draft(self, plan_id: str, content: PlanContent | GroupPlanContent) -> PlanVersion | Rejection:
        """A new draft of `plan_id`, numbered after the last version."""
        number = max((state.version for state in self._plans.versions(plan_id)), default=0) + 1
        outcome = apply(None, CreateDraft(plan_id, number, content))
        if isinstance(outcome, Rejection):
            return outcome
        self._plans.save(outcome[0])
        return outcome[0]

    def edit(self, plan_id: str, version: int, content: PlanContent | GroupPlanContent) -> PlanVersion | Rejection:
        return self._run(plan_id, version, Edit(content))

    def approve(self, plan_id: str, version: int, asset_id: str, content_hash: str, educator_id: str) -> PlanVersion | Rejection:
        """An educator's approval of one text, picture or item's lexical data, bound to the hash the educator saw."""
        bilingual = self._educators.is_bilingual(educator_id)
        if bilingual is None:
            return Rejection("unknown_educator", "that educator is not registered")
        try:
            approval = Approval(asset_id, content_hash, educator_id, self._clock.now(), bilingual)
        except ValueError as problem:
            return Rejection("invalid_approval", str(problem))
        return self._run(plan_id, version, Approve(approval))

    def preapprove(self, plan_id: str, version: int) -> tuple[PlanVersion, PreapprovalReport] | Rejection:
        """Ask `005-safety` to pre-approve every text an educator has approved and that has no verdict yet (FR-CUR-3)."""
        state = self._load(plan_id, version)
        if isinstance(state, Rejection):
            return state
        recorded: list[str] = []
        refused: list[str] = []
        waiting: list[str] = []
        done = {preapproval.text_hash for preapproval in state.preapprovals}
        for asset in state.content.assets:
            if asset.kind is not AssetKind.TEXT or asset.usage is Usage.TEACHER or asset.text_hash in done:  # a guide is never spoken
                continue
            signers = sorted(a.educator_id for a in state.approvals if a.content_hash == asset.content_hash)
            if not signers:
                waiting.append(asset.asset_id)
                continue
            claim = ApprovalRef(signers[0], asset.content_hash)
            if slots_of(asset.content):  # a facilitation template: pre-approved as one, its slots are filled before it is spoken (CUR-D21)
                verdict = self._preapproval.preapprove(asset.content, claim, template=True)
            else:
                verdict = self._preapproval.preapprove(asset.content, claim)
            if isinstance(verdict, VerdictRef) and verdict.kind == "Preapproved" and verdict.text_hash == asset.text_hash:
                outcome = apply(state, Preapprove(Preapproval(verdict.text_hash, verdict.id)))
                state = outcome[0]  # a Preapprove is never refused
                done.add(asset.text_hash)
                recorded.append(asset.asset_id)
            else:
                refused.append(asset.asset_id)
        self._plans.save(state)
        return state, PreapprovalReport(tuple(recorded), tuple(refused), tuple(waiting))

    def submit(self, plan_id: str, version: int) -> PlanVersion | Rejection:
        return self._run(plan_id, version, Submit())

    def send_back(self, plan_id: str, version: int) -> PlanVersion | Rejection:
        return self._run(plan_id, version, Reject())

    def retire(self, plan_id: str, version: int) -> PlanVersion | Rejection:
        return self._run(plan_id, version, Retire())

    def fork(self, plan_id: str, version: int) -> PlanVersion | Rejection:
        """A new draft that copies a published version; the published one is untouched (CUR-I3)."""
        state = self._load(plan_id, version)
        if isinstance(state, Rejection):
            return state
        number = max(other.version for other in self._plans.versions(plan_id)) + 1
        outcome = apply(state, Fork(number))
        if isinstance(outcome, Rejection):
            return outcome
        event = outcome[1][0]
        assert isinstance(event, Forked)
        draft = forked_draft(state, event)
        self._plans.save(draft)
        return draft

    def publish(self, plan_id: str, version: int) -> PlanVersion | Rejection:
        """Publish a version in review: the checks of CUR-I2, then the status and the index rows in one transaction."""
        state = self._load(plan_id, version)
        if isinstance(state, Rejection):
            return state
        outcome = apply(state, Publish())
        if isinstance(outcome, Rejection):
            return outcome
        published = outcome[0]
        clashes = [item.item_id for item in published.content.items if self._differs_from_published(published, item)]
        if clashes:
            return Rejection("item_conflict", "an item version is already published with other content: " + ", ".join(clashes))
        rows = index_rows(published.plan_id, published.version, published.content_hash, published.content)
        self._plans.commit_publication(published, rows)
        return published

    def _differs_from_published(self, state: PlanVersion, item) -> bool:
        for other in self._plans.all_versions():
            existing = other.content.item(item.ref) if other.published_hash is not None else None
            if existing is not None:
                return item_fingerprint(other.content, existing) != item_fingerprint(state.content, item)
        return False
