"""Group plans through the workflow, the reader and the retrieval index (specs/003-curriculum CUR-D20 to CUR-D25; CUR-I2, CUR-I3, CUR-P1; GS-GRP-14).

A seed group plan (invented, every text a draft) is imported from its authoring file, approved text by text, pre-approved by `005-safety` (the real
pre-approval service behind a small adapter, the room-addressing check included), submitted and published. A teacher guide is indexed with usage `teacher`
and never returned for teaching. A production profile refuses to load a published plan that holds a draft text.
"""

from __future__ import annotations

from dataclasses import replace
from pathlib import Path

import pytest

from arkacademy.curriculum.adapters.content_files import ContentError, import_documents, read_documents
from arkacademy.curriculum.adapters.group_files import build_group_plan
from arkacademy.curriculum.application import published as mapping
from arkacademy.curriculum.application.audit import audit_retrieval
from arkacademy.curriculum.application.group_reader import GroupPlanReader
from arkacademy.curriculum.application.ports import ApprovalRef as CurriculumApprovalRef
from arkacademy.curriculum.application.ports import PreapprovalRefused, VerdictRef
from arkacademy.curriculum.application.review_packet import review_packet
from arkacademy.curriculum.contracts.group import DraftTextRefused, UnknownGroupPlan, well_formed
from arkacademy.curriculum.contracts.types import PlanRef
from arkacademy.curriculum.domain.content import Usage
from arkacademy.curriculum.domain.group_seed import seed_group_plan
from arkacademy.curriculum.domain.plan import GUIDE_STEP, Status, index_rows
from arkacademy.safety.adapters.memory import InMemoryApprovals, InMemoryVerdicts
from arkacademy.safety.application.guards import OutputEvaluator
from arkacademy.safety.application.ports import Timeouts
from arkacademy.safety.application.preapproval import PreapprovalService
from arkacademy.safety.contracts import ApprovalRef as SafetyApprovalRef
from arkacademy.safety.contracts import PreapprovalRefused as SafetyRefused
from arkacademy.safety.contracts import template_context
from arkacademy.safety.domain.policy import default_policy
from arkacademy.safety.domain.text import sha256_hex
from arkacademy.safety.domain.verdict import ApprovalRecord
from arkacademy.shared.result import Rejection
from tests.integration.curriculum.rig import Rig
from tests.integration.safety.harness import ScriptedClassifier, grounded, new_clock, new_ids, safe
from tests.property.curriculum.builders import NOW

GROUPS = Path(__file__).resolve().parents[2] / "fixtures" / "curriculum" / "groups"
PLAN = "seed-group-a"


def published_rig(twin: str = "A") -> tuple[Rig, int]:
    rig = Rig()
    content = seed_group_plan(twin)
    state = rig.publish_new(content, f"seed-group-{twin.lower()}")
    return rig, state.version


@pytest.mark.invariant("CUR-I2", "integration")
def test_the_seed_group_plan_is_approved_preapproved_and_published() -> None:
    rig, version = published_rig()
    state = rig.catalog.get(PLAN, version)
    assert state.status is Status.PUBLISHED and state.published_hash == state.content.hash
    assert {p.text_hash for p in state.preapprovals} == {a.text_hash for a in state.content.assets if a.usage is not Usage.TEACHER}
    assert not any(a.asset_id.startswith("guide") and a.text_hash in {p.text_hash for p in state.preapprovals} for a in state.content.assets)


@pytest.mark.invariant("CUR-I2", "integration")
def test_a_group_plan_that_leaks_does_not_publish_and_the_message_names_the_pair() -> None:
    from tests.property.curriculum.group_builders import defective

    content, _ = defective("A", ("praise_says_a_concealed_word",))
    rig = Rig()
    draft = rig.workflow.create_draft(PLAN, content)
    rig.approve_all(PLAN, draft.version)
    assert not isinstance(rig.workflow.submit(PLAN, draft.version), Rejection)
    refused = rig.workflow.publish(PLAN, draft.version)
    assert isinstance(refused, Rejection) and refused.code == "incomplete" and "leak phase call move mv.praise.word" in refused.detail
    assert rig.catalog.get(PLAN, draft.version).status is Status.IN_REVIEW and rig.catalog.rows_of(PLAN, draft.version, content.hash) == []


@pytest.mark.invariant("CUR-I2", "integration")
def test_the_published_plan_is_one_that_open_class_accepts_and_names_its_words() -> None:  # the contract test: `well_formed` is shared
    rig, version = published_rig()
    reader = GroupPlanReader(rig.catalog, "development")
    state = rig.catalog.get(PLAN, version)
    plan = reader.published_plan(PLAN, version, state.content_hash)
    assert well_formed(plan) == [] and plan.content_hash == state.content_hash and plan.version == version
    assert [(w.item_id, w.version) for w in plan.words] == [("gw-banana", 1), ("gw-apple", 1)] or len(plan.words) == 2
    assert all(text.verdict_ref and text.text_hash for move in plan.moves for text in move.texts.values())  # every move text has its verdict
    assert all(text.verdict_ref for text in (*plan.persona.intro.values(), *plan.persona.goodbye.values()))
    assert plan.persona.name == {"ko": "루미", "en": "Lumi"}


@pytest.mark.invariant("CUR-I2", "integration")
def test_every_text_of_a_published_group_plan_is_approved_by_hash_and_the_korean_by_a_bilingual_educator() -> None:
    rig, version = published_rig()
    state = rig.catalog.get(PLAN, version)
    by_hash = {a.content_hash: [x for x in state.approvals if x.content_hash == a.content_hash] for a in state.content.assets}
    assert all(by_hash[a.content_hash] for a in state.content.assets)
    assert all(any(x.bilingual for x in by_hash[a.content_hash]) for a in state.content.assets if a.language.value == "ko")


# --- CUR-P1: the teacher guide is never retrieved for teaching ---------------------------------------------------------------------


@pytest.mark.invariant("CUR-P1", "unit")
def test_the_teacher_guide_is_indexed_with_usage_teacher_and_never_returned_for_teaching() -> None:
    rig, version = published_rig()
    state = rig.catalog.get(PLAN, version)
    rows = rig.catalog.rows_of(PLAN, version, state.content_hash)
    guide_rows = [r for r in rows if r.step == GUIDE_STEP]
    assert {r.asset.asset_id for r in guide_rows} == {"guide.ko", "guide.en"} and all(r.asset.usage is Usage.TEACHER for r in guide_rows)
    for step in range(-1, len(state.content.phases) + 1):
        assert all(a.usage == "teaching" for a in rig.retrieval.retrieve(PlanRef(PLAN, version, state.content_hash), step, 10))
    assert rig.retrieval.retrieve(PlanRef(PLAN, version, state.content_hash), GUIDE_STEP, 10) == []  # nothing for teaching at the guide's step


@pytest.mark.invariant("CUR-P1", "integration")
def test_a_retrieval_log_that_returned_the_guide_is_a_violation_of_the_audit() -> None:
    from arkacademy.curriculum.application.ports import RetrievalLogEntry

    rig, version = published_rig()
    state = rig.catalog.get(PLAN, version)
    clean = RetrievalLogEntry(PLAN, version, state.content_hash, 1, ())
    guide = RetrievalLogEntry(PLAN, version, state.content_hash, GUIDE_STEP, ("guide.ko",))
    assert audit_retrieval([clean], rig.catalog) == []
    found = audit_retrieval([guide], rig.catalog)
    assert [(v.asset_id, v.reason) for v in found] == [("guide.ko", "not_teaching")]


@pytest.mark.invariant("CUR-P1", "unit")
def test_the_activity_pictures_of_a_phase_are_indexed_at_its_position_for_teaching() -> None:
    from arkacademy.curriculum.domain.content import Asset, AssetKind, Language

    content = seed_group_plan("A")
    picture = Asset("pic-call", AssetKind.PICTURE, Usage.TEACHING, Language.EN, content.assets[0].source, "media/call.png")
    with_picture = replace(content, assets=(*content.assets, picture),
                           phases=tuple(replace(p, attached=("pic-call",)) if p.phase_id == "call" else p for p in content.phases))
    rows = index_rows("g", 1, with_picture.hash, with_picture)
    assert [(r.step, r.asset.asset_id) for r in rows] == [(1, "pic-call"), (GUIDE_STEP, "guide.ko"), (GUIDE_STEP, "guide.en")]
    assert index_rows("g", 1, content.hash, replace(content, guide=None)) == ()


@pytest.mark.invariant("CUR-I3", "integration")
def test_a_published_group_version_never_changes_and_a_fork_is_a_new_draft() -> None:
    rig, version = published_rig()
    assert isinstance(rig.workflow.edit(PLAN, version, seed_group_plan("B")), Rejection)
    fork = rig.workflow.fork(PLAN, version)
    assert fork.status is Status.DRAFT and fork.version == version + 1 and fork.content == rig.catalog.get(PLAN, version).content


# --- the production profile and the draft marks (CUR-D25, FR-CUR-14) ---------------------------------------------------------------


@pytest.mark.invariant("CUR-I2", "integration")
def test_a_production_profile_refuses_a_published_plan_that_holds_a_draft_text() -> None:
    rig, version = published_rig()
    ref = rig.catalog.get(PLAN, version)
    for profile in ("development", "test"):
        assert GroupPlanReader(rig.catalog, profile).published_plan(PLAN, version, ref.content_hash).drafts != frozenset()
    for reader in (GroupPlanReader(rig.catalog, "production"), GroupPlanReader(rig.catalog)):  # the default is the safe one
        with pytest.raises(DraftTextRefused) as refused:
            reader.published_plan(PLAN, version, ref.content_hash)
        assert refused.value.count == len(ref.content.drafts) > 0 and "mv.wait" not in str(refused.value)
        with pytest.raises(DraftTextRefused):
            reader.next_plan("course-seed", 6)


def test_a_plan_whose_marks_the_owner_cleared_loads_in_production() -> None:
    rig = Rig()
    cleared = replace(seed_group_plan("A"), drafts=frozenset())  # an edit: a new hash, new approvals (S7)
    assert cleared.hash != seed_group_plan("A").hash
    state = rig.publish_new(cleared, PLAN)
    plan = GroupPlanReader(rig.catalog, "production").published_plan(PLAN, state.version, state.content_hash)
    assert plan.drafts == frozenset() and plan.plan_id == PLAN


def test_a_reader_has_a_known_profile_and_refuses_unknown_and_unpublished_references() -> None:
    rig, version = published_rig()
    with pytest.raises(ValueError, match="^a profile is development, test or production$"):
        GroupPlanReader(rig.catalog, "staging")
    reader = GroupPlanReader(rig.catalog, "development")
    good = rig.catalog.get(PLAN, version).content_hash
    for ref in ((PLAN, version, "0" * 64), (PLAN, version + 1, good), ("nope", 1, good)):
        with pytest.raises(UnknownGroupPlan):
            reader.published_plan(*ref)
    draft = rig.workflow.create_draft("seed-group-b", seed_group_plan("B"))
    with pytest.raises(UnknownGroupPlan):
        reader.published_plan("seed-group-b", draft.version, draft.content_hash)  # not published
    lesson = rig.publish_new(plan_id="lesson-1")
    with pytest.raises(UnknownGroupPlan):
        reader.published_plan("lesson-1", lesson.version, lesson.content_hash)  # a lesson plan is not a group plan


def test_next_plan_is_the_newest_published_group_plan_of_the_course() -> None:
    rig, version = published_rig()
    reader = GroupPlanReader(rig.catalog, "development")
    assert reader.next_plan("course-seed", 6).version == version and reader.next_plan("course-seed", 1) is not None
    assert reader.next_plan("course-seed", 0) is None and reader.next_plan("course-seed", -3) is None  # an empty roster has no plan
    assert reader.next_plan("another-course", 6) is None
    newer = rig.publish_new(replace(seed_group_plan("A"), drafts=frozenset()), PLAN)  # a later version of the same plan
    assert newer.version == version + 1 and reader.next_plan("course-seed", 6).version == version + 1
    rig.workflow.retire(PLAN, newer.version)
    assert reader.next_plan("course-seed", 6).version == version  # a retired version is no longer offered; the earlier one is


# --- the authoring file (T062) -----------------------------------------------------------------------------------------------------


def documents():
    return read_documents(GROUPS)


@pytest.mark.invariant("CUR-I2", "integration")
def test_the_authoring_files_import_as_drafts_equal_to_the_seed_plans() -> None:
    rig = Rig()
    report = import_documents(documents(), rig.catalog, rig.workflow, rig.courses)
    assert report.errors == [] and sorted(report.created) == [("seed-group-a", 1), ("seed-group-b", 1)]
    for twin in "AB":
        state = rig.catalog.get(f"seed-group-{twin.lower()}", 1)
        assert state.status is Status.DRAFT and state.content == seed_group_plan(twin) and state.content.hash == seed_group_plan(twin).hash
    again = import_documents(documents(), rig.catalog, rig.workflow, rig.courses)
    assert again.created == [] and sorted(again.unchanged) == ["seed-group-a", "seed-group-b"]  # importing again changes nothing


def test_an_authoring_file_without_the_draft_line_is_marked_draft_and_one_with_draft_false_is_not() -> None:
    from arkacademy.curriculum.adapters.content_files import build_item
    from arkacademy.curriculum.adapters.yaml_lite import load

    docs = documents()
    items = {d["item"]: build_item(d, n) for n, d in docs if "item" in d}
    group = next(d for n, d in docs if n == "seed-a.yaml")
    without = {k: v for k, v in group.items() if k != "draft"}
    assert build_group_plan(without, items, "x.yaml")[1].drafts != frozenset()
    assert build_group_plan({**group, "draft": False}, items, "x.yaml")[1].drafts == frozenset()
    text = (GROUPS / "seed-a.yaml").read_text(encoding="utf-8")
    assert load(text)["group"] == "seed-group-a"


@pytest.mark.parametrize(("change", "where"), [
    ({"words": ["gw-ghost@1"]}, "words"), ({"course": 5}, "course"), ({"moves": [5]}, "moves[0]"), ({"phases": [5]}, "phases[0]"),
    ({"params": {"cap": "six"}}, "params.cap"), ({"params": {"cap": True}}, "params.cap"), ({"params": {"nonsense": 1}}, "params.nonsense"),
    ({"persona": {}}, "persona"), ({"age_band": [5]}, "age_band"), ({"ladder": "x"}, "ladder"),
])
def test_a_malformed_authoring_file_is_a_content_error_that_names_the_field_and_quotes_nothing(change: dict, where: str) -> None:
    from arkacademy.curriculum.adapters.content_files import build_item

    docs = documents()
    items = {d["item"]: build_item(d, n) for n, d in docs if "item" in d}
    group = next(d for n, d in docs if n == "seed-a.yaml")
    with pytest.raises(ContentError) as raised:
        build_group_plan({**group, **change}, items, "seed-a.yaml")
    assert str(raised.value).startswith("seed-a.yaml") and where.split(".")[0].split("[")[0] in str(raised.value)
    assert "ghost" not in str(raised.value) or where == "words"


def test_moves_and_phases_with_unknown_kinds_are_content_errors() -> None:
    from arkacademy.curriculum.adapters.content_files import build_item

    docs = documents()
    items = {d["item"]: build_item(d, n) for n, d in docs if "item" in d}
    group = next(d for n, d in docs if n == "seed-a.yaml")
    bad_move = [{**group["moves"][0], "kind": "Shout"}, *group["moves"][1:]]
    with pytest.raises(ContentError, match=r"moves\[0\]\.kind: is not one of its values$"):
        build_group_plan({**group, "moves": bad_move}, items, "seed-a.yaml")
    bad_phase = [{**group["phases"][0], "mode": "Anywhere"}, *group["phases"][1:]]
    with pytest.raises(ContentError, match=r"phases\[0\]\.mode"):
        build_group_plan({**group, "phases": bad_phase}, items, "seed-a.yaml")
    with pytest.raises(ContentError, match="a group plan file is a mapping"):
        build_group_plan([], items, "seed-a.yaml")
    no_guide = {k: v for k, v in group.items() if k != "guide"}
    assert build_group_plan(no_guide, items, "x.yaml")[1].guide is None


# --- the review packet and the published mapping -----------------------------------------------------------------------------------


def test_the_review_packet_of_a_group_plan_lists_phases_texts_hashes_and_draft_marks() -> None:
    rig = Rig()
    state = rig.workflow.create_draft(PLAN, seed_group_plan("A"))
    packet = review_packet(state)
    assert f"Review packet: group plan {PLAN} version 1 (draft)" in packet and f"Content hash: {state.content.hash}" in packet
    assert "- warmup WarmUp 180s Whole RoomOnly -; conceals: gw-banana, gw-apple; script: mv.warmup.hello, mv.prompt.picture" in packet
    assert "- mv.wait.ko " + next(a.content_hash for a in state.content.assets if a.asset_id == "mv.wait.ko") + " ko teaching DRAFT [bilingual educator]" in packet
    assert "  천천히 해도 괜찮아요." in packet and "guide.en" in packet and "teacher DRAFT" in packet
    assert "gw-banana.v1.lexical" in packet and "Hangul forms: 바나나" in packet


def test_the_published_mapping_of_a_lesson_plan_is_unchanged_and_a_group_plan_has_no_lesson_view() -> None:
    rig, version = published_rig()
    group = rig.catalog.get(PLAN, version)
    with pytest.raises(TypeError, match="^a group plan has no lesson steps$"):
        mapping.plan(group)
    lesson = rig.publish_new(plan_id="lesson-2")
    with pytest.raises(TypeError, match="^a lesson plan is not a group plan$"):
        mapping.group_plan(lesson)
    assert mapping.plan(lesson).ref.plan_id == "lesson-2"


# --- pre-approval by 005, the room-addressing check included ----------------------------------------------------------------------


class SafetyPreapproval:
    """`005-safety`'s real pre-approval service behind curriculum's port: a text a person approved (by its hash) and the output guard allows. A template
    (a text with a slot) is pre-approved in the template context of `005` (`safety.contracts.template_context`)."""

    def __init__(self, healthy: bool = True) -> None:
        policy = default_policy()
        self.approvals, self.verdicts = InMemoryApprovals(), InMemoryVerdicts()
        self.classifier = ScriptedClassifier(safe(0.02 if healthy else 0.9))
        self.service = PreapprovalService(
            policy=policy, evaluator=OutputEvaluator(policy, self.classifier, ScriptedClassifier(grounded()), Timeouts()),
            approvals=self.approvals, verdicts=self.verdicts, ids=new_ids("g"), clock=new_clock())
        self.templates: list[str] = []
        self._n = 0

    def preapprove(self, text: str, approval_ref: CurriculumApprovalRef, *, template: bool = False):
        self._n += 1
        digest = sha256_hex(text)
        self.approvals.add(ApprovalRecord(f"appr-{self._n}", digest, approval_ref.educator_id, "curriculum", NOW))  # the educator's approval, by hash
        ctx = None
        if template:
            self.templates.append(text)
            ctx = template_context("ko" if any(ord(c) > 0x3000 for c in text) else "en")
        result = self.service.preapprove(text, SafetyApprovalRef(f"appr-{self._n}", digest), ctx)
        if isinstance(result, SafetyRefused):
            return PreapprovalRefused(result.reason.value)
        return VerdictRef(result.id, result.text_hash, "Preapproved")


@pytest.mark.invariant("CUR-I2", "integration")
def test_the_seed_group_plan_is_preapproved_by_the_real_safety_service_templates_included() -> None:
    adapter = SafetyPreapproval()
    rig = Rig(preapproval=adapter)
    content = seed_group_plan("A")
    draft = rig.workflow.create_draft(PLAN, content)
    rig.approve_all(PLAN, draft.version)  # approves, then asks `005` for a verdict on every spoken text (the guide needs none)
    state = rig.catalog.get(PLAN, draft.version)
    assert {p.text_hash for p in state.preapprovals} == {a.text_hash for a in content.assets if a.usage is not Usage.TEACHER}
    assert {t for t in adapter.templates} == {a.content for a in content.assets if "{" in a.content}  # the slot texts went as templates
    assert len(adapter.templates) == 12 and not any(a.content in adapter.templates for a in content.assets if a.asset_id.startswith("persona"))
    assert not isinstance(rig.workflow.submit(PLAN, draft.version), Rejection)
    assert rig.workflow.publish(PLAN, draft.version).status is Status.PUBLISHED


def test_a_text_the_safety_guard_blocks_is_refused_and_the_plan_does_not_publish() -> None:
    adapter = SafetyPreapproval(healthy=False)
    rig = Rig(preapproval=adapter)
    draft = rig.workflow.create_draft(PLAN, seed_group_plan("A"))
    for asset in draft.content.assets:
        who = "educator-2" if asset.language.value == "ko" else "educator-1"
        rig.workflow.approve(PLAN, draft.version, asset.asset_id, asset.content_hash, who)
    for item in draft.content.items:
        rig.workflow.approve(PLAN, draft.version, item.lexical_id, item.lexical_hash, "educator-2")
    state, report = rig.workflow.preapprove(PLAN, draft.version)
    assert report.recorded == () and len(report.refused) == len([a for a in draft.content.assets if a.usage is not Usage.TEACHER])
    assert state.preapprovals == frozenset()
    rig.workflow.submit(PLAN, draft.version)
    refused = rig.workflow.publish(PLAN, draft.version)
    assert isinstance(refused, Rejection) and refused.code == "unapproved" and "not_preapproved" in refused.detail


def test_a_literal_slot_is_not_speakable_in_a_live_room_text_only_a_template_may_hold_one() -> None:
    """The slot allowance of `template_context` is for pre-approving a template and nothing else: a live room text that still holds `{word}` is blocked."""
    from arkacademy.safety.application.guards import SafetyGuard
    from arkacademy.safety.application.room_guard import RoomSafetyGuard
    from arkacademy.safety.contracts import AllPermits, Block, GuardContext, RoomGuardContext, Unattributed

    adapter = SafetyPreapproval()
    live = SafetyGuard(policy=default_policy(), input_classifier=ScriptedClassifier(safe()), safety_classifier=adapter.classifier,
                       grounding_classifier=ScriptedClassifier(grounded()), verdicts=adapter.verdicts, ids=new_ids("l"), clock=new_clock())
    room = RoomSafetyGuard(live, None)  # type: ignore[arg-type]
    permit = template_context("en").room.permits
    context = GuardContext(language="en", room=RoomGuardContext(Unattributed("UnknownSpeaker"), permits=permit))
    verdict = room.check_output("{word}! Everyone say it together.", context)
    assert isinstance(verdict, Block) and "check:speakable:markup" in verdict.reasons
    assert isinstance(AllPermits(permit), AllPermits)
