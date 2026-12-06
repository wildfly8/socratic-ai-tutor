"""A learner's lease on a connection to a thread schema (specs/009-platform PLT-D40 (3), FR-PLT-24, T133; PLT-P2 S6, A12).

LangGraph's PostgreSQL saver runs its SQL on a connection it is given, and the tables it uses (`tutoring_cp`) hold one learner's graph state
in rows keyed by a free-text thread id. The platform lets the saver run only inside a *lease*: one library operation (`get_tuple`, `put`,
`put_writes`, `list`, `delete_thread`), for one learner, on one connection. A lease is

1. a connection from the source (a pool), refused for any scope that is not a `LearnerScope` (a guardian never leases a thread schema: a
   guardian reads a learner's progress through `progress`, not a learner's graph state);
2. one transaction around the operation, whose first statement is `set_config('app.learner_id', <learner>, true)`: the setting lasts for
   that transaction and no longer (A12), so a connection that serves two learners in turn carries nothing of the first into the second, and
   a statement run on the connection outside a lease has no learner at all and sees and writes nothing (the policies compare with an empty
   setting);
3. the connection handed to the caller, which is the source's own `psycopg.Connection`, because the library tests it with `isinstance`;
4. the transaction's end: commit when the operation returned, rollback when it raised (the error reaches the caller unchanged);
5. the connection's return to the source; or, when its transaction did not end (a failed commit, a body that left the connection in a state
   the source cannot take back), its closing, so that the source replaces it: a connection in an unknown state is never handed to another
   learner.

The learner of a write is never the caller's: the policies and the column default read the setting, and `learner_id` is not a column the
library names. A lease is one operation and is not nested (a lease taken inside another borrows a second connection, which a pool of one
never has).

`check_startup` is the startup check of the connection (A3, T129): the role the source connects as is the application's, is not a superuser
and has no `BYPASSRLS` (either bypasses row-level security, forced or not), and the connection's `search_path` is the thread schema alone,
because the library names its tables unqualified (`domain.thread_schema`).

Free of any driver: the connection is whatever `ConnectionSource` lends, with `transaction()`, `execute()` and `close()` as psycopg's have
them; `adapters/pg_scoped_connection.py` is the psycopg pool behind it.
"""

from __future__ import annotations

from collections.abc import Callable, Iterator, Mapping, Sequence
from contextlib import AbstractContextManager, contextmanager
from typing import Any, Generic, Protocol, TypeVar

from socratic_ai_tutor.shared.scope import LearnerScope, ScopeError

from ..domain.scoped import scope_setting
from ..domain.thread_schema import APPLICATION_ROLE, ROLE_FACTS_SQL, SCOPE_SQL, StartupFacts, startup_problems, thread_schema
from .scope import RlsNotEnforced

__all__ = ["ConnectionSource", "LeaseStartupFailed", "PooledThreadLeases", "SyncConnection"]


class SyncConnection(Protocol):
    """The part of psycopg's `Connection` that a lease uses."""

    def transaction(self) -> AbstractContextManager[Any]: ...

    def execute(self, query: str, params: Sequence[object] | None = None) -> Any: ...

    def close(self) -> None: ...


C = TypeVar("C", bound=SyncConnection)
C_co = TypeVar("C_co", bound=SyncConnection, covariant=True)


class ConnectionSource(Protocol[C_co]):
    """Where connections come from (a pool): `borrow` lends one for the block and takes it back, or discards it when it was closed."""

    def borrow(self) -> AbstractContextManager[C_co]: ...

    def close(self) -> None: ...


class LeaseStartupFailed(RlsNotEnforced):
    """The connection that leases hand to the library is not safe to scope. `problems` are the codes of
    `domain.thread_schema.startup_problems` (or `role-unknown` when the catalog has no such role), in a fixed order."""

    def __init__(self, problems: tuple[str, ...]) -> None:
        super().__init__("the scoped connection is not safe to use: " + ", ".join(problems))
        self.problems = problems


class PooledThreadLeases(Generic[C]):
    def __init__(self, source: ConnectionSource[C], *, schema: str, is_idle: Callable[[C], bool]) -> None:
        """Leases over `source` for the registered thread schema `schema`. `is_idle(connection)` says that a connection is open and in no
        transaction, which is what a lease leaves behind when it ends as it should; anything else is closed."""
        self._source = source
        self._schema = thread_schema(schema)
        self._is_idle = is_idle

    @contextmanager
    def lease(self, scope: LearnerScope) -> Iterator[C]:
        """The connection, inside a transaction that is scoped to `scope`'s learner, for one operation of the library."""
        if not isinstance(scope, LearnerScope):
            raise ScopeError("a lease is held under a LearnerScope")
        name, value = scope_setting(scope)
        with self._source.borrow() as connection:
            try:
                with connection.transaction():
                    connection.execute(SCOPE_SQL, (name, value))
                    yield connection
            finally:
                if not self._is_idle(connection):
                    connection.close()

    def check_startup(self) -> None:
        """Raises `LeaseStartupFailed` unless the connection is the application's role, subject to row-level security, with the schema
        alone on its path."""
        with self._source.borrow() as connection:
            row: Mapping[str, object] | None = connection.execute(ROLE_FACTS_SQL, (APPLICATION_ROLE,)).fetchone()
        if row is None:
            raise LeaseStartupFailed(("role-unknown",))
        facts = StartupFacts(
            superuser=bool(row["rolsuper"]),
            bypass_rls=bool(row["rolbypassrls"]),
            application_role=bool(row["application_role"]),
            search_path=str(row["search_path"]),
        )
        problems = startup_problems(facts, self._schema)
        if problems:
            raise LeaseStartupFailed(problems)

    def close(self) -> None:
        """Closes the source: no lease can be taken after it."""
        self._source.close()
