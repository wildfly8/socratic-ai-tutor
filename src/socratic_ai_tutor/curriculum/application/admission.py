"""The admission policy: "your essays only" (specs/003-curriculum CUR-D30, contracts/knowledge-base-importer.md §3).

`admit(document, text)` is a pure function: the first rule that applies decides. It is an **allowlist on structure** (a top-level markdown
file that is not the README), not a list of folder names, so that an archive folder that did not exist when this was written is excluded
too. It does not judge content: a top-level file that is not an essay passes it, and the reviewer, who sees the document's name and
provenance in the packet, is the check on that.

| Order | Reason | Excluded when |
|---|---|---|
| 1 | `not_markdown` | the name does not end in `.md` |
| 2 | `not_top_level` | `folder` is not empty (a source archive) |
| 3 | `readme` | the name is `README.md` in any letter case |
| 4 | `no_provenance` | the front matter lacks `kb_file_id`, `kb_name` or `kb_modified_time`, or one is malformed |
| 5 | `unreadable` | the read failed (`not_found`, `unreadable`, `too_large`) |
| 6 | `empty` | the body is empty after trimming |
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Literal

from .ports import KbDocument, KbFailure, KbText, KnowledgeBase

ExclusionReason = Literal["not_markdown", "not_top_level", "readme", "no_provenance", "unreadable", "empty"]
REASONS: tuple[ExclusionReason, ...] = ("not_markdown", "not_top_level", "readme", "no_provenance", "unreadable", "empty")


@dataclass(frozen=True)
class Admitted:
    document: KbDocument


@dataclass(frozen=True)
class Excluded:
    reason: ExclusionReason


def excluded_by_structure(document: KbDocument) -> Excluded | None:
    """Rules 1 to 3, which need only what the listing says: the importer reads an essay only when none of them applies."""
    if not document.name.lower().endswith(".md"):
        return Excluded("not_markdown")
    if document.folder:
        return Excluded("not_top_level")
    if document.name.lower() == "readme.md":
        return Excluded("readme")
    return None


def admit(document: KbDocument, text: KbText | KbFailure) -> Admitted | Excluded:
    """The decision for one document and what reading it gave."""
    by_structure = excluded_by_structure(document)
    if by_structure is not None:
        return by_structure
    if isinstance(text, KbFailure):
        return Excluded("no_provenance" if text.reason == "no_provenance" else "unreadable")
    if not text.body.strip():
        return Excluded("empty")
    return Admitted(document)


def consider(kb: KnowledgeBase, document: KbDocument) -> tuple[Admitted | Excluded, KbText | KbFailure | None]:
    """The decision for one document of an export and the read it needed: an essay is read only when its listing does not exclude it."""
    early = excluded_by_structure(document)
    if early is not None:
        return early, None
    text = kb.read(document.document_id)
    return admit(document, text), text


def count_by_reason(decisions: list[Admitted | Excluded]) -> dict[str, int]:
    """How many documents each exclusion reason excluded, in the order of the table (a reason that excluded none is left out)."""
    reasons = [decision.reason for decision in decisions if isinstance(decision, Excluded)]
    counts = {reason: reasons.count(reason) for reason in REASONS}
    return {reason: count for reason, count in counts.items() if count}
