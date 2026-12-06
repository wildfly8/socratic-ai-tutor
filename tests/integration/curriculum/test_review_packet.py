"""The review packet: what a reviewer reads before approving one version of an inquiry (specs/003-curriculum FR-CUR-17, CUR-D28, CUR-D31, CUR-D36).

The expected lines are spelled out here from invented content, so that a change of a label or a field is seen. The packet shows the content: it
is printed to the reviewer who asked for it and is never logged.
"""

from __future__ import annotations

from dataclasses import replace

from socratic_ai_tutor.curriculum.application.review_packet import review_packet, shared_form_warnings
from socratic_ai_tutor.curriculum.domain.content import Authorship, DraftRef
from socratic_ai_tutor.curriculum.domain.inquiry import InquiryVersion, Status, ai_drafted
from tests.integration.curriculum.rig import INQUIRY, Rig
from tests.property.curriculum.builders import ORIGIN, REVIEWER, build_content, principal, say, spec, with_claim, with_question

CONTENT = build_content(2)


def lines_of(text: str) -> list[str]:
    assert text.endswith("\n") and not text.endswith("\n\n")
    return text.rstrip("\n").split("\n")


def draft(content=CONTENT, inquiry_id: str = INQUIRY) -> tuple[Rig, InquiryVersion]:
    rig = Rig()
    return rig, rig.draft(content, inquiry_id)


def test_the_packet_opens_with_the_identity_the_hash_the_provenance_and_the_licence() -> None:
    _, state = draft()
    lines = lines_of(review_packet(state))
    assert lines[0] == "Review packet: inquiry inquiry-1 version 1 (draft)"
    assert lines[1] == f"Content hash: {CONTENT.hash}"
    assert lines[2] == (f"Provenance: onto-kb document doc-synthetic-1, name synthetic-essay.md, modified {ORIGIN.modified_at.isoformat()}, "
                        f"essay hash {ORIGIN.content_hash}")
    assert lines[3] == "Licence: in-house (provider in-house); for minors: False"


def test_a_version_without_provenance_says_so() -> None:
    bare = replace(CONTENT, source=replace(CONTENT.source, origin=None))
    _, state = draft(bare)
    assert lines_of(review_packet(state))[2] == "Provenance: none"


def test_the_status_is_named_in_the_first_line() -> None:
    rig = Rig()
    published = rig.publish_new()
    assert lines_of(review_packet(published))[0] == "Review packet: inquiry inquiry-1 version 1 (published)"
    assert lines_of(review_packet(rig.workflow.retire(INQUIRY, 1)))[0].endswith("(retired)")


def test_a_publishable_version_lists_no_problem_and_a_defective_one_lists_each_with_its_code_and_place() -> None:
    rig = Rig()
    ready = rig.draft()
    rig.approve_all(INQUIRY, 1)
    rig.workflow.submit(INQUIRY, 1)
    text = review_packet(rig.catalog.get(INQUIRY, 1))
    assert "Problems that would block publication (0):\n  none\n" in text
    leaking = with_question(CONTENT, "q1", l2=say(CONTENT.teaching[0].l2, principal(CONTENT, "c1")))
    _, defective = draft(replace(leaking, for_minors=None))
    text = review_packet(defective)
    assert "Problems that would block publication (" in text and "  incomplete: missing_field for_minors\n" in text
    assert "  leak: leak q1.l2\n" in text and "  unapproved: unapproved " in text
    assert ready.status is Status.DRAFT


def test_each_unit_is_listed_in_id_order_with_its_hash_its_author_and_who_approved_it() -> None:
    rig, state = draft()
    unit = next(u for u in state.content.units if u.unit_id == "title")
    rig.workflow.approve(INQUIRY, 1, unit.unit_id, unit.hash, REVIEWER)
    lines = lines_of(review_packet(rig.catalog.get(INQUIRY, 1)))
    start = lines.index(f"Units ({len(CONTENT.units)}):")
    unit_lines = [line for line in lines[start + 1:] if line.startswith("  ") and not line.startswith("    ")][: len(CONTENT.units)]
    assert [line.split()[0] for line in unit_lines] == [u.unit_id for u in CONTENT.units]
    assert f"  title  {unit.hash}  person  approved by reviewer-1" in unit_lines
    assert all("NOT approved" in line for line in unit_lines if not line.startswith("  title "))


def test_a_unit_the_model_drafted_says_so_and_by_which_route_and_the_count_closes_the_list() -> None:
    ref = DraftRef("curriculum.draft", "c" * 64, "r" * 64)
    rig = Rig()
    state = rig.workflow.create_draft(INQUIRY, CONTENT, ai_drafted(CONTENT, ref))
    text = review_packet(state)
    assert f"  claim.c1  {next(u.hash for u in CONTENT.units if u.unit_id == 'claim.c1')}  ai-drafted via curriculum.draft  NOT approved\n" in text
    assert f"AI-drafted units: {len(CONTENT.units)} of {len(CONTENT.units)}; each needs a person's approval before publication (CUR-D31).\n" in text
    persons = review_packet(draft()[1])
    assert "AI-drafted units: 0 of " in persons and "ai-drafted" not in persons.split("Units (")[1].split("AI-drafted units")[0]


def test_the_body_of_each_kind_of_unit_is_shown_as_the_reviewer_needs_to_read_it() -> None:
    _, state = draft()
    text = review_packet(state)
    claim = CONTENT.claims[0]
    assert f"    statement: {claim.statement}\n    concepts: evidence\n" in text
    assert f"    rubric e1: {claim.rubric[0].description} (accepts " in text and '    concealed: "evidence", "evidential", "evidentially", "turned out otherwise"' in text
    misconception = claim.misconceptions[0]
    assert (f"    description: {misconception.description}\n    trigger: " in text and f"    probe: {misconception.probe}\n    challenge: {misconception.challenge}\n" in text)
    assert f"    scaffold example for q1: {CONTENT.materials[0].text}\n" in text
    assert f"    explanation excerpt for q1 (Section 2): {CONTENT.materials[1].text}\n" in text
    assert "    for_minors: False\n    prerequisites: (none)\n    questions: q1, q2, x1, y1, x2, y2\n" in text
    assert "    support from a result\n" in text and f"    {CONTENT.title}\n" in text  # a concept's label and a text unit


def test_the_texts_before_the_explanation_are_shown_beside_the_claim_they_must_not_give_away() -> None:
    _, state = draft()
    lines = lines_of(review_packet(state))
    start = lines.index("Pre-explanation texts beside the claims they must not give away:")
    block = lines[start + 1:]
    assert block[0] == "  q1 (position 1, claim c1)" and block[1] == f"    claim: {CONTENT.claims[0].statement}"
    assert block[2].startswith('    must not state: "evidence", "evidential", "evidentially", "turned out otherwise"')
    assert '"sample", "samples"' in block[2]  # at the first question both claims are still concealed
    assert [line.split(":")[0].strip() for line in block[3:11]] == ["question", "l1", "l2", "l3", "l4", "redirect", "scaffold material m1a", "q2 (position 2, claim c2)"][:8]
    q2 = block.index("  q2 (position 2, claim c2)")
    assert '"evidence"' not in block[q2 + 2] and '"sample"' in block[q2 + 2]  # at the second only the second claim's terms are
    assert f"    l3: {CONTENT.teaching[0].l3}" in block and f"    scaffold material m1a: {CONTENT.materials[0].text}" in block


def test_a_form_two_inquiries_both_conceal_is_a_warning_and_not_a_gate() -> None:
    rig = Rig()
    rig.publish_new(CONTENT, "inquiry-1")
    other = with_claim(build_content(2), "c1", concealed=(spec(["evidence", "support"]), spec(["turned out otherwise"])))
    draft_state = rig.draft(other, "inquiry-2")
    warnings = shared_form_warnings(draft_state, rig.catalog.all_versions())
    assert 'claim c1 states "evidence" which claim c1 of inquiry-1 conceals' in warnings and len(warnings) >= 2
    text = review_packet(draft_state, rig.catalog.all_versions())
    assert f"Warnings (not a gate): forms shared with other published inquiries ({len(warnings)}):\n  claim c1 states" in text
    assert "Warnings (not a gate): forms shared with other published inquiries (0):\n  none\n" in review_packet(rig.catalog.get("inquiry-1", 1), [rig.catalog.get("inquiry-1", 1)])


def test_a_draft_a_version_in_review_and_the_version_itself_are_no_other_published_inquiry() -> None:
    rig = Rig()
    first = rig.draft(CONTENT, "inquiry-1")
    second = rig.draft(CONTENT, "inquiry-2")  # the same forms, but neither is published
    assert shared_form_warnings(second, [first, second]) == [] and shared_form_warnings(first, [first]) == []
    published = Rig().publish_new(CONTENT, "inquiry-3")
    assert shared_form_warnings(published, [published]) == []  # an inquiry is not compared with itself


def test_the_packet_is_plain_text_that_ends_with_one_newline_and_depends_only_on_the_version_and_its_neighbours() -> None:
    _, state = draft()
    assert review_packet(state) == review_packet(state, ()) and review_packet(state).count("\n\n") >= 4 and Authorship.PERSON.value == "person"
