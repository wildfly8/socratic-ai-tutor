"""Running a command on an aggregate over an `EventStore` (specs/007-evaluation plan.md): the time of an append reaches the store."""

from __future__ import annotations

import asyncio
from collections.abc import Sequence
from datetime import UTC, datetime

from socratic_ai_tutor.evaluation.application.ports import StreamId, VersionConflict
from socratic_ai_tutor.evaluation.application.streams import ATTEMPTS, create_stream, run_command
from socratic_ai_tutor.evaluation.domain.events import Event
from socratic_ai_tutor.shared.result import Rejection

AT = datetime(2027, 2, 1, 9, 30, tzinfo=UTC)
STREAM = StreamId("artifact", "suite:mvp:1")


class Spy:
    """A store that keeps what it was asked: the stream, the version the writer decided on, the events and the time."""

    def __init__(self, conflicts: int = 0) -> None:
        self.appended: list[tuple[StreamId, int, tuple[Event, ...], datetime]] = []
        self.conflicts, self.events = conflicts, [Event("ArtifactDrafted", {"n": 1})]

    async def load(self, stream: StreamId) -> tuple[tuple[Event, ...], int]:
        return tuple(self.events), len(self.events)

    async def append(self, stream: StreamId, expected_version: int, events: Sequence[Event], at: datetime) -> None:
        if self.conflicts:
            self.conflicts -= 1
            raise VersionConflict("the stream moved")
        self.appended.append((stream, expected_version, tuple(events), at))

    async def stream_ids(self, kind: str) -> tuple[str, ...]:
        return ()


def test_a_stream_is_started_at_version_zero_with_its_events_and_the_time_it_is_given() -> None:
    store = Spy()
    events = [Event("ArtifactDrafted", {"n": 2})]
    assert asyncio.run(create_stream(store, STREAM, events, AT)) == tuple(events)  # type: ignore[arg-type]
    assert store.appended == [(STREAM, 0, tuple(events), AT)]


def test_a_stream_that_is_already_there_is_not_started_again() -> None:
    class Taken(Spy):
        async def append(self, stream, expected_version, events, at) -> None:  # type: ignore[no-untyped-def]
            raise VersionConflict("exists")

    assert asyncio.run(create_stream(Taken(), STREAM, [Event("ArtifactDrafted", {})], AT)) == Rejection("exists", "the stream already exists")  # type: ignore[arg-type]


def test_a_command_is_decided_on_the_version_just_read_and_appended_with_the_time_it_is_given() -> None:
    store = Spy()
    decided = asyncio.run(run_command(store, STREAM, lambda events: len(events), lambda state: (Event("ArtifactFrozen", {"hash": str(state)}),), AT))  # type: ignore[arg-type]
    assert decided == (Event("ArtifactFrozen", {"hash": "1"}),)
    assert store.appended == [(STREAM, 1, (Event("ArtifactFrozen", {"hash": "1"}),), AT)]


def test_a_command_that_lost_a_race_is_decided_again_and_gives_up_after_its_attempts() -> None:
    store = Spy(conflicts=ATTEMPTS - 1)
    done = asyncio.run(run_command(store, STREAM, lambda events: len(events), lambda state: (Event("ArtifactFrozen", {}),), AT))  # type: ignore[arg-type]
    assert done == (Event("ArtifactFrozen", {}),) and len(store.appended) == 1
    hopeless = Spy(conflicts=ATTEMPTS)
    assert asyncio.run(run_command(hopeless, STREAM, lambda events: len(events), lambda state: (Event("ArtifactFrozen", {}),), AT)) == Rejection(  # type: ignore[arg-type]
        "conflict", "another writer kept changing the stream") and hopeless.appended == []


def test_a_command_with_nothing_to_do_or_a_refusal_appends_nothing_and_an_unknown_stream_is_refused() -> None:
    store = Spy()
    assert asyncio.run(run_command(store, STREAM, lambda events: len(events), lambda state: (), AT)) == ()  # type: ignore[arg-type]
    refusal = Rejection("frozen", "a frozen version is never edited; fork a new draft")
    assert asyncio.run(run_command(store, STREAM, lambda events: len(events), lambda state: refusal, AT)) == refusal  # type: ignore[arg-type]
    assert store.appended == []
    assert asyncio.run(run_command(store, STREAM, lambda events: None, lambda state: (), AT)) == Rejection(  # type: ignore[arg-type]
        "unknown_stream", "there is no such stream")
