"""Leases on a thread schema's connection, as other contexts use them (specs/009-platform PLT-D40 (3), FR-PLT-24, T133; PLT-P2 S6, A12).

A context whose library keeps state in tables it keys by a free-text thread id (LangGraph's saver, in `tutoring_cp`) runs that library only
inside a *lease*: `with leases.lease(LearnerScope(learner_id)) as connection:` hands over a connection inside one transaction scoped to that
learner (`set_config('app.learner_id', <learner>, true)`, gone when the transaction ends), for one operation of the library, and takes it
back. The connection is the driver's own (`psycopg.Connection`), which is why this module names no type for it:
`ThreadLeases[psycopg.Connection[Any]]` is what the context writes, and the driver stays behind the two modules the import contracts name.

The platform builds the implementation (`platform.adapters.pg_scoped_connection.open_thread_leases`, over a pool of connections that open as
the application's role with the thread schema alone on their `search_path`); a composition root passes it to the context's adapter. A lease
is one operation and is not nested; a guardian's scope is refused (`ScopeError`); `LeaseStartupFailed` is raised by `check_startup` when the
role could bypass row-level security or the path is wrong (`RlsNotEnforced`, the platform's startup check of A3, is its parent).
"""

from __future__ import annotations

from contextlib import AbstractContextManager
from typing import Protocol, TypeVar

from socratic_ai_tutor.platform.application.thread_lease import LeaseStartupFailed
from socratic_ai_tutor.platform.domain.thread_schema import APPLICATION_ROLE, SCOPE_SQL
from socratic_ai_tutor.shared.scope import LearnerScope, ScopeError

__all__ = ["APPLICATION_ROLE", "SCOPE_SQL", "LearnerScope", "LeaseStartupFailed", "ScopeError", "ThreadLeases"]

C_co = TypeVar("C_co", covariant=True)


class ThreadLeases(Protocol[C_co]):
    def lease(self, scope: LearnerScope) -> AbstractContextManager[C_co]:
        """The connection inside a transaction scoped to the learner, for one operation; `ScopeError` for any other scope."""
        ...

    def check_startup(self) -> None:
        """Raises `LeaseStartupFailed` unless the connection is the application's role, subject to row-level security, with the schema
        alone on its `search_path`."""
        ...

    def close(self) -> None: ...
