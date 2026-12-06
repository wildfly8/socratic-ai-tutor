"""The parallel pair of the turn graph: `guard_in` and `understand` (specs/001-tutoring contracts/turn-graph.md, TUT-D16, research R2,
T161).

The input guard runs beside understanding so that its latency hides behind it: in production the two branches of the observation overlap in
LangGraph's own threads and nothing here is in the way. The two branches write **disjoint keys** (`input_verdict` on one side, `label`,
`band` and `understanding` on the other) and the join (`commit_response`) reads them by name, so the order in which they finish changes
nothing a lesson records (`007-evaluation` EVL-P2 S2: a lesson whose log depends on which of two parallel nodes finished first is a defect).

This module is what makes that claim testable. `Turnstile` is the shuffle hook: given to the graph, it lets the branches of a pair pass
**one at a time in an order that an `Order` names** (the canonical one, the reverse, or one drawn from a seed), however the library
schedules its threads, so that a test, a replay or the golden harness can run a lesson with the guard first, the classifier first and in a
seeded mix, and demand the same log. It has no other effect: the branches do the same work in either order; it holds no state of a lesson
and imports no framework.
"""

from __future__ import annotations

import random
import threading
from collections.abc import Iterator
from contextlib import contextmanager
from typing import Protocol

GUARD_IN = "guard_in"
UNDERSTAND = "understand"
PAIR = (GUARD_IN, UNDERSTAND)
"""The two branches of the observation, in the canonical order."""

PAIR_WRITES: dict[str, frozenset[str]] = {
    GUARD_IN: frozenset({"input_verdict"}),
    UNDERSTAND: frozenset({"label", "band", "understanding"}),
}
"""What each branch may write: disjoint sets, and no `goto` (the join is a static edge, the branches route nowhere)."""


class Order(Protocol):
    def order(self, run: int) -> tuple[str, ...]:
        """The order the branches of the `run`-th pair (1, 2, ...) pass the turnstile in: every branch of `PAIR` once."""


class Canonical:
    """The guard first, then understanding."""

    def order(self, run: int) -> tuple[str, ...]:
        return PAIR


class Reversed:
    """Understanding first, then the guard."""

    def order(self, run: int) -> tuple[str, ...]:
        return PAIR[::-1]


class Shuffled:
    """An order that depends on a seed and on how many pairs have run: the stand-in for what two threads, two processes or two hash seeds do
    to a real lesson. A lesson that records the same events for every seed does not depend on it."""

    def __init__(self, seed: int) -> None:
        self._seed = seed

    def order(self, run: int) -> tuple[str, ...]:
        return PAIR if random.Random(f"{self._seed}:{run}").random() < 0.5 else PAIR[::-1]


class TurnstileStuck(RuntimeError):
    """A branch waited for its turn for too long: the branch before it never passed (a defect of the wiring, never of a lesson)."""


class Turnstile:
    """Lets the branches of one parallel step pass one at a time, in the order of `order`.

    A step is identified by the thread (the session) and the super-step the library runs the branches in; the `n`-th step this turnstile
    sees asks `order` for its order. A branch that raises releases the ones behind it (`finally`), so a crash of a branch is the crash of
    that branch and not a hang of the other. `wait_s` bounds a wait: a turnstile is a test instrument and must fail loudly rather than
    hang.
    """

    def __init__(self, order: Order | None = None, *, wait_s: float = 30.0) -> None:
        self._order: Order = order if order is not None else Canonical()
        self._wait_s = wait_s
        self._cond = threading.Condition()
        self._runs = 0
        self._steps: dict[tuple[str, int], tuple[tuple[str, ...], set[str]]] = {}
        self.orders: list[tuple[str, ...]] = []  # the order each step actually ran in, for a test's assertions

    @contextmanager
    def passage(self, thread: str, step: int, branch: str) -> Iterator[None]:
        """Held by `branch` for the whole of its work: it starts when every branch before it in this step's order has finished."""
        key = (thread, step)
        with self._cond:
            if key not in self._steps:
                self._runs += 1
                chosen = tuple(self._order.order(self._runs))
                if sorted(chosen) != sorted(PAIR):
                    raise ValueError("an order names each branch of the pair once")
                self._steps[key] = (chosen, set())
                self.orders.append(chosen)
            order, finished = self._steps[key]
            before = order[: order.index(branch)]
            if not self._cond.wait_for(lambda: finished.issuperset(before), timeout=self._wait_s):
                raise TurnstileStuck("a branch of the parallel pair waited for its turn for too long")
        try:
            yield
        finally:
            with self._cond:
                finished.add(branch)
                if len(finished) == len(order):
                    del self._steps[key]
                self._cond.notify_all()
