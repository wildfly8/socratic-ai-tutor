"""The `KnowledgeBase` over `content/kb/`: the owner's exported essays (specs/003-curriculum contracts/knowledge-base-importer.md §2,
CUR-D30).

The owner (or a script the owner runs, CUR-Q13) exports the knowledge base's files into `content/kb/` as markdown. Each file begins with a
front-matter block that the export writes:

    ---
    kb_file_id: "<the knowledge-base file id>"
    kb_name: "validity-and-truth.md"
    kb_modified_time: "2026-11-02T18:04:00Z"
    ---
    <the essay's markdown body>

The block may hold other keys (a title, a summary, tags: the export merges the file's own front matter into one block): the three above are
read, anything else is ignored, and the whole block is removed from the body. `document_id` is `kb_file_id`, `name` is `kb_name`,
`modified_at` is `kb_modified_time` (UTC) and `folder` is the path of the file below the root. A markdown file without a well-formed
block, or whose `kb_file_id` another file already holds, is listed with an id derived from its path and `read` gives
`KbFailure("no_provenance")`.

The **content hash** is the SHA-256 of the body after front matter, with newlines made LF and the text NFC and nothing else changed, so that
it is the same on every platform and unchanged by the front matter. A symbolic link (a file or a directory), a file outside the root, an
unreadable file and a file larger than `max_bytes` are failures, never reads. This adapter is the only code that touches the directory; no
failure names the file's content.
"""

from __future__ import annotations

import os
import re
import unicodedata
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path

from ..application.ports import KbDocument, KbFailure, KbReason, KbText
from ..domain.canonical import HASH_PREFIX, sha256_hex

HEADER_BYTES = 65536  # how much of a file is read to find its front matter when it is only listed
DEFAULT_MAX_BYTES = 2_000_000
_KEY = re.compile(r"(kb_file_id|kb_name|kb_modified_time)[ \t]*:[ \t]*(.*)")


@dataclass(frozen=True)
class FrontMatter:
    file_id: str
    name: str
    modified_at: datetime


def normalize_newlines(text: str) -> str:
    """CRLF and a lone CR become LF."""
    return text.replace("\r\n", "\n").replace("\r", "\n")


def _scalar(raw: str) -> str:
    """A front-matter value as text: a quoted string without its quotes, a plain one without a trailing comment."""
    value = raw.strip()
    if len(value) >= 2 and value[0] == value[-1] and value[0] in "\"'":
        inner = value[1:-1]
        return inner.replace('\\"', '"').replace("\\\\", "\\") if value[0] == '"' else inner.replace("''", "'")
    return re.sub(r"[ \t]+#.*$", "", value).strip()


def _time(value: str) -> datetime | None:
    """An ISO 8601 time with an offset, as UTC; a time without an offset is malformed."""
    try:
        parsed = datetime.fromisoformat(value)
    except ValueError:
        return None
    return parsed.astimezone(UTC) if parsed.tzinfo is not None and parsed.utcoffset() is not None else None


def split_front_matter(text: str) -> tuple[FrontMatter | None, str]:
    """`(front matter, body)` of an exported file. The front matter is None when the file has no well-formed block with the three
    keys; the body is then the whole text. Newlines are made LF first; a leading byte-order mark is ignored."""
    text = normalize_newlines(text.removeprefix("﻿"))
    if not text.startswith("---\n"):
        return None, text
    lines = text.split("\n")
    for index in range(1, len(lines)):
        if lines[index].rstrip() in ("---", "..."):
            body = "\n".join(lines[index + 1:])
            found: dict[str, str] = {}
            for line in lines[1:index]:
                match = _KEY.fullmatch(line)
                if match is not None and match[1] not in found:
                    found[match[1]] = _scalar(match[2])
            modified = _time(found.get("kb_modified_time", ""))
            file_id, name = found.get("kb_file_id", ""), found.get("kb_name", "")
            if not file_id or not name or modified is None:
                return None, body
            return FrontMatter(file_id, name, modified), body
    return None, text


def body_hash(body: str) -> str:
    """The content hash of an essay's body (LF newlines, NFC): `sha256:` and 64 hexadecimal digits."""
    return HASH_PREFIX + sha256_hex(unicodedata.normalize("NFC", normalize_newlines(body)))


@dataclass(frozen=True)
class _Entry:
    document: KbDocument
    path: Path
    failure: KbReason | None  # what reading it gives, when it is not an essay's text


class KbDirectory:
    """A read-only view of an export directory. Every call scans the directory again, so the view is never stale."""

    def __init__(self, root: Path, *, max_bytes: int = DEFAULT_MAX_BYTES) -> None:
        if max_bytes < 1:
            raise ValueError("max_bytes is positive")
        self._root = Path(root)
        self._max_bytes = max_bytes

    # --- the port -----------------------------------------------------------------------------------------------------------

    def documents(self) -> Sequence[KbDocument]:
        return [entry.document for entry in self._entries()]

    def read(self, document_id: str) -> KbText | KbFailure:
        entry = next((entry for entry in self._entries() if entry.document.document_id == document_id), None)
        if entry is None:
            return KbFailure(document_id, "not_found")
        if entry.failure is not None:
            return KbFailure(document_id, entry.failure)
        try:
            raw = entry.path.read_bytes()
            text = raw.decode("utf-8")
        except (OSError, UnicodeDecodeError):
            return KbFailure(document_id, "unreadable")
        front, body = split_front_matter(text)
        if front is None:
            return KbFailure(document_id, "no_provenance")
        body = unicodedata.normalize("NFC", body)
        return KbText(entry.document, body, body_hash(body))

    # --- the scan -----------------------------------------------------------------------------------------------------------

    def _entries(self) -> list[_Entry]:
        root = self._root
        if not root.is_dir():
            return []
        found: list[_Entry] = []
        seen: set[str] = set()
        for here, directories, files in os.walk(root, followlinks=False):
            directories.sort()
            base = Path(here)
            folder = base.relative_to(root).parts
            for name in sorted(files + [d for d in directories if (base / d).is_symlink()]):
                entry = self._entry(base / name, folder, seen)
                found.append(entry)
                seen.add(entry.document.document_id)
            directories[:] = [d for d in directories if not (base / d).is_symlink()]
        return found

    def _entry(self, path: Path, folder: tuple[str, ...], seen: set[str]) -> _Entry:
        relative = "/".join((*folder, path.name))
        derived = f"path:{relative}"
        try:
            status = path.lstat()
            modified = datetime.fromtimestamp(status.st_mtime, UTC)
        except OSError:
            return _Entry(KbDocument(derived, path.name, datetime.fromtimestamp(0, UTC), folder), path, "unreadable")
        plain = KbDocument(derived, path.name, modified, folder)
        if path.is_symlink() or not path.is_file() or not self._inside(path):
            return _Entry(plain, path, "unreadable")
        if not path.name.lower().endswith(".md"):
            return _Entry(plain, path, None)
        try:
            with path.open("rb") as handle:
                head = handle.read(HEADER_BYTES).decode("utf-8", "ignore")
        except OSError:
            return _Entry(plain, path, "unreadable")
        front, _ = split_front_matter(head)
        if front is None or front.file_id in seen:
            return _Entry(plain, path, "too_large" if status.st_size > self._max_bytes else "no_provenance")
        failure: KbReason | None = "too_large" if status.st_size > self._max_bytes else None
        return _Entry(KbDocument(front.file_id, front.name, front.modified_at, folder), path, failure)

    def _inside(self, path: Path) -> bool:
        try:
            return path.resolve().is_relative_to(self._root.resolve())
        except (OSError, RuntimeError):
            return False
