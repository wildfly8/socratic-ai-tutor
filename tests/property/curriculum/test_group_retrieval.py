"""CUR-P1 for group plans (specs/003-curriculum invariants.md, CUR-2026-12-02): retrieval returns only approved teaching assets of the pinned version, and a
teacher asset (the guide) is never returned for teaching, at any step, for any number asked, whatever else is published.

pt-step: from every catalog of published group plans (either twin, with or without activity pictures, forks and later versions around) every retrieval
returns only rows of the pinned version with usage teaching, and the index holds the guide with usage teacher at the guide's step. pt-trace: random
histories of publishing, forking and retiring, with every retrieval checked against the ghost of what was published.
"""

from __future__ import annotations

from dataclasses import replace

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st
from hypothesis.stateful import RuleBasedStateMachine, invariant, precondition, rule

from arkacademy.curriculum.contracts.types import PlanRef
from arkacademy.curriculum.domain.content import Asset, AssetKind, Language, Usage
from arkacademy.curriculum.domain.group_seed import seed_group_plan
from arkacademy.curriculum.domain.plan import GUIDE_STEP
from arkacademy.shared.result import Rejection
from tests.integration.curriculum.rig import Rig


def with_pictures(twin: str, pictures: int):
    content = seed_group_plan(twin)
    source = content.assets[0].source
    assets = tuple(Asset(f"pic-{n}", AssetKind.PICTURE, Usage.TEACHING, Language.EN, source, f"media/pic-{n}.png") for n in range(pictures))
    phases = tuple(replace(p, attached=tuple(a.asset_id for a in assets[: index % (pictures + 1)])) for index, p in enumerate(content.phases))
    return replace(content, assets=(*content.assets, *assets), phases=phases, drafts=content.drafts | {a.asset_id for a in assets})


def check_retrieval(rig: Rig, plan_id: str, version: int, step: int, k: int) -> None:
    state = rig.catalog.get(plan_id, version)
    ref = PlanRef(plan_id, version, state.content_hash)
    found = rig.retrieval.retrieve(ref, step, k)
    assert len(found) <= max(k, 0)
    assert all(a.usage == "teaching" for a in found), "a non-teaching asset was returned for teaching"  # CUR-P1 (a teacher asset included)
    approved = {a.content_hash for a in state.content.assets}
    assert all(a.content_hash in approved and a.asset_id in {x.asset_id for x in state.content.assets} for a in found)
    assert all(a.asset_id not in ("guide.ko", "guide.en") for a in found), "the teacher guide was returned"


@pytest.mark.invariant("CUR-P1", "pt-step")
@settings(max_examples=40, deadline=None)
@given(twin=st.sampled_from("AB"), pictures=st.integers(0, 3), step=st.integers(-2, 8), k=st.integers(-1, 10))
def test_retrieval_over_a_published_group_plan_returns_teaching_assets_of_the_pinned_version_only(twin: str, pictures: int, step: int, k: int) -> None:
    rig = Rig()
    state = rig.publish_new(with_pictures(twin, pictures), f"seed-group-{twin.lower()}")
    check_retrieval(rig, state.plan_id, state.version, step, k)
    rows = rig.catalog.rows_of(state.plan_id, state.version, state.content_hash)
    guide = [r for r in rows if r.step == GUIDE_STEP]
    assert {r.asset.asset_id for r in guide} == {"guide.ko", "guide.en"} and all(r.asset.usage is Usage.TEACHER for r in guide)
    assert {r.asset.asset_id for r in rows if r.step != GUIDE_STEP} <= {f"pic-{n}" for n in range(pictures)}
    assert rig.retrieval.retrieve(PlanRef(state.plan_id, state.version, state.content_hash), GUIDE_STEP, 10) == []


class GroupCatalogTrace(RuleBasedStateMachine):
    def __init__(self) -> None:
        super().__init__()
        self.rig = Rig()
        self.published: list[tuple[str, int]] = []

    @rule(twin=st.sampled_from("AB"), pictures=st.integers(0, 2))
    def publish_a_new_plan(self, twin: str, pictures: int) -> None:
        plan_id = f"g-{len(self.published)}"
        state = self.rig.publish_new(with_pictures(twin, pictures), plan_id)
        self.published.append((plan_id, state.version))

    @precondition(lambda self: self.published)
    @rule(data=st.data())
    def fork_and_publish_again(self, data) -> None:
        plan_id, version = data.draw(st.sampled_from(self.published))
        fork = self.rig.workflow.fork(plan_id, version)
        if isinstance(fork, Rejection):
            return
        self.rig.approve_all(plan_id, fork.version)
        self.rig.workflow.submit(plan_id, fork.version)
        if not isinstance(self.rig.workflow.publish(plan_id, fork.version), Rejection):
            self.published.append((plan_id, fork.version))

    @precondition(lambda self: self.published)
    @rule(data=st.data())
    def retire(self, data) -> None:
        plan_id, version = data.draw(st.sampled_from(self.published))
        self.rig.workflow.retire(plan_id, version)

    @precondition(lambda self: self.published)
    @rule(data=st.data(), step=st.integers(-1, 7), k=st.integers(0, 8))
    def retrieve(self, data, step: int, k: int) -> None:
        plan_id, version = data.draw(st.sampled_from(self.published))
        check_retrieval(self.rig, plan_id, version, step, k)

    @invariant()
    def every_logged_retrieval_is_a_teaching_row_of_the_pinned_version(self) -> None:
        from arkacademy.curriculum.application.audit import audit_retrieval

        assert audit_retrieval(self.rig.log.entries, self.rig.catalog) == []


TestGroupCatalogTrace = GroupCatalogTrace.TestCase
TestGroupCatalogTrace.settings = settings(max_examples=20, stateful_step_count=12, deadline=None)
TestGroupCatalogTrace.pytestmark = [pytest.mark.invariant("CUR-P1", "pt-trace")]
