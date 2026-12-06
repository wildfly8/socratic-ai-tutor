"""The authoring format and its import as drafts and courses (specs/003-curriculum CUR-D4, CUR-D7, CUR-D31, CUR-D39, FR-CUR-6; invariants.md
CUR-I1, CUR-I2, CUR-I3).

The files are written by the tests themselves into `tmp_path` from invented inquiries (`tests/property/curriculum/builders.py`): there is no
learner and no real essay in them, and nothing here reads `content/`.
"""

from __future__ import annotations

import os
from dataclasses import replace
from datetime import UTC, datetime
from pathlib import Path

import pytest

from socratic_ai_tutor.curriculum.adapters.content_files import (
    ContentError,
    DirectorySink,
    dump_inquiry,
    parse_course,
    parse_inquiry,
    read_documents,
    read_file,
    stamp_origin,
    write_atomically,
)
from socratic_ai_tutor.curriculum.application.importer import CourseDocument, InquiryDocument, import_documents
from socratic_ai_tutor.curriculum.application.ports import InquiryDraft
from socratic_ai_tutor.curriculum.domain.content import Authorship, DraftRef, Provenance
from socratic_ai_tutor.curriculum.domain.course import Course
from socratic_ai_tutor.curriculum.domain.inquiry import InquiryContent, Status, UnitAuthor, ai_drafted
from socratic_ai_tutor.shared.result import Rejection
from tests.integration.curriculum.rig import Rig
from tests.property.curriculum.builders import ORIGIN, build_content, with_question
from tests.property.curriculum.steps import persons

ASSISTANT = DraftRef("assistant-session", "none", "none")
CONTENT = build_content(2)


def write(directory: Path, name: str, text: str) -> Path:
    path = directory / name
    path.write_text(text, encoding="utf-8", newline="\n")
    return path


def inquiry_file(directory: Path, inquiry_id: str, content: InquiryContent = CONTENT, authorship: tuple[UnitAuthor, ...] | None = None,
                 draft_ref: DraftRef | None = None) -> Path:
    return write(directory, f"{inquiry_id}.yaml", dump_inquiry(content, inquiry_id, authorship or persons(content), draft_ref))


def course_file(directory: Path, name: str, course_id: str, members: list[str], edges: list[tuple[str, str]] = ()) -> Path:  # type: ignore[assignment]
    lines = [f"course: {course_id}", "inquiries:", *[f"  - {member}" for member in members]]
    if edges:
        lines += ["prerequisites:", *[f"  - [{first}, {then}]" for first, then in edges]]
    return write(directory, name, "\n".join(lines) + "\n")


def document(content: InquiryContent = CONTENT, inquiry_id: str = "inquiry-1", authorship: tuple[UnitAuthor, ...] | None = None,
             draft_ref: DraftRef | None = None) -> InquiryDocument:
    return InquiryDocument(f"{inquiry_id}.yaml", inquiry_id, content, authorship or persons(content), draft_ref)


def run(rig: Rig, inquiries=(), courses=()):
    return import_documents(list(inquiries), list(courses), store=rig.catalog, workflow=rig.workflow, course_store=rig.courses)


# --- the format of an inquiry file ----------------------------------------------------------------------------------------------------


@pytest.mark.parametrize("content", [build_content(1, extras=False), build_content(2), build_content(4), build_content(3, minors=True, order=[2, 0, 1]),
                                      build_content(2, prerequisites=("inquiry-8", "inquiry-9"))])
def test_an_inquiry_file_is_the_content_in_the_format_and_reads_back_as_the_same_content(content: InquiryContent) -> None:
    parsed = parse_inquiry(dump_inquiry(content, "inquiry-1", persons(content)), "inquiry-1.yaml")
    assert (parsed.name, parsed.inquiry_id, parsed.content, parsed.authorship, parsed.draft_ref) == ("inquiry-1.yaml", "inquiry-1", content, persons(content), None)
    assert parsed.content.hash == content.hash and not parsed.proposal


def test_the_texts_of_a_file_keep_their_quotes_backslashes_line_breaks_tabs_and_accents() -> None:
    odd = replace(CONTENT, title='She said "stop" \\ then left.\nThen café\tclosed.')
    parsed = parse_inquiry(dump_inquiry(odd, "inquiry-1", persons(odd)), "f.yaml")
    assert parsed.content.title == odd.title and parsed.content == odd


def test_a_text_the_format_cannot_carry_is_refused_when_the_file_is_written() -> None:
    with pytest.raises(ValueError, match="control character"):
        dump_inquiry(replace(CONTENT, title="a\x07b"), "inquiry-1", persons(CONTENT))


def test_a_file_that_the_model_drafted_marks_its_units_ai_drafted_with_the_draft_reference_and_names_the_units_a_person_wrote() -> None:
    drafted = ai_drafted(CONTENT, ASSISTANT)
    mixed = tuple(UnitAuthor(a.unit_id, Authorship.PERSON) if a.unit_id in ("title", "q1.l1") else a for a in drafted)
    parsed = parse_inquiry(dump_inquiry(CONTENT, "inquiry-1", mixed, ASSISTANT), "f.yaml")
    assert parsed.authorship == mixed and parsed.draft_ref == ASSISTANT and not parsed.proposal  # a person wrote two units
    whole = parse_inquiry(dump_inquiry(CONTENT, "inquiry-1", drafted, ASSISTANT), "f.yaml")
    assert whole.authorship == drafted and whole.proposal and all(a.draft_ref == ASSISTANT for a in whole.authorship)


def test_a_real_model_call_is_referred_to_by_its_route_and_the_hashes_of_its_configuration_and_request() -> None:
    ref = DraftRef("curriculum.draft", "c" * 64, "r" * 64)
    parsed = parse_inquiry(dump_inquiry(CONTENT, "inquiry-1", ai_drafted(CONTENT, ref), ref), "f.yaml")
    assert parsed.draft_ref == ref


def test_a_file_cannot_be_written_with_drafted_units_and_no_draft_reference() -> None:
    with pytest.raises(ValueError, match="draft reference"):
        dump_inquiry(CONTENT, "inquiry-1", ai_drafted(CONTENT, ASSISTANT))


def test_the_header_of_a_file_is_a_comment_and_does_not_change_what_is_read() -> None:
    text = dump_inquiry(CONTENT, "inquiry-1", persons(CONTENT), None, "DRAFT written by a test.\n\nSecond paragraph.")
    assert text.startswith("# DRAFT written by a test.\n#\n# Second paragraph.\ninquiry: inquiry-1\n")
    assert parse_inquiry(text, "f.yaml").content == CONTENT


GOOD = dump_inquiry(CONTENT, "inquiry-1", persons(CONTENT))


@pytest.mark.parametrize(("old", "new", "where", "reason"), [
    ("inquiry: inquiry-1\n", "inquiry: Bad Id\n", "f.yaml.inquiry", "is a slug"),
    ("inquiry: inquiry-1\n", "", "f.yaml.inquiry", "is required"),
    ("for_minors: false", "for_minors: maybe", "f.yaml.for_minors", "is true or false"),
    ("concepts:\n", "colour: red\nconcepts:\n", "f.yaml.colour", "is not a field of this file"),
    ("    usage: teaching\n", "    usage: lecture\n", "f.yaml.questions.q1.usage", "is teaching or assessment"),
    ("    format: explain\n", "    format: essay\n", "f.yaml.questions.x1.format", "is explain or choice"),
    ("        correct: true\n", "        correct: yes\n", "f.yaml.questions.y1.options.o1.correct", "is true or false"),
    ("    usage: scaffold\n", "    usage: assessment\n", "f.yaml.materials.m1a", "usage is scaffold or explanation"),
    ("    kind: example\n", "    kind: poem\n", "f.yaml.materials.m1a.kind", "is excerpt, example, analogy or counter_example"),
    ('  provider: "in-house"', '  provider: "partner"', "f.yaml.source", "provider is in-house"),
    ("      l1:", "      l9:", "f.yaml.questions.q1.ladder.l9", "is not a field of this file"),
])
def test_an_invalid_file_is_refused_with_the_file_the_place_and_the_reason_and_never_a_value(old: str, new: str, where: str, reason: str) -> None:
    assert GOOD.count(old) >= 1, old
    with pytest.raises(ContentError) as raised:
        parse_inquiry(GOOD.replace(old, new, 1), "f.yaml")
    assert raised.value.where == where and reason in raised.value.reason and str(raised.value) == f"{where}: {raised.value.reason}"
    for value in ("maybe", "lecture", "essay", "poem", "partner", "Bad Id"):
        assert value not in str(raised.value)


@pytest.mark.parametrize("text", ["- a\n- b\n", "just text", "", "inquiry: [unclosed\n"])
def test_a_file_that_is_not_a_mapping_or_does_not_parse_is_refused_by_name(text: str) -> None:
    with pytest.raises(ContentError) as raised:
        parse_inquiry(text, "odd.yaml")
    assert str(raised.value).startswith("odd.yaml")


def test_a_file_that_is_ai_drafted_must_name_its_draft_reference_and_the_person_units_must_exist() -> None:
    drafted = dump_inquiry(CONTENT, "inquiry-1", ai_drafted(CONTENT, ASSISTANT), ASSISTANT)
    block = drafted[drafted.index("draft_ref:"):drafted.index("concepts:")]
    with pytest.raises(ContentError, match="draft_ref"):
        parse_inquiry(drafted.replace(block, ""), "f.yaml")
    with pytest.raises(ContentError, match="authorship"):
        parse_inquiry(drafted.replace("authorship: ai-drafted", "authorship: robot"), "f.yaml")
    with pytest.raises(ContentError, match="person_units"):
        parse_inquiry(drafted.replace("draft_ref:", 'person_units:\n  - "nowhere.text"\ndraft_ref:'), "f.yaml")
    with pytest.raises(ContentError, match="both hashes are none"):  # the assistant route takes the hashes none and no others
        parse_inquiry(drafted.replace('config_hash: "none"', 'config_hash: "abc"'), "f.yaml")


@pytest.mark.parametrize(("text", "fragment"), [
    ("course: Bad Course\ninquiries: [a]\n", "course id"),
    ('course: c\ninquiries: ["A b"]\n', "inquiry id"),
    ("course: c\ninquiries: [a, b]\nprerequisites:\n  - [a]\n", "prerequisites[1]"),
    ("course: c\ninquiries: [a, b]\nprerequisites:\n  - [a, 3]\n", "prerequisites[1]"),
    ("course: c\ninquiries: [a, b]\nextra: 1\n", "extra"),
    ("inquiries: [a]\n", "course"),
])
def test_an_invalid_course_file_is_refused_by_name_and_reason(text: str, fragment: str) -> None:
    with pytest.raises(ContentError) as raised:
        parse_course(text, "course.yaml")
    assert str(raised.value).startswith("course.yaml") and fragment in str(raised.value)


def test_a_course_file_lists_its_inquiries_in_order_and_its_extra_prerequisites() -> None:
    parsed = parse_course("course: c1\ninquiries:\n  - a\n  - b\n  - c\nprerequisites:\n  - [a, c]\n", "course.yaml")
    assert (parsed.course_id, parsed.inquiries, parsed.prerequisites, parsed.name) == ("c1", ("a", "b", "c"), (("a", "c"),), "course.yaml")


# --- reading a directory ---------------------------------------------------------------------------------------------------------------


def test_reading_a_directory_parses_every_yaml_file_sorted_by_name_skips_proposals_and_ignores_the_rest(tmp_path: Path) -> None:
    inquiry_file(tmp_path, "inquiry-2", build_content(1, extras=False))
    inquiry_file(tmp_path, "inquiry-1")
    course_file(tmp_path, "course.yaml", "course-1", ["inquiry-1", "inquiry-2"])
    inquiry_file(tmp_path, "inquiry-1.proposal-0123abcd", CONTENT).rename(tmp_path / "inquiry-1.proposal-0123abcd.yaml")
    write(tmp_path, "notes.txt", "not an authoring file")
    write(tmp_path, "README.md", "# not an authoring file")
    inquiries, courses, skipped = read_documents(tmp_path)
    assert [d.inquiry_id for d in inquiries] == ["inquiry-1", "inquiry-2"] and [c.course_id for c in courses] == ["course-1"]
    assert skipped == ["inquiry-1.proposal-0123abcd.yaml"]


def test_a_proposal_is_read_when_it_is_named_on_its_own(tmp_path: Path) -> None:
    path = write(tmp_path, "inquiry-1.proposal-0123abcd.yaml", dump_inquiry(CONTENT, "inquiry-1", ai_drafted(CONTENT, ASSISTANT), ASSISTANT))
    inquiries, courses, skipped = read_documents(path)
    assert [d.inquiry_id for d in inquiries] == ["inquiry-1"] and inquiries[0].proposal and courses == [] and skipped == []


def test_two_files_that_name_the_same_inquiry_and_a_bad_file_are_refused_by_file_name(tmp_path: Path) -> None:
    inquiry_file(tmp_path, "one", CONTENT)
    write(tmp_path, "two.yaml", GOOD.replace("inquiry: inquiry-1", "inquiry: one"))
    with pytest.raises(ContentError, match="another file names too"):
        read_documents(tmp_path)
    (tmp_path / "two.yaml").unlink()
    write(tmp_path, "broken.yaml", "inquiry: three\ntitle: [unclosed\n")
    with pytest.raises(ContentError) as raised:
        read_documents(tmp_path)
    assert str(raised.value).startswith("broken.yaml")


def test_a_file_that_is_neither_an_inquiry_nor_a_course_and_one_that_is_both_are_refused(tmp_path: Path) -> None:
    for name, text in (("neither.yaml", "title: x\n"), ("both.yaml", "inquiry: a\ncourse: b\n"), ("list.yaml", "- a\n")):
        with pytest.raises(ContentError, match="neither an inquiry file nor a course file"):
            read_file(write(tmp_path, name, text))


def test_a_link_a_directory_and_a_file_that_is_not_text_are_refused(tmp_path: Path) -> None:
    target = inquiry_file(tmp_path, "inquiry-1")
    os.symlink(target, tmp_path / "linked.yaml")
    with pytest.raises(ContentError, match="not a regular file"):
        read_file(tmp_path / "linked.yaml")
    (tmp_path / "folder.yaml").mkdir()
    with pytest.raises(ContentError, match="not a regular file"):
        read_file(tmp_path / "folder.yaml")
    (tmp_path / "binary.yaml").write_bytes(b"\xff\xfe\x00bad")
    with pytest.raises(ContentError, match="UTF-8"):
        read_file(tmp_path / "binary.yaml")


# --- completing the provenance of a file --------------------------------------------------------------------------------------------------


def test_the_provenance_of_a_file_is_completed_without_touching_its_comments_or_layout() -> None:
    blank = replace(CONTENT, source=replace(CONTENT.source, origin=replace(ORIGIN, name="old.md", content_hash="")))
    text = dump_inquiry(blank, "inquiry-1", persons(blank), None, "A header that stays.")
    stamped = stamp_origin(text, ORIGIN, "f.yaml")
    assert parse_inquiry(stamped, "f.yaml").content.source.origin == ORIGIN
    changed = [(a, b) for a, b in zip(text.split("\n"), stamped.split("\n"), strict=True) if a != b]
    assert len(changed) == 2 and all(a.startswith("    ") for a, _ in changed)  # the name and the hash; the time was the same instant


def test_a_time_written_another_way_for_the_same_instant_keeps_the_files_own_spelling() -> None:
    text = dump_inquiry(CONTENT, "inquiry-1", persons(CONTENT)).replace(
        f'modified_at: "{ORIGIN.modified_at.isoformat()}"', 'modified_at: "2026-11-02T18:04:00Z"')
    assert 'modified_at: "2026-11-02T18:04:00Z"' in stamp_origin(text, ORIGIN, "f.yaml")


def test_a_file_without_an_origin_or_with_part_of_it_cannot_be_stamped() -> None:
    text = dump_inquiry(CONTENT, "inquiry-1", persons(CONTENT))
    bare = replace(CONTENT, source=replace(CONTENT.source, origin=None))
    with pytest.raises(ContentError, match="origin"):
        stamp_origin(dump_inquiry(bare, "inquiry-1", persons(bare)), ORIGIN, "f.yaml")
    with pytest.raises(ContentError, match="lacks"):
        stamp_origin(text.replace("    content_hash:", "    other:"), ORIGIN, "f.yaml")


def test_a_file_is_replaced_atomically_and_leaves_no_temporary_file(tmp_path: Path) -> None:
    path = write(tmp_path, "a.yaml", "old\n")
    write_atomically(path, "new\n")
    assert path.read_text() == "new\n" and sorted(p.name for p in tmp_path.iterdir()) == ["a.yaml"]


# --- the drafting step's output directory ---------------------------------------------------------------------------------------------


def draft_of(content: InquiryContent = CONTENT) -> InquiryDraft:
    return InquiryDraft(content, ai_drafted(content, ASSISTANT), ASSISTANT)


def test_a_draft_file_is_named_by_its_inquiry_and_a_proposal_beside_it_by_eight_digits_of_the_essays_hash(tmp_path: Path) -> None:
    sink = DirectorySink(tmp_path / "drafts")
    assert not sink.exists("inquiry-1.yaml")
    assert sink.write("inquiry-1", draft_of()) == "inquiry-1.yaml" and sink.exists("inquiry-1.yaml")
    assert sink.write("inquiry-1", draft_of(), "0123abcd") == "inquiry-1.proposal-0123abcd.yaml"
    text = (tmp_path / "drafts" / "inquiry-1.yaml").read_text()
    assert text.startswith("# DRAFT written by the drafting step") and "authorship: ai-drafted" in text
    assert (tmp_path / "drafts" / "inquiry-1.proposal-0123abcd.yaml").read_text().startswith("# PROPOSAL for inquiry-1")
    assert parse_inquiry(text, "inquiry-1.yaml").proposal


def test_a_file_that_exists_is_never_overwritten_and_a_name_that_is_not_a_slug_or_eight_digits_is_refused(tmp_path: Path) -> None:
    sink = DirectorySink(tmp_path)
    sink.write("inquiry-1", draft_of())
    before = (tmp_path / "inquiry-1.yaml").read_text()
    with pytest.raises(FileExistsError):
        sink.write("inquiry-1", draft_of(with_question(CONTENT, "q1", l1="Another question?")))
    assert (tmp_path / "inquiry-1.yaml").read_text() == before
    for inquiry_id, proposal in (("Bad Id", None), ("../escape", None), ("inquiry-1", "xyz"), ("inquiry-1", "0123ABCD"), ("inquiry-1", "0123abc")):
        with pytest.raises(ValueError):
            sink.write(inquiry_id, draft_of(), proposal)
    assert sorted(p.name for p in tmp_path.iterdir()) == ["inquiry-1.yaml"]


# --- importing inquiry files as drafts ------------------------------------------------------------------------------------------------------


@pytest.mark.invariant("CUR-I2", "integration")
def test_an_inquiry_file_imports_as_a_draft_and_publishes_only_after_review() -> None:
    rig = Rig()
    report = run(rig, [document()])
    assert report.ok and [(o.inquiry_id, o.status, o.version) for o in report.outcomes] == [("inquiry-1", "created", 1)]
    state = rig.catalog.get("inquiry-1", 1)
    assert state.status is Status.DRAFT and state.content == CONTENT and state.approvals == frozenset() and state.preapprovals == frozenset()
    assert rig.catalog.rows_of("inquiry-1", 1, state.content_hash) == []  # an imported draft has no rows
    rig.approve_all("inquiry-1", 1)
    assert not isinstance(rig.workflow.submit("inquiry-1", 1), Rejection)
    assert rig.workflow.publish("inquiry-1", 1).status is Status.PUBLISHED


@pytest.mark.invariant("CUR-I2", "integration")
def test_the_importer_has_no_reviewer_and_whatever_the_file_says_it_records_no_approval() -> None:
    rig = Rig()
    run(rig, [document(authorship=ai_drafted(CONTENT, ASSISTANT), draft_ref=ASSISTANT)])
    state = rig.catalog.get("inquiry-1", 1)
    assert state.status is Status.DRAFT and state.approvals == frozenset() and state.preapprovals == frozenset() and state.submitted_hash is None
    assert all(author.authorship is Authorship.AI_DRAFTED and author.draft_ref == ASSISTANT for author in state.authorship)
    assert rig.workflow.submit("inquiry-1", 1).status is Status.IN_REVIEW
    assert isinstance(rig.workflow.publish("inquiry-1", 1), Rejection)  # nothing the model drafted is published by being imported


def test_importing_again_changes_nothing_and_a_changed_file_edits_the_draft_in_place() -> None:
    rig = Rig()
    run(rig, [document()])
    unit = next(u for u in rig.catalog.get("inquiry-1", 1).content.units if u.unit_id == "title")
    rig.workflow.approve("inquiry-1", 1, unit.unit_id, unit.hash, "reviewer-1")
    again = run(rig, [document()])
    assert [(o.status, o.version) for o in again.outcomes] == [("unchanged", 1)] and len(rig.catalog.versions("inquiry-1")) == 1
    changed = with_question(CONTENT, "q1", l1="Which part would you check first?")
    updated = run(rig, [document(changed)])
    assert [(o.status, o.version) for o in updated.outcomes] == [("updated", 1)]
    state = rig.catalog.get("inquiry-1", 1)
    assert state.content == changed and len(state.approvals) == 1  # an approval stays bound to the hash it was given for
    assert state.author_of("q1.l1").authorship is Authorship.PERSON


@pytest.mark.invariant("CUR-I3", "integration")
def test_a_changed_file_never_alters_a_published_version_it_becomes_a_new_draft_version() -> None:
    rig = Rig()
    first = rig.publish_new(CONTENT)
    changed = with_question(CONTENT, "q1", l1="A corrected first question?")
    report = run(rig, [document(changed)])
    assert [(o.status, o.version) for o in report.outcomes] == [("created", 2)]
    assert rig.catalog.get("inquiry-1", 1) == first
    assert rig.catalog.get("inquiry-1", 2).status is Status.DRAFT and rig.catalog.get("inquiry-1", 2).content == changed
    assert [(o.status, o.version) for o in run(rig, [document(CONTENT)]).outcomes] == [("updated", 2)]  # the latest version is a draft: edited in place
    assert [(o.status, o.version) for o in run(rig, [document(CONTENT)]).outcomes] == [("unchanged", 2)]
    assert rig.catalog.get("inquiry-1", 1) == first


@pytest.mark.invariant("CUR-I3", "integration")
def test_a_file_that_equals_the_published_version_is_unchanged_and_makes_no_new_version() -> None:
    rig = Rig()
    rig.publish_new(CONTENT)
    assert [(o.status, o.version) for o in run(rig, [document(CONTENT)]).outcomes] == [("unchanged", 1)]
    assert [v.version for v in rig.catalog.versions("inquiry-1")] == [1]


def test_a_version_in_review_is_left_alone_and_reported() -> None:
    rig = Rig()
    rig.draft(CONTENT)
    rig.approve_all("inquiry-1", 1)
    rig.workflow.submit("inquiry-1", 1)
    report = run(rig, [document(with_question(CONTENT, "q1", l1="A changed question?"))])
    assert [(o.status, o.version) for o in report.outcomes] == [("in_review", 1)] and report.ok
    assert rig.catalog.get("inquiry-1", 1).content == CONTENT


def test_an_untouched_proposal_does_not_replace_a_draft_a_person_has_worked_on() -> None:
    rig = Rig()
    run(rig, [document(authorship=ai_drafted(CONTENT, ASSISTANT), draft_ref=ASSISTANT)])
    proposal = with_question(CONTENT, "q1", l1="The model's second try at the first question?")
    again = document(proposal, authorship=ai_drafted(proposal, ASSISTANT), draft_ref=ASSISTANT)
    assert again.proposal
    assert [o.status for o in run(rig, [again]).outcomes] == ["updated"]  # nobody has touched the draft: it is replaced
    unit = next(u for u in rig.catalog.get("inquiry-1", 1).content.units if u.unit_id == "title")
    rig.workflow.approve("inquiry-1", 1, unit.unit_id, unit.hash, "reviewer-1")
    third = with_question(CONTENT, "q1", l1="The model's third try?")
    report = run(rig, [document(third, authorship=ai_drafted(third, ASSISTANT), draft_ref=ASSISTANT)])
    assert [(o.status, o.version) for o in report.outcomes] == [("draft_in_progress", 1)]
    assert rig.catalog.get("inquiry-1", 1).content == proposal  # untouched by the third
    edited = rig.workflow.edit("inquiry-1", 1, with_question(proposal, "q2", l2="A person's own second hint?"))
    assert edited.author_of("q2.l2").authorship is Authorship.PERSON
    fourth = with_question(CONTENT, "q1", l1="The model's fourth try?")
    assert [o.status for o in run(rig, [document(fourth, authorship=ai_drafted(fourth, ASSISTANT), draft_ref=ASSISTANT)]).outcomes] == ["draft_in_progress"]


def test_a_person_edited_file_is_imported_over_a_draft_even_when_the_draft_has_work() -> None:
    rig = Rig()
    run(rig, [document()])
    unit = next(u for u in rig.catalog.get("inquiry-1", 1).content.units if u.unit_id == "title")
    rig.workflow.approve("inquiry-1", 1, unit.unit_id, unit.hash, "reviewer-1")
    changed = with_question(CONTENT, "q1", l1="Which part would you check first?")
    assert [o.status for o in run(rig, [document(changed)]).outcomes] == ["updated"]  # the file is a person's: not a proposal


def test_the_provenance_a_file_carries_is_kept_when_it_already_holds_a_hash_and_reported_when_it_cannot_be_completed() -> None:
    rig = Rig()
    blank = replace(CONTENT, source=replace(CONTENT.source, origin=replace(ORIGIN, content_hash="")))
    report = run(rig, [document(blank)])  # no knowledge base is given
    assert report.notes == ("inquiry-1: origin_unresolved",) and rig.catalog.get("inquiry-1", 1).content.source.origin.content_hash == ""
    kept = run(Rig(), [document()])
    assert kept.notes == ()


# --- importing a course file (CUR-I1) --------------------------------------------------------------------------------------------------------------


@pytest.mark.invariant("CUR-I1", "integration")
def test_a_course_file_saves_the_course_with_its_order_and_prerequisites() -> None:
    rig = Rig()
    report = run(rig, [], [CourseDocument("course.yaml", "course-1", ("a", "b", "c"), (("a", "b"), ("b", "c")))])
    assert report.ok and report.courses == ("course-1",)
    assert rig.courses.get("course-1") == Course("course-1", ("a", "b", "c"), frozenset({("a", "b"), ("b", "c")}))


@pytest.mark.invariant("CUR-I1", "integration")
def test_a_course_file_whose_prerequisites_make_a_cycle_is_refused_with_the_reason_and_nothing_of_it_is_kept() -> None:
    rig = Rig()
    report = run(rig, [], [CourseDocument("course.yaml", "course-1", ("a", "b", "c"), (("a", "b"), ("b", "c"), ("c", "a")))])
    assert not report.ok and report.errors == ("course-1: cycle c a",) and report.courses == () and rig.courses.get("course-1") is None


@pytest.mark.invariant("CUR-I1", "integration")
@pytest.mark.parametrize(("members", "edges", "error"), [
    (("a", "b"), (("b", "a"),), "course-1: order b a"),  # the prerequisite would come after the inquiry it is for
    (("a", "b"), (("a", "z"),), "course-1: unknown_inquiry a z"),  # an inquiry that is not in the course
    (("a", "b"), (("a", "a"),), "course-1: cycle a a"),
    (("a", "a"), (), "course-1: inquiry_exists a"),
])
def test_a_course_file_that_breaks_the_order_names_a_stranger_or_repeats_a_member_is_refused_with_the_precise_reason(members, edges, error) -> None:
    rig = Rig()
    report = run(rig, [], [CourseDocument("course.yaml", "course-1", members, edges)])
    assert report.errors == (error,) and rig.courses.get("course-1") is None


@pytest.mark.invariant("CUR-I1", "integration")
def test_the_prerequisites_a_published_version_declares_are_added_to_the_course_when_both_are_members() -> None:
    rig = Rig()
    rig.publish_new(build_content(1, extras=False), "inquiry-1")
    rig.publish_new(build_content(1, extras=False, prerequisites=("inquiry-1", "inquiry-9")), "inquiry-2")
    report = run(rig, [], [CourseDocument("course.yaml", "course-1", ("inquiry-1", "inquiry-2"))])
    assert report.ok and rig.courses.get("course-1").prerequisites == frozenset({("inquiry-1", "inquiry-2")})  # inquiry-9 is not a member
    backwards = run(rig, [], [CourseDocument("course.yaml", "course-2", ("inquiry-2", "inquiry-1"))])
    assert backwards.errors == ("course-2: order inquiry-1 inquiry-2",)  # the declared prerequisite comes after: refused, and nothing is kept
    assert rig.courses.get("course-2") is None


def test_one_bad_course_does_not_stop_the_others_and_a_good_one_replaces_the_course_of_the_same_id() -> None:
    rig = Rig()
    report = run(rig, [], [CourseDocument("bad.yaml", "bad", ("a", "b"), (("b", "a"),)), CourseDocument("good.yaml", "good", ("a", "b"), (("a", "b"),))])
    assert report.courses == ("good",) and len(report.errors) == 1 and not report.ok
    run(rig, [], [CourseDocument("good.yaml", "good", ("b", "a"))])
    assert rig.courses.get("good").members == ("b", "a")


def test_a_course_file_is_imported_after_the_inquiry_files_of_the_same_run_so_that_declared_prerequisites_count() -> None:
    rig = Rig()
    rig.publish_new(build_content(1, extras=False), "inquiry-1")
    declaring = build_content(1, extras=False, prerequisites=("inquiry-1",))
    report = run(rig, [document(declaring, "inquiry-2")], [CourseDocument("course.yaml", "course-1", ("inquiry-1", "inquiry-2"))])
    assert report.ok and rig.courses.get("course-1").prerequisites == frozenset()  # inquiry-2 is only a draft: it declares nothing yet


def test_the_files_of_a_directory_import_end_to_end(tmp_path: Path) -> None:
    inquiry_file(tmp_path, "inquiry-1", build_content(1, extras=False))
    inquiry_file(tmp_path, "inquiry-2", build_content(2))
    course_file(tmp_path, "course.yaml", "course-1", ["inquiry-1", "inquiry-2"], [("inquiry-1", "inquiry-2")])
    inquiries, courses, skipped = read_documents(tmp_path)
    rig = Rig()
    report = run(rig, inquiries, courses)
    assert report.ok and skipped == [] and sorted(o.inquiry_id for o in report.outcomes) == ["inquiry-1", "inquiry-2"]
    assert all(o.status == "created" for o in report.outcomes) and report.courses == ("course-1",)
    assert rig.courses.get("course-1").prerequisites == frozenset({("inquiry-1", "inquiry-2")})
    assert datetime(2026, 11, 2, 18, 4, tzinfo=UTC) == ORIGIN.modified_at and isinstance(ORIGIN, Provenance)
