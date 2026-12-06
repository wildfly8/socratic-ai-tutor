"""The authoring command line (specs/003-curriculum CUR-D7, contracts/knowledge-base-importer.md, contracts/curriculum-api.md).

Every command runs on invented essays and inquiries, held in memory or written into `tmp_path`. Each test starts in an empty working
directory, so a default path (`content/kb`, `content/inquiries/drafts`) can never find the owner's `content/`: nothing here reads it.
The expected lines are written out in full, so that a change of what the command prints is seen.
"""

from __future__ import annotations

import json
import re
from dataclasses import replace
from pathlib import Path

import pytest

from socratic_ai_tutor.curriculum.adapters.cli import NO_DRAFTER, NO_STORE, Services, main, pacific
from socratic_ai_tutor.curriculum.adapters.content_files import dump_inquiry, parse_inquiry
from socratic_ai_tutor.curriculum.adapters.kb_directory import body_hash
from socratic_ai_tutor.curriculum.adapters.memory import ListImportLog, utc
from socratic_ai_tutor.curriculum.application.ports import DraftingFailure, KbDocument
from socratic_ai_tutor.curriculum.application.workflow import InquiryWorkflow
from socratic_ai_tutor.curriculum.domain.canonical import sha256_hex
from socratic_ai_tutor.curriculum.domain.content import ORIGIN_SYSTEM, Provenance
from socratic_ai_tutor.curriculum.domain.inquiry import Status
from socratic_ai_tutor.shared.result import Rejection
from tests.integration.curriculum.fakes import BODY, CHANGED, FakeDrafter, course_file, essay, export, front_matter, inquiry_file, write
from tests.integration.curriculum.rig import INQUIRY, Rig
from tests.property.curriculum.builders import ORIGIN, OWN, REVIEWER, build_content, with_question
from tests.property.curriculum.steps import persons

CONTENT = build_content(2)
SPOKEN = 36  # the texts of the invented content that `005-safety` is asked about
REHEARSAL = "REHEARSAL: no curriculum store is configured; drafts are imported into memory and nothing is stored"
UNIT_LINE = re.compile(r"^  (\S+)  (sha256:[0-9a-f]{64})  person  NOT approved$", re.MULTILINE)
ESSAY_TIME = "[0-9]{4}-[0-9]{2}-[0-9]{2} [0-9:]{8} P[SD]T"


@pytest.fixture(autouse=True)
def empty_working_directory(tmp_path_factory: pytest.TempPathFactory, monkeypatch: pytest.MonkeyPatch) -> Path:
    here = tmp_path_factory.mktemp("working")
    monkeypatch.chdir(here)
    return here


def run(services: Services | None, *argv: str) -> tuple[int, list[str]]:
    lines: list[str] = []
    return main(list(argv), services=services, out=lines.append), lines


def services_of(rig: Rig, kb=None, drafter=None, log=None) -> Services:
    return Services(rig.catalog, rig.workflow, rig.courses, rig.clock, kb=kb, drafter=drafter, log=log)


def at(command: str, version: int = 1, inquiry: str = INQUIRY) -> list[str]:
    return [command, "--inquiry", inquiry, "--version", str(version)]


def memory_hash(body: str) -> str:
    """The hash the in-memory export gives an essay (the directory adapter's differs by normalising newlines and accents)."""
    return "sha256:" + sha256_hex(body)


def names(directory: Path) -> list[str]:
    return sorted(path.name for path in directory.iterdir()) if directory.exists() else []


def unstamped_file(directory: Path, inquiry_id: str = INQUIRY) -> Path:
    """An inquiry file that names its essay and leaves the name, the time and the hash to the importer (CUR-D39)."""
    blank = replace(CONTENT, source=replace(CONTENT.source, origin=replace(ORIGIN, name="old.md", content_hash="")))
    return write(directory, f"{inquiry_id}.yaml", dump_inquiry(blank, inquiry_id, persons(blank), None, "A header that stays."))


def published_from(rig: Rig, document_id: str, name: str, digest: str, inquiry_id: str = INQUIRY) -> None:
    origin = Provenance(ORIGIN_SYSTEM, document_id, name, utc(2026, 11, 2, 18, 4), digest)
    rig.publish_new(replace(CONTENT, source=replace(OWN, origin=origin)), inquiry_id)


# --- usage -------------------------------------------------------------------------------------------------------------------------


@pytest.mark.parametrize("argv", [
    [], ["nonsense"], ["packet"], ["packet", "--inquiry", INQUIRY], ["packet", "--inquiry", INQUIRY, "--version", "one"],
    ["approve", "--inquiry", INQUIRY, "--version", "1"], ["import"], ["stamp"], ["kb-list", "--no-such-flag"],
], ids=lambda argv: " ".join(argv) or "nothing")
def test_a_usage_error_exits_two_writes_the_usage_to_the_error_stream_and_nothing_to_the_output(
    argv: list[str], capsys: pytest.CaptureFixture[str],
) -> None:
    assert run(None, *argv) == (2, [])
    assert capsys.readouterr().err.startswith("usage: socratic_ai_tutor curriculum")


def test_help_exits_zero_and_lists_the_commands(capsys: pytest.CaptureFixture[str]) -> None:
    for argv in (["--help"], ["kb-list", "-h"], ["approve", "--help"]):
        assert run(None, *argv) == (0, [])
    assert "kb-list" in capsys.readouterr().out


STORE_COMMANDS = [
    at("packet"), at("preapprove"), at("submit"), at("publish"), at("retire"), at("fork"), ["drift"],
    [*at("approve"), "--unit", "title", "--hash", "sha256:" + "0" * 64, "--reviewer", REVIEWER],
]


@pytest.mark.parametrize("argv", STORE_COMMANDS, ids=lambda argv: argv[0])
def test_a_command_that_needs_a_store_says_so_and_exits_two_when_there_is_none(argv: list[str]) -> None:
    assert run(None, *argv) == (2, [NO_STORE])


def test_draft_without_the_drafting_route_says_so_and_writes_nothing(tmp_path: Path) -> None:
    out = tmp_path / "drafts"
    assert run(None, "draft", "--out", str(out)) == (2, [NO_DRAFTER])
    assert run(services_of(Rig(), kb=export(essay("kb-1", "essay.md"))), "draft", "--out", str(out)) == (2, [NO_DRAFTER])
    assert not out.exists()


@pytest.mark.parametrize(("moment", "shown"), [
    (utc(2026, 11, 2, 18, 4), "2026-11-02 10:04:00 PST"),
    (utc(2026, 7, 1, 19, 30), "2026-07-01 12:30:00 PDT"),
    (utc(2026, 3, 8, 9, 59), "2026-03-08 01:59:00 PST"),  # the minute before the clocks go forward
    (utc(2026, 3, 8, 10, 0), "2026-03-08 03:00:00 PDT"),
    (utc(2026, 11, 1, 8, 59), "2026-11-01 01:59:00 PDT"),  # the hour that happens twice
    (utc(2026, 11, 1, 9, 0), "2026-11-01 01:00:00 PST"),
    (utc(2027, 1, 1, 7, 59), "2026-12-31 23:59:00 PST"),  # the new year in Pacific time arrives at 08:00 UTC
])
def test_a_time_is_shown_in_pacific_time_with_its_zone_name(moment, shown: str) -> None:
    assert pacific(moment) == shown


# --- the knowledge base ------------------------------------------------------------------------------------------------------------


def test_kb_list_names_each_file_with_its_pacific_time_its_hash_and_the_decision_and_never_prints_a_text() -> None:
    kb = export(essay("kb-1", "Validity and Truth.md"), essay("kb-2", "README.md"), essay("kb-3", "old.md", folder=("archive",)),
                essay("kb-4", "blank.md", body="\n"), essay("kb-5", "notes.txt"))
    kb.add_failing(KbDocument("kb-6", "gone.md", utc(2026, 11, 2)), "unreadable")
    code, lines = run(services_of(Rig(), kb=kb), "kb-list")
    assert code == 0 and lines == [
        f"kb-1\tValidity and Truth.md\t2026-11-02 10:04:00 PST\t{memory_hash(BODY)}\tadmitted",
        "kb-2\tREADME.md\t2026-11-02 10:04:00 PST\t-\texcluded: readme",
        "kb-3\tarchive/old.md\t2026-11-02 10:04:00 PST\t-\texcluded: not_top_level",
        f"kb-4\tblank.md\t2026-11-02 10:04:00 PST\t{memory_hash(chr(10))}\texcluded: empty",
        "kb-5\tnotes.txt\t2026-11-02 10:04:00 PST\t-\texcluded: not_markdown",
        "kb-6\tgone.md\t2026-11-01 16:00:00 PST\t-\texcluded: unreadable",
        "documents: 6; admitted: 1; excluded: 5; not_markdown: 1; not_top_level: 1; readme: 1; unreadable: 1; empty: 1",
    ]
    assert not any("invented essay" in line for line in lines)


def test_kb_list_reads_an_export_directory_without_a_store(tmp_path: Path) -> None:
    root = tmp_path / "export"
    write(root, "Validity.md", front_matter("kb-1", "Validity.md") + BODY)
    write(root, "README.md", "# About the export\n")
    write(root, "loose.md", "an essay that lost its front matter\n")
    write(root / "archive", "old.md", front_matter("kb-old", "old.md") + BODY)
    code, lines = run(None, "kb-list", "--kb", str(root))
    assert code == 0 and len(lines) == 5
    fields = [line.split("\t") for line in lines[:-1]]
    assert [(f[0], f[1], f[3], f[4]) for f in fields] == [
        ("path:README.md", "README.md", "-", "excluded: readme"),
        ("kb-1", "Validity.md", body_hash(BODY), "admitted"),
        ("path:loose.md", "loose.md", "-", "excluded: no_provenance"),
        ("kb-old", "archive/old.md", "-", "excluded: not_top_level"),
    ]
    assert fields[1][2] == "2026-11-02 10:04:00 PST" and all(re.fullmatch(ESSAY_TIME, f[2]) for f in fields)
    assert lines[-1] == "documents: 4; admitted: 1; excluded: 3; not_top_level: 1; readme: 1; no_provenance: 1"
    assert not any("invented essay" in line for line in lines)


def test_the_default_export_is_content_kb_below_the_working_directory(empty_working_directory: Path) -> None:
    assert run(None, "kb-list") == (0, ["documents: 0; admitted: 0; excluded: 0"])
    write(empty_working_directory / "content" / "kb", "Validity.md", front_matter("kb-1", "Validity.md") + BODY)
    code, lines = run(None, "kb-list")
    assert code == 0 and lines[0].split("\t")[:2] == ["kb-1", "Validity.md"] and lines[-1] == "documents: 1; admitted: 1; excluded: 0"


# --- import: a rehearsal without a store, then with one ------------------------------------------------------------------------------


def test_import_without_a_store_is_a_rehearsal_that_reports_and_stores_nothing(tmp_path: Path) -> None:
    folder = tmp_path / "files"
    inquiry_file(folder, INQUIRY)
    course_file(folder, "course-a.yaml", "course-a", [INQUIRY])
    write(folder, "inquiry-1.proposal-0123abcd.yaml", (folder / "inquiry-1.yaml").read_text(encoding="utf-8"))
    before = names(folder)
    expected = [REHEARSAL, "skipped proposal file inquiry-1.proposal-0123abcd.yaml (import it by its own name)",
                "created\tinquiry-1 version 1", "inquiries: created 1; courses: 1"]
    assert run(None, "import", str(folder)) == (0, expected)
    assert run(None, "import", str(folder)) == (0, expected)  # nothing was kept: the second rehearsal creates the same version
    assert names(folder) == before


def test_import_with_packet_prints_the_review_packet_of_each_version_after_the_report(tmp_path: Path) -> None:
    code, lines = run(None, "import", str(inquiry_file(tmp_path / "files", INQUIRY)), "--packet")
    assert code == 0 and lines[:3] == [REHEARSAL, "created\tinquiry-1 version 1", "inquiries: created 1; courses: 0"]
    assert lines[3] == "" and len(lines) == 5
    assert lines[4].startswith("Review packet: inquiry inquiry-1 version 1 (draft)\nContent hash: ") and not lines[4].endswith("\n")
    assert CONTENT.title in lines[4] and not any(CONTENT.title in line for line in lines[:4])


def test_importing_again_changes_nothing_and_an_edited_file_edits_the_draft_in_place(tmp_path: Path) -> None:
    rig, folder = Rig(), tmp_path / "files"
    inquiry_file(folder, INQUIRY)
    assert run(services_of(rig), "import", str(folder)) == (0, ["created\tinquiry-1 version 1", "inquiries: created 1; courses: 0"])
    assert run(services_of(rig), "import", str(folder)) == (0, ["unchanged\tinquiry-1 version 1", "inquiries: unchanged 1; courses: 0"])
    inquiry_file(folder, INQUIRY, with_question(CONTENT, "q1", l1="A reworded question?"))
    assert run(services_of(rig), "import", str(folder)) == (0, ["updated\tinquiry-1 version 1", "inquiries: updated 1; courses: 0"])
    assert [state.version for state in rig.catalog.versions(INQUIRY)] == [1] and rig.catalog.get(INQUIRY, 1).content.teaching[0].l1 == "A reworded question?"


def test_a_version_in_review_is_left_alone_and_a_changed_file_after_publication_becomes_a_new_draft_version(tmp_path: Path) -> None:
    rig, folder = Rig(), tmp_path / "files"
    inquiry_file(folder, INQUIRY)
    run(services_of(rig), "import", str(folder))
    rig.approve_all(INQUIRY, 1)
    assert run(services_of(rig), *at("submit")) == (0, ["OK submit inquiry-1 version 1"])
    assert run(services_of(rig), "import", str(folder)) == (0, ["in_review\tinquiry-1 version 1", "inquiries: in_review 1; courses: 0"])
    assert run(services_of(rig), *at("publish")) == (0, ["OK publish inquiry-1 version 1"])
    assert run(services_of(rig), "import", str(folder)) == (0, ["unchanged\tinquiry-1 version 1", "inquiries: unchanged 1; courses: 0"])
    inquiry_file(folder, INQUIRY, with_question(CONTENT, "q1", l1="A reworded question?"))
    assert run(services_of(rig), "import", str(folder)) == (0, ["created\tinquiry-1 version 2", "inquiries: created 1; courses: 0"])
    assert [(s.version, s.status) for s in rig.catalog.versions(INQUIRY)] == [(1, Status.PUBLISHED), (2, Status.DRAFT)]


def test_import_refuses_a_missing_path_and_a_bad_file_by_name_and_exits_one(tmp_path: Path) -> None:
    assert run(None, "import", str(tmp_path / "nothing.yaml")) == (1, ["REFUSED nothing.yaml: does not exist"])
    bad = write(tmp_path / "files", "bad.yaml", "a: [1")
    assert run(None, "import", str(bad)) == (1, ["REFUSED bad.yaml: line 1: a flow list is not closed"])
    inquiry_file(tmp_path / "files", INQUIRY)
    # one bad file refuses the whole directory: nothing is half imported, and no REHEARSAL line is printed for a run that did not start
    assert run(None, "import", str(tmp_path / "files")) == (1, ["REFUSED bad.yaml: line 1: a flow list is not closed"])
    write(tmp_path / "other", "weird.yaml", "- a\n- b\n")
    assert run(None, "import", str(tmp_path / "other")) == (1, ["REFUSED weird.yaml: is neither an inquiry file nor a course file"])


def test_a_refused_inquiry_is_reported_by_its_code_and_exits_one(tmp_path: Path) -> None:
    class Refusing(InquiryWorkflow):
        def create_draft(self, inquiry_id, content, authorship=None):  # type: ignore[no-untyped-def]
            return Rejection("exists", "that inquiry version already exists")

    rig = Rig()
    services = Services(rig.catalog, Refusing(rig.catalog, rig.preapproval, rig.reviewers, rig.clock), rig.courses, rig.clock)
    assert run(services, "import", str(inquiry_file(tmp_path / "files", INQUIRY))) == (1, [
        "refused\tinquiry-1\texists", "ERROR\tinquiry-1: exists", "inquiries: refused 1; courses: 0"])
    assert rig.catalog.all_versions() == []


def test_a_course_that_breaks_the_order_is_reported_with_the_reason_and_does_not_stop_the_inquiries(tmp_path: Path) -> None:
    folder = tmp_path / "files"
    inquiry_file(folder, "inquiry-1")
    inquiry_file(folder, "inquiry-2")
    course_file(folder, "course-a.yaml", "course-a", ["inquiry-1", "inquiry-2"], [("inquiry-1", "inquiry-2"), ("inquiry-2", "inquiry-1")])
    course_file(folder, "course-b.yaml", "course-b", ["inquiry-2", "inquiry-1"], [("inquiry-2", "inquiry-1")])
    assert run(services_of(Rig()), "import", str(folder)) == (1, [
        "created\tinquiry-1 version 1", "created\tinquiry-2 version 1", "ERROR\tcourse-a: cycle inquiry-2 inquiry-1",
        "inquiries: created 2; courses: 1"])  # course-b, which only lists the same edge once, is saved


def test_a_file_that_leaves_its_provenance_to_the_importer_is_completed_from_the_export_or_noted_as_unresolved(tmp_path: Path) -> None:
    folder = tmp_path / "files"
    unstamped_file(folder)
    kb = export(essay("doc-synthetic-1", "synthetic-essay.md"))
    rig = Rig()
    assert run(services_of(rig, kb=kb), "import", str(folder)) == (0, [
        "created\tinquiry-1 version 1", "note\tinquiry-1: origin_completed", "inquiries: created 1; courses: 0"])
    origin = rig.catalog.get(INQUIRY, 1).content.source.origin
    assert origin == Provenance(ORIGIN_SYSTEM, "doc-synthetic-1", "synthetic-essay.md", utc(2026, 11, 2, 18, 4), memory_hash(BODY))
    assert (folder / "inquiry-1.yaml").read_text(encoding="utf-8").count('content_hash: ""') == 1  # the file itself is not touched
    assert run(None, "import", str(folder), "--kb", str(tmp_path / "no-export")) == (0, [
        REHEARSAL, "created\tinquiry-1 version 1", "note\tinquiry-1: origin_unresolved", "inquiries: created 1; courses: 0"])


def test_the_default_export_of_an_import_is_content_kb_below_the_working_directory(tmp_path: Path, empty_working_directory: Path) -> None:
    folder = tmp_path / "files"
    unstamped_file(folder)
    assert run(None, "import", str(folder)) == (0, [
        REHEARSAL, "created\tinquiry-1 version 1", "note\tinquiry-1: origin_unresolved", "inquiries: created 1; courses: 0"])
    write(empty_working_directory / "content" / "kb", "synthetic.md", front_matter("doc-synthetic-1", "synthetic-essay.md") + BODY)
    assert run(None, "import", str(folder)) == (0, [
        REHEARSAL, "created\tinquiry-1 version 1", "note\tinquiry-1: origin_completed", "inquiries: created 1; courses: 0"])


def test_an_empty_directory_imports_nothing_and_says_so(tmp_path: Path) -> None:
    (tmp_path / "files").mkdir()
    assert run(services_of(Rig()), "import", str(tmp_path / "files")) == (0, ["inquiries: none; courses: 0"])


# --- the review workflow: packet, approve by hash, pre-approve, submit, publish, retire, fork --------------------------------------------


def test_a_reviewer_reads_the_packet_approves_every_unit_by_its_hash_and_publishes(tmp_path: Path) -> None:
    rig = Rig()
    services = services_of(rig)
    run(services, "import", str(inquiry_file(tmp_path / "files", INQUIRY)))
    code, packet = run(services, *at("packet"))
    text = "\n".join(packet)
    assert code == 0 and len(packet) == 1 and text.startswith("Review packet: inquiry inquiry-1 version 1 (draft)\n") and not text.endswith("\n")
    units = UNIT_LINE.findall(text)
    assert [unit_id for unit_id, _ in units] == [unit.unit_id for unit in CONTENT.units] and len(units) == len(CONTENT.units)
    for unit_id, digest in units:
        assert run(services, *at("approve"), "--unit", unit_id, "--hash", digest, "--reviewer", REVIEWER) == (0, [f"OK approved {unit_id}"])
    assert run(services, *at("publish")) == (1, ["REFUSED not_in_review: only a version in review can be published"])
    assert run(services, *at("preapprove")) == (0, [f"pre-approved {SPOKEN}; refused 0; waiting for a reviewer 0"])
    assert run(services, *at("submit")) == (0, ["OK submit inquiry-1 version 1"])
    assert run(services, *at("submit")) == (1, ["REFUSED not_draft: only a draft can be submitted"])
    assert run(services, *at("publish")) == (0, ["OK publish inquiry-1 version 1"])
    assert rig.catalog.get(INQUIRY, 1).status is Status.PUBLISHED
    assert "approved by reviewer-1" in "\n".join(run(services, *at("packet"))[1]) and run(services, *at("packet"))[1][0].startswith(
        "Review packet: inquiry inquiry-1 version 1 (published)")
    assert run(services, *at("retire")) == (0, ["OK retire inquiry-1 version 1"])
    assert run(services, *at("fork")) == (0, ["OK fork inquiry-1 version 1 as version 2"])
    assert [(state.version, state.status) for state in rig.catalog.versions(INQUIRY)] == [(1, Status.RETIRED), (2, Status.DRAFT)]


@pytest.mark.parametrize(("unit", "digest", "reviewer", "refused"), [
    ("title", "nope", REVIEWER, "REFUSED invalid_approval: a unit hash is sha256: and 64 lower-case hexadecimal digits"),
    ("title", "sha256:" + "0" * 64, REVIEWER, "REFUSED stale_hash: that is not the current hash of the unit"),
    ("no-such-unit", "sha256:" + "0" * 64, REVIEWER, "REFUSED unknown_unit: that unit is not in this version"),
    ("title", next(u.hash for u in CONTENT.units if u.unit_id == "title"), "drafter-model",
     "REFUSED unknown_reviewer: that reviewer is not in the directory"),
])
def test_an_approval_is_refused_by_code_when_the_hash_is_not_the_units_current_one_or_the_reviewer_is_not_in_the_directory(
    unit: str, digest: str, reviewer: str, refused: str, tmp_path: Path,
) -> None:
    rig = Rig()
    rig.draft()
    assert run(services_of(rig), *at("approve"), "--unit", unit, "--hash", digest, "--reviewer", reviewer) == (1, [refused])
    assert rig.catalog.get(INQUIRY, 1).approvals == frozenset()


def test_a_text_that_the_output_guard_refuses_is_reported_and_exits_one() -> None:
    refused = CONTENT.teaching[0].l3
    rig = Rig(refuse=frozenset({refused}))
    rig.draft()
    for unit in CONTENT.units:
        assert run(services_of(rig), *at("approve"), "--unit", unit.unit_id, "--hash", unit.hash, "--reviewer", REVIEWER)[0] == 0
    assert run(services_of(rig), *at("preapprove")) == (1, [f"pre-approved {SPOKEN - 1}; refused 1; waiting for a reviewer 0"])
    assert run(services_of(rig), *at("submit"))[0] == 0
    code, lines = run(services_of(rig), *at("publish"))
    assert code == 1 and len(lines) == 1 and lines[0].startswith("REFUSED unapproved: ")  # the refused text is not pre-approved, so not published


def test_a_version_that_does_not_exist_or_is_in_the_wrong_state_is_refused_with_the_code_and_the_reason() -> None:
    rig = Rig()
    services = services_of(rig)
    unknown = "REFUSED unknown_version: that inquiry version does not exist"
    for command in ("packet", "preapprove", "submit", "publish", "retire", "fork"):
        assert run(services, *at(command, 1, "nothing")) == (1, [unknown])
    assert run(services, *at("approve", 3), "--unit", "title", "--hash", "sha256:" + "0" * 64, "--reviewer", REVIEWER) == (1, [unknown])
    rig.draft()
    assert run(services, *at("retire")) == (1, ["REFUSED not_published: only a published version can be retired"])
    assert run(services, *at("fork")) == (1, ["REFUSED cannot_fork: only a published or retired version can be forked, into a later version number"])
    assert run(services, *at("packet", 2)) == (1, [unknown])


# --- draft: the drafting step over the export -------------------------------------------------------------------------------------------


def test_draft_writes_a_file_for_each_admitted_essay_reports_the_excluded_and_keeps_its_records_beside_the_files(tmp_path: Path) -> None:
    out, drafter = tmp_path / "drafts", FakeDrafter()
    kb = export(essay("kb-1", "Validity and Truth.md"), essay("kb-2", "README.md"))
    code, lines = run(services_of(Rig(), kb=kb, drafter=drafter), "draft", "--out", str(out))
    assert (code, lines) == (0, ["written\tkb-1\tvalidity-and-truth\tvalidity-and-truth.yaml", "excluded\tkb-2\treadme",
                                 "written: 1; proposals: 0; unchanged: 0; failed: 0; excluded: 1; readme: 1"])
    assert names(out) == [".import-records.jsonl", "validity-and-truth.yaml"] and drafter.seen == ["kb-1"]
    records = [json.loads(line) for line in (out / ".import-records.jsonl").read_text(encoding="utf-8").splitlines()]
    assert [(r["document_id"], r["admission"], r["reason"]) for r in records] == [("kb-1", "admitted", None), ("kb-2", "excluded", "readme")]
    assert "invented essay" not in (out / ".import-records.jsonl").read_text(encoding="utf-8")  # ids, names, times, hashes and codes only
    again = run(services_of(Rig(), kb=kb, drafter=drafter), "draft", "--out", str(out))
    assert again == (0, ["unchanged\tkb-1\tvalidity-and-truth", "excluded\tkb-2\treadme",
                         "written: 0; proposals: 0; unchanged: 1; failed: 0; excluded: 1; readme: 1"])
    assert drafter.seen == ["kb-1"]  # the same essay with the same prompt: no second model call


def test_a_changed_essay_is_written_as_a_proposal_beside_the_draft_and_never_over_it(tmp_path: Path) -> None:
    out, drafter, log = tmp_path / "drafts", FakeDrafter(), ListImportLog()
    document, _ = essay("kb-1", "essay.md")
    run(services_of(Rig(), kb=export((document, BODY)), drafter=drafter, log=log), "draft", "--out", str(out))
    before = (out / "essay.yaml").read_text(encoding="utf-8")
    suffix = sha256_hex(CHANGED)[:8]
    code, lines = run(services_of(Rig(), kb=export((document, CHANGED)), drafter=drafter, log=log), "draft", "--out", str(out))
    assert (code, lines) == (0, [f"proposal_written\tkb-1\tessay\tessay.proposal-{suffix}.yaml",
                                 "written: 0; proposals: 1; unchanged: 0; failed: 0; excluded: 0"])
    assert names(out) == [f"essay.proposal-{suffix}.yaml", "essay.yaml"] and (out / "essay.yaml").read_text(encoding="utf-8") == before


def test_a_failed_draft_is_reported_with_its_reason_and_exits_one(tmp_path: Path) -> None:
    out = tmp_path / "drafts"
    drafter = FakeDrafter(failure=DraftingFailure("model_failure"))
    code, lines = run(services_of(Rig(), kb=export(essay("kb-1", "essay.md")), drafter=drafter), "draft", "--out", str(out))
    assert (code, lines) == (1, ["failed\tkb-1\tessay\tmodel_failure", "written: 0; proposals: 0; unchanged: 0; failed: 1; excluded: 0"])
    assert [name for name in names(out) if name.endswith(".yaml")] == []


def test_one_document_can_be_named_and_the_log_can_be_put_elsewhere(tmp_path: Path) -> None:
    out, state, drafter = tmp_path / "drafts", tmp_path / "state" / "records.jsonl", FakeDrafter()
    kb = export(essay("kb-1", "one.md"), essay("kb-2", "two.md", "# Another invented essay\n"))
    code, lines = run(services_of(Rig(), kb=kb, drafter=drafter), "draft", "--out", str(out), "--log", str(state), "--document", "kb-2")
    assert (code, lines) == (0, ["written\tkb-2\ttwo\ttwo.yaml", "written: 1; proposals: 0; unchanged: 0; failed: 0; excluded: 0"])
    assert names(out) == ["two.yaml"] and drafter.seen == ["kb-2"] and state.is_file()
    assert run(services_of(Rig(), kb=kb, drafter=drafter), "draft", "--out", str(out), "--document", "kb-9")[1] == [
        "written: 0; proposals: 0; unchanged: 0; failed: 0; excluded: 0"]


def test_a_log_that_cannot_be_read_refuses_the_run_before_anything_is_written(tmp_path: Path) -> None:
    out, log, drafter = tmp_path / "drafts", write(tmp_path, "records.jsonl", "{}\n"), FakeDrafter()
    code, lines = run(services_of(Rig(), kb=export(essay("kb-1", "essay.md")), drafter=drafter), "draft", "--out", str(out), "--log", str(log))
    assert (code, lines) == (1, ["REFUSED records.jsonl: line 1 is not an import record"]) and drafter.seen == [] and not out.exists()


def test_the_default_output_is_content_inquiries_drafts_below_the_working_directory(empty_working_directory: Path) -> None:
    code, lines = run(services_of(Rig(), kb=export(essay("kb-1", "essay.md")), drafter=FakeDrafter()), "draft")
    assert (code, lines[0]) == (0, "written\tkb-1\tessay\tessay.yaml")
    assert names(empty_working_directory / "content" / "inquiries" / "drafts") == [".import-records.jsonl", "essay.yaml"]


def test_a_draft_file_imports_as_a_draft_and_nothing_in_the_commands_approves_it(tmp_path: Path) -> None:
    out, rig = tmp_path / "drafts", Rig()
    services = services_of(rig, kb=export(essay("kb-1", "essay.md")), drafter=FakeDrafter())
    run(services, "draft", "--out", str(out))
    assert rig.catalog.all_versions() == []  # drafting stores no inquiry
    assert run(services, "import", str(out), "--kb", str(tmp_path / "no-export")) == (0, [
        "created\tessay version 1", "inquiries: created 1; courses: 0"])
    state = rig.catalog.get("essay", 1)
    assert state.status is Status.DRAFT and state.approvals == frozenset() and state.preapprovals == frozenset()
    assert run(services, *at("publish", 1, "essay"))[0] == 1


# --- stamp: the provenance of a file ---------------------------------------------------------------------------------------------------


def test_stamp_completes_the_origin_of_a_file_from_the_export_and_changes_nothing_else(tmp_path: Path) -> None:
    path = unstamped_file(tmp_path / "files")
    before = path.read_text(encoding="utf-8")
    services = services_of(Rig(), kb=export(essay("doc-synthetic-1", "synthetic-essay.md")))
    assert run(services, "stamp", str(path)) == (0, [f"inquiry-1.yaml: stamped {memory_hash(BODY)}"])
    after = path.read_text(encoding="utf-8")
    changed = [(a, b) for a, b in zip(before.split("\n"), after.split("\n"), strict=True) if a != b]
    assert len(changed) == 2 and all(a.startswith("    ") for a, _ in changed)  # the name and the hash; the time was the same instant
    assert after.startswith("# A header that stays.\n") and names(path.parent) == ["inquiry-1.yaml"]
    origin = parse_inquiry(after, path.name).content.source.origin
    assert origin == Provenance(ORIGIN_SYSTEM, "doc-synthetic-1", "synthetic-essay.md", utc(2026, 11, 2, 18, 4), memory_hash(BODY))
    assert run(services, "stamp", str(path)) == (0, ["inquiry-1.yaml: already_stamped"]) and path.read_text(encoding="utf-8") == after


def test_stamp_leaves_a_file_alone_whose_essay_is_not_in_the_export_and_says_why(tmp_path: Path) -> None:
    path = unstamped_file(tmp_path / "files")
    before = path.read_text(encoding="utf-8")
    assert run(services_of(Rig(), kb=export(essay("another-essay", "other.md"))), "stamp", str(path)) == (1, ["inquiry-1.yaml: origin_unresolved"])
    assert run(None, "stamp", str(path), "--kb", str(tmp_path / "no-export")) == (1, ["inquiry-1.yaml: origin_unresolved"])
    unreadable = export(essay("doc-synthetic-1", "synthetic-essay.md"))
    unreadable.add_failing(KbDocument("doc-synthetic-1", "synthetic-essay.md", utc(2026, 11, 2, 18, 4)), "too_large")
    assert run(services_of(Rig(), kb=unreadable), "stamp", str(path)) == (1, ["inquiry-1.yaml: origin_unreadable_too_large"])
    assert path.read_text(encoding="utf-8") == before


def test_stamp_says_when_a_file_names_no_essay_and_refuses_a_file_it_cannot_read_while_it_goes_on_with_the_rest(tmp_path: Path) -> None:
    folder = tmp_path / "files"
    bare = inquiry_file(folder, "own", replace(CONTENT, source=replace(CONTENT.source, origin=None)))
    broken = write(folder, "broken.yaml", "a: [1")
    stamped = unstamped_file(folder, "wanted")
    services = services_of(Rig(), kb=export(essay("doc-synthetic-1", "synthetic-essay.md")))
    code, lines = run(services, "stamp", str(bare), str(folder / "missing.yaml"), str(broken), str(stamped))
    assert code == 1 and lines == ["own.yaml: no_origin", "missing.yaml: REFUSED cannot be read",
                                   "broken.yaml: REFUSED broken.yaml: line 1: a flow list is not closed",
                                   f"wanted.yaml: stamped {memory_hash(BODY)}"]
    assert run(services, "stamp", str(bare)) == (0, ["own.yaml: no_origin"])


def test_stamp_reads_the_export_directory_named_by_kb(tmp_path: Path) -> None:
    path = unstamped_file(tmp_path / "files")
    write(tmp_path / "export", "synthetic.md", front_matter("doc-synthetic-1", "synthetic-essay.md") + BODY)
    assert run(None, "stamp", str(path), "--kb", str(tmp_path / "export")) == (0, [f"inquiry-1.yaml: stamped {body_hash(BODY)}"])
    assert parse_inquiry(path.read_text(encoding="utf-8"), path.name).content.source.origin.content_hash == body_hash(BODY)


# --- drift: published versions against the essays as the export now holds them -----------------------------------------------------------


def test_drift_reports_a_changed_a_renamed_and_a_missing_essay_for_every_published_version_and_exits_one() -> None:
    rig = Rig()
    published_from(rig, "kb-1", "essay.md", memory_hash(BODY), "inquiry-1")
    published_from(rig, "kb-2", "second.md", memory_hash(BODY), "inquiry-2")
    published_from(rig, "kb-3", "third.md", memory_hash(BODY), "inquiry-3")
    kb = export(essay("kb-1", "essay.md", CHANGED), essay("kb-2", "renamed.md", BODY))
    assert run(services_of(rig, kb=kb), "drift") == (1, [
        "changed\tinquiry-1\tversion 1\tkb-1", "renamed\tinquiry-2\tversion 1\tkb-2", "missing\tinquiry-3\tversion 1\tkb-3", "drift: 3"])


def test_nothing_drifts_while_the_essays_are_as_they_were_and_drift_changes_nothing() -> None:
    rig = Rig()
    published_from(rig, "kb-1", "essay.md", memory_hash(BODY))
    before = rig.catalog.all_versions()
    assert run(services_of(rig, kb=export(essay("kb-1", "essay.md"))), "drift") == (0, ["drift: 0"])
    run(services_of(rig, kb=export(essay("kb-1", "other.md", CHANGED))), "drift")
    assert rig.catalog.all_versions() == before


def test_drift_over_an_export_directory_sees_an_essay_change_and_disappear(tmp_path: Path) -> None:
    rig, root = Rig(), tmp_path / "export"
    published_from(rig, "kb-1", "essay.md", body_hash(BODY))
    page = write(root, "essay.md", front_matter("kb-1", "essay.md") + BODY)
    assert run(services_of(rig), "drift", "--kb", str(root)) == (0, ["drift: 0"])
    write(root, "essay.md", front_matter("kb-1", "essay.md") + CHANGED)
    assert run(services_of(rig), "drift", "--kb", str(root)) == (1, ["changed\tinquiry-1\tversion 1\tkb-1", "drift: 1"])
    page.unlink()
    assert run(services_of(rig), "drift", "--kb", str(root)) == (1, ["missing\tinquiry-1\tversion 1\tkb-1", "drift: 1"])


# --- what the commands print --------------------------------------------------------------------------------------------------------------


def test_only_the_packet_prints_content_every_other_command_names_ids_codes_and_counts(tmp_path: Path) -> None:
    rig = Rig()
    kb = export(essay("doc-synthetic-1", "synthetic-essay.md"))
    services = services_of(rig, kb=kb, drafter=FakeDrafter(), log=ListImportLog())
    folder = tmp_path / "files"
    unstamped_file(folder)
    commands = [["kb-list"], ["stamp", str(folder / "inquiry-1.yaml")], ["import", str(folder)], ["draft", "--out", str(tmp_path / "drafts")],
                ["drift"], *[[*at(command)] for command in ("preapprove", "submit", "publish", "retire", "fork")]]
    commands += [[*at("approve"), "--unit", unit.unit_id, "--hash", unit.hash, "--reviewer", REVIEWER] for unit in CONTENT.units[:3]]
    printed = [line for argv in commands for line in run(services, *argv)[1]]
    texts = [CONTENT.title, CONTENT.claims[0].statement, CONTENT.teaching[0].l1, CONTENT.teaching[0].l3, CONTENT.materials[0].text, "invented essay"]
    assert printed and not any(text in line for line in printed for text in texts)
    assert any(CONTENT.title in line for line in run(services, *at("packet"))[1])
