"""One connection for one piece of work (specs/009-platform): the stores that a long-running process uses ask for a connection each time
they work, so that one the database dropped is replaced by the next call, and give it back (or close it) when they are done."""

from __future__ import annotations

import contextlib
from collections.abc import AsyncIterator, Awaitable, Callable
from contextlib import asynccontextmanager
from typing import Any

__all__ = ["borrowed"]


@asynccontextmanager
async def borrowed(connect: Callable[[], Awaitable[Any]], release: Callable[[Any], Awaitable[None]] | None = None) -> AsyncIterator[Any]:
    """A connection from `connect`, handed to `release` afterwards (a pool's) or closed."""
    connection = await connect()
    try:
        yield connection
    finally:
        with contextlib.suppress(Exception):
            if release is not None:
                await release(connection)
            else:
                await connection.close()
