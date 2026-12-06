"""Ports of the evaluation context: the stores, and the neighbours it drives (specs/007-evaluation plan.md).

* `EventStore`: the append-only change log of every aggregate (invariants.md, "Standard rehydration"), with optimistic
  concurrency: an append names the version it was decided on, and loses when another writer got there first.
* `VerdictStore`: the signed verdicts the deploy job reads by digest (EVL-P1 S1).
* The neighbours not built yet: `TutoringHarness` (`001-tutoring`'s turn graph through its test ports), `ModelPort` (the model
  gateway of `009-platform`), `LearnerVoice` and the gateway rig (`006-voice`), `PartnerAdapter` (a speech or vision partner behind
  its anti-corruption layer). Each is a Protocol here, with a scripted fake in the tests; the wiring to the real service is the
  integration step (specs/007-evaluation plan.md, "As built").

Every call that leaves the process has a typed failure, never an escaping exception.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import datetime
from typing import Any, Protocol

from socratic_ai_tutor.evaluation.domain.events import Event
from socratic_ai_tutor.evaluation.domain.release import SignedVerdict
from socratic_ai_tutor.evaluation.domain.session_log import SpokenUtterance

STREAM_KINDS = ("artifact", "run", "calibration", "review_batch", "benchmark")


@dataclass(frozen=True)
class StreamId:
    kind: str  # one of STREAM_KINDS
    id: str


class VersionConflict(Exception):
    """An append was decided on a version that another writer has moved past. The caller reloads and decides again."""


class VerdictConflict(Exception):
    """A different verdict is already stored for the run (a run has one)."""


class EventStore(Protocol):
    async def load(self, stream: StreamId) -> tuple[tuple[Event, ...], int]:
        """The stream's events in order and its version (their number); an unknown stream is `((), 0)`."""

    async def append(self, stream: StreamId, expected_version: int, events: Sequence[Event], at: datetime) -> None:
        """Append `events` after `expected_version`; raises `VersionConflict` if the stream is no longer at that version."""

    async def stream_ids(self, kind: str) -> tuple[str, ...]:
        """The ids of the streams of a kind, sorted."""


class VerdictStore(Protocol):
    async def publish(self, signed: SignedVerdict) -> None:
        """Store the verdict of a run once; the same verdict again is a no-op, a different one raises `VerdictConflict`."""

    async def for_digest(self, digest: str) -> tuple[SignedVerdict, ...]:
        """Every verdict of exactly this build digest (EVL-P1 S1)."""


# --- the neighbours ---------------------------------------------------------------------------------------------------


@dataclass(frozen=True)
class ModelRequest:
    """One call to a model through the gateway. `route` names what it is for (`judge`, `simulator`); the request is hashed for
    the recordings store (T1), so everything that changes the answer is in it."""

    route: str
    model: str
    system: str
    user: str
    schema: str  # the name of the structured output the answer must have
    effort: str | None = None


@dataclass(frozen=True)
class ModelReply:
    structured: Mapping[str, Any]
    model: str  # the model that actually answered: the configuration actually used (EVL-I4 S1)


@dataclass(frozen=True)
class ModelFailure:
    kind: str  # timeout, refusal, invalid, recording_missing, rejected (a defect of the caller), unavailable


class ModelPort(Protocol):
    async def complete(self, request: ModelRequest) -> ModelReply | ModelFailure: ...


@dataclass(frozen=True)
class Audit:
    """The answer of an invariant's own checker, for the invariants of other contexts: whether it holds over this run."""

    holds: bool
    detail: str = ""  # a short code, never text of the lesson

__all__ = [
    "STREAM_KINDS", "Audit", "EventStore", "ModelFailure", "ModelPort", "ModelReply", "ModelRequest", "SpokenUtterance", "StreamId",
    "VerdictConflict", "VerdictStore", "VersionConflict",
]
