"""The recordings store of the deterministic tiers (specs/007-evaluation T031, EVL-D9; FR-PLT-5 "record and replay for T1").

At T1 the lesson's models answer from recordings keyed by the hash of the request, so a scenario replays byte for byte (EVL-P2 S1). A
`RecordingModelPort` serves a recorded reply whenever one exists, and otherwise either asks the live model once and records the answer
(record mode: the port has an `inner`) or reports a typed `recording_missing` failure (replay mode: no live model at all; a miss is never
a silent live call). A failure of the live model is passed on and never recorded: a recording is a reply the model gave.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Protocol

from socratic_ai_tutor.evaluation.domain.canonical import content_hash

from .ports import ModelFailure, ModelPort, ModelReply, ModelRequest


def request_hash(request: ModelRequest) -> str:
    """The key of a request: everything that can change the answer, so equal requests share a recording and no other does."""
    return content_hash({"route": request.route, "model": request.model, "system": request.system, "user": request.user,
                         "schema": request.schema, "effort": request.effort})


@dataclass(frozen=True)
class Recording:
    key: str
    reply: ModelReply


class RecordingStore(Protocol):
    def get(self, key: str) -> Recording | None: ...

    def put(self, recording: Recording) -> None: ...


class RecordingModelPort:
    def __init__(self, store: RecordingStore, inner: ModelPort | None = None) -> None:
        self._store, self._inner = store, inner

    async def complete(self, request: ModelRequest) -> ModelReply | ModelFailure:
        key = request_hash(request)
        recorded = self._store.get(key)
        if recorded is not None:
            return recorded.reply
        if self._inner is None:
            return ModelFailure("recording_missing")
        reply = await self._inner.complete(request)
        if isinstance(reply, ModelReply):
            self._store.put(Recording(key, reply))
        return reply
