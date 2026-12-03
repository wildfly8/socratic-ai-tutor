"""An event as the store holds it (specs/001-tutoring contracts/session-events.md): the envelope's id and version beside the event.

Its own module so that what is built from a stored event (`SpeakableUtterance`, the realizer's recent turns) and the ports that
return one depend on nothing but this.
"""

from __future__ import annotations

from dataclasses import dataclass

from socratic_ai_tutor.tutoring.domain import Event


@dataclass(frozen=True)
class NewEvent:
    """An event about to be stored, with the id the store will know it by (UUIDv7 in production)."""

    event_id: str
    event: Event


@dataclass(frozen=True)
class StoredEvent:
    """An event read back from the store: the only thing a `SpeakableUtterance` is made from (TUT-P1 S-P1.1)."""

    session_id: str
    version: int
    event_id: str
    event: Event
