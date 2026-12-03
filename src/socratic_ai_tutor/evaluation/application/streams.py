"""Running a command on an event-sourced aggregate over an `EventStore`: load, rehydrate, decide, append, retry on a lost race.

The decision is made on the state rehydrated at the version just read and appended with that version as the expected one, so two
writers never both decide on the same state: the loser gets `VersionConflict`, reloads, and decides again (usually to be refused,
as a second verdict is). Nothing here raises for a business rule: a refusal is a `Rejection`.
"""

from __future__ import annotations

from collections.abc import Callable, Sequence
from datetime import datetime
from typing import TypeVar

from socratic_ai_tutor.evaluation.domain.events import Decision, Event
from socratic_ai_tutor.shared.result import Rejection

from .ports import EventStore, StreamId, VersionConflict

S = TypeVar("S")
ATTEMPTS = 5


async def create_stream(store: EventStore, stream: StreamId, events: Sequence[Event], at: datetime) -> tuple[Event, ...] | Rejection:
    """Start a stream with its first events; refused if the stream already exists (a version or a run is created once)."""
    try:
        await store.append(stream, 0, events, at)
    except VersionConflict:
        return Rejection("exists", "the stream already exists")
    return tuple(events)


async def run_command(store: EventStore, stream: StreamId, rehydrate: Callable[[Sequence[Event]], S | None],
                      decide: Callable[[S], Decision], at: datetime) -> tuple[Event, ...] | Rejection:
    """Decide a command on the stream's current state and append its events; `()` means accepted with nothing to do."""
    for _ in range(ATTEMPTS):
        events, version = await store.load(stream)
        state = rehydrate(events)
        if state is None:
            return Rejection("unknown_stream", "there is no such stream")
        decision = decide(state)
        if isinstance(decision, Rejection) or not decision:
            return decision
        try:
            await store.append(stream, version, decision, at)
        except VersionConflict:
            continue
        return decision
    return Rejection("conflict", "another writer kept changing the stream")
