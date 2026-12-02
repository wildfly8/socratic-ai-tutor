"""Learner isolation, the in-process half (specs/009-platform PLT-P2 S1, S3, S4, S5; PLT-D12).

A `LearnerScope` names one child and a `GuardianScope` one guardian and the children `004-family` records for them
(`shared.scope`); since 2026-12-02 a `ClassScope` names one class of one operator and an `OperatorScope` one operator, and neither reaches
a child's record (PLT-P2 S6 to S8, PLT-D30). What this module adds is the small set of things every context uses so that one child's data
cannot reach another
child or another family:

- `scope_setting`: the transaction-local setting PostgreSQL's row-level security reads (`app.child_id`, `app.guardian_id`);
- `bind_row`: the row a repository writes, whose child id comes from the scope and never from the input (S1);
- `ScopedValue` and `require_scope`: a value read under a scope remembers it, and the realizer's context accepts only values read
  under the session's own scope (S4: `LearnerContext.from_scope`);
- `ScopedCache`: a cache of child data keyed by the child id, with no way to read without a scope (S3);
- `ScopedRows`: the reference model of a child-data table behind a repository, with the same reading rules as the table under
  forced row-level security; a guardian reads one child of theirs at a time (S5). Property tests run on it, and the PostgreSQL store
  is tested against it. It refuses a class or operator scope (`child_of`, S6);
- `ClassScopedValue`, `require_class_scope`, `ClassScopedCache`, `ClassRows`: the same for a class: a value read under a class scope
  remembers it, a cache of class data is keyed by (class, participant) and never by the room or the device alone (S7), and the reference
  model of a class-level table reads by `app.class_id` (S8).

Pure: the standard library and `shared.scope`.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from typing import Generic, TypeVar

from arkacademy.shared.ids import require_id
from arkacademy.shared.scope import ClassScope, GuardianScope, LearnerScope, OperatorScope, ScopeError, require_child_scope

__all__ = [
    "APP_CHILD", "APP_CLASS", "APP_GUARDIAN", "CHILD_COLUMN", "ClassRows", "ClassScopedCache", "ClassScopedValue", "ScopeError",
    "ScopedCache", "ScopedRows", "ScopedValue", "bind_row", "child_of", "class_of", "class_setting", "require_class_scope", "require_scope",
    "scope_setting",
]

APP_CHILD = "app.child_id"
APP_GUARDIAN = "app.guardian_id"
APP_CLASS = "app.class_id"
CHILD_COLUMN = "child_id"

T = TypeVar("T")


def scope_setting(scope: LearnerScope | GuardianScope) -> tuple[str, str]:
    """The setting a transaction makes for `scope`, which the table policies compare with a row's child or guardian (A3). A class or
    operator scope is refused here: it reaches no child's record (`class_setting` is a class's)."""
    refuse_class_scopes(scope)
    if isinstance(scope, LearnerScope):
        return APP_CHILD, scope.child_id
    if isinstance(scope, GuardianScope):
        return APP_GUARDIAN, scope.guardian_id
    raise ScopeError("a scope is a LearnerScope or a GuardianScope")


def refuse_class_scopes(scope: object) -> None:
    """A child-record repository's guard (S6): a class scope or an operator scope is refused, in a type check (`shared.scope`) and here."""
    if isinstance(scope, ClassScope | OperatorScope):
        require_child_scope(scope)  # raises ScopeError("a class operator's scope reaches no child's record")


def child_of(scope: object) -> str:
    """The child a child-record repository works for: a learner scope's. A class or operator scope, a guardian's and anything else
    is refused (S6)."""
    refuse_class_scopes(scope)
    if not isinstance(scope, LearnerScope):
        raise ScopeError("a read is made under a LearnerScope")
    return scope.child_id


def class_of(scope: object) -> str:
    """The class a class-level table is read for: a class scope's. An operator scope names no class, and a child's or a guardian's scope
    is not a class's: all refused (S8)."""
    if not isinstance(scope, ClassScope):
        raise ScopeError("a class-level table is reached under a ClassScope")
    return scope.class_id


def class_setting(scope: ClassScope) -> tuple[str, str]:
    """The setting a transaction makes for a class scope (`app.class_id`), which the class-level tables' policies read (S8)."""
    return APP_CLASS, class_of(scope)


def bind_row(scope: LearnerScope, values: Mapping[str, object], child_column: str = CHILD_COLUMN) -> dict[str, object]:
    """The row to write for `scope`: its values and the child column set from the scope. A payload that names the child column is
    refused, whoever it names: the child of a write is the scope's (S1)."""
    refuse_class_scopes(scope)
    if not isinstance(scope, LearnerScope):
        raise ScopeError("a write is made under a LearnerScope")
    if child_column in values:
        raise ScopeError("a write names its child only through its scope")
    return {**values, child_column: scope.child_id}


@dataclass(frozen=True)
class ScopedValue(Generic[T]):
    """A value read under `scope`. A repository returns these; a context that assembles child data accepts only the scope's own."""

    scope: LearnerScope
    value: T

    def __repr__(self) -> str:  # the value may be a child's words
        return f"ScopedValue(scope={self.scope!r})"


def require_scope(scope: LearnerScope, *values: ScopedValue[object]) -> None:
    """`LearnerContext.from_scope`'s check: every value was read under `scope` (S4)."""
    for item in values:
        if not isinstance(item, ScopedValue) or item.scope != scope:
            raise ScopeError("a value read under another scope")


class ScopedCache(Generic[T]):
    """A cache of one child's data. The key includes the child id and a read needs a scope, so a cache shared by a tablet's
    children cannot give one child another's entry (S3; the counterexample of PLT-P2)."""

    def __init__(self) -> None:
        self._entries: dict[tuple[str, str], T] = {}

    @staticmethod
    def _key(scope: LearnerScope, key: str) -> tuple[str, str]:
        return child_of(scope), require_id(key, "a cache key")

    def get(self, scope: LearnerScope, key: str) -> T | None:
        return self._entries.get(self._key(scope, key))

    def put(self, scope: LearnerScope, key: str, value: T) -> None:
        self._entries[self._key(scope, key)] = value

    def discard(self, scope: LearnerScope) -> int:
        """Forget everything cached for `scope`'s child (a deletion, a revocation); how many entries went."""
        child = child_of(scope)
        doomed = [key for key in self._entries if key[0] == child]
        for key in doomed:
            del self._entries[key]
        return len(doomed)

    def clear(self) -> None:
        """A restart: nothing scoped survives in memory."""
        self._entries.clear()

    def __len__(self) -> int:
        return len(self._entries)


class ScopedRows:
    """The reference model of a child-data table: rows of `(kind, key, value)`, each owned by one child.

    It reads the way the table does under forced row-level security: a read under a scope sees that child's rows and no one
    else's, and a write stores a row for the scope's child. A guardian reads through `read_for_guardian`, which narrows their scope
    to one of their own children first (S5): a report is one child's, never the household's.
    """

    def __init__(self) -> None:
        self._rows: dict[tuple[str, str, str], object] = {}

    def put(self, scope: LearnerScope, kind: str, key: str, value: object, payload: Mapping[str, object] | None = None) -> None:
        """Store `value` for `scope`'s child; `payload` is the command's own fields, which may not name a child (S1)."""
        row = bind_row(scope, payload or {})
        self._rows[(str(row[CHILD_COLUMN]), require_id(kind, "a kind"), require_id(key, "a key"))] = value

    def get(self, scope: LearnerScope, kind: str, key: str) -> object | None:
        return self._rows.get((child_of(scope), kind, key))

    def read(self, scope: LearnerScope, kind: str) -> list[tuple[str, object]]:
        """`(key, value)` of every row of `kind` that belongs to `scope`'s child, by key."""
        owner = child_of(scope)
        return sorted((k, value) for (child, row_kind, k), value in self._rows.items() if child == owner and row_kind == kind)

    def read_for_guardian(self, guardian: GuardianScope, child_id: str, kind: str) -> list[tuple[str, object]]:
        """What a guardian's report or portal view reads: one child of theirs, refused for any other (S5)."""
        return self.read(guardian.learner(child_id), kind)

    def owners(self) -> set[str]:
        """The children that have rows (a sweep of the table)."""
        return {child for child, _, _ in self._rows}

    def clear(self) -> None:
        self._rows.clear()


# --- a class (PLT-2026-12-02: PLT-P2 S6 to S8) --------------------------------------------------------------------------------


@dataclass(frozen=True)
class ClassScopedValue(Generic[T]):
    """A value read under a class scope. A group prompt accepts only values of its own class (`ClassPromptContext.from_class_scope`)."""

    scope: ClassScope
    value: T

    def __repr__(self) -> str:  # the value may be words said in a room
        return f"ClassScopedValue(scope={self.scope!r})"


def require_class_scope(scope: ClassScope, *values: object) -> None:
    """Every value was read under `scope`: a value read under another class's scope, a child's (`ScopedValue`) or none is refused (S6)."""
    for item in values:
        if not isinstance(item, ClassScopedValue) or item.scope != scope:
            raise ScopeError("a value read under another scope")


class ClassScopedCache(Generic[T]):
    """A cache of class data. The key is the class, the participant and the name, so a cache shared by a room's participants cannot give
    one participant another's entry (S7; the counterexample of PLT-P2's group extension), and a read needs a class scope."""

    def __init__(self) -> None:
        self._entries: dict[tuple[str, str, str], T] = {}

    @staticmethod
    def _key(scope: ClassScope, participant: str, key: str) -> tuple[str, str, str]:
        return class_of(scope), require_id(participant, "a participant id"), require_id(key, "a cache key")

    def get(self, scope: ClassScope, participant: str, key: str) -> T | None:
        return self._entries.get(self._key(scope, participant, key))

    def put(self, scope: ClassScope, participant: str, key: str, value: T) -> None:
        self._entries[self._key(scope, participant, key)] = value

    def discard(self, scope: ClassScope, participant: str | None = None) -> int:
        """Forget what is cached for a participant of the class (a child removed), or for the whole class (it ended); how many went."""
        class_id = class_of(scope)
        if participant is not None:
            require_id(participant, "a participant id")
        doomed = [k for k in self._entries if k[0] == class_id and (participant is None or k[1] == participant)]
        for k in doomed:
            del self._entries[k]
        return len(doomed)

    def clear(self) -> None:
        """A restart: nothing scoped survives in memory."""
        self._entries.clear()

    def __len__(self) -> int:
        return len(self._entries)


class ClassRows:
    """The reference model of a class-level table (symbolic state and pseudonymous ids): rows of `(kind, key, value)`, each owned by one
    class. It reads the way the table does under forced row-level security on `app.class_id`: a class scope sees its own class's rows and
    no other's; an operator scope names no class and sees none (S8)."""

    def __init__(self) -> None:
        self._rows: dict[tuple[str, str, str], object] = {}

    def put(self, scope: ClassScope, kind: str, key: str, value: object) -> None:
        self._rows[(class_of(scope), require_id(kind, "a kind"), require_id(key, "a key"))] = value

    def get(self, scope: ClassScope, kind: str, key: str) -> object | None:
        return self._rows.get((class_of(scope), kind, key))

    def read(self, scope: ClassScope, kind: str) -> list[tuple[str, object]]:
        """`(key, value)` of every row of `kind` of `scope`'s class, by key."""
        class_id = class_of(scope)
        return sorted((k, value) for (owner, row_kind, k), value in self._rows.items() if owner == class_id and row_kind == kind)

    def owners(self) -> set[str]:
        """The classes that have rows (a sweep of the table)."""
        return {owner for owner, _, _ in self._rows}

    def clear(self) -> None:
        self._rows.clear()
