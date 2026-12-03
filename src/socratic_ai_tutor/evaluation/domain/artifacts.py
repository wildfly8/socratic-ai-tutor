"""Versioned artifacts: the scenario suite, the rubric and a judge configuration (specs/007-evaluation EVL-I1).

One aggregate for all three kinds, because their rule is one rule: a version is a `Draft` until it is `Frozen`, `Freeze` sets
`frozen_hash := sha256(canonical content)` once, and nothing edits a frozen version, so a version that a run references (a run
pins only frozen versions, `run.EvaluationRun.create`) never changes. A change is a `fork`: a new `Draft` version.

Pure: no I/O, no clock, no randomness. The content is kept as its canonical JSON text, so equality of contents and equality of
hashes are the same question.
"""

from __future__ import annotations

import json
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from enum import StrEnum
from typing import Any

from socratic_ai_tutor.shared.ids import require_id
from socratic_ai_tutor.shared.result import Rejection

from .canonical import canonical_json, is_json, sha256_hex
from .events import Decision, Event

MAX_CONTENT_CHARS = 2_000_000


class ArtifactKind(StrEnum):
    SUITE = "suite"
    RUBRIC = "rubric"
    JUDGE_CONFIG = "judge_config"


class ArtifactStatus(StrEnum):
    DRAFT = "Draft"
    FROZEN = "Frozen"


@dataclass(frozen=True, order=True)
class ArtifactRef:
    kind: ArtifactKind
    artifact_id: str
    version: int

    def __post_init__(self) -> None:
        if not isinstance(self.kind, ArtifactKind):
            raise ValueError("an artifact has a kind")
        require_id(self.artifact_id, "an artifact id")
        if isinstance(self.version, bool) or not isinstance(self.version, int) or self.version < 1:
            raise ValueError("a version is a positive integer")

    @property
    def stream_id(self) -> str:
        return f"{self.kind.value}:{self.artifact_id}:{self.version}"

    def to_data(self) -> dict[str, Any]:
        return {"kind": self.kind.value, "artifact_id": self.artifact_id, "version": self.version}

    @classmethod
    def from_data(cls, data: Mapping[str, Any]) -> ArtifactRef:
        return cls(ArtifactKind(data["kind"]), data["artifact_id"], data["version"])


@dataclass(frozen=True)
class Edit:
    content: Any


@dataclass(frozen=True)
class Freeze:
    pass


def _content_problem(content: Any) -> Rejection | None:
    if not is_json(content):
        return Rejection("not_json", "the content is plain JSON")
    if len(canonical_json(content)) > MAX_CONTENT_CHARS:
        return Rejection("too_large", "the content is at most 2,000,000 characters")
    return None


@dataclass(frozen=True)
class Artifact:
    ref: ArtifactRef
    status: ArtifactStatus
    content: str  # canonical JSON text
    frozen_hash: str | None = None
    forked_from: int | None = None  # the version this one was forked from

    @property
    def value(self) -> Any:
        return json.loads(self.content)

    # --- commands ---------------------------------------------------------------------------------------------------

    @staticmethod
    def draft(ref: ArtifactRef, content: Any, forked_from: int | None = None) -> Decision:
        problem = _content_problem(content)
        if problem is not None:
            return problem
        return (Event("ArtifactDrafted", {**ref.to_data(), "content": content, "forked_from": forked_from}),)

    def decide(self, command: Edit | Freeze) -> Decision:
        if isinstance(command, Edit):
            if self.status is ArtifactStatus.FROZEN:
                return Rejection("frozen", "a frozen version is never edited; fork a new draft")
            problem = _content_problem(command.content)
            if problem is not None:
                return problem
            return (Event("ArtifactEdited", {"content": command.content}),)
        if self.status is ArtifactStatus.FROZEN:
            return ()  # freezing is idempotent
        return (Event("ArtifactFrozen", {"hash": sha256_hex(self.content)}),)

    def fork(self, version: int) -> Decision:
        """The events that start the new draft version (they belong to the new version's stream)."""
        if isinstance(version, bool) or not isinstance(version, int) or version <= self.ref.version:
            return Rejection("not_later", "a fork is a later version")
        return Artifact.draft(ArtifactRef(self.ref.kind, self.ref.artifact_id, version), self.value, self.ref.version)

    # --- events -----------------------------------------------------------------------------------------------------

    def evolve(self, event: Event) -> Artifact:
        if event.type == "ArtifactEdited":
            return Artifact(self.ref, self.status, canonical_json(event.data["content"]), self.frozen_hash, self.forked_from)
        if event.type == "ArtifactFrozen":
            if event.data["hash"] != sha256_hex(self.content):
                raise ValueError("the frozen hash is not the hash of the content: the log is corrupt")
            return Artifact(self.ref, ArtifactStatus.FROZEN, self.content, event.data["hash"], self.forked_from)
        raise ValueError("an artifact log holds drafts, edits and freezes")

    @classmethod
    def rehydrate(cls, events: Sequence[Event]) -> Artifact | None:
        """The state a log leads to; `None` for an empty log."""
        state: Artifact | None = None
        for event in events:
            if state is None:
                if event.type != "ArtifactDrafted":
                    raise ValueError("an artifact log starts with its draft")
                state = cls(ArtifactRef.from_data(event.data), ArtifactStatus.DRAFT, canonical_json(event.data["content"]),
                            None, event.data["forked_from"])
            else:
                state = state.evolve(event)
        return state
