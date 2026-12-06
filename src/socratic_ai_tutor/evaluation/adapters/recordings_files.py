"""A recordings store in files: `<directory>/<request hash>.json` holds one recorded reply (specs/007-evaluation T031).

Written once and never rewritten: a recording that exists is the answer, so a changed prompt is a different hash and a new file. The
files hold the model's replies to synthetic scenarios only; the hash is the file's name, so nothing in a name is a learner's word.
"""

from __future__ import annotations

import json
from pathlib import Path

from socratic_ai_tutor.evaluation.application.ports import ModelReply
from socratic_ai_tutor.evaluation.application.recordings import Recording
from socratic_ai_tutor.evaluation.domain.canonical import canonical_json


class FileRecordings:
    def __init__(self, directory: Path) -> None:
        self._directory = directory

    def get(self, key: str) -> Recording | None:
        path = self._directory / f"{key}.json"
        if not path.is_file():
            return None
        body = json.loads(path.read_text(encoding="utf-8"))
        return Recording(key, ModelReply(body["structured"], body["model"]))

    def put(self, recording: Recording) -> None:
        self._directory.mkdir(parents=True, exist_ok=True)
        path = self._directory / f"{recording.key}.json"
        if not path.exists():
            body = {"structured": dict(recording.reply.structured), "model": recording.reply.model}
            path.write_text(canonical_json(body), encoding="utf-8")
