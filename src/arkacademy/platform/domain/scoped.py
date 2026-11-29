"""Learner isolation, the in-process half (specs/009-platform PLT-P2 S1, S3, S4, S5; PLT-D12).

A `LearnerScope` names one child and a `GuardianScope` one guardian and the children `004-family` records for them
(`shared.scope`). What this module adds is the small set of things every context uses so that one child's data cannot reach another
child or another family:

- `scope_setting`: the transaction-local setting PostgreSQL's row-level security reads (`app.child_id`, `app.guardian_id`);
- `bind_row`: the row a repository writes, whose child id comes from the scope and never from the input (S1);
- `ScopedValue` and `require_scope`: a value read under a scope remembers it, and the realizer's context accepts only values read
  under the session's own scope (S4: `LearnerContext.from_scope`);
- `ScopedCache`: a cache of child data keyed by the child id, with no way to read without a scope (S3);
- `ScopedRows`: the reference model of a child-data table behind a repository, with the same reading rules as the table under
  forced row-level security; a guardian reads one child of theirs at a time (S5). Property tests run on it, and the PostgreSQL store
  is tested against it.

Pure: the standard library and `shared.scope`.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from typing import Generic, TypeVar

from arkacademy.shared.ids import require_id
from arkacademy.shared.scope import GuardianScope, LearnerScope, ScopeError

__all__ = [
    "APP_CHILD", "APP_GUARDIAN", "CHILD_COLUMN", "ScopeError", "ScopedCache", "ScopedRows", "ScopedValue", "bind_row",
    "require_scope", "scope_setting",
]

APP_CHILD = "app.child_id"
APP_GUARDIAN = "app.guardian_id"
CHILD_COLUMN = "child_id"

T = TypeVar("T")


def scope_setting(scope: LearnerScope | GuardianScope) -> tuple[str, str]:
    """The setting a transaction makes for `scope`, which the table policies compare with a row's child or guardian (A3)."""
    if isinstance(scope, LearnerScope):
        return APP_CHILD, scope.child_id
    if isinstance(scope, GuardianScope):
        return APP_GUARDIAN, scope.guardian_id
    raise ScopeError("a scope is a LearnerScope or a GuardianScope")


def bind_row(scope: LearnerScope, values: Mapping[str, object], child_column: str = CHILD_COLUMN) -> dict[str, object]:
    """The row to write for `scope`: its values and the child column set from the scope. A payload that names the child column is
    refused, whoever it names: the child of a write is the scope's (S1)."""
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
        return scope.child_id, require_id(key, "a cache key")

    def get(self, scope: LearnerScope, key: str) -> T | None:
        return self._entries.get(self._key(scope, key))

    def put(self, scope: LearnerScope, key: str, value: T) -> None:
        self._entries[self._key(scope, key)] = value

    def discard(self, scope: LearnerScope) -> int:
        """Forget everything cached for `scope`'s child (a deletion, a revocation); how many entries went."""
        doomed = [key for key in self._entries if key[0] == scope.child_id]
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
        return self._rows.get((scope.child_id, kind, key))

    def read(self, scope: LearnerScope, kind: str) -> list[tuple[str, object]]:
        """`(key, value)` of every row of `kind` that belongs to `scope`'s child, by key."""
        return sorted(((k, value) for (child, row_kind, k), value in self._rows.items() if child == scope.child_id and row_kind == kind),
                      key=lambda pair: pair[0])

    def read_for_guardian(self, guardian: GuardianScope, child_id: str, kind: str) -> list[tuple[str, object]]:
        """What a guardian's report or portal view reads: one child of theirs, refused for any other (S5)."""
        return self.read(guardian.learner(child_id), kind)

    def owners(self) -> set[str]:
        """The children that have rows (a sweep of the table)."""
        return {child for child, _, _ in self._rows}

    def clear(self) -> None:
        self._rows.clear()
