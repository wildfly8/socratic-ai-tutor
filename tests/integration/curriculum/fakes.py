"""Fakes the importer and command-line tests share: an invented export held in memory and a drafting step that returns an invented inquiry.

Everything is synthetic; nothing here reads `content/`.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import replace
from datetime import datetime
from pathlib import Path

from socratic_ai_tutor.curriculum.adapters.content_files import dump_inquiry
from socratic_ai_tutor.curriculum.adapters.memory import InMemoryKnowledgeBase, utc
from socratic_ai_tutor.curriculum.application.ports import DraftingFailure, InquiryDraft, KbDocument, KbText
from socratic_ai_tutor.curriculum.domain.content import DraftRef
from socratic_ai_tutor.curriculum.domain.inquiry import InquiryContent, ai_drafted
from tests.property.curriculum.builders import build_content
from tests.property.curriculum.steps import persons

BODY = "# An invented essay\n\nA claim, then a reason for it.\n"
CHANGED = BODY + "\nA second reason, added later.\n"
REF = DraftRef("assistant-session", "none", "none")


def write(directory: Path, name: str, text: str) -> Path:
    """A file of invented text in a test's own directory, with LF newlines on every platform."""
    directory.mkdir(parents=True, exist_ok=True)
    path = directory / name
    path.write_text(text, encoding="utf-8", newline="\n")
    return path


def inquiry_file(directory: Path, inquiry_id: str, content: InquiryContent | None = None, header: str = "") -> Path:
    """An inquiry file written by a person: every unit `person`."""
    content = content or build_content(2)
    return write(directory, f"{inquiry_id}.yaml", dump_inquiry(content, inquiry_id, persons(content), None, header))


def course_file(directory: Path, name: str, course_id: str, members: Sequence[str], edges: Sequence[tuple[str, str]] = ()) -> Path:
    lines = [f"course: {course_id}", "inquiries:", *[f"  - {member}" for member in members]]
    if edges:
        lines += ["prerequisites:", *[f"  - [{first}, {then}]" for first, then in edges]]
    return write(directory, name, "\n".join(lines) + "\n")


def front_matter(file_id: str, name: str, modified: str = "2026-11-02T18:04:00Z") -> str:
    """The block an export writes at the top of an essay's file."""
    return f'---\nkb_file_id: "{file_id}"\nkb_name: "{name}"\nkb_modified_time: "{modified}"\n---\n'


def essay(file_id: str, name: str, body: str = BODY, folder: tuple[str, ...] = (), modified: datetime | None = None) -> tuple[KbDocument, str]:
    return KbDocument(file_id, name, modified or utc(2026, 11, 2, 18, 4), folder), body


def export(*documents: tuple[KbDocument, str]) -> InMemoryKnowledgeBase:
    kb = InMemoryKnowledgeBase()
    for document, body in documents:
        kb.add(document, body)
    return kb


class FakeDrafter:
    """A drafting step that returns an invented inquiry for any essay, or the failure it is given, and counts its calls."""

    def __init__(self, prompt_version: str = "draft_inquiry_v1", failure: DraftingFailure | None = None, source=None) -> None:
        self.prompt_version = prompt_version
        self.failure = failure
        self.source = source
        self.seen: list[str] = []

    def draft(self, essay: KbText) -> InquiryDraft | DraftingFailure:
        self.seen.append(essay.document.document_id)
        if self.failure is not None:
            return self.failure
        content = build_content(2)
        if self.source is not None:
            content = replace(content, source=self.source)
        return InquiryDraft(content, ai_drafted(content, REF), REF)
