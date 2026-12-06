"""The harness cleans up after sessions that died without running their teardown (a restart of the machine, a usage limit): a
cluster is stale when the session that owns it is gone, and removing it must never touch a live session's cluster."""

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

from tests.pg import LEGACY_MAX_AGE_S, OWNER_FILE, sweep_stale_clusters


def dead_pid() -> int:
    """The pid of a process that has just ended."""
    learner = subprocess.Popen([sys.executable, "-c", "pass"])
    learner.wait()
    return learner.pid


def cluster(base: Path, name: str, owner: int | None = None) -> Path:
    root = base / f"arkpg-{name}"
    (root / "data").mkdir(parents=True)
    (root / "data" / "PG_VERSION").write_text("16")
    if owner is not None:
        (root / OWNER_FILE).write_text(str(owner))
    return root


def test_a_cluster_whose_owner_is_gone_is_removed(tmp_path: Path) -> None:
    stale = cluster(tmp_path, "dead", dead_pid())
    assert sweep_stale_clusters(tmp_path) == [stale]
    assert not stale.exists()


def test_a_cluster_whose_owner_is_alive_is_kept(tmp_path: Path) -> None:
    live = cluster(tmp_path, "live", os.getpid())  # this very test session
    assert sweep_stale_clusters(tmp_path) == []
    assert live.exists()


def test_an_unreadable_owner_file_counts_as_a_dead_owner(tmp_path: Path) -> None:
    root = cluster(tmp_path, "garbled")
    (root / OWNER_FILE).write_text("not a number")
    assert sweep_stale_clusters(tmp_path) == [root]


def test_a_cluster_without_an_owner_file_is_removed_only_when_it_is_old(tmp_path: Path) -> None:
    legacy = cluster(tmp_path, "legacy")
    created = legacy.stat().st_ctime
    assert sweep_stale_clusters(tmp_path, now=created + LEGACY_MAX_AGE_S - 60) == []
    assert legacy.exists()
    assert sweep_stale_clusters(tmp_path, now=created + LEGACY_MAX_AGE_S + 60) == [legacy]
    assert not legacy.exists()


def test_only_arkpg_directories_are_considered(tmp_path: Path) -> None:
    other = tmp_path / "somebody-elses"
    other.mkdir()
    (tmp_path / "arkpg-a-file").write_text("not a directory")
    assert sweep_stale_clusters(tmp_path, now=10**12) == []
    assert other.exists() and (tmp_path / "arkpg-a-file").exists()


def test_a_stale_postmaster_file_naming_a_dead_process_does_not_stop_the_sweep(tmp_path: Path) -> None:
    stale = cluster(tmp_path, "crashed", dead_pid())
    (stale / "data" / "postmaster.pid").write_text(f"{dead_pid()}\n{stale / 'data'}\n")
    assert sweep_stale_clusters(tmp_path) == [stale]
    assert not stale.exists()


def test_a_postmaster_file_naming_somebody_elses_process_is_never_killed(tmp_path: Path) -> None:
    """The pid in a stale cluster's file might have been reused by a process that has nothing to do with PostgreSQL."""
    bystander = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(60)"])
    try:
        stale = cluster(tmp_path, "reused", dead_pid())
        (stale / "data" / "postmaster.pid").write_text(f"{bystander.pid}\n{stale / 'data'}\n")
        assert sweep_stale_clusters(tmp_path) == [stale]
        assert bystander.poll() is None  # still running
    finally:
        bystander.kill()
        bystander.wait()
