"""A throwaway PostgreSQL 16 for the adapters' tests: a real server on a Unix socket in a temporary directory.

No Docker and no TCP port: `initdb` and `pg_ctl` from the distribution's PostgreSQL 16 (`apt install postgresql`), run as
the `postgres` user when the tests run as root. Durability is off (it is a test database). Fixtures:

- `pg_server`  (session): the running server;
- `pg_database` (function): a fresh empty database, and its connection settings (`PgDatabase.connect()` gives an asyncpg
  connection; `PgDatabase.dsn` a DSN string for code that takes one).

Tests that use them are skipped when PostgreSQL 16 is not installed.

A test's database is dropped when the test ends (an undropped one is 7 MB: a session of a thousand tests left 2 GB behind and spent
minutes removing it), and a session starts by removing the clusters that dead sessions left (`sweep_stale_clusters`).
"""

from __future__ import annotations

import contextlib
import os
import shutil
import signal
import subprocess
import tempfile
import time
import uuid
from dataclasses import dataclass
from pathlib import Path

import pytest

BIN = Path("/usr/lib/postgresql/16/bin")


def _run(command: list[str], *, as_postgres: bool, cwd: str | None = None) -> subprocess.CompletedProcess[str]:
    if as_postgres and os.geteuid() == 0:
        command = ["runuser", "-u", "postgres", "--", *command]
    return subprocess.run(command, capture_output=True, text=True, cwd=cwd or "/", check=False)


OWNER_FILE = "owner.pid"  # the pid of the pytest session that owns a cluster, written when it is created
LEGACY_MAX_AGE_S = 2 * 3600  # a cluster without an owner file (an older harness) is stale after this long


def _owner_alive(pid: int) -> bool:
    if pid <= 0:
        return False
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    try:
        return b"python" in Path(f"/proc/{pid}/cmdline").read_bytes()  # a reused pid of another program is not an owner
    except OSError:
        return False


def _stale(root: Path, now: float) -> bool:
    try:
        owner = int((root / OWNER_FILE).read_text().strip())
    except FileNotFoundError:
        return now - root.stat().st_ctime > LEGACY_MAX_AGE_S  # an older harness, or a cluster being created this very moment
    except (OSError, ValueError):
        return True
    return not _owner_alive(owner)


def _stop_postmaster(root: Path) -> None:
    """Stops the postmaster of a stale cluster if it is still running: only a process whose command line names this cluster's
    data directory (a pid in an old file may belong to anything by now)."""
    data = root / "data"
    try:
        pid = int((data / "postmaster.pid").read_text().splitlines()[0])
        cmdline = Path(f"/proc/{pid}/cmdline").read_bytes()
    except (OSError, ValueError, IndexError):
        return
    if str(data).encode() not in cmdline:
        return
    _run([str(BIN / "pg_ctl"), "-D", str(data), "-m", "immediate", "-w", "stop"], as_postgres=True)
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return
    os.kill(pid, signal.SIGKILL)


def sweep_stale_clusters(base: Path | None = None, *, now: float | None = None) -> list[Path]:
    """Removes the throwaway clusters that dead sessions left behind (a restart of the machine or a usage limit kills a session
    before its teardown runs): the ones whose owner is gone. A live session's cluster is never touched."""
    base = base or Path(tempfile.gettempdir())
    now = time.time() if now is None else now
    removed: list[Path] = []
    for root in sorted(base.glob("arkpg-*")):
        if root.is_dir() and _stale(root, now):
            _stop_postmaster(root)
            shutil.rmtree(root, ignore_errors=True)
            removed.append(root)
    return removed


@dataclass(frozen=True)
class PgServer:
    socket_dir: str

    def sql(self, statement: str, database: str = "postgres") -> None:
        result = _run([str(BIN / "psql"), "-h", self.socket_dir, "-U", "postgres", "-d", database, "-v", "ON_ERROR_STOP=1",
                       "-q", "-c", statement], as_postgres=True)
        if result.returncode:
            raise RuntimeError(result.stderr.strip())


@dataclass(frozen=True)
class PgDatabase:
    socket_dir: str
    name: str

    @property
    def dsn(self) -> str:
        return f"postgresql://postgres@/{self.name}?host={self.socket_dir}"

    async def connect(self):
        import asyncpg

        return await asyncpg.connect(host=self.socket_dir, user="postgres", database=self.name)


@pytest.fixture(scope="session")
def pg_server():
    if not (BIN / "initdb").exists():
        pytest.skip("PostgreSQL 16 is not installed (apt install postgresql)")
    try:
        import asyncpg  # noqa: F401
    except ImportError:
        pytest.skip("asyncpg is not installed")
    sweep_stale_clusters()
    root = Path(tempfile.mkdtemp(prefix="arkpg-"))
    (root / OWNER_FILE).write_text(str(os.getpid()))
    os.chmod(root, 0o755)
    data, sockets = root / "data", root / "sock"
    sockets.mkdir()
    if os.geteuid() == 0:
        shutil.chown(root, "postgres", "postgres")
        shutil.chown(sockets, "postgres", "postgres")
    init = _run([str(BIN / "initdb"), "-D", str(data), "-U", "postgres", "-A", "trust", "--no-sync", "-E", "UTF8",
                 "--locale=C.UTF-8"], as_postgres=True)
    if init.returncode:
        shutil.rmtree(root, ignore_errors=True)
        pytest.skip(f"initdb failed: {init.stderr.strip()[:200]}")
    options = f"-c listen_addresses='' -c unix_socket_directories={sockets} -c fsync=off -c synchronous_commit=off " \
              f"-c full_page_writes=off -c max_connections=60"
    start = _run([str(BIN / "pg_ctl"), "-D", str(data), "-o", options, "-w", "-l", str(root / "log"), "start"], as_postgres=True)
    if start.returncode:
        log = (root / "log").read_text()[-400:] if (root / "log").exists() else ""
        shutil.rmtree(root, ignore_errors=True)
        pytest.skip(f"pg_ctl start failed: {start.stderr.strip()[:200]} {log}")
    try:
        yield PgServer(str(sockets))
    finally:
        _run([str(BIN / "pg_ctl"), "-D", str(data), "-m", "immediate", "-w", "stop"], as_postgres=True)
        shutil.rmtree(root, ignore_errors=True)


@pytest.fixture()
def pg_database(pg_server: PgServer):
    name = "t_" + uuid.uuid4().hex[:12]
    pg_server.sql(f'CREATE DATABASE "{name}"')
    try:
        yield PgDatabase(pg_server.socket_dir, name)
    finally:
        with contextlib.suppress(RuntimeError):  # WITH (FORCE) disconnects what the test left open; a failure here must not replace the test's own outcome
            pg_server.sql(f'DROP DATABASE IF EXISTS "{name}" WITH (FORCE)')


# The roles the platform's migrator creates before any context's migration runs (`socratic_ai_tutor.platform.domain.roles.ROLES`, 009 PLT-D16;
# `tests/infra/test_app_roles.py` keeps this list equal to that registry). A test that applies a context's migration by hand to a bare
# database creates them first, because a migration only grants to roles that exist.
APP_ROLES = ("socratic_ai_tutor_app", "socratic_ai_tutor_purge", "socratic_ai_tutor_notifier", "socratic_ai_tutor_reviewer")


async def ensure_app_roles(connection) -> None:
    """Creates the four roles of the service on an asyncpg connection (a superuser's), NOLOGIN and without any privilege of their own,
    and leaves one that exists as it is: it can be called again, and for every database of the same server."""
    for name in APP_ROLES:
        await connection.execute(
            f"DO $$ BEGIN IF NOT EXISTS (SELECT FROM pg_roles WHERE rolname = '{name}') THEN "
            f"CREATE ROLE {name} NOLOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOREPLICATION NOBYPASSRLS; END IF; END $$"
        )
