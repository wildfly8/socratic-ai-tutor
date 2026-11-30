"""The parallel pair of the turn graph: `guard_in` and `understand` (specs/001-tutoring contracts/turn-graph.md, TUT-D16, research R2).

The input guard runs beside understanding so that its latency hides behind it. The two write disjoint results that the join reads by
name, so the order in which they finish changes nothing a lesson records; what runs them is a port, so that production overlaps the two
in threads and a test or a replay runs them in any order it likes (`007-evaluation` EVL-P2 S2: a lesson whose log depends on which of
two parallel nodes finished first is a defect). Every runner returns the pair in the order it was given: `(first(), second())`.
"""

from __future__ import annotations

import random
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor, wait
from typing import Protocol, TypeVar

A = TypeVar("A")
B = TypeVar("B")


class Parallel(Protocol):
    def both(self, first: Callable[[], A], second: Callable[[], B]) -> tuple[A, B]:
        """The results of the two calls, in this order, whatever order they ran or finished in."""


class SequentialParallel:
    """The canonical order: the first call, then the second."""

    def both(self, first: Callable[[], A], second: Callable[[], B]) -> tuple[A, B]:
        return first(), second()


class ShuffledParallel:
    """One after the other, but in an order that depends on a seed and on how many pairs have run: the stand-in for what two threads,
    two processes or two hash seeds do to a real lesson. A lesson that records the same events for every seed does not depend on it."""

    def __init__(self, seed: int) -> None:
        self._seed = seed
        self._runs = 0

    def both(self, first: Callable[[], A], second: Callable[[], B]) -> tuple[A, B]:
        self._runs += 1
        if random.Random(f"{self._seed}:{self._runs}").random() < 0.5:
            a = first()
            return a, second()
        b = second()
        return first(), b


class ThreadedParallel:
    """The two calls overlap in two threads; an exception of either is raised once both have finished."""

    def __init__(self) -> None:
        self._pool = ThreadPoolExecutor(max_workers=2, thread_name_prefix="tutoring-parallel")

    def both(self, first: Callable[[], A], second: Callable[[], B]) -> tuple[A, B]:
        later = self._pool.submit(second)
        try:
            a = first()
        finally:
            wait([later])  # never leave a call running behind an exception of the other
        return a, later.result()

    def close(self) -> None:
        self._pool.shutdown(wait=True)
