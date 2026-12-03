"""The domain event of this context's aggregates: a name and plain JSON data (constitution, Domain Modelling Rules).

Aggregates are event-sourced: `decide(command)` returns events or a `Rejection`, `evolve(event)` returns the next state, and a
state is the fold of its log (O4). An event is a name and a JSON object, so a log round-trips through PostgreSQL's `jsonb`
and through `canonical_json` unchanged, and an upcaster is a function of JSON (O5). The envelope (stream, position, time) is
the store's, not the aggregate's.
"""

from __future__ import annotations

import json
import re
from collections.abc import Mapping
from dataclasses import dataclass, field
from typing import Any

from socratic_ai_tutor.shared.result import Rejection

from .canonical import canonical_json, is_json

_TYPE = re.compile(r"[A-Z][A-Za-z0-9]{0,63}")


@dataclass(frozen=True)
class Event:
    type: str
    data: Mapping[str, Any] = field(default_factory=dict)

    def __post_init__(self) -> None:
        if not isinstance(self.type, str) or _TYPE.fullmatch(self.type) is None:
            raise ValueError("an event type is a capitalised name")
        if not isinstance(self.data, dict) or not is_json(self.data):
            raise ValueError("event data is a JSON object")

    def to_json(self) -> str:
        return canonical_json({"type": self.type, "data": self.data})

    @classmethod
    def from_json(cls, raw: str) -> Event:
        try:
            body = json.loads(raw)
        except (TypeError, ValueError):
            raise ValueError("an event is JSON") from None
        if not isinstance(body, dict) or set(body) != {"type", "data"}:
            raise ValueError("an event is an object with a type and data")
        return cls(body["type"], body["data"])


Decision = tuple[Event, ...] | Rejection
"""What `decide` returns: the events to append (an empty tuple: accepted, nothing to do) or the reason it refused."""
