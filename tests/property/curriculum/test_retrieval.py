"""CUR-P1: retrieval returns only approved teaching assets of the pinned version (invariants.md).

The oracle computes, from the pinned version alone, what `retrieve(plan_ref, step, k)` must return: nothing unless the
version is published (or retired) and the reference carries its content hash; else the teaching assets attached to the step in
its frozen content, approved for their hashes, with the learner's variants first. pt-init: an empty catalog returns nothing.
pt-step: from catalogs with published and retired versions, drafts, versions in review, assessment assets attached to steps
and index rows written only by publication (S1), any publish, edit, fork, send-back, retire or retrieval keeps P. pt-trace:
random histories with a ghost record of the content each version was published with.
"""

from __future__ import annotations

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st
from hypothesis.stateful import RuleBasedStateMachine, invariant, precondition, rule

from socratic_ai_tutor.curriculum.contracts.types import PlanRef
from socratic_ai_tutor.curriculum.domain.content import Usage
from socratic_ai_tutor.curriculum.domain.plan import PlanVersion, Status, index_rows
from socratic_ai_tutor.shared.result import Rejection
from tests.integration.curriculum.rig import Rig
from tests.property.curriculum.builders import version_of
from tests.property.curriculum.strategies import scenarios

FROZEN = (Status.PUBLISHED, Status.RETIRED)
INTERESTS = (frozenset(), frozenset({"robots"}))
COMMANDS = ["publish", "publish", "edit", "fork", "send_back", "retire", "submit", "approve_all"]


def expected(version: PlanVersion | None, ref: PlanRef, step: int, k: int, interests: frozenset[str]) -> list[str]:
    """What the spec says a retrieval returns: ids, in order."""
    if version is None or version.status not in FROZEN or version.content_hash != ref.content_hash:
        return []
    if not 0 <= step < len(version.content.steps):
        return []
    attached = [version.content.asset(a) for a in version.content.steps[step].attached]
    teaching = [asset for asset in attached if asset.usage is Usage.TEACHING]
    chosen = [a for a in teaching if a.tags & interests] + [a for a in teaching if not a.tags]
    return [asset.asset_id for asset in chosen][: max(k, 0)]


def check_one(rig: Rig, pin: PlanRef, steps, interests_choices) -> None:
    pinned = rig.catalog.get(pin.plan_id, pin.version)
    for step in steps:
        for interests in interests_choices:
            got = rig.retrieval.retrieve(pin, step, 10, interests=interests)
            assert [a.asset_id for a in got] == expected(pinned, pin, step, 10, interests), (pin, step, interests)
            for asset in got:
                assert asset.usage == "teaching"
                assert asset.content_hash in {a.content_hash for a in pinned.approvals}, "an unapproved asset"
                assert asset.content_hash == pinned.content.asset(asset.asset_id).content_hash


def check_retrievals(rig: Rig, only: set[tuple[str, int]] | None = None) -> None:
    """P for the versions of the catalog (or `only` those): every step with the right pin and each kind of interests, and
    with two wrong pins (another version's hash; another version's number) at the first steps."""
    versions = rig.catalog.all_versions()
    for version in versions:
        if only is not None and (version.plan_id, version.version) not in only:
            continue
        check_one(rig, PlanRef(version.plan_id, version.version, version.content_hash),
                  range(-1, len(version.content.steps) + 1), INTERESTS)
        other = next((v for v in versions if v is not version), None)
        if other is not None:
            check_one(rig, PlanRef(version.plan_id, version.version, other.content_hash), (0, 1), INTERESTS[1:])
            check_one(rig, PlanRef(version.plan_id, other.version, version.content_hash), (0, 1), INTERESTS[1:])


def populate(rig: Rig, specs: list[tuple[Status, object]], plan_id: str = "plan-1") -> None:
    """A catalog that satisfies J: each version written directly, its index rows only if it is published or retired and then
    exactly the rows of its own frozen content (S1)."""
    for number, (status, shape) in enumerate(specs, start=1):
        state = version_of(status, shape.content, plan_id=plan_id, version=number, evidence=(shape.approvals, shape.preapprovals))
        if status in FROZEN:
            rig.catalog.commit_publication(state, index_rows(plan_id, number, state.content_hash, state.content))
        else:
            rig.catalog.save(state)


@st.composite
def catalogs(draw: st.DrawFn) -> Rig:
    rig = Rig()
    count = draw(st.integers(1, 4))
    statuses = draw(st.lists(st.sampled_from(list(Status)), min_size=count, max_size=count))
    ready = {Status.IN_REVIEW: draw(st.booleans())}  # a version in review is often one that can be published
    specs = [(status, draw(scenarios(clean=status in FROZEN or ready.get(status, False), small=True, uniform=True,
                                     assessment=True))) for status in statuses]
    populate(rig, specs)
    if draw(st.booleans()):
        populate(rig, [(Status.PUBLISHED, draw(scenarios(clean=True, small=True, uniform=True, assessment=True)))], "plan-2")
    return rig


def perform(rig: Rig, version: PlanVersion, name: str, shape) -> None:
    ids = (version.plan_id, version.version)
    if name == "edit":
        rig.workflow.edit(*ids, shape.content)
    elif name == "approve_all":
        if rig.catalog.get(*ids).status in (Status.DRAFT, Status.IN_REVIEW):
            rig.approve_all(*ids)
    else:
        getattr(rig.workflow, name)(*ids)


@pytest.mark.invariant("CUR-P1", "pt-init")
def test_an_empty_catalog_returns_nothing() -> None:
    rig = Rig()
    assert rig.catalog.all_versions() == []
    for step in (-1, 0, 5):
        assert rig.retrieval.retrieve(PlanRef("plan-1", 1, "0" * 64), step, 10) == []
        assert rig.catalog.query("plan-1", 1, "0" * 64, step) == [] and rig.catalog.rows_of("plan-1", 1, "0" * 64) == []


@pytest.mark.invariant("CUR-P1", "pt-step")
@settings(max_examples=40)
@given(catalogs())
def test_a_catalog_that_satisfies_j_returns_only_approved_teaching_assets_of_the_pinned_version(rig: Rig) -> None:
    check_retrievals(rig)


@pytest.mark.invariant("CUR-P1", "pt-step")
@settings(max_examples=40)
@given(st.data())
def test_any_workflow_step_keeps_p(data: st.DataObject) -> None:
    rig = data.draw(catalogs())
    for _ in range(data.draw(st.integers(1, 3))):
        version = data.draw(st.sampled_from(rig.catalog.all_versions()))
        perform(rig, version, data.draw(st.sampled_from(COMMANDS)), data.draw(scenarios(small=True, uniform=True, assessment=True)))
        check_retrievals(rig)


@pytest.mark.invariant("CUR-P1", "pt-step")
@settings(max_examples=30)
@given(st.data())
def test_publishing_a_version_while_another_draft_differs_indexes_the_version_not_the_draft(data: st.DataObject) -> None:
    """The CTI of CUR-P1: an index built from the latest draft. Two drafts of one plan with different assets; publishing the
    older one must index the older one's own assets."""
    first = data.draw(scenarios(clean=True, small=True, uniform=True))
    second = data.draw(scenarios(clean=True, small=True, uniform=True).filter(lambda s: s.content.hash != first.content.hash))
    rig = Rig()
    populate(rig, [(Status.IN_REVIEW, first), (Status.DRAFT, second)])
    published = rig.workflow.publish("plan-1", 1)
    assert not isinstance(published, Rejection), published
    ref = PlanRef("plan-1", 1, first.content.hash)
    check_retrievals(rig)
    got = [a.asset_id for step in range(len(first.content.steps)) for a in rig.retrieval.retrieve(ref, step, 10)]
    own = [a for step in first.content.steps for a in step.attached if first.content.asset(a).usage is Usage.TEACHING and not first.content.asset(a).tags]
    assert got == own


class RetrievalTrace(RuleBasedStateMachine):
    """Random histories. `frozen` is the ghost: the content each version had when it was published."""

    def __init__(self) -> None:
        super().__init__()
        self.rig = Rig()
        self.frozen: dict[tuple[str, int], object] = {}

    def note_publications(self) -> None:
        for version in self.rig.catalog.all_versions():
            if version.status in FROZEN:
                self.frozen.setdefault((version.plan_id, version.version), version.content)

    @rule(shape=scenarios(clean=True, small=True, uniform=True, assessment=True))
    def new_draft(self, shape) -> None:
        draft = self.rig.workflow.create_draft("plan-1", shape.content)
        if not isinstance(draft, Rejection):
            self.rig.approve_all("plan-1", draft.version)
            self.rig.workflow.submit("plan-1", draft.version)

    @precondition(lambda self: self.rig.catalog.all_versions())
    @rule(data=st.data())
    def step(self, data: st.DataObject) -> None:
        version = data.draw(st.sampled_from(self.rig.catalog.all_versions()))
        perform(self.rig, version, data.draw(st.sampled_from(COMMANDS)), data.draw(scenarios(small=True, uniform=True, assessment=True)))
        self.note_publications()

    @invariant()
    def p_holds(self) -> None:
        check_retrievals(self.rig)

    def teardown(self) -> None:
        for (plan_id, number), content in self.frozen.items():
            state = self.rig.catalog.get(plan_id, number)
            assert state.content == content  # what was published is what is there
            assert self.rig.catalog.rows_of(plan_id, number, state.content_hash) == list(
                index_rows(plan_id, number, state.content_hash, content))  # and its rows are those of that content


TestRetrievalTrace = RetrievalTrace.TestCase
TestRetrievalTrace.settings = settings(max_examples=25, stateful_step_count=12, deadline=None)
TestRetrievalTrace.pytestmark = [pytest.mark.invariant("CUR-P1", "pt-trace")]
