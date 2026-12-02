"""The execution cursor of a room's turn graph (specs/011-facilitation contracts/ports.md "The room turn graph"; FAC-P4 S-P4.1).

`RoomTurnState` says which node runs next and holds only what makes a re-executed node derive what the first execution did: the cause
and ordinal of the move (its id is derived from them), and how many realization attempts were STARTED (written before the model is
called: FAC-P2 S-P2.5). It holds no roster, no facet, no floor, no ledger, no plan position, no mode and no hold: those come from
`rehydrate` (a cache that disagrees with the store must not open a revoked child's turn, FAC-P4's CTI). It is JSON, replaced as a whole
after every node.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass
from typing import Any

OBSERVE = "observe"
RECORD = "record"
DECIDE = "decide"
REALIZE = "realize"
GUARD = "guard"
COMMIT = "commit"
SPEAK = "speak"
AWAIT = "await"
NODES = (OBSERVE, RECORD, DECIDE, REALIZE, GUARD, COMMIT, SPEAK, AWAIT)
_KEYS = ("room", "node", "epoch", "connection_id", "cause", "attempts", "in_flight")


@dataclass(frozen=True)
class RoomTurnState:
    room: str
    node: str
    epoch: int
    connection_id: str
    cause: str | None = None
    attempts: int = 0
    in_flight: bool = False

    def to_json(self) -> dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_json(cls, raw: object) -> RoomTurnState | None:
        """Total: a value that is not a checkpoint of this version is `None` (the runner starts from the store alone)."""
        if not isinstance(raw, dict) or set(raw) != set(_KEYS) or raw["node"] not in NODES:
            return None
        try:
            return cls(str(raw["room"]), str(raw["node"]), int(raw["epoch"]), str(raw["connection_id"]),
                       None if raw["cause"] is None else str(raw["cause"]), int(raw["attempts"]), bool(raw["in_flight"]))
        except (TypeError, ValueError):
            return None
