"""The importer: admission and the drafting step over an export, the draft files it writes, the import records and the drift check (specs/003-
curriculum FR-CUR-6, FR-CUR-19, CUR-D4, CUR-D30, CUR-D31, CUR-D38, CUR-D39; contracts/knowledge-base-importer.md §3 to §6).

The export is an in-memory fake or a directory built in `tmp_path`; the drafting step is a fake that returns an invented inquiry; the essays are
invented. Nothing here reads `content/`, whether or not it exists.
"""

from __future__ import annotations

import json
from dataclasses import fields, replace
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

from socratic_ai_tutor.curriculum.adapters.content_files import DirectorySink, read_documents
from socratic_ai_tutor.curriculum.adapters.import_log import JsonlImportLog
from socratic_ai_tutor.curriculum.adapters.kb_directory import KbDirectory, body_hash
from socratic_ai_tutor.curriculum.adapters.memory import InMemoryKnowledgeBase, ListImportLog, utc
from socratic_ai_tutor.curriculum.application.importer import (
    DriftEntry,
    draft_essays,
    drift,
    import_documents,
    inquiry_id_for,
)
from socratic_ai_tutor.curriculum.application.ports import DraftingFailure, ImportRecord, InquiryDraft, KbDocument
from socratic_ai_tutor.curriculum.domain.canonical import sha256_hex
from socratic_ai_tutor.curriculum.domain.content import ORIGIN_SYSTEM, Authorship, Provenance
from socratic_ai_tutor.shared.clock import ManualClock
from tests.integration.curriculum.fakes import BODY, CHANGED, REF, FakeDrafter, essay, export
from tests.integration.curriculum.rig import Rig
from tests.property.curriculum.builders import NOW, OWN, build_content


def run(kb, drafter, directory: Path, log: ListImportLog | None = None, clock: ManualClock | None = None, document_id: str | None = None):
    log = log if log is not None else ListImportLog()
    report = draft_essays(kb=kb, drafter=drafter, sink=DirectorySink(directory), log=log, clock=clock or ManualClock(NOW), document_id=document_id)
    return report, log


def names(directory: Path) -> list[str]:
    return sorted(path.name for path in directory.iterdir()) if directory.exists() else []


# --- admission and the draft files --------------------------------------------------------------------------------------------------------


def test_an_admitted_essay_becomes_a_draft_file_named_after_it_and_stamped_with_where_it_came_from(tmp_path: Path) -> None:
    kb = export(essay("kb-1", "Validity and Truth.md"))
    report, _ = run(kb, FakeDrafter(), tmp_path)
    [outcome] = report.outcomes
    assert (outcome.document_id, outcome.status, outcome.inquiry_id, outcome.file, outcome.code) == ("kb-1", "written", "validity-and-truth", "validity-and-truth.yaml", None)
    assert names(tmp_path) == ["validity-and-truth.yaml"]
    [document], _, _ = read_documents(tmp_path)
    origin = document.content.source.origin
    assert origin == Provenance(ORIGIN_SYSTEM, "kb-1", "Validity and Truth.md", utc(2026, 11, 2, 18, 4), body_hash(BODY))
    assert document.proposal and document.draft_ref == REF and all(a.authorship is Authorship.AI_DRAFTED for a in document.authorship)


def test_the_importer_not_the_model_sets_the_source_of_a_draft(tmp_path: Path) -> None:
    lying = replace(OWN, origin=Provenance(ORIGIN_SYSTEM, "somewhere-else", "other.md", utc(2020, 1, 1), "sha256:" + "0" * 64))
    run(export(essay("kb-1", "essay.md")), FakeDrafter(source=lying), tmp_path)
    [document], _, _ = read_documents(tmp_path)
    assert document.content.source.provider == "in-house" and document.content.source.licence == "in-house"
    assert document.content.source.origin.document_id == "kb-1" and document.content.source.origin.content_hash == body_hash(BODY)


def test_the_documents_the_policy_excludes_are_recorded_and_never_drafted(tmp_path: Path) -> None:
    kb = export(essay("kb-1", "essay.md"), essay("kb-2", "README.md"), essay("kb-3", "notes.txt"), essay("kb-4", "old.md", folder=("archive",)),
                essay("kb-5", "blank.md", body="\n"))
    kb.add_failing(KbDocument("kb-6", "gone.md", utc(2026, 11, 2)), "unreadable")
    kb.add_failing(KbDocument("kb-7", "loose.md", utc(2026, 11, 2)), "no_provenance")
    drafter = FakeDrafter()
    report, log = run(kb, drafter, tmp_path)
    assert drafter.seen == ["kb-1"] and names(tmp_path) == ["essay.yaml"]
    assert report.exclusions() == {"readme": 1, "not_markdown": 1, "not_top_level": 1, "empty": 1, "unreadable": 1, "no_provenance": 1}
    assert {o.document_id: o.code for o in report.by_status("excluded")} == {
        "kb-2": "readme", "kb-3": "not_markdown", "kb-4": "not_top_level", "kb-5": "empty", "kb-6": "unreadable", "kb-7": "no_provenance"}
    excluded = [r for r in log.records() if r.admission == "excluded"]
    assert len(excluded) == 6 and all(r.inquiry_id is None and r.prompt_version is None for r in excluded)


def test_an_essay_the_structure_excludes_is_not_even_read() -> None:
    reads: list[str] = []

    class Counting(InMemoryKnowledgeBase):
        def read(self, document_id):
            reads.append(document_id)
            return super().read(document_id)

    kb = Counting()
    for document, body in (essay("kb-1", "essay.md"), essay("kb-2", "README.md"), essay("kb-3", "old.md", folder=("archive",))):
        kb.add(document, body)
    draft_essays(kb=kb, drafter=FakeDrafter(), sink=_ListSink(), log=ListImportLog(), clock=ManualClock(NOW))
    assert reads == ["kb-1"]


class _ListSink:
    def __init__(self) -> None:
        self.files: dict[str, InquiryDraft] = {}

    def exists(self, name: str) -> bool:
        return name in self.files

    def write(self, inquiry_id: str, draft: InquiryDraft, proposal_of: str | None = None) -> str:
        name = f"{inquiry_id}.yaml" if proposal_of is None else f"{inquiry_id}.proposal-{proposal_of}.yaml"
        assert name not in self.files, "a file is never overwritten"
        self.files[name] = draft
        return name


def test_an_import_record_holds_ids_names_times_hashes_and_codes_and_never_a_text(tmp_path: Path) -> None:
    clock = ManualClock(NOW)
    _, log = run(export(essay("kb-1", "essay.md")), FakeDrafter(), tmp_path, clock=clock)
    [record] = log.records()
    assert record == ImportRecord("kb-1", "essay.md", utc(2026, 11, 2, 18, 4), body_hash(BODY), "admitted", None, "essay", "draft_inquiry_v1", NOW)
    assert {field.name for field in fields(ImportRecord)} == {
        "document_id", "name", "modified_at", "content_hash", "admission", "reason", "inquiry_id", "prompt_version", "at"}


def test_the_same_essay_with_the_same_prompt_makes_no_new_file_and_no_new_model_call(tmp_path: Path) -> None:
    kb, drafter, log = export(essay("kb-1", "essay.md")), FakeDrafter(), ListImportLog()
    run(kb, drafter, tmp_path, log=log)
    report, _ = run(kb, drafter, tmp_path, log=log)
    assert [o.status for o in report.outcomes] == ["unchanged"] and drafter.seen == ["kb-1"] and names(tmp_path) == ["essay.yaml"]


def test_a_changed_essay_writes_a_proposal_beside_the_draft_and_never_over_it(tmp_path: Path) -> None:
    drafter, log = FakeDrafter(), ListImportLog()
    run(export(essay("kb-1", "essay.md")), drafter, tmp_path, log=log)
    before = (tmp_path / "essay.yaml").read_text()
    changed = export(essay("kb-1", "essay.md", CHANGED, modified=utc(2026, 12, 1)))
    report, _ = run(changed, drafter, tmp_path, log=log)
    suffix = body_hash(CHANGED).removeprefix("sha256:")[:8]
    [outcome] = report.outcomes
    assert (outcome.status, outcome.file, outcome.inquiry_id) == ("proposal_written", f"essay.proposal-{suffix}.yaml", "essay")
    assert names(tmp_path) == ["essay.proposal-" + suffix + ".yaml", "essay.yaml"] and (tmp_path / "essay.yaml").read_text() == before
    assert read_documents(tmp_path)[2] == [f"essay.proposal-{suffix}.yaml"]  # a directory import skips the proposal
    again, _ = run(changed, drafter, tmp_path, log=log)
    assert [o.status for o in again.outcomes] == ["unchanged"] and len(names(tmp_path)) == 2 and drafter.seen == ["kb-1", "kb-1"]


def test_a_new_prompt_drafts_an_essay_again_as_a_proposal(tmp_path: Path) -> None:
    kb, log = export(essay("kb-1", "essay.md")), ListImportLog()
    run(kb, FakeDrafter("draft_inquiry_v1"), tmp_path, log=log)
    report, _ = run(kb, FakeDrafter("draft_inquiry_v2"), tmp_path, log=log)
    assert [o.status for o in report.outcomes] == ["proposal_written"] and len(names(tmp_path)) == 2
    assert {r.prompt_version for r in log.records()} == {"draft_inquiry_v1", "draft_inquiry_v2"}


def test_two_essays_that_make_the_same_inquiry_id_are_told_apart_by_the_hash_of_the_document_id(tmp_path: Path) -> None:
    kb = export(essay("kb-1", "Same Name.md"), essay("kb-2", "same name.md", "# Another invented essay\n"))
    report, _ = run(kb, FakeDrafter(), tmp_path)
    ids = [o.inquiry_id for o in report.outcomes]
    assert ids[0] == "same-name" and ids[1] == f"same-name-{sha256_hex('kb-2')[:8]}" and len(names(tmp_path)) == 2


def test_a_failed_draft_is_recorded_with_its_reason_writes_nothing_and_is_tried_again_next_time(tmp_path: Path) -> None:
    kb, log = export(essay("kb-1", "essay.md")), ListImportLog()
    for reason in ("no_recording", "model_failure", "refused", "malformed", "too_long"):
        report, _ = run(kb, FakeDrafter(failure=DraftingFailure(reason)), tmp_path, log=log)  # type: ignore[arg-type]
        assert [(o.status, o.code, o.file) for o in report.outcomes] == [("failed", reason, None)]
    assert names(tmp_path) == [] and [r.reason for r in log.records()] == [f"draft_failed:{reason}" for reason in (
        "no_recording", "model_failure", "refused", "malformed", "too_long")]
    assert all(r.inquiry_id is None and r.admission == "admitted" for r in log.records())
    ok, _ = run(kb, FakeDrafter(), tmp_path, log=log)
    assert [o.status for o in ok.outcomes] == ["written"]


def test_one_document_of_the_export_can_be_named_and_the_rest_are_left_alone(tmp_path: Path) -> None:
    kb = export(essay("kb-1", "one.md"), essay("kb-2", "two.md", "# Another invented essay\n"))
    drafter = FakeDrafter()
    report, log = run(kb, drafter, tmp_path, document_id="kb-2")
    assert [o.document_id for o in report.outcomes] == ["kb-2"] and drafter.seen == ["kb-2"] and names(tmp_path) == ["two.yaml"]
    assert [r.document_id for r in log.records()] == ["kb-2"]


def test_drafting_stores_no_inquiry_only_a_file_becomes_a_draft_by_the_import_command(tmp_path: Path) -> None:
    rig = Rig()
    run(export(essay("kb-1", "essay.md")), FakeDrafter(), tmp_path)
    assert rig.catalog.all_versions() == []
    inquiries, courses, _ = read_documents(tmp_path)
    report = import_documents(inquiries, courses, store=rig.catalog, workflow=rig.workflow, course_store=rig.courses)
    assert [o.status for o in report.outcomes] == ["created"]
    state = rig.catalog.get("essay", 1)
    assert state.approvals == frozenset() and all(a.draft_ref == REF for a in state.authorship)


@pytest.mark.parametrize(("name", "expected"), [
    ("Validity and Truth.md", "validity-and-truth"), ("lottery_propositions.md", "lottery-propositions"), ("A.md", "a"), ("  Spaces   Everywhere  .md", "spaces-everywhere"),
    ("Café society.md", "caf-society"), ("???.md", "inquiry"), ("no-extension", "no-extension"), ("two.dots.in.name.md", "two-dots-in-name"),
    ("UPPER-case.MD", "upper-case"),
])
def test_an_inquiry_id_is_a_slug_of_the_file_name(name: str, expected: str) -> None:
    assert inquiry_id_for(KbDocument("kb-1", name, utc(2026, 1, 1)), set()) == expected


def test_a_long_name_gives_a_slug_of_at_most_eighty_characters_and_a_taken_one_gets_a_suffix() -> None:
    document = KbDocument("kb-1", "x" * 200 + ".md", utc(2026, 1, 1))
    slug = inquiry_id_for(document, set())
    assert slug == "x" * 80 and inquiry_id_for(document, {slug}) == f"{slug}-{sha256_hex('kb-1')[:8]}"


# --- the import records on disk ---------------------------------------------------------------------------------------------------------------


def test_the_records_in_a_file_survive_a_new_run_and_make_the_command_idempotent(tmp_path: Path) -> None:
    kb = export(essay("kb-1", "essay.md"), essay("kb-2", "README.md"))
    log_path, drafts = tmp_path / "state" / "import-log.jsonl", tmp_path / "drafts"
    first = draft_essays(kb=kb, drafter=FakeDrafter(), sink=DirectorySink(drafts), log=JsonlImportLog(log_path), clock=ManualClock(NOW))
    drafter = FakeDrafter()
    second = draft_essays(kb=kb, drafter=drafter, sink=DirectorySink(drafts), log=JsonlImportLog(log_path), clock=ManualClock(NOW + timedelta(days=1)))
    assert [o.status for o in first.outcomes] == ["written", "excluded"] and [o.status for o in second.outcomes] == ["unchanged", "excluded"]
    assert drafter.seen == [] and len(JsonlImportLog(log_path).records()) == 3  # the exclusion is recorded each time, the draft once


def test_a_record_round_trips_through_a_line_and_a_line_that_is_not_a_record_is_refused_by_number(tmp_path: Path) -> None:
    path = tmp_path / "log.jsonl"
    log = JsonlImportLog(path)
    assert log.records() == []
    record = ImportRecord("kb-1", "café.md", utc(2026, 11, 2), "sha256:" + "a" * 64, "admitted", None, "cafe", "v1", NOW)
    excluded = ImportRecord("kb-2", "README.md", utc(2026, 11, 2), None, "excluded", "readme", None, None, NOW)
    log.record(record)
    log.record(excluded)
    assert log.records() == [record, excluded] and "café" in path.read_text(encoding="utf-8")  # not escaped
    with path.open("a", encoding="utf-8") as handle:
        handle.write("\n" + json.dumps({"document_id": "x"}) + "\n")
    with pytest.raises(ValueError, match="line 4 is not an import record"):
        log.records()
    path.write_text(json.dumps({**json.loads(path.read_text().splitlines()[0]), "admission": "maybe"}) + "\n", encoding="utf-8")
    with pytest.raises(ValueError, match="line 1"):
        log.records()


# --- the drift check (FR-CUR-19, CUR-D38) -------------------------------------------------------------------------------------------------------


def published_from(rig: Rig, document: KbDocument, body: str, inquiry_id: str = "inquiry-1"):
    origin = Provenance(ORIGIN_SYSTEM, document.document_id, document.name, document.modified_at, body_hash(body))
    return rig.publish_new(replace(build_content(2), source=replace(OWN, origin=origin)), inquiry_id)


def test_nothing_drifts_while_the_essay_is_as_it_was() -> None:
    document, body = essay("kb-1", "essay.md")
    rig = Rig()
    published_from(rig, document, body)
    assert drift(rig.catalog, export((document, body))) == []


def test_a_changed_essay_a_renamed_file_and_a_missing_one_are_reported_for_every_published_version_that_came_from_it() -> None:
    document, body = essay("kb-1", "essay.md")
    rig = Rig()
    published_from(rig, document, body)
    published_from(rig, KbDocument("kb-2", "second.md", document.modified_at), body, "inquiry-2")
    published_from(rig, KbDocument("kb-3", "third.md", document.modified_at), body, "inquiry-3")
    kb = export(essay("kb-1", "essay.md", CHANGED), essay("kb-2", "renamed.md", body))
    assert drift(rig.catalog, kb) == [DriftEntry("inquiry-1", 1, "kb-1", "changed"), DriftEntry("inquiry-2", 1, "kb-2", "renamed"),
                                      DriftEntry("inquiry-3", 1, "kb-3", "missing")]


def test_a_renamed_and_changed_file_is_reported_both_ways_and_an_unreadable_one_as_unreadable() -> None:
    document, body = essay("kb-1", "essay.md")
    rig = Rig()
    published_from(rig, document, body)
    renamed_and_changed = export(essay("kb-1", "new-name.md", CHANGED))
    assert [entry.kind for entry in drift(rig.catalog, renamed_and_changed)] == ["renamed", "changed"]
    broken = InMemoryKnowledgeBase()
    broken.add_failing(document, "unreadable")
    assert [entry.kind for entry in drift(rig.catalog, broken)] == ["unreadable"]


def test_only_a_published_version_drifts_a_draft_a_version_in_review_and_a_retired_one_are_not_reported() -> None:
    document, body = essay("kb-1", "essay.md")
    origin = Provenance(ORIGIN_SYSTEM, "kb-1", "essay.md", document.modified_at, body_hash(body))
    content = replace(build_content(2), source=replace(OWN, origin=origin))
    rig = Rig()
    rig.draft(content, "inquiry-1")
    rig.draft(content, "inquiry-2")
    rig.approve_all("inquiry-2", 1)
    rig.workflow.submit("inquiry-2", 1)
    retired = published_from(rig, document, body, "inquiry-3")
    rig.workflow.retire("inquiry-3", retired.version)
    gone = export()
    assert drift(rig.catalog, gone) == []
    published_from(rig, document, body, "inquiry-4")
    assert [(entry.inquiry_id, entry.kind) for entry in drift(rig.catalog, gone)] == [("inquiry-4", "missing")]


def test_drift_changes_nothing() -> None:
    document, body = essay("kb-1", "essay.md")
    rig = Rig()
    published = published_from(rig, document, body)
    drift(rig.catalog, export(essay("kb-1", "other.md", CHANGED)))
    assert rig.catalog.get("inquiry-1", 1) == published and datetime(2026, 11, 2, 18, 4, tzinfo=UTC) == document.modified_at


# --- over a directory -----------------------------------------------------------------------------------------------------------------------------


def test_the_whole_path_over_a_directory_export(tmp_path: Path) -> None:
    root = tmp_path / "export"
    root.mkdir()
    front = '---\nkb_file_id: "kb-1"\nkb_name: "Validity.md"\nkb_modified_time: "2026-11-02T18:04:00Z"\n---\n'
    (root / "Validity.md").write_text(front + BODY, encoding="utf-8")
    (root / "README.md").write_text("# About the export\n", encoding="utf-8")
    (root / "archive").mkdir()
    (root / "archive" / "old.md").write_text(front.replace("kb-1", "kb-old") + BODY, encoding="utf-8")
    kb, drafts = KbDirectory(root), tmp_path / "drafts"
    report = draft_essays(kb=kb, drafter=FakeDrafter(), sink=DirectorySink(drafts), log=ListImportLog(), clock=ManualClock(NOW))
    assert [(o.document_id, o.status) for o in report.outcomes if o.status != "excluded"] == [("kb-1", "written")] and names(drafts) == ["validity.yaml"]
    assert report.exclusions() == {"not_top_level": 1, "readme": 1}
    rig = Rig()
    inquiries, courses, _ = read_documents(drafts)
    assert import_documents(inquiries, courses, store=rig.catalog, workflow=rig.workflow, course_store=rig.courses, kb=kb).ok
    assert drift(rig.catalog, kb) == []
    (root / "Validity.md").write_text(front + CHANGED, encoding="utf-8")
    rig.approve_all("validity", 1)
    rig.workflow.submit("validity", 1)
    assert rig.workflow.publish("validity", 1).published_hash
    assert [(entry.inquiry_id, entry.kind) for entry in drift(rig.catalog, kb)] == [("validity", "changed")]
