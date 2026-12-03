"""Recordings of model calls on disk, for record and replay (specs/009-platform FR-PLT-5, T012; `007` EVL-P2).

One JSON file per recording, named by the hash of its request (`<hash>.json`); the file holds the model's text and numbers, or the kind
of a failure, and no prompt (`domain.recording`). Recording is for development and CI with synthetic data: `recording_allowed` is false
in staging and the pilot, and the sink refuses to be built there (a production prompt and completion are never exported, constitution
VIII). Replay needs no key and no network.
"""

from __future__ import annotations

import json
import os
from collections.abc import Mapping
from pathlib import Path

from socratic_ai_tutor.platform.domain.production import environment_of
from socratic_ai_tutor.platform.domain.recording import Recording, recording_from_dict, recording_to_dict

__all__ = ["JsonRecordings", "RecordingRefused", "load_recordings", "recording_allowed"]


class RecordingRefused(Exception):
    """Recording was asked for in staging or the pilot."""


def recording_allowed(environ: Mapping[str, str] | None = None) -> bool:
    return not environment_of(os.environ if environ is None else environ).is_production


class JsonRecordings:
    """A `RecordingSink` that writes `<hash>.json` files into a directory."""

    def __init__(self, directory: Path, environ: Mapping[str, str] | None = None) -> None:
        if not recording_allowed(environ):
            raise RecordingRefused("model calls are not recorded in staging or the pilot")
        self._directory = directory

    def save(self, recording: Recording) -> None:
        self._directory.mkdir(parents=True, exist_ok=True)
        text = json.dumps(recording_to_dict(recording), indent=2, sort_keys=True, ensure_ascii=False) + "\n"
        (self._directory / f"{recording.request_hash}.json").write_text(text, encoding="utf-8")


def load_recordings(directory: Path) -> dict[str, Recording]:
    """Every `*.json` recording of a directory by request hash. A file that is not a recording raises `ValueError` naming the file."""
    found: dict[str, Recording] = {}
    for path in sorted(directory.glob("*.json")):
        try:
            recording = recording_from_dict(json.loads(path.read_text(encoding="utf-8")))
        except ValueError as error:
            raise ValueError(f"{path.name} is not a model recording") from error
        if path.stem != recording.request_hash:
            raise ValueError(f"{path.name} is not named by the hash of its request")
        found[recording.request_hash] = recording
    return found
