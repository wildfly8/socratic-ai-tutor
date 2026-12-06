"""The in-memory store keeps the promises that the proofs assume of the database (specs/008-outcomes invariants.md A1): a transaction commits
all of its writes or none, the logs are only appended to, the locks are shared among readers and exclusive for a writer and are held to the
end of the transaction, and a snapshot is stored once under its name. `test_postgres_store.py` holds the PostgreSQL adapter to the same
promises. Synthetic data only."""

from __future__ import annotations

import asyncio
from dataclasses import replace

import pytest

from socratic_ai_tutor.outcomes.adapters.memory import InMemoryOutcomesStore
from socratic_ai_tutor.outcomes.domain import enrollment as E
from socratic_ai_tutor.outcomes.domain.exposure import ExposureLedger, SessionFact
from socratic_ai_tutor.outcomes.domain.rows import EnrollmentRow, SnapshotTables
from socratic_ai_tutor.outcomes.domain.snapshot import Snapshot
from tests.property.outcomes.strategies import at

LEARNER_1, LEARNER_2 = "learner-synthetic-1", "learner-synthetic-2"


def test_a_transaction_commits_all_of_its_writes_or_none() -> None:
    async def scenario() -> None:
        store = InMemoryOutcomesStore()
        async with store.begin() as tx:
            await tx.append("protocol:p-1", ["a"])
            assert await tx.read("protocol:p-1") == ["a"]  # a transaction reads its own writes
            async with store.begin() as other:
                assert await other.read("protocol:p-1") == []  # and nobody else does before the commit
        assert store.peek("protocol:p-1") == ["a"]
        ledger = ExposureLedger((SessionFact("lesson-1", frozenset({"w-00"}), frozenset(), at()),))
        with pytest.raises(RuntimeError, match="^a failure inside the transaction$"):
            async with store.begin() as tx:
                await tx.append("protocol:p-1", ["b"])
                await tx.save_ledger(LEARNER_1, ledger)
                raise RuntimeError("a failure inside the transaction")
        assert store.peek("protocol:p-1") == ["a"] and store.ledgers == {}  # a transaction that failed left nothing
        async with store.begin() as tx:
            await tx.append("protocol:p-1", ["b"])
            await tx.save_ledger(LEARNER_1, ledger)
        assert store.peek("protocol:p-1") == ["a", "b"]  # appended after what was there, never replacing it
        async with store.begin() as tx:
            assert await tx.ledger(LEARNER_1) == ledger and await tx.ledger(LEARNER_2) == ExposureLedger()

    asyncio.run(scenario())


def test_the_streams_are_listed_by_prefix_with_what_the_transaction_staged_and_a_stream_knows_its_learner() -> None:
    async def scenario() -> None:
        store = InMemoryOutcomesStore()
        async with store.begin() as tx:
            await tx.append(f"assessment:{LEARNER_1}:s-1", ["x"], learner_id=LEARNER_1)
        async with store.begin() as tx:
            await tx.append(f"assessment:{LEARNER_1}:s-2", ["y"], learner_id=LEARNER_1)
            await tx.append(f"offer:{LEARNER_1}", ["z"], learner_id=LEARNER_1)
            assert await tx.streams(f"assessment:{LEARNER_1}:") == [f"assessment:{LEARNER_1}:s-1", f"assessment:{LEARNER_1}:s-2"]
            assert await tx.streams(f"assessment:{LEARNER_2}:") == [] and await tx.streams("offer:") == [f"offer:{LEARNER_1}"]
            with pytest.raises(ValueError, match="^a learner id is a short identifier$"):
                await tx.append("offer:x", ["w"], learner_id="not an id")
        assert store.learner_of[f"assessment:{LEARNER_1}:s-1"] == LEARNER_1 and store.learner_of["offer:" + LEARNER_1] == LEARNER_1

    asyncio.run(scenario())


def test_a_learners_lock_is_shared_among_readers_exclusive_for_a_writer_and_released_at_the_end() -> None:
    async def scenario() -> None:
        store = InMemoryOutcomesStore()
        order: list[str] = []

        async def reader(name: str) -> None:
            async with store.begin() as tx:
                await tx.lock_learner(LEARNER_1, exclusive=False)
                order.append(f"{name} in")
                await asyncio.sleep(0.05)
                order.append(f"{name} out")

        async def writer() -> None:
            await asyncio.sleep(0.01)  # the readers are inside by now
            async with store.begin() as tx:
                await tx.lock_learner(LEARNER_1, exclusive=True)
                order.append("writer in")

        await asyncio.gather(reader("r1"), reader("r2"), writer())
        assert max(order.index("r1 in"), order.index("r2 in")) < min(order.index("r1 out"), order.index("r2 out"))  # readers overlap
        assert order.index("writer in") > max(order.index("r1 out"), order.index("r2 out"))  # a writer waits for all of them
        with pytest.raises(ValueError, match="^leaving$"):
            async with store.begin() as tx:
                await tx.lock_learner(LEARNER_1, exclusive=True)
                await tx.lock_register()
                raise ValueError("leaving")
        async with store.begin() as tx:  # released although the transaction failed
            await asyncio.wait_for(tx.lock_learner(LEARNER_1, exclusive=True), 1)
            await asyncio.wait_for(tx.lock_register(), 1)

    asyncio.run(scenario())


def test_a_transaction_holds_a_lock_once_and_never_upgrades_a_shared_one() -> None:
    async def scenario() -> None:
        store = InMemoryOutcomesStore()
        async with store.begin() as tx:
            for _ in range(2):  # asking again waits for nothing: the transaction already holds it
                await asyncio.wait_for(tx.lock_learner(LEARNER_1, exclusive=True), 1)
                await asyncio.wait_for(tx.lock_register(), 1)
            await asyncio.wait_for(tx.lock_learner(LEARNER_1, exclusive=False), 1)  # an exclusive lock covers a shared one
        async with store.begin() as tx:
            await tx.lock_learner(LEARNER_2, exclusive=False)
            await asyncio.wait_for(tx.lock_learner(LEARNER_2, exclusive=False), 1)
            with pytest.raises(RuntimeError, match="^a transaction does not upgrade a shared lock of a learner$"):
                await tx.lock_learner(LEARNER_2, exclusive=True)
            with pytest.raises(ValueError, match="^a learner id is a short identifier$"):
                await tx.lock_learner("not an id", exclusive=False)

    asyncio.run(scenario())


def test_the_register_lock_is_one_lock_for_everyone() -> None:
    async def scenario() -> None:
        store = InMemoryOutcomesStore()
        order: list[str] = []

        async def holder(name: str, pause: float) -> None:
            async with store.begin() as tx:
                await tx.lock_register()
                order.append(f"{name} in")
                await asyncio.sleep(pause)
                order.append(f"{name} out")

        await asyncio.gather(holder("first", 0.05), holder("second", 0))
        assert order == ["first in", "first out", "second in", "second out"]  # never two inside together

    asyncio.run(scenario())


def test_a_snapshot_is_stored_once_under_its_name_and_never_replaced() -> None:
    async def scenario() -> None:
        store = InMemoryOutcomesStore()
        tables = SnapshotTables(enrollments=(EnrollmentRow("p-1", "A", "typical", "completed"),))
        snapshot = Snapshot.build("a" * 64, at(), tables)
        async with store.begin() as tx:
            assert await tx.snapshot(snapshot.hash) is None
            await tx.put_snapshot(snapshot)
            assert await tx.snapshot(snapshot.hash) == snapshot  # visible to its own transaction
        async with store.begin() as tx:
            await tx.put_snapshot(snapshot)  # the same again: nothing changes
            forged = replace(snapshot, tables=SnapshotTables())  # other content under the same name
            with pytest.raises(ValueError, match="^a snapshot is never replaced$"):
                await tx.put_snapshot(forged)
        assert store.snapshots == {snapshot.hash: snapshot} and snapshot.verify()

    asyncio.run(scenario())


def test_a_learners_enrollment_is_found_in_the_register_log_and_an_unknown_learner_has_none() -> None:
    async def scenario() -> None:
        store = InMemoryOutcomesStore()
        async with store.begin() as tx:
            assert await tx.enrollment_of(LEARNER_1) is None  # no register yet
            await tx.append("register:register-2027", [E.RegisterOpened("register-2027", "a" * 64),
                                                       E.Enrolled(1, LEARNER_1, "participant-1", "A", "typical", 1, at(), "owner-msg-1", at())])
        async with store.begin() as tx:
            found = await tx.enrollment_of(LEARNER_1)
            assert found is not None and (found.seq, found.arm, found.participant_key) == (1, "A", "participant-1")
            assert await tx.enrollment_of(LEARNER_2) is None

    asyncio.run(scenario())


def test_a_learners_stream_names_its_learner_and_no_other_stream_does_as_the_database_demands() -> None:
    """The migration's CHECK (`scope = 'learner'` exactly when `learner_id` is set): a store that let a learner's rows go in without the learner, or another
    stream's with one, would be a store whose tests pass where the database would refuse (`purge_learner` and row-level security read that column)."""
    async def scenario() -> None:
        store = InMemoryOutcomesStore()
        message = "^a learner's stream names its learner and no other stream does$"
        async with store.begin() as tx:
            for stream in ("assessment:learner-synthetic-1:s-1", "offer:learner-synthetic-1", "survey:learner-synthetic-1"):
                with pytest.raises(ValueError, match=message):
                    await tx.append(stream, ["x"])
            for stream in ("protocol:p-1", "decisions:" + "a" * 64, "register:r-1"):
                with pytest.raises(ValueError, match=message):
                    await tx.append(stream, ["x"], learner_id=LEARNER_1)
            assert await tx.streams("") == []  # a refused append staged nothing
            await tx.append("offer:learner-synthetic-1", ["ok"], learner_id=LEARNER_1)
            await tx.append("register:r-1", ["ok"])
        assert store.learner_of == {"offer:learner-synthetic-1": LEARNER_1, "register:r-1": None}

    asyncio.run(scenario())
