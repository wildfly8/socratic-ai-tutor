"""The in-memory progress store: the semantics every `ProgressUnitOfWork` must have (invariants.md A1, A2, A4 and A5), as the PostgreSQL
adapter has them: atomic commit and rollback of everything a transaction staged (the records of one event included), the gate's
share lock held for the whole transaction, one writer per learner at a time, a read-only snapshot."""

from __future__ import annotations

import asyncio
from contextlib import asynccontextmanager

import pytest

from socratic_ai_tutor.family.contracts import GateRefused
from socratic_ai_tutor.progress.adapters.memory import InMemoryProgressStore
from socratic_ai_tutor.progress.application.ports import Handled, ProcessedRecord, ReadOnlyTransaction
from socratic_ai_tutor.progress.domain.evidence import Outcome
from socratic_ai_tutor.progress.domain.progress import LearnerProgress
from tests.integration.progress.fakes import DELETED, GRANTED, NONE, REVOKED, Crash, FakeGate, FakeTx
from tests.property.progress.strategies import LEARNER, event_records, independent, progress_of, session_fact, supported

OTHER = "learner-synthetic-2"


def run(coroutine):
    return asyncio.run(coroutine)


def applied(event_id: str, learner: str | None = LEARNER) -> ProcessedRecord:
    return ProcessedRecord(event_id, "tutoring.evidence", Handled.APPLIED, None, learner)


def keys(progress: LearnerProgress) -> list[tuple[str, str]]:
    return sorted(progress.evidence)


def test_a_learner_the_store_has_never_seen_has_new_progress() -> None:
    async def scenario() -> None:
        store = InMemoryProgressStore(FakeGate())
        async with store.begin(LEARNER) as tx:
            assert await tx.load() == LearnerProgress(LEARNER)

    run(scenario())


def test_a_committed_transaction_is_visible_to_the_next_one() -> None:
    async def scenario() -> None:
        store = InMemoryProgressStore(FakeGate())
        state = progress_of(independent("evt-1"), supported("evt-2", hours=1), session_fact("close-1"))
        async with store.begin(LEARNER) as tx:
            await tx.save(state)
            await tx.record_processed(applied("evt-1"))
        async with store.begin(LEARNER, read_only=True) as tx:
            assert await tx.load() == state
        assert [r.event_id for r in await store.processed_records()] == ["evt-1"] and await store.learner_ids() == [LEARNER]

    run(scenario())


def test_a_transaction_sees_its_own_writes() -> None:
    async def scenario() -> None:
        store = InMemoryProgressStore(FakeGate())
        state = progress_of(independent("evt-1"))
        async with store.begin(LEARNER) as tx:
            await tx.save(state)
            assert await tx.load() == state

    run(scenario())


def test_a_transaction_that_raises_changes_nothing_not_even_part_of_an_event() -> None:
    async def scenario() -> None:
        store = InMemoryProgressStore(FakeGate())
        before = progress_of(independent("evt-1"))
        async with store.begin(LEARNER) as tx:
            await tx.save(before)
        two_concepts = event_records("evt-2", Outcome.SUPPORTED, ("c-valid-argument", "c-sound-argument"), hours=1)
        with pytest.raises(Crash):
            async with store.begin(LEARNER) as tx:
                await tx.save(progress_of(independent("evt-1"), *two_concepts))  # both records of the event
                await tx.record_processed(applied("evt-2"))
                await tx.purge()
                raise Crash("killed")
        async with store.begin(LEARNER, read_only=True) as tx:
            assert await tx.load() == before
        assert await store.processed_records() == []

    run(scenario())


def test_the_records_of_one_event_are_committed_together() -> None:
    async def scenario() -> None:
        store = InMemoryProgressStore(FakeGate())
        records = event_records("evt-1", Outcome.INDEPENDENT, ("c-modus-ponens", "c-valid-argument", "c-fallacy"))
        async with store.begin(LEARNER) as tx:
            await tx.save(progress_of(*records))
            await tx.record_processed(applied("evt-1"))
        async with store.begin(LEARNER, read_only=True) as tx:
            state = await tx.load()
        assert keys(state) == [("evt-1", "c-fallacy"), ("evt-1", "c-modus-ponens"), ("evt-1", "c-valid-argument")] and state.version == 3

    run(scenario())


def test_the_gate_is_read_inside_the_transaction_and_its_share_lock_is_held_until_the_end() -> None:
    async def scenario() -> None:
        gate = FakeGate()
        store = InMemoryProgressStore(gate)
        order: list[str] = []

        async def consumer() -> None:
            async with store.begin(LEARNER) as tx:
                assert tx.token == gate.token_of(LEARNER) and tx.token.consent_status == GRANTED
                order.append("transaction opened")
                await asyncio.sleep(0.02)
                order.append("transaction closing")

        async def guardian() -> None:
            await asyncio.sleep(0.005)
            await gate.change(LEARNER, status=REVOKED)  # waits for the exclusive lock
            order.append("consent revoked")

        await asyncio.gather(consumer(), guardian())
        assert order == ["transaction opened", "transaction closing", "consent revoked"]
        assert gate.share_locks_taken == 1

    run(scenario())


def test_a_read_only_transaction_cannot_write_and_does_not_take_the_learner_lock() -> None:
    async def scenario() -> None:
        store = InMemoryProgressStore(FakeGate())
        async with store.begin(LEARNER) as writer:
            await writer.save(progress_of(independent("evt-1")))
            async with store.begin(LEARNER, read_only=True) as reader:  # not blocked by the writer
                assert (await reader.load()).version == 0  # sees only what was committed
                for write in (reader.save(progress_of(independent("evt-1"))), reader.record_processed(applied("evt-1")), reader.purge()):
                    with pytest.raises(ReadOnlyTransaction, match="^this transaction is read-only$"):
                        await write

    run(scenario())


def test_saving_the_progress_of_another_learner_is_refused() -> None:
    async def scenario() -> None:
        store = InMemoryProgressStore(FakeGate())
        async with store.begin(LEARNER) as tx:
            with pytest.raises(ValueError, match="^this transaction belongs to another learner$"):
                await tx.save(progress_of(independent("evt-1"), learner=OTHER))

    run(scenario())


def test_an_invalid_learner_id_is_refused_before_anything_is_locked() -> None:
    async def scenario() -> None:
        gate = FakeGate()
        store = InMemoryProgressStore(gate)
        with pytest.raises(ValueError, match="^a learner id is a short identifier$"):
            async with store.begin("has space"):
                raise AssertionError("not reached")
        assert gate.share_locks_taken == 0

    run(scenario())


def test_an_applied_row_stands_and_any_other_row_is_replaced_by_a_later_outcome() -> None:
    async def scenario() -> None:
        store = InMemoryProgressStore(FakeGate())
        dropped = ProcessedRecord("evt-1", "tutoring.evidence", Handled.DROPPED, "consent_revoked", None)
        async with store.begin(LEARNER) as tx:
            await tx.record_processed(dropped)
            await tx.record_processed(ProcessedRecord("evt-2", "tutoring.evidence", Handled.DROPPED, "malformed", LEARNER))
        assert {r.event_id: r.reason for r in await store.processed_records()} == {"evt-1": "consent_revoked", "evt-2": "malformed"}
        async with store.begin(LEARNER) as tx:  # delivered again under a new consent: now applied
            await tx.record_processed(applied("evt-1"))
            await tx.record_processed(ProcessedRecord("evt-1", "tutoring.evidence", Handled.DUPLICATE, None, LEARNER))  # leaves it
        async with store.begin(LEARNER) as tx:
            await tx.record_processed(ProcessedRecord("evt-1", "tutoring.evidence", Handled.DROPPED, "consent_revoked", None))
            await tx.record_processed(ProcessedRecord("evt-2", "tutoring.evidence", Handled.DROPPED, "unknown_schema", LEARNER))
        rows = {r.event_id: r for r in await store.processed_records()}
        assert rows["evt-1"] == applied("evt-1") and rows["evt-2"].reason == "unknown_schema"

    run(scenario())


def test_purge_removes_the_learners_progress_reports_and_applied_rows_but_not_other_learners_or_consent_drops() -> None:
    async def scenario() -> None:
        store = InMemoryProgressStore(FakeGate())
        state, _ = progress_of(independent("evt-1"), session_fact("close-1")).render_report()
        async with store.begin(LEARNER) as tx:
            await tx.save(state)
            await tx.record_processed(applied("evt-1"))
            await tx.record_processed(ProcessedRecord("evt-8", "tutoring.evidence", Handled.DROPPED, "malformed", LEARNER))
        async with store.begin(OTHER) as tx:
            await tx.save(progress_of(independent("evt-3"), learner=OTHER))
            await tx.record_processed(applied("evt-3", OTHER))
        async with store.begin(LEARNER) as tx:
            await tx.record_processed(ProcessedRecord("evt-9", "tutoring.evidence", Handled.DROPPED, "consent_revoked", None))
        async with store.begin(LEARNER) as tx:
            await tx.purge()
            assert await tx.load() == LearnerProgress(LEARNER)  # inside the transaction already
        async with store.begin(LEARNER, read_only=True) as tx:
            assert await tx.load() == LearnerProgress(LEARNER)
        assert sorted(r.event_id for r in await store.processed_records()) == ["evt-3", "evt-9"]
        assert await store.learner_ids() == [OTHER]

    run(scenario())


def test_writes_after_a_purge_in_the_same_transaction_are_kept() -> None:
    async def scenario() -> None:
        store = InMemoryProgressStore(FakeGate())
        async with store.begin(LEARNER) as tx:
            await tx.save(progress_of(independent("evt-1")))
        async with store.begin(LEARNER) as tx:
            await tx.purge()
            await tx.save(progress_of(independent("evt-5")))
        async with store.begin(LEARNER, read_only=True) as tx:
            assert keys(await tx.load()) == [("evt-5", "c-modus-ponens")]

    run(scenario())


def test_the_transactions_of_one_learner_run_one_at_a_time_so_no_update_is_lost() -> None:
    async def scenario() -> None:
        store = InMemoryProgressStore(FakeGate())

        async def add(event_id: str, hours: float) -> None:
            async with store.begin(LEARNER) as tx:
                state = await tx.load()
                await asyncio.sleep(0.005)  # a slow transaction: a second one that did not wait would overwrite its result
                await tx.save(state.apply_evidence(independent(event_id, hours))[0])

        await asyncio.gather(add("evt-1", 0), add("evt-2", 1), add("evt-3", 2))
        async with store.begin(LEARNER, read_only=True) as tx:
            assert [event for event, _ in keys(await tx.load())] == ["evt-1", "evt-2", "evt-3"]

    run(scenario())


def test_two_learners_do_not_wait_for_each_other_or_share_anything() -> None:
    async def scenario() -> None:
        store = InMemoryProgressStore(FakeGate())
        async with store.begin(LEARNER) as first:
            async with store.begin(OTHER) as second:  # the first transaction is still open
                await second.save(progress_of(independent("evt-2"), learner=OTHER))
            await first.save(progress_of(independent("evt-1")))
        async with store.begin(OTHER, read_only=True) as tx:
            assert keys(await tx.load()) == [("evt-2", "c-modus-ponens")]
        assert sorted(await store.learner_ids()) == [LEARNER, OTHER]

    run(scenario())


def test_what_a_caller_loaded_is_not_changed_by_a_later_transaction() -> None:
    async def scenario() -> None:
        store = InMemoryProgressStore(FakeGate())
        async with store.begin(LEARNER) as tx:
            await tx.save(progress_of(independent("evt-1")))
        async with store.begin(LEARNER, read_only=True) as tx:
            snapshot = await tx.load()
        async with store.begin(LEARNER) as tx:
            await tx.save(progress_of(independent("evt-1"), supported("evt-2", hours=1)))
        assert snapshot.version == 1  # a read sees one snapshot (repeatable read, S4.2)

    run(scenario())


@pytest.mark.invariant("LRN-P1", "unit")
@pytest.mark.parametrize(("status", "scopes", "code"), [
    (REVOKED, frozenset({"core"}), "consent-not-granted"),
    (DELETED, frozenset({"core"}), "consent-not-granted"),
    (NONE, frozenset({"core"}), "consent-not-granted"),
    (GRANTED, frozenset({"audio"}), "scope-missing"),
    (GRANTED, frozenset(), "scope-missing"),
])
def test_a_repository_refuses_to_save_under_a_token_that_does_not_permit_it(status: str, scopes: frozenset, code: str) -> None:
    """A3 of FAM-P1: the consumer checks the drop reason first, and the repository asks the token again before it writes."""

    async def scenario() -> None:
        store = InMemoryProgressStore(FakeGate(status, scopes))
        async with store.begin(LEARNER) as tx:
            with pytest.raises(GateRefused) as refused:
                await tx.save(progress_of(independent("evt-1")))
            assert refused.value.refusal.code == code and str(refused.value) == code
        async with store.begin(LEARNER, read_only=True) as tx:
            assert (await tx.load()).version == 0

    run(scenario())


@pytest.mark.invariant("LRN-P1", "unit")
def test_a_repository_refuses_to_save_under_a_token_whose_transaction_has_ended() -> None:
    class ExpiredGate(FakeGate):
        """A gate whose token outlives its transaction, as a hold that lapsed or a token kept across transactions does."""

        @asynccontextmanager
        async def share(self, learner_id):
            yield self.token_of(learner_id, FakeTx(1, open=False))

    async def scenario() -> None:
        store = InMemoryProgressStore(ExpiredGate())
        async with store.begin(LEARNER) as tx:
            with pytest.raises(GateRefused) as refused:
                await tx.save(progress_of(independent("evt-1")))
            assert refused.value.refusal.code == "token-expired"

    run(scenario())


@pytest.mark.invariant("LRN-P1", "unit")
def test_a_repository_refuses_to_save_under_a_token_that_was_never_read_in_a_transaction() -> None:
    class UnboundGate(FakeGate):
        def token_of(self, learner_id, tx=None):  # type: ignore[override]
            return super().token_of(learner_id, None)

    async def scenario() -> None:
        store = InMemoryProgressStore(UnboundGate())
        async with store.begin(LEARNER) as tx:
            with pytest.raises(GateRefused) as refused:
                await tx.save(progress_of(independent("evt-1")))
            assert refused.value.refusal.code == "token-unbound"

    run(scenario())


@pytest.mark.invariant("LRN-P1", "unit")
def test_a_purge_and_a_drop_record_are_not_refused_without_consent_because_they_write_nothing_about_a_learner() -> None:
    async def scenario() -> None:
        gate = FakeGate()
        store = InMemoryProgressStore(gate)
        async with store.begin(LEARNER) as tx:
            await tx.save(progress_of(independent("evt-1")))
        await gate.change(LEARNER, status=DELETED)
        async with store.begin(LEARNER) as tx:
            await tx.record_processed(ProcessedRecord("evt-2", "tutoring.evidence", Handled.DROPPED, "consent_deleted", None))
            await tx.purge()
        async with store.begin(LEARNER, read_only=True) as tx:
            assert (await tx.load()).version == 0
        assert [r.event_id for r in await store.processed_records()] == ["evt-2"]

    run(scenario())
