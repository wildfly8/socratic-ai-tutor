"""The execution cursor of a lesson's turn graph (specs/001-tutoring contracts/turn-graph.md "State (checkpointed)"; TUT-D2, TUT-P2).

A `TurnState` says where the graph is (`node`: the next node to run) and holds what that node needs from the nodes before it. It is a
cache, never the truth: the event store is (TUT-D2). What it must hold is exactly what makes a re-executed node derive what the first
execution did (TUT-P2 S-P2.1): the utterance and the prompt it answered, the cause of the next move, how many realization attempts were
started (S-P3.3), the committed move's id. It is JSON: a nested object per concern, written as a whole after every node.

Everything the child said is the redacted text (the store keeps no other), tutor drafts are the realizer's untrusted words until they
are committed; a checkpoint is deleted 24 hours after its lesson closes (TUT-D14).
"""

from __future__ import annotations

from dataclasses import asdict, dataclass, field, replace
from typing import Any

# the nodes of the turn graph, by their names in contracts/turn-graph.md
INGEST = "ingest"
UNDERSTAND = "understand"  # guard_in and understand, joined
COMMIT_RESPONSE = "commit_response"
DECIDE_MOVE = "decide_move"
REALIZE = "realize"
GUARD_OUT = "guard_out"
COMMIT_MOVE = "commit_move"
SPEAK = "speak"
ROUTE = "route"
END = "end"
NODES = (INGEST, UNDERSTAND, COMMIT_RESPONSE, DECIDE_MOVE, REALIZE, GUARD_OUT, COMMIT_MOVE, SPEAK, ROUTE, END)
WAITING = frozenset({INGEST, END})  # the graph rests here: it waits for the child, or the lesson is over


@dataclass(frozen=True)
class Pending:
    """The child's utterance the graph is working on, and the prompt it answers (checkpointed after `ingest`: S-P2.1)."""

    utterance_id: str
    prompt_id: str
    text: str | None = field(default=None, repr=False)  # redacted; none for a silence
    hypotheses: tuple[tuple[str, float], ...] = field(default=(), repr=False)
    asr_confidence: float | None = None


@dataclass(frozen=True)
class Heard:
    """What `guard_in` and `understand` made of the utterance: the classification, its grade and what said so, the redacted text to
    record."""

    classification: str
    grade: str | None = None
    text: str | None = field(default=None, repr=False)
    matcher_score: float | None = None
    matcher_band: str | None = None
    classifier_model: str | None = None
    stop_floor: bool | None = None
    input_verdict_ref: str | None = None
    category: str | None = None


@dataclass(frozen=True)
class Draft:
    """The words being made for the chosen move: the realizer's draft, or the fallback, and the verdict that clears them."""

    text: str = field(repr=False)
    model: str  # the realizer's model id, or `fallback`, or `approved-line`
    latency_ms: int = 0
    verdict_id: str | None = None  # set once the output guard allowed the draft (or the fallback is pre-approved)
    text_hash: str | None = None
    policy_version: str | None = None
    kind: str | None = None


@dataclass(frozen=True)
class Committed:
    """The move that was committed, by the store's own record of it (S-P1.1: speech reads the event, never the draft)."""

    event_id: str
    cmd_id: str
    version: int


@dataclass(frozen=True)
class TurnState:
    node: str
    epoch: int
    connection_id: str
    cause: str | None = None  # the command that made the next move due: the move's id is derived from it (TUT-D3)
    pending: Pending | None = None
    heard: Heard | None = None
    chosen: str | None = None  # the move the policy chose
    reason: str | None = None  # the policy's reason
    attempts: int = 0  # realization attempts STARTED: written before the model is called (S-P3.3)
    in_flight: bool = False  # an attempt began and has no outcome yet: a restart finds it, and counts it as failed
    forced: bool = False  # the fallback is due: a failure that asking again cannot cure
    draft: Draft | None = None
    committed: Committed | None = None
    redecides: int = 0  # how many times the choice had to be made again because the state moved
    gap_s: int | None = None
    held: tuple[Pending, ...] = ()  # utterances that arrived while the reaction was computed (TUT-Q8), in arrival order

    def to_json(self) -> dict[str, Any]:
        return asdict(self)

    def at(self, node: str, **changes: Any) -> TurnState:
        return replace(self, node=node, **changes)

    @classmethod
    def from_json(cls, data: dict[str, Any]) -> TurnState:
        """The state a checkpoint holds. A checkpoint that is not this shape raises, and the runner derives a fresh one from the store."""
        pending = data.get("pending")
        heard = data.get("heard")
        draft = data.get("draft")
        committed = data.get("committed")
        return cls(
            node=data["node"], epoch=data["epoch"], connection_id=data["connection_id"], cause=data.get("cause"),
            pending=None if pending is None else _pending(pending), heard=None if heard is None else Heard(**heard),
            chosen=data.get("chosen"), reason=data.get("reason"), attempts=data.get("attempts", 0), in_flight=data.get("in_flight", False),
            forced=data.get("forced", False), draft=None if draft is None else Draft(**draft),
            committed=None if committed is None else Committed(**committed), redecides=data.get("redecides", 0), gap_s=data.get("gap_s"),
            held=tuple(_pending(p) for p in data.get("held", ())),
        )


def _pending(data: dict[str, Any]) -> Pending:
    return Pending(data["utterance_id"], data["prompt_id"], data.get("text"),
                   tuple((text, confidence) for text, confidence in data.get("hypotheses", ())), data.get("asr_confidence"))
