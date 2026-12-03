"""Row locks with PostgreSQL's semantics: the share and exclusive modes, the queue, the timeouts, the release."""

from __future__ import annotations

import threading
import time

import pytest

from socratic_ai_tutor.family.adapters.locks import LockTimeout, RowLocks


def test_any_number_of_transactions_share_a_row() -> None:
    locks = RowLocks()
    for tx in ("t1", "t2", "t3"):
        locks.acquire_shared("row", tx, 0)
    assert [locks.holds("row", tx) for tx in ("t1", "t2", "t3", "t4")] == ["shared", "shared", "shared", None]


def test_an_exclusive_lock_waits_for_every_share_holder_and_excludes_everyone() -> None:
    locks = RowLocks()
    locks.acquire_shared("row", "t1", 0)
    with pytest.raises(LockTimeout, match="^an exclusive lock was not granted in time$"):
        locks.acquire_exclusive("row", "t2", 0)
    locks.release_all("t1")
    locks.acquire_exclusive("row", "t2", 0)
    assert locks.holds("row", "t2") == "exclusive"
    with pytest.raises(LockTimeout, match="^a share lock was not granted in time$"):
        locks.acquire_shared("row", "t3", 0)
    with pytest.raises(LockTimeout):
        locks.acquire_exclusive("row", "t3", 0)


def test_a_transaction_may_ask_again_and_may_upgrade_when_it_is_alone() -> None:
    locks = RowLocks()
    locks.acquire_shared("row", "t1", 0)
    locks.acquire_shared("row", "t1", 0)
    locks.acquire_exclusive("row", "t1", 0)  # the only share holder upgrades
    assert locks.holds("row", "t1") == "exclusive"
    locks.acquire_exclusive("row", "t1", 0)
    locks.acquire_shared("row", "t1", 0)  # asking for less keeps what it has
    assert locks.holds("row", "t1") == "exclusive"


def test_an_upgrade_waits_for_the_other_share_holders() -> None:
    locks = RowLocks()
    locks.acquire_shared("row", "t1", 0)
    locks.acquire_shared("row", "t2", 0)
    with pytest.raises(LockTimeout):
        locks.acquire_exclusive("row", "t1", 0)
    assert locks.holds("row", "t1") == "shared"


def test_rows_are_independent() -> None:
    locks = RowLocks()
    locks.acquire_exclusive("a", "t1", 0)
    locks.acquire_exclusive("b", "t2", 0)
    locks.release_all("t1")
    assert locks.holds("a", "t1") is None and locks.holds("b", "t2") == "exclusive"
    assert locks.holds("never-locked", "t1") is None


def test_release_frees_every_row_of_the_transaction_and_is_harmless_twice() -> None:
    locks = RowLocks()
    locks.acquire_shared("a", "t1", 0)
    locks.acquire_exclusive("b", "t1", 0)
    locks.release_all("t1")
    locks.release_all("t1")
    locks.acquire_exclusive("a", "t2", 0)
    locks.acquire_exclusive("b", "t2", 0)


def test_a_waiting_exclusive_request_goes_ahead_of_later_share_requests() -> None:
    locks = RowLocks()
    locks.acquire_shared("row", "reader-1", 0)
    order: list[str] = []
    writer = threading.Thread(target=lambda: (locks.acquire_exclusive("row", "writer", 5), order.append("writer"),
                                              locks.release_all("writer")))
    writer.start()
    time.sleep(0.1)  # the writer is queued behind reader-1
    with pytest.raises(LockTimeout):
        locks.acquire_shared("row", "reader-2", 0)  # a later reader waits behind the queued writer
    locks.release_all("reader-1")
    writer.join(5)
    locks.acquire_shared("row", "reader-2", 1)
    assert order == ["writer"] and locks.holds("row", "reader-2") == "shared"


def test_a_writer_that_gives_up_lets_the_readers_through_again() -> None:
    locks = RowLocks()
    locks.acquire_shared("row", "reader-1", 0)
    with pytest.raises(LockTimeout):
        locks.acquire_exclusive("row", "writer", 0.05)
    locks.acquire_shared("row", "reader-2", 0)
    assert locks.holds("row", "reader-2") == "shared"


def test_a_waiter_is_woken_when_the_holder_ends() -> None:
    locks = RowLocks()
    locks.acquire_exclusive("row", "t1", 0)
    got = []
    waiter = threading.Thread(target=lambda: (locks.acquire_shared("row", "t2", 5), got.append(locks.holds("row", "t2"))))
    waiter.start()
    time.sleep(0.05)
    assert got == []
    locks.release_all("t1")
    waiter.join(5)
    assert got == ["shared"]
