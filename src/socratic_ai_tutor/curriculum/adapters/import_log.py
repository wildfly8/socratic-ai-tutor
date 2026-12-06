"""The import records in a JSON-lines file (specs/003-curriculum data-model.md §10, contracts/knowledge-base-importer.md §6).

A stand-in for the table of the PostgreSQL adapter (T038) that lets the drafting command be idempotent across runs: one line per document
the importer considered, with ids, names, times, hashes and codes. It never holds an essay's text or a learner's data.
"""

from __future__ import annotations

import json
from datetime import datetime
from pathlib import Path

from ..application.ports import ImportRecord


def _line(record: ImportRecord) -> str:
    return json.dumps({
        "document_id": record.document_id, "name": record.name, "modified_at": record.modified_at.isoformat(),
        "content_hash": record.content_hash, "admission": record.admission, "reason": record.reason, "inquiry_id": record.inquiry_id,
        "prompt_version": record.prompt_version, "at": record.at.isoformat(),
    }, sort_keys=True, ensure_ascii=False)


def _record(line: str) -> ImportRecord:
    raw = json.loads(line)
    if raw["admission"] not in ("admitted", "excluded"):
        raise ValueError("an import record is admitted or excluded")
    return ImportRecord(
        raw["document_id"], raw["name"], datetime.fromisoformat(raw["modified_at"]), raw["content_hash"], raw["admission"], raw["reason"],
        raw["inquiry_id"], raw["prompt_version"], datetime.fromisoformat(raw["at"]),
    )


class JsonlImportLog:
    def __init__(self, path: Path) -> None:
        self._path = Path(path)

    def record(self, record: ImportRecord) -> None:
        self._path.parent.mkdir(parents=True, exist_ok=True)
        with self._path.open("a", encoding="utf-8", newline="\n") as handle:
            handle.write(_line(record) + "\n")

    def records(self) -> list[ImportRecord]:
        if not self._path.is_file():
            return []
        found = []
        for number, line in enumerate(self._path.read_text(encoding="utf-8").splitlines(), start=1):
            if not line.strip():
                continue
            try:
                found.append(_record(line))
            except (ValueError, KeyError, TypeError):
                raise ValueError(f"{self._path.name}: line {number} is not an import record") from None
        return found
