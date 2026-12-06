"""The turn graph's state and the config of a run (specs/001-tutoring contracts/turn-graph.md "State (checkpointed)", TUT-D39, T161).

This is the first of the graph modules that import `langgraph` and `langchain_core` (`.importlinter`): the state schema the graph is built
over, and the `RunnableConfig` that every run, read and write of the graph's thread takes. Only what is written here goes into a checkpoint,
and it is JSON-primitive (str, int, bool, None, list, dict) on purpose: LangGraph's serializer reads a checkpoint back only into the types
it is allowed to build, and a value that is not a primitive would need an allowlist entry for every type (strict msgpack,
`LANGGRAPH_STRICT_MSGPACK`).

**No key has a reducer, on purpose.** Every channel of the schema keeps the last value written, and the library refuses a super-step in
which two nodes write the same key (`InvalidUpdateError`): that is the contract's "the two parallel branches write disjoint keys" enforced
by the library itself rather than by a convention, and the join of the pair is therefore order-independent by construction (the shuffle
hook of `parallel.py` shows it on a whole lesson). A reducer that merged two writers would make the result depend on the order of the
merge; a reducer that took the larger `store_version` would keep a stale checkpoint's version after a restore, which is what `entry` must
overwrite (S-P2.4). The keys are the contract's and the extension keys of `nodes.py` (`goto`, `outcome`, `understanding`, `redecides`),
nothing else.
"""

from __future__ import annotations

from typing import Any, TypedDict, cast

from langchain_core.runnables import RunnableConfig

LEARNER_KEY = "learner_id"
"""The key of `config["configurable"]` that names the learner a run, a read or a write of the thread is for. The checkpointer
leases its connection in that learner's scope (`adapters/checkpointer.py`: one saver serves every learner, because the scope is
read at every call), and the nodes read the learner's scope from it as well. The state does not carry it: a checkpoint holds the
session's id, never a learner's."""

THREAD_KEY = "thread_id"
RECURSION_LIMIT = 400
"""Super-steps one run may take before the library gives up. The default (25) is smaller than a lesson's run through a handful of moves (a
move is up to eight nodes); a loop that does not stop still ends, with `GraphRecursionError`, a defect to be reported."""


class TurnState(TypedDict, total=False):
    """The checkpointed state of one session's turn (the contract's table, then `nodes.py`'s extension keys). A key that no node has written
    yet is absent; a node clears a key by writing `None` (or the neutral value `_fresh_turn` of `nodes.py` names)."""

    session_id: str
    epoch: int
    connection_id: str
    pending_input: dict[str, Any] | None
    input_verdict: dict[str, Any] | None
    label: str | None
    band: str | None
    cause_cmd_id: str | None
    move_ordinal: int
    allowed: list[str]
    chosen_move: str | None
    intent: dict[str, Any] | None
    draft: dict[str, Any] | None
    attempts: int
    in_flight: bool
    output_verdict: dict[str, Any] | None
    committed: dict[str, Any] | None
    store_version: int
    goto: str
    outcome: str | None
    understanding: dict[str, Any] | None
    redecides: int


TURN_KEYS: frozenset[str] = frozenset(TurnState.__annotations__)
"""The keys of the schema, for the checks that a node's update stays inside it."""


def thread_config(session_id: str, learner_id: str, **configurable: Any) -> RunnableConfig:
    """The config of the session's thread: `thread_id` is the session id (one thread per session, contracts/turn-graph.md
    "Configuration") and the learner is the one the session belongs to. `configurable` adds what a caller keeps for its own
    nodes (ids and counts: the library copies the scalar keys of `configurable` into every checkpoint's metadata)."""
    return cast(RunnableConfig, {"configurable": {THREAD_KEY: session_id, LEARNER_KEY: learner_id, **configurable}})
