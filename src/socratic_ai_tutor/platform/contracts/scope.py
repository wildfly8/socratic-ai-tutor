"""Learner isolation as other contexts use it (specs/009-platform PLT-P2, PLT-D12): scopes, the row a repository writes, values and caches
tied to a learner, and transactions that PostgreSQL's row-level security reads.

The rule every learner-data repository follows: a method takes a scope; the learner of a row it writes is the scope's (`bind_row` refuses a
payload that names one); it reads and writes inside `scoped_transaction`, which sets `app.learner_id` (or `app.guardian_id`) for exactly
that transaction; and what it returns is a `ScopedValue` that remembers the scope it was read under, so that the realizer's context
(`LearnerContext.from_scope`) can refuse a value read under another (`require_scope`). A cache of a learner's data is a `ScopedCache`: its
key includes the learner, and it cannot be read without a scope. A guardian's report or view reads one learner at a time:
`GuardianScope.learner(learner_id)` refuses a learner who is not theirs.

The application connects as a role that row-level security applies to: `assert_rls_enforced` checks that at startup.
"""

from __future__ import annotations

from socratic_ai_tutor.platform.application.scope import Connection, RlsNotEnforced, assert_rls_enforced, scoped_transaction
from socratic_ai_tutor.platform.domain.scoped import (
    APP_GUARDIAN,
    APP_LEARNER,
    LEARNER_COLUMN,
    ScopedCache,
    ScopedRows,
    ScopedValue,
    bind_row,
    require_scope,
    scope_setting,
)
from socratic_ai_tutor.shared.scope import GuardianScope, LearnerScope, ScopeError

__all__ = [
    "APP_GUARDIAN",
    "APP_LEARNER",
    "LEARNER_COLUMN",
    "Connection",
    "GuardianScope",
    "LearnerScope",
    "RlsNotEnforced",
    "ScopeError",
    "ScopedCache",
    "ScopedRows",
    "ScopedValue",
    "assert_rls_enforced",
    "bind_row",
    "require_scope",
    "scope_setting",
    "scoped_transaction",
]
