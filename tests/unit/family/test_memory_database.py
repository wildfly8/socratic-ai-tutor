"""The in-memory reference implementation of the storage ports: transactions, locks, repositories, the registry."""

from __future__ import annotations

import pytest

from socratic_ai_tutor.family.adapters.locks import LockTimeout
from socratic_ai_tutor.family.adapters.memory import LockModeError, MemoryDatabase, MemoryGateRows, MemoryHouseholds, MemoryTx
from socratic_ai_tutor.family.contracts import RegistryRow
from socratic_ai_tutor.family.domain.band import AgeBand, PartyKind
from socratic_ai_tutor.family.domain.household import Household
from socratic_ai_tutor.family.domain.learner_gate import Consent, LearnerGate
from tests.fixtures.family.world import LEARNER, OTHER_LEARNER, SHOWN, SPEECH, SPEECH_MOVED, VISION, World

CORE = frozenset({"core"})
GRANTED = LearnerGate(LEARNER, AgeBand.MINOR, Consent.GRANTED, CORE, "vpc-synthetic-1", frozenset(), 1, basis=PartyKind.GUARDIAN)  # a gate that is in force


def test_a_transaction_sees_its_own_writes_and_others_see_them_only_after_the_commit() -> None:
    db = MemoryDatabase()
    first, second = db.begin(0), db.begin(0)
    first.put("households", "h", "value")
    assert first.get("households", "h") == "value" and second.get("households", "h") is None
    first.commit()
    assert second.get("households", "h") == "value"  # READ COMMITTED: the next read sees the commit
    assert first.commit_seq == 1 and not first.is_open


def test_a_rollback_and_an_error_in_the_block_discard_everything() -> None:
    db = MemoryDatabase()
    tx = db.begin(0)
    tx.put("households", "h", "value")
    tx.append("outbox", ("topic", "payload"))
    tx.rollback()
    tx.rollback()  # harmless twice
    assert db.tables["households"] == {} and db.logs["outbox"] == [] and not tx.is_open
    with pytest.raises(RuntimeError, match="^boom$"), db.begin(0) as other:
        other.put("households", "h", "value")
        raise RuntimeError("boom")
    assert db.tables["households"] == {} and db.commit_seq == 0


def test_a_block_that_ends_the_transaction_itself_is_not_ended_again() -> None:
    db = MemoryDatabase()
    with db.begin(0) as tx:
        tx.put("households", "h", "v")
        tx.commit()
    assert db.tables["households"] == {"h": "v"} and db.commit_seq == 1
    with db.begin(0) as tx:
        tx.rollback()
    assert db.commit_seq == 1


def test_an_ended_transaction_refuses_every_use() -> None:
    tx = MemoryDatabase().begin(0)
    tx.commit()
    for use in (lambda: tx.get("households", "h"), lambda: tx.put("households", "h", 1), lambda: tx.delete("households", "h"),
                lambda: tx.items("households"), lambda: tx.append("outbox", 1), lambda: tx.lock_shared("k"),
                lambda: tx.lock_exclusive("k"), lambda: tx.after_commit(lambda seq: None), tx.commit):
        with pytest.raises(RuntimeError, match="^the transaction has ended$"):
            use()


def test_deletes_scans_and_appends_are_applied_at_the_commit_in_order() -> None:
    db = MemoryDatabase()
    with db.begin(0) as tx:
        tx.put("households", "b", 2)
        tx.put("households", "a", 1)
        tx.append("outbox", "first")
        tx.append("outbox", "second")
    with db.begin(0) as tx:
        tx.delete("households", "a")
        assert tx.get("households", "a") is None and tx.items("households") == [("b", 2)]
        tx.put("households", "c", 3)
        assert tx.items("households") == [("b", 2), ("c", 3)]
        assert db.tables["households"] == {"a": 1, "b": 2}  # not yet
    assert db.tables["households"] == {"b": 2, "c": 3} and db.logs["outbox"] == ["first", "second"]


def test_commit_callbacks_run_in_commit_order_with_the_sequence_number() -> None:
    db = MemoryDatabase()
    seen: list[tuple[str, int]] = []
    one, two = db.begin(0), db.begin(0)
    one.after_commit(lambda seq: seen.append(("one", seq)))
    two.after_commit(lambda seq: seen.append(("two", seq)))
    two.commit()
    one.commit()
    assert seen == [("two", 1), ("one", 2)]
    rolled = db.begin(0)
    rolled.after_commit(lambda seq: seen.append(("rolled", seq)))
    rolled.rollback()
    assert len(seen) == 2


def test_locks_last_until_the_transaction_ends_and_a_commit_releases_them() -> None:
    db = MemoryDatabase()
    holder, waiter = db.begin(0), db.begin(0)
    holder.lock_exclusive("row")
    assert holder.holds("row") == "exclusive"
    with pytest.raises(LockTimeout):
        waiter.lock_shared("row")
    holder.commit()
    waiter.lock_shared("row")
    assert waiter.holds("row") == "shared" and holder.holds("row") is None
    waiter.rollback()
    assert waiter.holds("row") is None


def test_a_commit_that_fails_in_a_callback_still_releases_the_locks() -> None:
    db = MemoryDatabase()
    tx = db.begin(0)
    tx.lock_exclusive("row")

    def broken(seq: int) -> None:
        raise ValueError("a callback broke")

    tx.after_commit(broken)
    with pytest.raises(ValueError):
        tx.commit()
    assert not tx.is_open
    db.begin(0).lock_exclusive("row")


def test_transactions_have_distinct_ids() -> None:
    db = MemoryDatabase()
    assert {db.begin().tx_id for _ in range(5)} == {f"tx-{n}" for n in range(1, 6)}


# --- the gate rows -----------------------------------------------------------------------------------------------------


def test_a_gate_row_is_created_once_and_is_visible_after_the_commit() -> None:
    world = World()
    with world.db.begin(0) as tx:
        assert world.gate_rows.create(tx, LearnerGate.new(LEARNER, AgeBand.MINOR)) is True
        assert world.gate_rows.create(tx, GRANTED) is False
        assert world.gate_rows.peek(tx, LEARNER) == LearnerGate.new(LEARNER, AgeBand.MINOR)
    with world.db.begin(0) as tx:
        assert world.gate_rows.create(tx, LearnerGate.new(LEARNER, AgeBand.MINOR)) is False
        assert world.gate_rows.peek(tx, LEARNER) == LearnerGate.new(LEARNER, AgeBand.MINOR)
        assert world.gate_rows.peek(tx, OTHER_LEARNER) is None
        assert world.gate_rows.read_shared(tx, OTHER_LEARNER) is None and world.gate_rows.read_exclusive(tx, OTHER_LEARNER) is None


def test_a_gate_row_is_written_only_under_the_exclusive_lock() -> None:
    world = World()
    world.new_learner()
    with world.db.begin(0) as tx:
        world.gate_rows.read_shared(tx, LEARNER)
        with pytest.raises(LockModeError, match="^a gate row is written under FOR UPDATE$"):
            world.gate_rows.write(tx, GRANTED)
    with world.db.begin(0) as tx:
        with pytest.raises(LockModeError):
            world.gate_rows.write(tx, GRANTED)  # no lock at all
        world.gate_rows.read_exclusive(tx, LEARNER)
        world.gate_rows.write(tx, GRANTED)
    assert world.gate().consent is Consent.GRANTED


def test_reads_wait_for_the_modes_the_database_defines() -> None:
    world = World()
    world.new_learner()
    updater = world.db.begin(0)
    world.gate_rows.read_exclusive(updater, LEARNER)
    for read in (world.gate_rows.read_shared, world.gate_rows.read_exclusive):
        with pytest.raises(LockTimeout):
            read(world.db.begin(0), LEARNER)
    assert world.gate_rows.peek(world.db.begin(0), LEARNER) == LearnerGate.new(LEARNER, AgeBand.MINOR)  # a peek takes no lock
    updater.rollback()


def test_the_ids_of_every_learner_with_a_gate_are_listed_in_order_including_the_transactions_own() -> None:
    world = World()
    world.new_learner(OTHER_LEARNER)
    with world.db.begin(0) as tx:
        world.gate_rows.create(tx, LearnerGate.new("learner-synthetic-0", AgeBand.MINOR))
        assert world.gate_rows.learner_ids(tx) == ("learner-synthetic-0", OTHER_LEARNER)
    with world.db.begin(0) as tx:
        assert world.gate_rows.learner_ids(tx) == ("learner-synthetic-0", OTHER_LEARNER)


def test_the_repositories_work_only_inside_this_databases_transactions() -> None:
    class Foreign:
        tx_id = "foreign"
        is_open = True

    rows = MemoryGateRows(MemoryDatabase())
    with pytest.raises(TypeError, match="^these repositories work inside a transaction of the in-memory database$"):
        rows.peek(Foreign(), LEARNER)
    assert isinstance(MemoryDatabase().begin(), MemoryTx)


# --- the outbox, the households, the records -----------------------------------------------------------------------------


def test_outbox_rows_are_numbered_in_commit_order_and_leave_the_pending_list_when_done() -> None:
    world = World()
    with world.db.begin(0) as tx:
        world.outbox.add(tx, "a", {"n": 1})
        world.outbox.add(tx, "b", {"n": 2})
    with world.db.begin(0) as tx:
        world.outbox.add(tx, "c", {"n": 3})
        assert len(world.outbox.pending()) == 2  # a row is visible once its transaction has committed
    assert [(r.row_id, r.topic, r.payload) for r in world.outbox.pending()] == [(1, "a", {"n": 1}), (2, "b", {"n": 2}),
                                                                                (3, "c", {"n": 3})]
    world.outbox.done(2)
    assert [r.row_id for r in world.outbox.pending()] == [1, 3]


def test_a_household_is_found_by_its_guardian_or_its_learner() -> None:
    world = World()
    scope, (learner,) = world.family()
    with world.db.begin(0) as tx:
        household = world.households.of_guardian(tx, scope.guardian_id)
        assert world.households.of_learner(tx, learner) == household and isinstance(household, Household)
        assert world.households.get(tx, household.household_id) == household
        assert world.households.of_guardian(tx, "guardian-synthetic-9") is None
        assert world.households.of_learner(tx, "learner-synthetic-9") is None
    assert isinstance(world.households, MemoryHouseholds)


# --- the registry ------------------------------------------------------------------------------------------------------------


def test_the_registry_names_an_entry_by_its_content_and_a_change_is_a_new_entry() -> None:
    world = World()
    assert world.registry.register(RegistryRow(SPEECH, CORE)) == SPEECH.hash  # the same content again: nothing changes
    assert len(world.registry.rows()) == 5  # the model provider, the audio platform, the speech provider, the notification provider, the vision provider
    world.registry.register(RegistryRow(SPEECH_MOVED, CORE))
    assert len(world.registry.rows()) == 6 and SPEECH_MOVED.hash != SPEECH.hash
    assert world.registry.required_for(CORE) == SHOWN | {SPEECH_MOVED.hash}


def test_an_entry_is_registered_for_one_set_of_scopes_only() -> None:
    world = World()
    with pytest.raises(ValueError, match="^an entry is registered once, for the scopes it was registered for$"):
        world.registry.register(RegistryRow(SPEECH, frozenset({"core", "audio"})))


def test_a_retired_entry_stays_for_old_disclosures_but_is_no_longer_required() -> None:
    world = World()
    world.registry.retire(SPEECH.hash)
    assert world.registry.required_for(CORE) == SHOWN - {SPEECH.hash}
    assert any(row.entry == SPEECH and not row.active for row in world.registry.rows())
    assert world.registry.required_for(frozenset({"vision"})) == frozenset({VISION.hash})
    assert world.registry.required_for(frozenset()) == frozenset()
    assert world.registry.required_for(frozenset({"core", "vision"})) == (SHOWN - {SPEECH.hash}) | {VISION.hash}
