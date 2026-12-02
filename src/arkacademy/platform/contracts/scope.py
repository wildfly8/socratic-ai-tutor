"""Learner isolation as other contexts use it (specs/009-platform PLT-P2, PLT-D12): scopes, the row a repository writes, values and caches
tied to a child, and transactions that PostgreSQL's row-level security reads.

The rule every child-data repository follows: a method takes a scope; the child of a row it writes is the scope's (`bind_row` refuses a
payload that names one); it reads and writes inside `scoped_transaction`, which sets `app.child_id` (or `app.guardian_id`) for exactly
that transaction; and what it returns is a `ScopedValue` that remembers the scope it was read under, so that the realizer's context
(`LearnerContext.from_scope`) can refuse a value read under another (`require_scope`). A cache of a child's data is a `ScopedCache`: its
key includes the child, and it cannot be read without a scope. A guardian's report or view reads one child at a time:
`GuardianScope.learner(child_id)` refuses a child who is not theirs.

A class (PLT-2026-12-02): `ClassScope(class_id, operator_id)` and `OperatorScope` (`shared.scope`) reach a class's own rows and never a
child's record:
a child-record repository refuses them (`child_of`, `require_child_scope`); a class-level table is read under `scoped_transaction` with a
`ClassScope`, which sets `app.class_id`; a value read there is a `ClassScopedValue`, a cache of class data a `ClassScopedCache` keyed by
(class, participant), and a group prompt is built only by `ClassPromptContext.from_class_scope` (`contracts.class_prompt`).

The application connects as a role that row-level security applies to: `assert_rls_enforced` checks that at startup.
"""

from __future__ import annotations

from arkacademy.platform.application.scope import Connection, RlsNotEnforced, assert_rls_enforced, scoped_transaction
from arkacademy.platform.domain.scoped import (
    APP_CHILD,
    APP_CLASS,
    APP_GUARDIAN,
    CHILD_COLUMN,
    ClassRows,
    ClassScopedCache,
    ClassScopedValue,
    ScopedCache,
    ScopedRows,
    ScopedValue,
    bind_row,
    child_of,
    class_of,
    class_setting,
    require_class_scope,
    require_scope,
    scope_setting,
)
from arkacademy.shared.scope import ClassScope, GuardianScope, LearnerScope, OperatorScope, ScopeError, require_child_scope

__all__ = [
    "APP_CHILD", "APP_CLASS", "APP_GUARDIAN", "CHILD_COLUMN", "ClassRows", "ClassScope", "ClassScopedCache", "ClassScopedValue",
    "Connection", "GuardianScope", "LearnerScope", "OperatorScope", "RlsNotEnforced", "ScopeError", "ScopedCache", "ScopedRows",
    "ScopedValue", "assert_rls_enforced", "bind_row", "child_of", "class_of", "class_setting", "require_child_scope", "require_class_scope",
    "require_scope", "scope_setting", "scoped_transaction",
]
