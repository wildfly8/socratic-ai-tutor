"""Scopes: whose data a repository call may touch (`009-platform` PLT-P2, `004-family` guardianship).

Every child-data repository method takes one; the child id of a row comes from the scope, never from input. A guardian
has a `GuardianScope`; to act on one child, `GuardianScope.learner` narrows it, and refuses a child who is not theirs.
"""

from __future__ import annotations

from dataclasses import dataclass

from .ids import ChildId, GuardianId, require_id


class ScopeError(Exception):
    """A request for data outside the scope it was made under."""


@dataclass(frozen=True)
class LearnerScope:
    child_id: ChildId

    def __post_init__(self) -> None:
        require_id(self.child_id, "a child id")


@dataclass(frozen=True)
class GuardianScope:
    guardian_id: GuardianId
    child_ids: frozenset[ChildId]

    def __post_init__(self) -> None:
        require_id(self.guardian_id, "a guardian id")
        if not isinstance(self.child_ids, frozenset):
            raise ValueError("child_ids is a frozenset")
        for child_id in self.child_ids:
            require_id(child_id, "a child id")

    def covers(self, child_id: str) -> bool:
        return child_id in self.child_ids

    def learner(self, child_id: str) -> LearnerScope:
        if not self.covers(child_id):
            raise ScopeError("the child is not in this guardian's scope")
        return LearnerScope(ChildId(child_id))
