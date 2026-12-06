"""The progress port of the child gate over `004-family`'s real gate (specs/002-learner-progress T036; specs/004-family
contracts/gate-port.md, "Replacing the stand-ins"): `FamilyGate` is the adapter that makes `ChildGate.token(tx, child_id)` the async
`share` and `read` the consumer and the stores use, and `ProgressPurgeTarget` is progress's entry in the deletion manifest of
`PurgeService` (FAM-D10). On the in-memory reference and on a throwaway PostgreSQL 16 (the family context's `make_world`).

What the swap must keep: the share lock is the gate row's, held for the whole block, so that a revocation either commits before it or
waits for it (FAM-P1); a block that is cancelled lets it go; the token says why a child gets nothing in the words `004` uses; and a
purge that the gate does not call for is refused, so that the job retries it instead of recording it as done."""

from __future__ import annotations

import asyncio
import threading
import time

import pytest

from socratic_ai_tutor.family.adapters.locks import LockTimeout
from socratic_ai_tutor.family.application.consent import ConsentDone
from socratic_ai_tutor.family.application.purge import PurgeService
from socratic_ai_tutor.family.contracts import ChildDeleted, GateToken
from socratic_ai_tutor.family.domain.child_gate import RequestDeletion, RevokeConsent
from socratic_ai_tutor.progress.adapters.family import FamilyGate, ProgressPurgeTarget, PurgeRefused
from socratic_ai_tutor.progress.adapters.memory import InMemoryProgressStore
from socratic_ai_tutor.progress.application.consumer import EvidenceConsumer
from socratic_ai_tutor.progress.application.ports import CORE_SCOPE, Handled, drop_reason
from tests.fixtures.family.world import CHILD, World
from tests.integration.progress.harness import evidence_row
from tests.property.progress.strategies import independent, supported


def gate_for(world: World, **options) -> FamilyGate:
    return FamilyGate(world.gates, lambda who: world.begin(30, who), **options)


def locked_out(world: World) -> bool:
    """Whether a revocation that may not wait is refused for a lock: someone holds the gate row."""
    try:
        world.command(CHILD, RevokeConsent())
    except LockTimeout:
        return True
    return False


def revoke_waiting(world: World) -> None:
    with world.begin(60, CHILD) as tx:  # waits for every holder of the row, as a guardian's revocation does
        world.gates.apply(tx, CHILD, RevokeConsent())


@pytest.mark.invariant("LRN-P1", "integration")
def test_a_share_block_yields_a_token_of_a_transaction_that_stays_open_and_holds_the_gate_row_until_the_block_ends(make_world) -> None:
    world = make_world()
    world.granted_child()

    async def scenario() -> GateToken:
        async with gate_for(world).share(CHILD) as token:
            assert isinstance(token, GateToken) and token.bound and token.current and token.child_id == CHILD
            assert (token.consent_granted, token.consent_status, token.consent_epoch) == (True, "granted", 1)
            assert CORE_SCOPE in token.scopes and drop_reason(token) is None
            assert locked_out(world) is True, "a revocation got through while a consumer held the share lock"
            return token

    token = asyncio.run(scenario())
    assert token.current is False, "a token that has ended must not be usable by a repository"
    assert locked_out(world) is False


@pytest.mark.invariant("LRN-P1", "integration")
def test_a_revocation_waits_for_the_block_that_holds_the_share_lock_and_the_next_block_says_why_nothing_is_applied(make_world) -> None:
    world = make_world()
    world.granted_child()
    committed = threading.Event()

    def revoke() -> None:
        revoke_waiting(world)
        committed.set()

    async def scenario() -> None:
        gate = gate_for(world)
        async with gate.share(CHILD) as token:
            thread = threading.Thread(target=revoke, daemon=True)
            thread.start()
            await asyncio.sleep(0.3)
            assert not committed.is_set() and token.consent_granted and drop_reason(token) is None  # the lock is still ours
        thread.join(30)
        assert committed.is_set()
        async with gate.share(CHILD) as after:
            assert (after.consent_granted, after.consent_status, after.consent_epoch) == (False, "revoked", 2)
            assert drop_reason(after) == "consent_revoked" and after.scopes == frozenset()

    asyncio.run(scenario())


@pytest.mark.invariant("LRN-P1", "integration")
def test_a_read_takes_the_token_in_a_transaction_that_has_ended_and_leaves_no_lock(make_world) -> None:
    world = make_world()
    world.granted_child()

    async def scenario() -> None:
        gate = gate_for(world)
        token = await gate.read(CHILD)
        assert token.consent_granted and token.current is False and drop_reason(token) is None
        assert locked_out(world) is False  # nothing is held: this revocation went through (it was only asking whether it could)
        revoked = await gate.read(CHILD)
        assert (revoked.consent_status, drop_reason(revoked)) == ("revoked", "consent_revoked")

    asyncio.run(scenario())


@pytest.mark.invariant("LRN-P1", "integration")
def test_the_statuses_of_the_real_gate_are_the_words_the_drop_reasons_know(make_world) -> None:
    world = make_world()
    world.new_child("child-synthetic-1")
    world.granted_child("child-synthetic-2")
    world.granted_child("child-synthetic-3")
    world.command("child-synthetic-3", RequestDeletion())

    async def scenario() -> dict[str, str | None]:
        gate = gate_for(world)
        reasons = {}
        for child in ("child-synthetic-1", "child-synthetic-2", "child-synthetic-3", "child-synthetic-9"):
            async with gate.share(child) as token:
                reasons[child] = drop_reason(token)
        return reasons

    assert asyncio.run(scenario()) == {"child-synthetic-1": "no_consent", "child-synthetic-2": None,
                                       "child-synthetic-3": "consent_deleted", "child-synthetic-9": "no_consent"}


@pytest.mark.invariant("LRN-P1", "integration")
def test_a_block_that_is_cancelled_in_the_middle_gives_the_gate_row_back(make_world) -> None:
    world = make_world()
    world.granted_child()

    async def scenario() -> None:
        inside = asyncio.Event()

        async def transaction() -> None:
            async with gate_for(world).share(CHILD):
                inside.set()
                await asyncio.sleep(30)

        task = asyncio.create_task(transaction())  # the relay's handler timeout cuts a consumer off
        await inside.wait()
        assert locked_out(world) is True
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task

    asyncio.run(scenario())
    assert locked_out(world) is False, "a cancelled consumer kept the gate row locked"


@pytest.mark.invariant("LRN-P1", "integration")
def test_a_block_that_outlives_the_longest_hold_has_a_token_that_is_no_longer_current_so_a_repository_refuses_it(make_world) -> None:
    world = make_world()
    world.granted_child()

    async def scenario() -> None:
        async with gate_for(world, max_hold_s=0.3).share(CHILD) as token:
            assert token.current is True
            deadline = time.monotonic() + 10
            while token.current and time.monotonic() < deadline:
                await asyncio.sleep(0.05)
            assert token.current is False and token.refusal(scope=CORE_SCOPE).code == "token-expired"  # type: ignore[union-attr]
            assert locked_out(world) is False, "the lock is let go with the hold"

    asyncio.run(scenario())


@pytest.mark.invariant("LRN-P1", "integration")
def test_a_gate_that_cannot_be_locked_in_time_raises_what_the_family_storage_raised_and_leaves_nothing_held(make_world) -> None:
    world = make_world()
    world.granted_child()
    holder = world.begin(30, CHILD)
    world.gate_rows.read_exclusive(holder, CHILD)  # a guardian's change is in the middle of its transaction

    async def scenario() -> None:
        gate = FamilyGate(world.gates, lambda who: world.begin(0.2, who))
        with pytest.raises(LockTimeout):
            async with gate.share(CHILD):
                raise AssertionError("a block was entered although the row could not be locked")
        with pytest.raises(LockTimeout):
            await gate.read(CHILD)
        holder.rollback()
        async with gate.share(CHILD) as token:
            assert token.consent_granted

    asyncio.run(scenario())


def test_the_longest_hold_is_positive() -> None:
    with pytest.raises(ValueError, match="^the longest hold of the gate is positive$"):
        FamilyGate(World().gates, lambda who: World().begin(None, who), max_hold_s=0)


# --- the deletion manifest ------------------------------------------------------------------------------------------------------


class Consumed:
    """The consumer and the store behind a purge target, over the real gate of a world."""

    def __init__(self, world: World) -> None:
        self.store = InMemoryProgressStore(gate_for(world))
        self.consumer = EvidenceConsumer(self.store)
        self.target = ProgressPurgeTarget(self.consumer)

    def apply(self, *records, child: str = CHILD) -> None:
        for record in records:
            result = asyncio.run(self.consumer.handle(evidence_row(record, learner=child)))
            assert result.handled is Handled.APPLIED, result

    def version(self, child: str = CHILD) -> int:
        async def read() -> int:
            async with self.store.begin(child, read_only=True) as tx:
                return (await tx.load()).version

        return asyncio.run(read())


@pytest.mark.invariant("LRN-P1", "integration")
def test_the_family_purge_job_empties_progress_for_a_deleted_child_and_only_for_that_child(make_world) -> None:
    world = make_world()
    scope, (child, other) = world.family(children=2)
    for who in (child, other):
        assert isinstance(world.consent.grant(scope, who, world.request()), ConsentDone)
    progress = Consumed(world)
    progress.apply(independent("evt-1", 0), supported("evt-2", hours=2), child=child)
    progress.apply(independent("evt-9", 0), child=other)
    assert progress.target.schema == "progress" and progress.version(child) == 2
    job = PurgeService(world.db, world.gates, world.households, world.purges, [progress.target], world.clock, expected=("progress",))
    world.consent.delete(scope, child)  # the gate closes at once; the job follows from the family.deletion message
    world.relay.pump()
    report = job.run()
    assert report.completed == (child,) and report.failed == ()
    assert progress.version(child) == 0 and progress.version(other) == 1
    records = asyncio.run(progress.store.processed_records())
    assert [r.learner_id for r in records if r.handled is Handled.APPLIED] == [other]
    assert job.run().completed == ()  # a finished job is not run again, and a purge that is asked for twice is harmless
    progress.target.purge(child)


@pytest.mark.invariant("LRN-P1", "integration")
def test_a_purge_before_the_gate_says_deleted_is_refused_so_the_job_keeps_the_schema_for_its_next_run(make_world) -> None:
    world = make_world()
    scope, (child,) = world.family()
    assert isinstance(world.consent.grant(scope, child, world.request()), ConsentDone)
    progress = Consumed(world)
    progress.apply(independent("evt-1", 0), child=child)
    with pytest.raises(PurgeRefused, match="^not_deleted$"):
        progress.target.purge(child)  # a purge on the word of a message alone would destroy a child's progress
    assert progress.version(child) == 1
    job = PurgeService(world.db, world.gates, world.households, world.purges, [progress.target], world.clock, expected=("progress",))
    job.schedule(ChildDeleted(child, 1))  # a message that is ahead of the gate, or a wrong one
    assert job.run().failed == ((child, "progress"),) and progress.version(child) == 1


@pytest.mark.invariant("LRN-P1", "integration")
@pytest.mark.parametrize("bad", ["", "has space", "x" * 101])
def test_a_purge_for_a_child_id_that_is_no_id_is_refused(make_world, bad: str) -> None:
    progress = Consumed(make_world())
    with pytest.raises(PurgeRefused, match="^invalid$"):
        progress.target.purge(bad)


@pytest.mark.invariant("LRN-P1", "integration")
def test_a_purge_called_from_inside_a_running_event_loop_still_runs(make_world) -> None:
    """The family job is synchronous and may be driven from a service that has a loop running in the calling thread."""
    world = make_world()
    scope, (child,) = world.family()
    world.consent.grant(scope, child, world.request())
    progress = Consumed(world)
    progress.apply(independent("evt-1", 0), child=child)
    world.consent.delete(scope, child)

    async def inside_a_loop() -> None:
        progress.target.purge(child)

    asyncio.run(inside_a_loop())
    assert progress.version(child) == 0
