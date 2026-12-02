"""Scopes: whose data a repository call may touch (`009-platform` PLT-P2, `004-family` guardianship).

Every child-data repository method takes one; the child id of a row comes from the scope, never from input. A guardian
has a `GuardianScope`; to act on one child, `GuardianScope.learner` narrows it, and refuses a child who is not theirs.

Since 2026-12-02 (`004` FAM-D31, `009` PLT-D27, `011-facilitation`) there are two more, for the teacher who runs a live
class: `OperatorScope` (an operator, not a guardian) and `ClassScope` (one class of one operator). Neither names a child and
neither narrows to one: a class operator reaches the class's own tables and never a household, a guardian's contact,
consent evidence, the ledger or a child's progress. A repository of child records refuses both (`require_child_scope`).
"""

from __future__ import annotations

from dataclasses import dataclass

from .ids import ChildId, ClassId, GuardianId, OperatorId, require_id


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


@dataclass(frozen=True)
class OperatorScope:
    """A class operator (a teacher of Ark Academy): an operator account that is no household's and no guardian's."""

    operator_id: OperatorId

    def __post_init__(self) -> None:
        require_id(self.operator_id, "an operator id")


@dataclass(frozen=True)
class ClassScope:
    """One class run by one operator: reaches the class's own rows, and no row keyed by a child's record."""

    class_id: ClassId
    operator_id: OperatorId

    def __post_init__(self) -> None:
        require_id(self.class_id, "a class id")
        require_id(self.operator_id, "an operator id")

    @property
    def operator(self) -> OperatorScope:
        return OperatorScope(self.operator_id)


def require_child_scope(scope: object) -> LearnerScope | GuardianScope:
    """The guard of a child-record repository (`004` FAM-D31, PLT-P2 S6): a class or operator scope is refused."""
    if isinstance(scope, (ClassScope, OperatorScope)):
        raise ScopeError("a class operator's scope reaches no child's record")
    if not isinstance(scope, (LearnerScope, GuardianScope)):
        raise TypeError("a scope is a LearnerScope or a GuardianScope")
    return scope
