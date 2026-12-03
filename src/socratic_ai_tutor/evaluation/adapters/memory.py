"""In-memory stores with the semantics of the PostgreSQL ones (optimistic versions, append-only), for tests and the mutation runs.

They do the work the database's primary key does: an append names the version it was decided on and loses if the stream moved.
`await_before_append` lets a test make two writers interleave between their read and their write, which is where a race lives.
"""

from __future__ import annotations

from collections.abc import Awaitable, Callable, Sequence
from datetime import datetime
from typing import Any

from socratic_ai_tutor.evaluation.application.ports import STREAM_KINDS, StreamId, VerdictConflict, VersionConflict
from socratic_ai_tutor.evaluation.domain.events import Event
from socratic_ai_tutor.evaluation.domain.release import SignedVerdict


class InMemoryEventStore:
    def __init__(self, before_append: Callable[[StreamId], Awaitable[None]] | None = None) -> None:
        self._streams: dict[tuple[str, str], list[tuple[Event, datetime]]] = {}
        self._before_append = before_append

    async def load(self, stream: StreamId) -> tuple[tuple[Event, ...], int]:
        entries = self._streams.get((stream.kind, stream.id), [])
        return tuple(event for event, _ in entries), len(entries)

    async def append(self, stream: StreamId, expected_version: int, events: Sequence[Event], at: datetime) -> None:
        if stream.kind not in STREAM_KINDS:
            raise ValueError("a stream has a known kind")
        if self._before_append is not None:
            await self._before_append(stream)
        entries = self._streams.setdefault((stream.kind, stream.id), [])
        if len(entries) != expected_version:
            raise VersionConflict("the stream moved")
        entries.extend((event, at) for event in events)

    async def stream_ids(self, kind: str) -> tuple[str, ...]:
        return tuple(sorted(stream_id for k, stream_id in self._streams if k == kind))


class InMemoryVerdictStore:
    def __init__(self) -> None:
        self._verdicts: dict[str, SignedVerdict] = {}

    async def publish(self, signed: SignedVerdict) -> None:
        known = self._verdicts.get(signed.verdict.run_id)
        if known is not None and known != signed:
            raise VerdictConflict("a run has one verdict")
        self._verdicts[signed.verdict.run_id] = signed

    async def for_digest(self, digest: str) -> tuple[SignedVerdict, ...]:
        return tuple(sv for _, sv in sorted(self._verdicts.items()) if sv.verdict.build_digest == digest)


class InMemoryRecordings:
    """A recordings store in a dictionary (`application.recordings.RecordingStore`)."""

    def __init__(self) -> None:
        self.recordings: dict[str, Any] = {}

    def get(self, key: str) -> Any:
        return self.recordings.get(key)

    def put(self, recording: Any) -> None:
        self.recordings[recording.key] = recording
