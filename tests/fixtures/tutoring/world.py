"""Helpers for the tests that run the real application over `TutoringWorld` (specs/001-tutoring part B): a child's utterance, a short name
for each event of a lesson, and a lesson that has started and waits for the child. Synthetic words only."""

from __future__ import annotations

import asyncio
from collections.abc import Sequence

from socratic_ai_tutor.shared.childdata import RedactedText
from socratic_ai_tutor.shared.scope import LearnerScope
from socratic_ai_tutor.tutoring.application.matching import AsrHypothesis
from socratic_ai_tutor.tutoring.application.runner import ChildUtterance, TurnRunner
from socratic_ai_tutor.tutoring.application.stored import StoredEvent
from socratic_ai_tutor.tutoring.domain import (
    MoveCommitted,
    QuestionResolved,
    ResponseRecorded,
    SessionClosed,
    SessionPaused,
    SessionResumed,
    SessionStarted,
)
from socratic_ai_tutor.tutoring.testing.world import CHILD, SESSION, TutoringWorld

__all__ = ["CHILD", "SCOPE", "SESSION", "TutoringWorld", "events", "lesson", "names", "say"]

SCOPE = LearnerScope(CHILD)  # type: ignore[arg-type]


def say(runner: TurnRunner, number: int, text: str, confidence: float = 0.9, *, epoch: int = 1, connection: str = "conn-1"):
    """The gateway delivers a final transcript with its utterance id (`u-<number>`) and the connection's epoch."""
    heard = (AsrHypothesis(RedactedText(text), confidence),)
    return runner.submit(ChildUtterance(f"u-{number}", connection, epoch, RedactedText(text), heard, confidence))


def lesson(world: TutoringWorld | None = None, **kwargs: object) -> tuple[TutoringWorld, TurnRunner]:
    """A world with a lesson that has started, its first connection attached and the first moves made: the runner waits for the child."""
    world = world or TutoringWorld(**kwargs)  # type: ignore[arg-type]
    return world, asyncio.run(world.started_runner())


def events(world: TutoringWorld, session_id: str = SESSION) -> tuple[StoredEvent, ...]:
    return world.store.events_of(session_id)


def names(world: TutoringWorld, session_id: str = SESSION) -> list[str]:
    """One short name per event: `Move:Hint`, `Said:Incorrect`, `Resolved:Correct`, `Closed:Ended/Safety`, `Paused`, `Resumed`."""
    out: list[str] = []
    for stored in events(world, session_id):
        event = stored.event
        if isinstance(event, MoveCommitted):
            out.append(f"Move:{event.move.value}")
        elif isinstance(event, ResponseRecorded):
            out.append(f"Said:{event.classification.value}")
        elif isinstance(event, QuestionResolved):
            out.append(f"Resolved:{event.outcome.value}")
        elif isinstance(event, SessionClosed):
            out.append(f"Closed:{event.status.value}" + (f"/{event.reason.value}" if event.reason else ""))
        elif isinstance(event, SessionPaused):
            out.append("Paused")
        elif isinstance(event, SessionResumed):
            out.append("Resumed")
        elif isinstance(event, SessionStarted):
            out.append("Started")
    return out


def moves(world: TutoringWorld, session_id: str = SESSION) -> list[MoveCommitted]:
    return [s.event for s in events(world, session_id) if isinstance(s.event, MoveCommitted)]


def responses(world: TutoringWorld, session_id: str = SESSION) -> Sequence[ResponseRecorded]:
    return [s.event for s in events(world, session_id) if isinstance(s.event, ResponseRecorded)]
