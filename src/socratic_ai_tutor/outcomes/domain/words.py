"""The pilot's words: the taught set T and the held-out set U are the word sets A and B of `003-curriculum`, counterbalanced
across children (specs/008-outcomes OUT-D1, FR-OUT-3); set C is taught to everyone and never assessed (pilot-protocol.md).

A child's *arm* is the set they are taught: `"A"` (taught A, held out B) or `"B"` (taught B, held out A). The randomization list of
the protocol holds one arm per sequence number.
"""

from __future__ import annotations

from dataclasses import dataclass

from socratic_ai_tutor.shared.ids import require_id

ARMS = ("A", "B")


@dataclass(frozen=True)
class WordRef:
    """A word as the curriculum publishes it: the item and the version the protocol pinned."""

    item_id: str
    version: int

    def __post_init__(self) -> None:
        require_id(self.item_id, "an item id")
        if isinstance(self.version, bool) or not isinstance(self.version, int) or self.version < 1:
            raise ValueError("a version is a positive integer")


@dataclass(frozen=True)
class WordSets:
    a: tuple[WordRef, ...] = ()
    b: tuple[WordRef, ...] = ()
    c: tuple[WordRef, ...] = ()

    def taught(self, arm: str) -> tuple[WordRef, ...]:
        """T: the set a child of this arm is taught."""
        return self.a if arm == "A" else self.b

    def held_out(self, arm: str) -> tuple[WordRef, ...]:
        """U: the set a child of this arm is not taught."""
        return self.b if arm == "A" else self.a

    def assessed(self) -> tuple[WordRef, ...]:
        return self.a + self.b

    def problems(self) -> tuple[str, ...]:
        """Why these sets cannot be locked: both assessed sets are non-empty, of one size, each word once, and no word is in
        two sets (a word in two sets would be taught to a child as T and withheld as U at once)."""
        problems = []
        if not self.a or not self.b:
            problems.append("word_sets_empty")
        if len(self.a) != len(self.b):
            problems.append("word_sets_unequal")
        ids = [word.item_id for word in self.a + self.b + self.c]
        if len(set(ids)) != len(ids):
            problems.append("word_sets_overlap")
        return tuple(problems)
