"""Transactions under a scope, and the check that row-level security applies to the connection (specs/009-platform PLT-P2 S2, A3).

`scoped_transaction` opens a transaction and sets the child (or guardian) setting that the table policies read, with
`set_config(..., true)`, which lasts for exactly that transaction (A3): a connection from a pool carries nothing of the previous
request into the next. `assert_rls_enforced` is the startup check that the application's role is neither a superuser nor
`BYPASSRLS`, because either bypasses row-level security whatever the tables say, forced or not.

Both work on a `Connection`: the part of asyncpg's connection they use, so that a context's adapter passes its own.
"""

from __future__ import annotations

from collections.abc import AsyncIterator
from contextlib import AbstractAsyncContextManager, asynccontextmanager
from typing import Any, Protocol

from arkacademy.shared.scope import ClassScope, GuardianScope, LearnerScope

from ..domain.scoped import class_setting, scope_setting

__all__ = ["Connection", "RlsNotEnforced", "assert_rls_enforced", "scoped_transaction"]


class Connection(Protocol):
    def transaction(self) -> AbstractAsyncContextManager[Any]: ...

    async def execute(self, query: str, *args: Any) -> Any: ...

    async def fetchrow(self, query: str, *args: Any) -> Any: ...


class RlsNotEnforced(Exception):
    """The connection's role bypasses row-level security: a scope would filter nothing."""


@asynccontextmanager
async def scoped_transaction(connection: Connection, scope: LearnerScope | GuardianScope | ClassScope) -> AsyncIterator[Connection]:
    """A transaction in which `scope` is the only one the policies see. Commits when the block ends, rolls back when it raises. A class
    scope sets `app.class_id` (class-level tables, PLT-P2 S8); an operator scope names no class and is refused."""
    name, value = class_setting(scope) if isinstance(scope, ClassScope) else scope_setting(scope)
    async with connection.transaction():
        await connection.execute("SELECT set_config($1, $2, true)", name, value)
        yield connection


async def assert_rls_enforced(connection: Connection) -> None:
    """Raises `RlsNotEnforced` unless the connection's role is subject to row-level security."""
    row = await connection.fetchrow("SELECT rolsuper, rolbypassrls FROM pg_roles WHERE rolname = current_user")
    if row is None or row["rolsuper"] or row["rolbypassrls"]:
        raise RlsNotEnforced("the connection's role bypasses row-level security")
