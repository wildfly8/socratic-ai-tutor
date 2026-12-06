"""The event envelope every event store stores (`009-platform`; constitution, Domain Modelling Rules).

Events are immutable and versioned (`Type@vN`). The envelope carries the stream, the position in it, the time, and the
payload the invariants are stated over. Its `repr` never shows the payload, which may hold a learner's words.
"""

from __future__ import annotations

import json
import math
import re
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from typing import Any

from .ids import require_id

_TYPE = re.compile(r"[A-Za-z][A-Za-z0-9]{0,63}")


def _json_safe(value: Any, depth: int = 0) -> bool:
    if depth > 20:
        return False
    if value is None or isinstance(value, (str, bool, int)):
        return True
    if isinstance(value, float):
        return math.isfinite(value)
    if isinstance(value, (list, tuple)):
        return all(_json_safe(v, depth + 1) for v in value)
    if isinstance(value, dict):
        return all(isinstance(k, str) and _json_safe(v, depth + 1) for k, v in value.items())
    return False


@dataclass(frozen=True)
class EventEnvelope:
    event_id: str
    stream_id: str
    seq: int  # position in the stream, from 0
    type: str  # `Name`, without the version
    version: int  # `@vN`
    occurred_at: datetime  # aware, UTC
    data: dict[str, Any] = field(repr=False)

    def __post_init__(self) -> None:
        require_id(self.event_id, "an event id")
        require_id(self.stream_id, "a stream id")
        if isinstance(self.seq, bool) or not isinstance(self.seq, int) or self.seq < 0:
            raise ValueError("seq is a non-negative integer")
        if not isinstance(self.type, str) or not _TYPE.fullmatch(self.type):
            raise ValueError("an event type is a name")
        if isinstance(self.version, bool) or not isinstance(self.version, int) or self.version < 1:
            raise ValueError("a version is a positive integer")
        if not isinstance(self.occurred_at, datetime) or self.occurred_at.utcoffset() != timedelta(0):
            raise ValueError("occurred_at is a UTC time")
        if not isinstance(self.data, dict) or not _json_safe(self.data):
            raise ValueError("data is a JSON object")

    @property
    def type_ref(self) -> str:
        return f"{self.type}@v{self.version}"

    def to_json(self) -> str:
        return json.dumps(
            {"event_id": self.event_id, "stream_id": self.stream_id, "seq": self.seq, "type": self.type_ref,
             "occurred_at": self.occurred_at.isoformat(), "data": self.data},
            ensure_ascii=False, separators=(",", ":"), sort_keys=True, allow_nan=False,
        )

    @classmethod
    def from_json(cls, raw: str) -> EventEnvelope:
        body = json.loads(raw)
        name, _, version = str(body["type"]).partition("@v")
        return cls(
            body["event_id"], body["stream_id"], body["seq"], name, int(version),
            datetime.fromisoformat(body["occurred_at"]).astimezone(UTC), body["data"],
        )
