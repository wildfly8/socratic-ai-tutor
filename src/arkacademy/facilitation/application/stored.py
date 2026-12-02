"""An event as the store holds it: its class, its position and its stable id (the one a consumer deduplicates on)."""

from __future__ import annotations

from dataclasses import dataclass

from arkacademy.facilitation.domain import Event


@dataclass(frozen=True)
class StoredEvent:
    class_id: str
    index: int  # position in the class's stream, from 0
    event: Event

    @property
    def event_id(self) -> str:
        return f"{self.class_id}:{self.index}"
