"""Retrieval of approved teaching assets of the pinned version (003-curriculum FR-CUR-5, CUR-P1, CUR-D5, CUR-D6, SC-CUR-2)."""

from __future__ import annotations

from dataclasses import replace

import pytest

from socratic_ai_tutor.curriculum.application.audit import Violation, audit_retrieval
from socratic_ai_tutor.curriculum.application.ports import RetrievalLogEntry
from socratic_ai_tutor.curriculum.application.retrieval import RetrievalService
from socratic_ai_tutor.curriculum.contracts.types import PlanRef
from socratic_ai_tutor.curriculum.domain.content import Usage
from socratic_ai_tutor.curriculum.domain.plan import Status
from tests.integration.curriculum.rig import Rig
from tests.property.curriculum.builders import build_content

ASSESSED = build_content(("brave", "kind"), word_sets={"brave": "A", "kind": "B"}, attach_assessment=True)


def ids(assets) -> list[str]:
    return [asset.asset_id for asset in assets]


@pytest.mark.invariant("CUR-P1", "unit")
def test_an_assessment_picture_of_the_same_word_is_never_returned_for_teaching() -> None:
    rig = Rig()
    published = rig.publish_new(ASSESSED)
    ref = rig.ref(published)
    assert "brave-assess-1" in [row.asset.asset_id for row in rig.catalog.rows_of(ref.plan_id, ref.version, ref.content_hash)]
    assert ids(rig.retrieval.retrieve(ref, 1, 10)) == ["brave-picture"]  # the teaching picture; the assessment one is attached too
    assert all(a.usage == "teaching" for step in range(len(published.content.steps)) for a in rig.retrieval.retrieve(ref, step, 10))


@pytest.mark.invariant("CUR-P1", "unit")
def test_a_draft_variant_and_a_version_that_is_not_published_have_nothing_to_retrieve() -> None:
    rig = Rig()
    published = rig.publish_new()
    rig.workflow.fork("plan-1", 1)
    draft = rig.catalog.get("plan-1", 2)
    variant = replace(draft.content, steps=(replace(draft.content.steps[0], attached=("brave-story",)), *draft.content.steps[1:]))
    rig.workflow.edit("plan-1", 2, variant)
    draft = rig.catalog.get("plan-1", 2)
    assert rig.retrieval.retrieve(PlanRef("plan-1", 2, draft.content_hash), 0, 10) == []  # a draft has no index rows
    assert ids(rig.retrieval.retrieve(rig.ref(published), 0, 10)) == ["brave-story"]
    rig.workflow.submit("plan-1", 2)
    assert rig.retrieval.retrieve(PlanRef("plan-1", 2, draft.content_hash), 0, 10) == []  # nor a version in review


@pytest.mark.invariant("CUR-P1", "integration")
def test_retrieval_after_a_fork_returns_the_assets_of_the_pinned_version() -> None:
    rig = Rig()
    first = rig.publish_new(build_content(("brave", "kind")))
    pinned = rig.ref(first)
    before = ids(rig.retrieval.retrieve(pinned, 0, 10))
    rig.workflow.fork("plan-1", 1)
    rig.workflow.edit("plan-1", 2, build_content(("banana", "apple")))
    rig.approve_all("plan-1", 2)
    rig.workflow.submit("plan-1", 2)
    second = rig.workflow.publish("plan-1", 2)
    assert before == ["brave-story"]
    assert ids(rig.retrieval.retrieve(pinned, 0, 10)) == before  # the lesson started on version 1 keeps version 1
    assert ids(rig.retrieval.retrieve(rig.ref(second), 0, 10)) == ["banana-story"]
    assert rig.retrieval.retrieve(PlanRef("plan-1", 1, second.content_hash), 0, 10) == []  # a hash of another version
    assert rig.retrieval.retrieve(PlanRef("plan-1", 2, first.content_hash), 0, 10) == []  # a version number of another
    assert rig.retrieval.retrieve(PlanRef("plan-9", 1, first.content_hash), 0, 10) == []
    rig.workflow.retire("plan-1", 1)
    assert ids(rig.retrieval.retrieve(pinned, 0, 10)) == before  # a retired version stays resolvable for its sessions


def test_the_steps_attached_assets_come_in_plan_order_and_k_limits_them() -> None:
    base = build_content()
    attached = replace(base, steps=(replace(base.steps[0], attached=("brave-example", "brave-picture", "brave-story")),
                                    *base.steps[1:]))
    rig = Rig()
    ref = rig.ref(rig.publish_new(attached))
    assert ids(rig.retrieval.retrieve(ref, 0, 10)) == ["brave-example", "brave-picture", "brave-story"]
    assert ids(rig.retrieval.retrieve(ref, 0, 2)) == ["brave-example", "brave-picture"]
    assert ids(rig.retrieval.retrieve(ref, 0, 1)) == ["brave-example"] and rig.retrieval.retrieve(ref, 0, 0) == []
    assert rig.retrieval.retrieve(ref, 0, -3) == [] and rig.retrieval.retrieve(ref, 2, 5) == []  # nothing attached
    assert rig.retrieval.retrieve(ref, 99, 5) == [] and ids(rig.retrieval.retrieve(ref, 6, 5)) == ["brave-example"]


def test_a_learners_interests_choose_the_variants_and_assets_for_other_interests_are_left_out() -> None:
    rig = Rig()
    ref = rig.ref(rig.publish_new())
    generic = ["brave-story"]
    assert ids(rig.retrieval.retrieve(ref, 0, 5)) == generic  # no interests: the generic story only
    assert ids(rig.retrieval.retrieve(ref, 0, 5, interests=frozenset({"robots"}))) == ["brave-story-robots", "brave-story"]
    assert ids(rig.retrieval.retrieve(ref, 0, 5, interests=frozenset({"dinosaurs"}))) == generic
    assert ids(rig.retrieval.retrieve(ref, 0, 1, interests=frozenset({"robots", "dinosaurs"}))) == ["brave-story-robots"]
    assert ids(rig.retrieval.retrieve(ref, 0, 5, interests=frozenset({"robots"}))) == ids(
        rig.reader.retrieve(ref, 0, 5, interests=frozenset({"robots"})))


def test_a_retrieved_asset_is_the_published_language_with_its_hash_and_source() -> None:
    rig = Rig()
    ref = rig.ref(rig.publish_new())
    asset = rig.retrieval.retrieve(ref, 0, 5, interests=frozenset({"robots"}))[0]
    domain = rig.catalog.get("plan-1", 1).content.asset("brave-story-robots")
    assert (asset.asset_id, asset.kind, asset.usage, asset.language) == ("brave-story-robots", "text", "teaching", "en")
    assert asset.content == domain.content and asset.content_hash == domain.content_hash and asset.tags == frozenset({"robots"})
    assert (asset.source.provider, asset.source.licence, asset.source.external_id) == ("in-house", "in-house", "synthetic")


def test_every_retrieval_is_logged_by_ids_alone_and_the_audit_finds_nothing_wrong_with_an_honest_log() -> None:
    rig = Rig()
    published = rig.publish_new(ASSESSED)
    ref = rig.ref(published)
    for step in range(len(published.content.steps)):
        rig.retrieval.retrieve(ref, step, 10, interests=frozenset({"robots"}))
    assert len(rig.log.entries) == len(published.content.steps)
    assert rig.log.entries[0] == RetrievalLogEntry("plan-1", 1, ref.content_hash, 0, ("brave-story-robots", "brave-story"))
    assert audit_retrieval(rig.log.entries, rig.catalog) == []
    quiet = RetrievalService(rig.catalog)  # no log: nothing recorded, nothing broken
    assert ids(quiet.retrieve(ref, 0, 5)) == ["brave-story"]


def test_the_audit_names_every_asset_a_retrieval_should_not_have_returned() -> None:
    rig = Rig()
    published = rig.publish_new(ASSESSED)
    ref = rig.ref(published)
    forged = [
        RetrievalLogEntry("plan-1", 1, ref.content_hash, 1, ("brave-assess-1",)),  # an assessment picture, attached to the step
        RetrievalLogEntry("plan-1", 1, ref.content_hash, 1, ("brave-picture", "kind-story")),  # one of another step
        RetrievalLogEntry("plan-1", 2, ref.content_hash, 1, ("brave-picture",)),  # a version that has no rows
        RetrievalLogEntry("plan-1", 1, "0" * 64, 1, ("brave-picture",)),  # a hash that has none
    ]
    found = audit_retrieval(forged, rig.catalog)
    assert [(v.asset_id, v.reason) for v in found] == [
        ("brave-assess-1", "not_teaching"), ("kind-story", "not_in_index"), ("brave-picture", "not_in_index"),
        ("brave-picture", "not_in_index")]
    assert all(isinstance(v, Violation) for v in found) and found[0].entry == forged[0]
    assert audit_retrieval([], rig.catalog) == []


def test_each_violation_carries_the_log_entry_it_was_found_in() -> None:
    rig = Rig()
    ref = rig.ref(rig.publish_new(ASSESSED))
    forged = [
        RetrievalLogEntry("plan-1", 1, ref.content_hash, 1, ("brave-assess-1",)),
        RetrievalLogEntry("plan-1", 1, ref.content_hash, 1, ("brave-picture", "kind-story")),
        RetrievalLogEntry("plan-1", 2, ref.content_hash, 1, ("brave-picture",)),
    ]
    found = audit_retrieval(forged, rig.catalog)
    assert [v.entry for v in found] == [forged[0], forged[1], forged[2]]
