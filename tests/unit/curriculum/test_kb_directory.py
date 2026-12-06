"""The knowledge-base port over an export directory, and the admission policy (specs/003-curriculum contracts/knowledge-base-importer.md §1 to §3,
CUR-D30, FR-CUR-19).

Every export here is built by the test in `tmp_path` from invented essays (`# An invented essay`): the tests read no file of the repository's
`content/` directory and do not depend on whether it exists. The same contract is run over the in-memory fake the other tests use.
"""

from __future__ import annotations

import os
import unicodedata
from datetime import UTC, datetime, timedelta, timezone
from pathlib import Path

import pytest

from socratic_ai_tutor.curriculum.adapters.kb_directory import (
    HEADER_BYTES,
    FrontMatter,
    KbDirectory,
    body_hash,
    normalize_newlines,
    split_front_matter,
)
from socratic_ai_tutor.curriculum.adapters.memory import InMemoryKnowledgeBase, utc
from socratic_ai_tutor.curriculum.application.admission import (
    REASONS,
    Admitted,
    Excluded,
    admit,
    consider,
    count_by_reason,
    excluded_by_structure,
)
from socratic_ai_tutor.curriculum.application.ports import KbDocument, KbFailure, KbText
from socratic_ai_tutor.curriculum.domain.canonical import is_hash, sha256_hex

WHEN = datetime(2026, 11, 2, 18, 4, tzinfo=UTC)
BODY = "# An invented essay\n\nA claim, then a reason for it.\n"


def front(file_id: str = "kb-1", name: str = "essay.md", modified: str = "2026-11-02T18:04:00Z", extra: str = "") -> str:
    return f'---\nkb_file_id: "{file_id}"\nkb_name: "{name}"\nkb_modified_time: "{modified}"\n{extra}---\n'


def export(root: Path, files: dict[str, str | bytes]) -> KbDirectory:
    for relative, content in files.items():
        path = root / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(content if isinstance(content, bytes) else content.encode("utf-8"))
    return KbDirectory(root)


def by_id(kb, document_id: str) -> KbDocument:
    return next(document for document in kb.documents() if document.document_id == document_id)


# --- the front matter ---------------------------------------------------------------------------------------------------------------


def test_the_front_matter_is_the_three_keys_of_the_export_and_is_removed_from_the_body() -> None:
    found, body = split_front_matter(front() + BODY)
    assert found == FrontMatter("kb-1", "essay.md", WHEN) and body == BODY


def test_other_keys_are_ignored_and_removed_too() -> None:
    found, body = split_front_matter(front(extra='title: "A title"\ntags: [a, b]\nsummary: |\n  two lines\n') + BODY)
    assert found == FrontMatter("kb-1", "essay.md", WHEN) and body == BODY


def test_a_file_without_a_block_is_all_body_and_has_no_front_matter() -> None:
    assert split_front_matter(BODY) == (None, BODY) and split_front_matter("") == (None, "")
    assert split_front_matter("--- not a block\n" + BODY)[0] is None


@pytest.mark.parametrize("text", [
    '---\nkb_file_id: "a"\nkb_name: "n.md"\n---\n' + BODY,  # no modified time
    '---\nkb_name: "n.md"\nkb_modified_time: "2026-11-02T18:04:00Z"\n---\n' + BODY,  # no file id
    '---\nkb_file_id: "a"\nkb_modified_time: "2026-11-02T18:04:00Z"\n---\n' + BODY,  # no name
    '---\nkb_file_id: ""\nkb_name: "n.md"\nkb_modified_time: "2026-11-02T18:04:00Z"\n---\n' + BODY,  # an empty id
    '---\nkb_file_id: "a"\nkb_name: "n.md"\nkb_modified_time: "yesterday"\n---\n' + BODY,  # a time that is not one
    '---\nkb_file_id: "a"\nkb_name: "n.md"\nkb_modified_time: "2026-11-02T18:04:00"\n---\n' + BODY,  # a time with no offset
])
def test_a_block_that_lacks_a_key_or_holds_a_malformed_one_is_no_front_matter_but_the_block_is_still_removed(text: str) -> None:
    found, body = split_front_matter(text)
    assert found is None and body == BODY


def test_a_block_that_is_never_closed_is_all_body() -> None:
    text = '---\nkb_file_id: "a"\nkb_name: "n.md"\nkb_modified_time: "2026-11-02T18:04:00Z"\n' + BODY
    assert split_front_matter(text) == (None, text)


def test_a_time_with_an_offset_is_read_as_utc() -> None:
    found, _ = split_front_matter(front(modified="2026-11-02T10:04:00-08:00") + BODY)
    assert found.modified_at == WHEN and found.modified_at.utcoffset() == timedelta(0)
    assert split_front_matter(front(modified="2026-11-02T18:04:00+00:00") + BODY)[0].modified_at == WHEN
    assert datetime(2026, 11, 2, 10, 4, tzinfo=timezone(timedelta(hours=-8))) == WHEN


def test_quoted_and_plain_scalars_are_read_and_the_first_of_a_repeated_key_wins() -> None:
    text = "---\nkb_file_id: 'it''s'\nkb_name: plain name.md # a comment\nkb_modified_time: 2026-11-02T18:04:00Z\nkb_file_id: other\n---\n" + BODY
    found, _ = split_front_matter(text)
    assert found == FrontMatter("it's", "plain name.md", WHEN)
    assert split_front_matter(front(name='say \\"hi\\" \\\\ now.md') + BODY)[0].name == 'say "hi" \\ now.md'


def test_a_closing_line_may_be_three_dots_and_trailing_blanks_and_a_byte_order_mark_are_ignored() -> None:
    text = "﻿---\nkb_file_id: a\nkb_name: n.md\nkb_modified_time: 2026-11-02T18:04:00Z\n...  \n" + BODY
    assert split_front_matter(text) == (FrontMatter("a", "n.md", WHEN), BODY)


def test_newlines_are_made_lf_before_anything_is_read() -> None:
    assert normalize_newlines("a\r\nb\rc\nd") == "a\nb\nc\nd"
    found, body = split_front_matter(front().replace("\n", "\r\n") + BODY.replace("\n", "\r\n"))
    assert found is not None and body == BODY


# --- the content hash -------------------------------------------------------------------------------------------------------------------


def test_the_content_hash_is_sha256_of_the_body_and_the_front_matter_is_not_in_it() -> None:
    assert body_hash(BODY) == "sha256:" + sha256_hex(BODY) and is_hash(body_hash(BODY))
    _, body = split_front_matter(front("a", "one.md", "2026-01-01T00:00:00Z", 'tags: [x]\n') + BODY)
    _, other = split_front_matter(front("b", "two.md", "2027-01-01T00:00:00Z") + BODY)
    assert body_hash(body) == body_hash(other)


def test_the_hash_is_the_same_on_every_platform_whatever_the_newlines_and_the_accents_are_composed_or_not() -> None:
    assert body_hash("a\r\nb\r\n") == body_hash("a\nb\n") == body_hash("a\rb\r")
    assert body_hash(unicodedata.normalize("NFD", "café\n")) == body_hash("café\n")
    assert body_hash("a\n") != body_hash("a \n") and body_hash("a\n") != body_hash("a")


# --- the directory ------------------------------------------------------------------------------------------------------------------------


def test_an_essay_is_listed_by_its_file_id_name_and_modified_time_from_its_front_matter_not_by_its_path(tmp_path: Path) -> None:
    kb = export(tmp_path, {"some-file-name.md": front("kb-77", "validity.md", "2026-11-02T10:04:00-08:00") + BODY})
    [document] = kb.documents()
    assert document == KbDocument("kb-77", "validity.md", WHEN, ())
    text = kb.read("kb-77")
    assert isinstance(text, KbText) and text.document == document and text.body == BODY and text.content_hash == "sha256:" + sha256_hex(BODY)


def test_every_file_is_listed_with_its_folder_and_the_listing_reads_no_body(tmp_path: Path) -> None:
    kb = export(tmp_path, {
        "a.md": front("kb-a", "a.md") + BODY, "README.md": "# About this export\n", "notes.txt": "plain text\n",
        "archive/old.md": front("kb-old", "old.md") + BODY, "archive/deeper/older.md": front("kb-older", "older.md") + BODY,
    })
    listing = {document.name: document for document in kb.documents()}
    assert set(listing) == {"a.md", "README.md", "notes.txt", "old.md", "older.md"}
    assert listing["a.md"].folder == () and listing["old.md"].folder == ("archive",) and listing["older.md"].folder == ("archive", "deeper")
    assert listing["README.md"].document_id == "path:README.md" and listing["notes.txt"].document_id == "path:notes.txt"  # no front matter: derived
    assert [document.document_id for document in kb.documents()] == [document.document_id for document in kb.documents()]


def test_a_file_without_front_matter_is_listed_under_an_id_derived_from_its_path_and_its_read_is_no_provenance(tmp_path: Path) -> None:
    kb = export(tmp_path, {"loose.md": BODY, "folder/loose.md": BODY})
    ids = sorted(document.document_id for document in kb.documents())
    assert ids == ["path:folder/loose.md", "path:loose.md"]
    assert kb.read("path:loose.md") == KbFailure("path:loose.md", "no_provenance")


def test_a_malformed_block_and_an_empty_file_are_no_provenance_and_an_empty_body_is_read_as_empty(tmp_path: Path) -> None:
    kb = export(tmp_path, {"bad.md": '---\nkb_file_id: "x"\n---\n' + BODY, "empty.md": "", "blank-body.md": front("kb-b", "b.md")})
    assert kb.read("path:bad.md") == KbFailure("path:bad.md", "no_provenance") and kb.read("path:empty.md") == KbFailure("path:empty.md", "no_provenance")
    blank = kb.read("kb-b")
    assert isinstance(blank, KbText) and blank.body == "" and blank.content_hash == "sha256:" + sha256_hex("")


def test_two_files_that_hold_the_same_file_id_leave_the_second_without_provenance(tmp_path: Path) -> None:
    kb = export(tmp_path, {"a.md": front("same", "a.md") + BODY, "b.md": front("same", "b.md") + "# Another invented essay\n"})
    assert sorted(document.document_id for document in kb.documents()) == ["path:b.md", "same"]
    assert kb.read("path:b.md") == KbFailure("path:b.md", "no_provenance") and isinstance(kb.read("same"), KbText)
    assert kb.read("same").document.name == "a.md"  # the first in name order holds the id


def test_an_essay_is_read_as_its_body_whatever_the_newlines_of_the_file(tmp_path: Path) -> None:
    kb = export(tmp_path, {"lf.md": front("lf", "e.md") + BODY, "crlf.md": (front("crlf", "e.md") + BODY).replace("\n", "\r\n")})
    lf, crlf = kb.read("lf"), kb.read("crlf")
    assert lf.body == crlf.body == BODY and lf.content_hash == crlf.content_hash


def test_a_body_is_read_in_nfc_and_hashed_so(tmp_path: Path) -> None:
    decomposed = unicodedata.normalize("NFD", "# Café\n")
    kb = export(tmp_path, {"a.md": front("a", "a.md") + decomposed})
    text = kb.read("a")
    assert text.body == "# Café\n" and text.content_hash == body_hash("# Café\n")


def test_a_link_is_listed_and_never_followed_and_a_linked_folder_is_not_entered(tmp_path: Path) -> None:
    outside = tmp_path / "outside"
    outside.mkdir()
    (outside / "secret.md").write_text(front("kb-out", "secret.md") + "# An invented essay outside the export\n")
    root = tmp_path / "export"
    kb = export(root, {"real.md": front("kb-real", "real.md") + BODY})
    os.symlink(outside / "secret.md", root / "link.md")
    os.symlink(outside, root / "linked-folder")
    listing = {document.document_id: document for document in kb.documents()}
    assert set(listing) == {"kb-real", "path:link.md", "path:linked-folder"}  # nothing inside the linked folder is listed
    assert kb.read("path:link.md") == KbFailure("path:link.md", "unreadable") and kb.read("kb-out") == KbFailure("kb-out", "not_found")
    assert kb.read("path:linked-folder") == KbFailure("path:linked-folder", "unreadable")


def test_a_file_that_is_not_utf8_is_unreadable_and_the_failure_names_nothing_of_it(tmp_path: Path) -> None:
    kb = export(tmp_path, {"odd.md": front("kb-odd", "odd.md").encode() + b"\xff\xfe broken \x00 bytes"})
    failure = kb.read("kb-odd")
    assert failure == KbFailure("kb-odd", "unreadable") and {"document_id", "reason"} == set(vars(failure))
    assert "broken" not in repr(failure)


def test_a_file_larger_than_the_limit_is_too_large_and_is_not_read(tmp_path: Path) -> None:
    export(tmp_path, {"big.md": front("kb-big", "big.md") + "x" * 400, "small.md": front("kb-small", "small.md") + "y"})
    kb = KbDirectory(tmp_path, max_bytes=300)
    assert kb.read("kb-big") == KbFailure("kb-big", "too_large") and isinstance(kb.read("kb-small"), KbText)
    assert by_id(kb, "kb-big").name == "big.md"  # still listed, with what its front matter says
    with pytest.raises(ValueError):
        KbDirectory(tmp_path, max_bytes=0)


def test_a_file_whose_front_matter_lies_beyond_the_header_is_found_to_have_none_when_listed(tmp_path: Path) -> None:
    kb = export(tmp_path, {"padded.md": "\n" * (HEADER_BYTES + 10) + front("kb-late", "late.md") + BODY})
    assert [document.document_id for document in kb.documents()] == ["path:padded.md"]


def test_an_unknown_id_and_a_directory_that_does_not_exist_give_not_found_and_nothing(tmp_path: Path) -> None:
    kb = export(tmp_path, {"a.md": front("kb-a", "a.md") + BODY})
    assert kb.read("kb-none") == KbFailure("kb-none", "not_found")
    missing = KbDirectory(tmp_path / "no-such-export")
    assert missing.documents() == [] and missing.read("anything") == KbFailure("anything", "not_found")
    assert KbDirectory(tmp_path / "a.md").documents() == []  # a file is not an export


def test_every_call_scans_the_directory_again_so_a_new_or_changed_essay_is_seen(tmp_path: Path) -> None:
    kb = export(tmp_path, {"a.md": front("kb-a", "a.md") + BODY})
    first = kb.read("kb-a").content_hash
    export(tmp_path, {"b.md": front("kb-b", "b.md") + BODY, "a.md": front("kb-a", "a.md") + BODY + "One more paragraph.\n"})
    assert {document.document_id for document in kb.documents()} == {"kb-a", "kb-b"} and kb.read("kb-a").content_hash != first


def test_the_view_has_no_way_to_write_delete_or_share() -> None:
    public = {name for name in dir(KbDirectory) if not name.startswith("_")}
    assert public == {"documents", "read"}


# --- the same contract over the fake the other tests use ---------------------------------------------------------------------------------


def memory_kb() -> InMemoryKnowledgeBase:
    kb = InMemoryKnowledgeBase()
    kb.add(KbDocument("kb-1", "essay.md", utc(2026, 11, 2, 18, 4)), BODY)
    kb.add(KbDocument("kb-2", "other.md", utc(2026, 11, 3)), "# Another invented essay\n")
    kb.add_failing(KbDocument("kb-3", "bad.md", utc(2026, 11, 4)), "unreadable")
    return kb


def test_the_fake_lists_every_document_and_reads_a_text_with_the_hash_of_its_body() -> None:
    kb = memory_kb()
    assert [document.document_id for document in kb.documents()] == ["kb-1", "kb-2", "kb-3"]
    text = kb.read("kb-1")
    assert isinstance(text, KbText) and text.body == BODY and text.content_hash == body_hash(BODY) and text.document.name == "essay.md"
    assert kb.read("kb-3") == KbFailure("kb-3", "unreadable") and kb.read("nope") == KbFailure("nope", "not_found")


# --- admission ------------------------------------------------------------------------------------------------------------------------------


def document(name: str = "essay.md", folder: tuple[str, ...] = ()) -> KbDocument:
    return KbDocument("kb-1", name, WHEN, folder)


def text_of(doc: KbDocument, body: str = BODY) -> KbText:
    return KbText(doc, body, body_hash(body))


def test_an_essay_at_the_top_level_that_is_not_the_readme_and_is_not_empty_is_admitted() -> None:
    doc = document()
    assert admit(doc, text_of(doc)) == Admitted(doc) and excluded_by_structure(doc) is None


@pytest.mark.parametrize(("doc", "reason"), [
    (document("essay.txt"), "not_markdown"), (document("essay"), "not_markdown"), (document("ESSAY.MD.bak"), "not_markdown"),
    (document("old.md", ("archive",)), "not_top_level"), (document("old.md", ("a", "b")), "not_top_level"),
    (document("README.md"), "readme"), (document("readme.MD"), "readme"), (document("Readme.md"), "readme"),
])
def test_the_structure_of_a_document_excludes_it_before_it_is_read(doc: KbDocument, reason: str) -> None:
    assert excluded_by_structure(doc) == Excluded(reason)  # type: ignore[arg-type]
    assert admit(doc, text_of(doc)) == Excluded(reason)  # type: ignore[arg-type]


def test_the_first_rule_that_applies_decides() -> None:
    both = document("README.txt", ("archive",))
    assert admit(both, KbFailure("kb-1", "unreadable")) == Excluded("not_markdown")
    assert admit(document("README.md", ("archive",)), text_of(document())) == Excluded("not_top_level")
    assert admit(document("README.md"), text_of(document(), "")) == Excluded("readme")


def test_a_read_that_failed_excludes_by_its_reason_and_an_empty_body_is_excluded_as_empty() -> None:
    doc = document()
    assert admit(doc, KbFailure("kb-1", "no_provenance")) == Excluded("no_provenance")
    for reason in ("not_found", "unreadable", "too_large"):
        assert admit(doc, KbFailure("kb-1", reason)) == Excluded("unreadable"), reason  # type: ignore[arg-type]
    for blank in ("", "  \n\t\n"):
        assert admit(doc, text_of(doc, blank)) == Excluded("empty")
    assert admit(doc, text_of(doc, ".")) == Admitted(doc)


def test_an_essay_is_read_only_when_its_listing_does_not_exclude_it() -> None:
    reads: list[str] = []

    class Counting(InMemoryKnowledgeBase):
        def read(self, document_id):
            reads.append(document_id)
            return super().read(document_id)

    kb = Counting()
    for index, doc in enumerate([document("a.md"), document("b.txt"), document("README.md"), document("c.md", ("archive",))]):
        kb.add(KbDocument(f"kb-{index}", doc.name, WHEN, doc.folder), BODY)
    decisions = [consider(kb, doc)[0] for doc in kb.documents()]
    assert reads == ["kb-0"] and decisions == [Admitted(kb.documents()[0]), Excluded("not_markdown"), Excluded("readme"), Excluded("not_top_level")]
    assert consider(kb, kb.documents()[1])[1] is None and isinstance(consider(kb, kb.documents()[0])[1], KbText)


def test_the_exclusions_are_counted_by_reason_in_the_order_of_the_table_and_a_reason_that_excluded_none_is_left_out() -> None:
    decisions = [Excluded("readme"), Admitted(document()), Excluded("not_top_level"), Excluded("not_top_level"), Excluded("empty")]
    counts = count_by_reason(decisions)  # type: ignore[arg-type]
    assert counts == {"not_top_level": 2, "readme": 1, "empty": 1} and list(counts) == ["not_top_level", "readme", "empty"]
    assert count_by_reason([]) == {} and REASONS == ("not_markdown", "not_top_level", "readme", "no_provenance", "unreadable", "empty")
