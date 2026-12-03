"""The authoring and publication workflow over the in-memory fakes (003-curriculum CUR-D2, CUR-D7, FR-CUR-3, CUR-I2, CUR-I3)."""

from __future__ import annotations

from dataclasses import replace

import pytest

from socratic_ai_tutor.curriculum.adapters.memory import FakePreapproval, InMemoryCatalog
from socratic_ai_tutor.curriculum.application.ports import ApprovalRef, FrozenVersionError
from socratic_ai_tutor.curriculum.application.workflow import PreapprovalReport
from socratic_ai_tutor.curriculum.domain.plan import Status
from socratic_ai_tutor.shared.result import Rejection
from tests.integration.curriculum.rig import Rig
from tests.property.curriculum.builders import BILINGUAL, EDUCATOR, UNLICENSED, build_content, defective


def refused(outcome: object, code: str, detail: str | None = None) -> None:
    assert isinstance(outcome, Rejection), outcome
    assert outcome.code == code
    if detail is not None:
        assert outcome.detail == detail


@pytest.mark.invariant("CUR-I2", "integration")
def test_an_educator_publishes_a_lesson_from_a_draft_through_review_and_the_output_guard() -> None:
    rig = Rig()
    draft = rig.workflow.create_draft("plan-1", build_content())
    assert (draft.version, draft.status) == (1, Status.DRAFT)
    refused(rig.workflow.publish("plan-1", 1), "not_in_review", "only a version in review can be published")
    rig.approve_all("plan-1", 1)
    review = rig.workflow.submit("plan-1", 1)
    assert review.status is Status.IN_REVIEW and review.submitted_hash == draft.content_hash
    published = rig.workflow.publish("plan-1", 1)
    assert published.status is Status.PUBLISHED and published.published_hash == draft.content_hash
    assert rig.catalog.get("plan-1", 1) == published
    assert len(rig.catalog.rows_of("plan-1", 1, published.content_hash)) == 8  # the attached assets: 2 + 1 + 2 + 1 + 1 + 1


@pytest.mark.invariant("CUR-I2", "integration")
def test_a_text_changed_after_approval_blocks_publication_until_it_is_approved_and_pre_approved_again() -> None:
    rig = Rig()
    rig.workflow.create_draft("plan-1", build_content())
    rig.approve_all("plan-1", 1)
    changed = replace(build_content(), assets=tuple(
        replace(a, content="The brave bird flew home.") if a.asset_id == "brave-example" else a for a in build_content().assets))
    assert rig.workflow.edit("plan-1", 1, changed).content == changed
    rig.workflow.submit("plan-1", 1)
    refused(rig.workflow.publish("plan-1", 1), "unapproved",
            "unapproved (2): unapproved brave-example, not_preapproved brave-example")
    asset = changed.asset("brave-example")
    rig.workflow.approve("plan-1", 1, "brave-example", asset.content_hash, EDUCATOR)
    refused(rig.workflow.publish("plan-1", 1), "unapproved", "unapproved (1): not_preapproved brave-example")
    report = rig.workflow.preapprove("plan-1", 1)[1]
    assert report == PreapprovalReport(("brave-example",), (), ())
    assert rig.workflow.publish("plan-1", 1).status is Status.PUBLISHED


@pytest.mark.invariant("CUR-I2", "integration")
def test_the_output_guard_can_refuse_a_text_and_then_publication_is_blocked() -> None:
    rig = Rig(preapproval=FakePreapproval(refuse=frozenset({"The monkey ate a banana for lunch."})))
    content = build_content(("brave", "banana"))
    rig.workflow.create_draft("plan-1", content)
    for asset in content.assets:
        rig.workflow.approve("plan-1", 1, asset.asset_id, asset.content_hash, BILINGUAL)
    state, report = rig.workflow.preapprove("plan-1", 1)
    assert report.refused == ("banana-example",) and report.unapproved == () and len(report.recorded) > 20
    assert asked_once(rig.preapproval, "The monkey ate a banana for lunch.")
    rig.workflow.submit("plan-1", 1)
    refused(rig.workflow.publish("plan-1", 1), "unapproved")


def asked_once(preapproval: FakePreapproval, text: str) -> bool:
    return [asked for asked, _ in preapproval.asked].count(text) == 1


def test_a_text_no_educator_has_approved_is_not_sent_to_the_output_guard() -> None:
    rig = Rig()
    rig.workflow.create_draft("plan-1", build_content())
    state, report = rig.workflow.preapprove("plan-1", 1)
    assert report.recorded == () and report.refused == () and len(report.unapproved) == sum(
        a.kind.value == "text" for a in build_content().assets)
    assert rig.preapproval.asked == [] and state.preapprovals == frozenset()


def test_the_output_guard_is_asked_with_the_exact_text_and_the_educators_approval() -> None:
    rig = Rig()
    content = build_content(("brave",), l1=False)
    rig.workflow.create_draft("plan-1", content)
    asset = content.asset("brave-example")
    rig.workflow.approve("plan-1", 1, "brave-example", asset.content_hash, EDUCATOR)
    rig.workflow.preapprove("plan-1", 1)
    assert rig.preapproval.asked == [(asset.content, ApprovalRef(EDUCATOR, asset.content_hash))]
    rig.workflow.preapprove("plan-1", 1)
    assert len(rig.preapproval.asked) == 1  # a text that already has its verdict is not asked about again


def test_a_verdict_for_other_text_or_of_another_kind_is_not_trusted() -> None:
    from socratic_ai_tutor.curriculum.application.ports import VerdictRef

    class Careless:
        def __init__(self, verdict) -> None:
            self.verdict = verdict

        def preapprove(self, text, approval_ref):
            return self.verdict

    content = build_content(("brave",), l1=False)
    asset = content.asset("brave-example")
    for verdict in (VerdictRef("v-1", "0" * 64, "Preapproved"), VerdictRef("v-1", asset.text_hash, "Allow")):
        rig = Rig(preapproval=Careless(verdict))
        rig.workflow.create_draft("plan-1", content)
        rig.workflow.approve("plan-1", 1, "brave-example", asset.content_hash, EDUCATOR)
        state, report = rig.workflow.preapprove("plan-1", 1)
        assert report.refused == ("brave-example",) and state.preapprovals == frozenset()


def test_approvals_come_from_registered_educators_for_a_well_formed_hash() -> None:
    rig = Rig()
    rig.workflow.create_draft("plan-1", build_content())
    asset = build_content().assets[0]
    refused(rig.workflow.approve("plan-1", 1, asset.asset_id, asset.content_hash, "nobody"), "unknown_educator",
            "that educator is not registered")
    refused(rig.workflow.approve("plan-1", 1, asset.asset_id, "not-a-hash", EDUCATOR), "invalid_approval",
            "a content hash is 64 lower-case hexadecimal digits")
    refused(rig.workflow.approve("plan-1", 9, asset.asset_id, asset.content_hash, EDUCATOR), "unknown_version",
            "that plan version does not exist")
    state = rig.workflow.approve("plan-1", 1, asset.asset_id, asset.content_hash, BILINGUAL)
    approval = next(iter(state.approvals))
    assert (approval.educator_id, approval.bilingual, approval.at) == (BILINGUAL, True, rig.clock.now())
    plain = rig.workflow.approve("plan-1", 1, "other", asset.content_hash, EDUCATOR)
    assert next(iter(plain.approvals - {approval})).bilingual is False


def test_every_workflow_step_refuses_an_unknown_version() -> None:
    rig = Rig()
    for call in (lambda: rig.workflow.edit("plan-1", 1, build_content()), lambda: rig.workflow.submit("plan-1", 1),
                 lambda: rig.workflow.send_back("plan-1", 1), lambda: rig.workflow.publish("plan-1", 1),
                 lambda: rig.workflow.retire("plan-1", 1), lambda: rig.workflow.fork("plan-1", 1)):
        refused(call(), "unknown_version", "that plan version does not exist")
    refused(rig.workflow.preapprove("plan-1", 1), "unknown_version", "that plan version does not exist")


def test_a_version_in_review_can_be_sent_back_and_edited_and_submitted_again() -> None:
    rig = Rig()
    rig.workflow.create_draft("plan-1", build_content())
    rig.workflow.submit("plan-1", 1)
    refused(rig.workflow.edit("plan-1", 1, build_content(("kind", "brave"))), "not_draft")
    back = rig.workflow.send_back("plan-1", 1)
    assert back.status is Status.DRAFT and back.submitted_hash is None
    other = build_content(("kind", "brave"))
    assert rig.workflow.edit("plan-1", 1, other).content == other
    assert rig.workflow.submit("plan-1", 1).submitted_hash == other.hash


@pytest.mark.invariant("CUR-I3", "integration")
def test_a_lesson_pinned_to_a_version_keeps_it_when_the_next_one_is_published() -> None:
    rig = Rig()
    first = rig.publish_new()
    pinned = rig.ref(first)
    rows = [row.asset.asset_id for row in rig.catalog.rows_of(*pinned.__dict__.values())]
    forked = rig.workflow.fork("plan-1", 1)
    assert (forked.version, forked.status) == (2, Status.DRAFT) and forked.content == first.content
    rig.workflow.edit("plan-1", 2, build_content(("kind", "banana")))
    rig.approve_all("plan-1", 2)
    rig.workflow.submit("plan-1", 2)
    second = rig.workflow.publish("plan-1", 2)
    assert second.status is Status.PUBLISHED and second.content_hash != first.content_hash
    assert rig.catalog.get("plan-1", 1).content == first.content and rig.catalog.get("plan-1", 1).status is Status.PUBLISHED
    assert [row.asset.asset_id for row in rig.catalog.rows_of("plan-1", 1, first.content_hash)] == rows
    assert rig.workflow.retire("plan-1", 1).status is Status.RETIRED
    assert rig.catalog.get("plan-1", 1).content == first.content  # still resolvable for the sessions that pin it


@pytest.mark.invariant("CUR-I3", "integration")
def test_the_store_refuses_to_change_the_content_of_a_published_version() -> None:
    rig = Rig()
    published = rig.publish_new()
    with pytest.raises(FrozenVersionError, match="^a published version's content cannot be updated$"):
        rig.catalog.save(replace(published, content=build_content(("kind", "banana"))))
    with pytest.raises(FrozenVersionError):
        rig.catalog.save(replace(published, status=Status.DRAFT))
    with pytest.raises(FrozenVersionError):
        rig.catalog.save(replace(published, published_hash="f" * 64))
    rig.catalog.save(replace(published, status=Status.RETIRED))  # a status move and evidence are allowed
    retired = rig.catalog.get("plan-1", 1)
    assert retired.status is Status.RETIRED
    rig.catalog.save(replace(retired, approvals=retired.approvals))
    with pytest.raises(FrozenVersionError):
        rig.catalog.save(replace(retired, status=Status.PUBLISHED, content=build_content(("kind", "banana"))))


@pytest.mark.invariant("CUR-I3", "integration")
def test_a_fork_numbers_after_the_last_version_and_only_a_published_version_forks() -> None:
    rig = Rig()
    rig.workflow.create_draft("plan-1", build_content())
    refused(rig.workflow.fork("plan-1", 1), "cannot_fork")
    rig.approve_all("plan-1", 1)
    rig.workflow.submit("plan-1", 1)
    rig.workflow.publish("plan-1", 1)
    assert rig.workflow.fork("plan-1", 1).version == 2
    assert rig.workflow.fork("plan-1", 1).version == 3
    assert [v.version for v in rig.catalog.versions("plan-1")] == [1, 2, 3]
    assert rig.workflow.create_draft("plan-1", build_content()).version == 4
    assert [v.version for v in rig.catalog.versions("plan-2")] == [] and rig.workflow.create_draft("plan-2", build_content()).version == 1


def test_an_item_version_is_published_once_and_a_correction_is_a_new_version() -> None:
    rig = Rig()
    rig.publish_new(build_content(("brave", "kind")), "plan-1")
    edited = build_content(("brave", "banana"))
    other_explanation = replace(edited, assets=tuple(
        replace(a, content="Brave is a different word.") if a.asset_id == "brave-explanation" else a for a in edited.assets))
    rig.workflow.create_draft("plan-2", other_explanation)
    rig.approve_all("plan-2", 1)
    rig.workflow.submit("plan-2", 1)
    refused(rig.workflow.publish("plan-2", 1), "item_conflict",
            "an item version is already published with other content: w-brave")
    assert rig.catalog.get("plan-2", 1).status is Status.IN_REVIEW and rig.catalog.rows_of("plan-2", 1, other_explanation.hash) == []
    same = rig.workflow.create_draft("plan-3", build_content(("brave", "banana")))
    rig.approve_all("plan-3", 1)
    rig.workflow.submit("plan-3", 1)
    assert rig.workflow.publish("plan-3", 1).status is Status.PUBLISHED  # the same brave in another plan is not a conflict


@pytest.mark.invariant("CUR-P1", "integration")
def test_a_publication_killed_between_the_rows_and_the_status_leaves_neither() -> None:
    def crash() -> None:
        raise RuntimeError("the process was killed")

    rig = Rig(catalog=InMemoryCatalog(before_status_write=crash))
    rig.workflow.create_draft("plan-1", build_content())
    rig.approve_all("plan-1", 1)
    rig.workflow.submit("plan-1", 1)
    content_hash = rig.catalog.get("plan-1", 1).content_hash
    with pytest.raises(RuntimeError, match="^the process was killed$"):
        rig.workflow.publish("plan-1", 1)
    assert rig.catalog.get("plan-1", 1).status is Status.IN_REVIEW and rig.catalog.get("plan-1", 1).published_hash is None
    assert rig.catalog.rows_of("plan-1", 1, content_hash) == [] and rig.catalog.query("plan-1", 1, content_hash, 0) == []
    rig.catalog._before_status_write = None
    assert rig.workflow.publish("plan-1", 1).status is Status.PUBLISHED  # and the retry publishes
    assert len(rig.catalog.rows_of("plan-1", 1, content_hash)) == 8


def test_a_plan_with_an_asset_under_an_unlisted_licence_is_refused_at_publication() -> None:
    rig = Rig()
    rig.workflow.create_draft("plan-1", build_content(source=UNLICENSED))
    rig.approve_all("plan-1", 1)
    rig.workflow.submit("plan-1", 1)
    assert rig.workflow.publish("plan-1", 1).code == "unlicensed"
    assert rig.catalog.get("plan-1", 1).status is Status.IN_REVIEW and rig.catalog.all_versions()[0].published_hash is None


def test_the_report_names_the_texts_still_waiting_for_an_educator() -> None:
    rig = Rig()
    content = build_content(("brave",), l1=False)
    rig.workflow.create_draft("plan-1", content)
    rig.workflow.approve("plan-1", 1, "brave-example", content.asset("brave-example").content_hash, EDUCATOR)
    state, report = rig.workflow.preapprove("plan-1", 1)
    waiting = tuple(a.asset_id for a in content.assets if a.kind.value == "text" and a.asset_id != "brave-example")
    assert report.recorded == ("brave-example",) and report.refused == () and report.unapproved == waiting
    assert "brave-explanation" in report.unapproved and "brave-picture" not in report.unapproved


def test_one_question_is_asked_per_distinct_text_however_many_assets_share_it() -> None:
    rig = Rig()
    content = build_content(("brave",), l1=False)
    rig.workflow.create_draft("plan-1", content)
    rig.approve_all("plan-1", 1)
    distinct = {a.text_hash for a in content.assets if a.kind.value == "text"}
    assert len(distinct) < sum(a.kind.value == "text" for a in content.assets)  # the story is said by four assets
    assert len(rig.preapproval.asked) == len(distinct) == len({text for text, _ in rig.preapproval.asked})
    assert len(rig.catalog.get("plan-1", 1).preapprovals) == len(distinct)


def test_every_clashing_item_is_named_and_a_draft_elsewhere_is_no_clash() -> None:
    from dataclasses import replace

    rig = Rig()
    rig.publish_new(build_content(("brave", "kind")), "plan-1")
    base = build_content(("brave", "kind"))
    other = replace(base, assets=tuple(
        replace(a, content=a.content.replace("is a word", "is another word")) if a.asset_id.endswith("-explanation") else a
        for a in base.assets))
    rig.workflow.create_draft("plan-2", other)
    rig.approve_all("plan-2", 1)
    rig.workflow.submit("plan-2", 1)
    refused(rig.workflow.publish("plan-2", 1), "item_conflict",
            "an item version is already published with other content: w-brave, w-kind")
    # a draft that says other things about brave is not a published version: it blocks nothing
    rig2 = Rig()
    rig2.workflow.create_draft("plan-0", other)  # sorts before plan-1: the check meets it first
    rig2.publish_new(build_content(("brave", "kind")), "plan-1")
    assert rig2.catalog.get("plan-1", 1).status is Status.PUBLISHED
