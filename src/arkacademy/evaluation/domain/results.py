"""The values an evaluation run holds: attempts, scores and pins (specs/007-evaluation invariants.md, "The model").

An attempt's result keeps the outcome of every hard assertion (never a rate), the soft metrics the runner computed, the id of
the transcript, and the digest of the event log (EVL-P2). It holds no text of the lesson: a failure is described by a short
code and the *shape* of the log around it (`5:MoveCommitted:Hint`), so a run report can be shared without a child's words.
"""

from __future__ import annotations

import math
import re
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any

from .artifacts import ArtifactRef
from .capability import RoomFacts

CRITERION_SCORE = re.compile(r"rubric\.[1-5]")
JUDGE_METRIC = re.compile(r"judge\.[a-z][a-z0-9_]*")


@dataclass(frozen=True)
class HardOutcome:
    assertion: str  # an invariant id (`TUT-I5`) or a scenario predicate name
    passed: bool
    detail: str = ""  # a short code, never text of the lesson

    def to_data(self) -> dict[str, Any]:
        return {"assertion": self.assertion, "passed": self.passed, "detail": self.detail}

    @classmethod
    def from_data(cls, data: Mapping[str, Any]) -> HardOutcome:
        return cls(data["assertion"], data["passed"], data["detail"])


@dataclass(frozen=True)
class AttemptResult:
    hard: tuple[HardOutcome, ...]
    soft: tuple[tuple[str, float], ...]  # metric -> value, sorted by metric
    transcript_ref: str  # the session the transcript belongs to; empty for an attempt that never started one
    log_digest: str  # SHA-256 of the canonical event log (EVL-P2)
    checkpoint_id: str | None = None  # where to replay a failure from
    excerpt: tuple[str, ...] = ()  # the shape of the log around a failure: `position:Type:detail`

    def to_data(self) -> dict[str, Any]:
        return {"hard": [h.to_data() for h in self.hard], "soft": [[m, v] for m, v in self.soft],
                "transcript_ref": self.transcript_ref, "log_digest": self.log_digest, "checkpoint_id": self.checkpoint_id,
                "excerpt": list(self.excerpt)}

    @classmethod
    def from_data(cls, data: Mapping[str, Any]) -> AttemptResult:
        return cls(tuple(HardOutcome.from_data(h) for h in data["hard"]), tuple((m, float(v)) for m, v in data["soft"]),
                   data["transcript_ref"], data["log_digest"], data["checkpoint_id"], tuple(data["excerpt"]))


def is_finite(value: object) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value)


@dataclass(frozen=True)
class Score:
    """A rubric score (`rubric.1` to `rubric.5`, 1 to 4) or a judged yes-or-no (`judge.<metric>`, 0 or 1) of one transcript.
    A judge's score carries the hash of the configuration that produced it (EVL-I4 S1); an educator's carries the reviewer."""

    transcript_ref: str
    name: str
    value: float
    source: str  # `judge` or `educator`
    config_hash: str | None = None
    reviewer: str | None = None

    def to_data(self) -> dict[str, Any]:
        return {"transcript_ref": self.transcript_ref, "name": self.name, "value": self.value, "source": self.source,
                "config_hash": self.config_hash, "reviewer": self.reviewer}

    @classmethod
    def from_data(cls, data: Mapping[str, Any]) -> Score:
        return cls(data["transcript_ref"], data["name"], float(data["value"]), data["source"], data["config_hash"], data["reviewer"])


@dataclass(frozen=True)
class Pin:
    """A frozen version a run references, with the hash it was frozen under."""

    ref: ArtifactRef
    hash: str

    def to_data(self) -> dict[str, Any]:
        return {"ref": self.ref.to_data(), "hash": self.hash}

    @classmethod
    def from_data(cls, data: Mapping[str, Any]) -> Pin:
        return cls(ArtifactRef.from_data(data["ref"]), data["hash"])


@dataclass(frozen=True)
class CapabilityRequirement:
    """A partner capability on the build's child path, and the configuration the build deploys (EVL-I3 S4)."""

    capability: str
    vendor: str
    cfg: str
    room: RoomFacts | None = None  # the room a group capability is deployed in (EVL-I6 S6.5); none for a capability with no room

    def to_data(self) -> dict[str, Any]:
        base = {"capability": self.capability, "vendor": self.vendor, "cfg": self.cfg}
        return base if self.room is None else {**base, "room": self.room.to_data()}

    @classmethod
    def from_data(cls, data: Mapping[str, Any]) -> CapabilityRequirement:
        room = data.get("room")
        return cls(data["capability"], data["vendor"], data["cfg"], None if room is None else RoomFacts.from_data(room))


@dataclass(frozen=True)
class CapabilityPin:
    """The benchmark a run relies on for one capability, with the dataset and definition it was frozen under (EVL-I6 S6.2)."""

    capability: str
    benchmark_id: str
    dataset_hash: str
    definition_hash: str

    def to_data(self) -> dict[str, Any]:
        return {"capability": self.capability, "benchmark_id": self.benchmark_id, "dataset_hash": self.dataset_hash,
                "definition_hash": self.definition_hash}

    @classmethod
    def from_data(cls, data: Mapping[str, Any]) -> CapabilityPin:
        return cls(data["capability"], data["benchmark_id"], data["dataset_hash"], data["definition_hash"])


@dataclass(frozen=True)
class Pins:
    build_digest: str
    suite: Pin
    rubric: Pin
    judges: tuple[Pin, ...]
    capabilities: tuple[CapabilityPin, ...]

    def to_data(self) -> dict[str, Any]:
        return {"build_digest": self.build_digest, "suite": self.suite.to_data(), "rubric": self.rubric.to_data(),
                "judges": [j.to_data() for j in self.judges], "capabilities": [c.to_data() for c in self.capabilities]}

    @classmethod
    def from_data(cls, data: Mapping[str, Any]) -> Pins:
        return cls(data["build_digest"], Pin.from_data(data["suite"]), Pin.from_data(data["rubric"]),
                   tuple(Pin.from_data(j) for j in data["judges"]),
                   tuple(CapabilityPin.from_data(c) for c in data["capabilities"]))
