"""The platform's integration tests drop the database they made. `tests/pg.py`'s `pg_database` leaves every database in the throwaway
server, and the whole suite makes hundreds (about 8 MB each, 1.3 GB in a run), so that deleting the server's directory at the end of the
session takes minutes. This one has the same name, so it replaces it for the tests of this directory."""

from __future__ import annotations

import contextlib
import uuid
from collections.abc import Iterator

import pytest

from tests.pg import PgDatabase, PgServer


@pytest.fixture()
def pg_database(pg_server: PgServer) -> Iterator[PgDatabase]:
    name = "t_" + uuid.uuid4().hex[:12]
    pg_server.sql(f'CREATE DATABASE "{name}"')
    try:
        yield PgDatabase(pg_server.socket_dir, name)
    finally:
        with contextlib.suppress(RuntimeError):  # the server is going down: the session's cleanup takes the database
            pg_server.sql(f'DROP DATABASE IF EXISTS "{name}" WITH (FORCE)')
