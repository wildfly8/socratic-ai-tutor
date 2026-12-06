"""The scoped connection for a thread schema, over psycopg's pool (specs/009-platform PLT-D40 (3), FR-PLT-24, T133; PLT-P2 S6, A12, T129).

One of the two modules of the source that import `psycopg` and `psycopg_pool` (the other is tutoring's checkpointer adapter, which names
the connection's type to LangGraph's saver); `.importlinter` names both. The library's saver is synchronous and takes a
`psycopg.Connection`, so this adapter is synchronous, and nothing else of the platform (asyncpg) is touched.

Every connection of the pool opens as the login in the DSN with `options = -c search_path=<schema>` (the schema alone: the library's SQL
names its tables unqualified, and the option cannot be overridden by the DSN), `autocommit` on (the library's own mode; a lease's
transaction is explicit), `prepare_threshold=0` and rows as dicts (what the saver reads). The pool checks a connection before lending it.
The login must be a member of `socratic_ai_tutor_app` and neither a superuser nor `BYPASSRLS`: `open_thread_leases` runs the startup check
(A3) before it returns and refuses otherwise, closing the pool. The DSN is the caller's secret: it is passed to the pool and to nothing
else, and no message here names it.

What a lease does is `application/thread_lease.py`; this is the wiring of that to the pool.
"""

from __future__ import annotations

from contextlib import AbstractContextManager

import psycopg
from psycopg import pq
from psycopg.rows import DictRow, dict_row
from psycopg_pool import ConnectionPool

from ..application.thread_lease import PooledThreadLeases
from ..domain.thread_schema import connection_options

__all__ = ["PoolSource", "ThreadConnection", "is_idle", "open_thread_leases"]

ThreadConnection = psycopg.Connection[DictRow]
"""The connection a lease hands over: psycopg's own, because the library tests `isinstance(connection, psycopg.Connection)`."""


def is_idle(connection: ThreadConnection) -> bool:
    """Open, and in no transaction: what a lease leaves behind when it ends as it should."""
    return not connection.closed and connection.info.transaction_status == pq.TransactionStatus.IDLE


class PoolSource:
    """A `ConnectionSource` over a psycopg pool: a connection that was closed is discarded by the pool and replaced."""

    def __init__(self, pool: ConnectionPool[ThreadConnection]) -> None:
        self._pool = pool

    def borrow(self) -> AbstractContextManager[ThreadConnection]:
        return self._pool.connection()

    def close(self) -> None:
        self._pool.close()


def open_thread_leases(
    conninfo: str,
    *,
    schema: str = "tutoring_cp",
    min_size: int = 1,
    max_size: int = 4,
    timeout: float = 30.0,
    name: str | None = None,
) -> PooledThreadLeases[ThreadConnection]:
    """Leases over a pool of connections to `conninfo`, scoped to the registered thread schema `schema`.

    Waits up to `timeout` seconds for `min_size` connections, then runs the startup check; raises `LeaseStartupFailed` (a `RlsNotEnforced`)
    when the login could bypass row-level security or is not the application's, `ValueError` for a schema that is not registered, and
    `psycopg_pool.PoolTimeout` when the database does not answer. `max_size` is also the number of leases that can be held at once (a
    lease holds a connection for one operation; a caller that waits longer than `timeout` for one gets `PoolTimeout`).
    """
    options = connection_options(schema)
    pool: ConnectionPool[ThreadConnection] = ConnectionPool(
        conninfo,
        kwargs={"autocommit": True, "prepare_threshold": 0, "row_factory": dict_row, "options": options},
        min_size=min_size,
        max_size=max_size,
        open=False,
        check=ConnectionPool.check_connection,
        name=name or f"thread-leases-{schema}",
        timeout=timeout,
    )
    leases = PooledThreadLeases(PoolSource(pool), schema=schema, is_idle=is_idle)
    try:
        pool.open(wait=True, timeout=timeout)
        leases.check_startup()
    except BaseException:
        pool.close()
        raise
    return leases
