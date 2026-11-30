"""The permit of a call to a speech vendor over `004-family`'s real gate (specs/006-voice VOX-D20, FAM-P2 S3 and S4; specs/004-family
contracts/gate-port.md, "Replacing the stand-ins"). On the in-memory reference and on a throwaway PostgreSQL 16 (the family context's
`make_world`, `tests/integration/voice/conftest.py`).

What is checked is what the swap added: the permit is the gate's own `GateToken`, of a transaction that stays open for exactly one call
and holds the child's gate row shared (a revocation, which takes the row exclusively, waits for the call, and the next permit says
revoked); a token that has ended permits nothing; a permit that is cancelled, or never given back, lets the row go; and a gate that
cannot be read is `GateUnavailable`, with nothing said of why."""

from __future__ import annotations

import asyncio
import threading
import time
from contextlib import contextmanager

import pytest

from arkacademy.family.adapters.locks import LockTimeout
from arkacademy.family.contracts import GateToken
from arkacademy.family.domain.child_gate import RevokeConsent, UpdateConsent
from arkacademy.voice.adapters.azure_speech import AzureSpeechConfig
from arkacademy.voice.adapters.family_gate import GatePermits
from arkacademy.voice.application.ports import GateUnavailable
from tests.fixtures.family.world import AZURE, CHILD, SHOWN, World

CORE = frozenset({"core"})
ENTRY = AzureSpeechConfig().processor_entry()


def permits_for(world: World, *, child: str = CHILD, **options) -> GatePermits:
    """Permits over the child's gate. The end of a block waits for the gate's transaction as long as it takes (a loaded machine may take
    seconds), so that what a test asserts after a block is deterministic; the bounded wait is tested on its own."""
    return GatePermits(world.gates.audio_gate(child), **{"release_wait_s": 30.0, **options})


def permit_threads() -> list[threading.Thread]:
    return [thread for thread in threading.enumerate() if thread.name == "voice-permit" and thread.is_alive()]


def settled(timeout_s: float = 20.0) -> bool:
    """Whether every thread that holds a permit, or waits for the gate row to have one, has ended: a thread that was late to the row
    may still be on its way to it, and the row is free only when the last of them is done."""
    deadline = time.monotonic() + timeout_s
    while permit_threads() and time.monotonic() < deadline:
        time.sleep(0.02)
    return not permit_threads()


def consenting_world(make_world) -> World:
    world = make_world()
    world.granted_child(scopes=CORE, disclosure=SHOWN)
    return world


def locked_out(world: World) -> bool:
    """Whether a change of consent that may not wait is refused for a lock: someone holds the gate row."""
    try:
        world.command(CHILD, UpdateConsent(CORE, SHOWN, frozenset()))
    except LockTimeout:
        return True
    return False


def test_the_adapters_entry_is_the_entry_the_family_registry_lists_for_the_core_scope() -> None:
    """The guardian is shown, and accepts, the entry that the adapter declares: a drift of one word would make every call refuse."""
    assert ENTRY == AZURE and ENTRY.hash == AZURE.hash


@pytest.mark.invariant("FAM-P2", "integration")
def test_the_permit_is_a_token_of_a_transaction_that_stays_open_for_the_block_and_holds_the_gate_row_shared(make_world) -> None:
    world = consenting_world(make_world)

    async def scenario() -> GateToken:
        async with permits_for(world).permit() as permit:
            assert isinstance(permit, GateToken) and permit.current and permit.bound and permit.child_id == CHILD
            assert permit.permits(ENTRY) is True and permit.permits(ENTRY, "lesson") is True
            assert locked_out(world) is True, "a change of consent got through while a call held its permit"
            assert permit.consent_granted and permit.scopes == CORE and permit.consent_epoch == 1
            return permit

    permit = asyncio.run(scenario())
    assert permit.current is False and permit.permits(ENTRY) is False, "a token that has ended must permit nothing"
    assert locked_out(world) is False


@pytest.mark.invariant("FAM-P2", "integration")
def test_every_call_gets_a_permit_of_its_own_and_a_change_between_two_calls_is_seen_by_the_second(make_world) -> None:
    world = consenting_world(make_world)

    async def scenario() -> None:
        permits = permits_for(world)
        async with permits.permit() as first:
            assert first.permits(ENTRY) is True and first.consent_epoch == 1
        world.command(CHILD, UpdateConsent(CORE, frozenset(), frozenset()))  # the guardian takes the vendor out of the disclosure
        async with permits.permit() as second:
            assert second is not first and second.consent_epoch == 2 and second.permits(ENTRY) is False
        assert first.permits(ENTRY) is False  # and the first one, which had ended, stays ended

    asyncio.run(scenario())


@pytest.mark.invariant("FAM-P2", "integration")
def test_a_revocation_waits_for_the_call_that_holds_a_permit_and_the_next_permit_says_revoked(make_world) -> None:
    world = consenting_world(make_world)
    committed = threading.Event()

    def revoke() -> None:
        with world.begin(30, CHILD) as tx:
            world.gates.apply(tx, CHILD, RevokeConsent())
        committed.set()

    async def scenario() -> None:
        permits = permits_for(world)
        async with permits.permit() as permit:
            thread = threading.Thread(target=revoke, daemon=True)
            thread.start()
            await asyncio.sleep(0.3)
            assert not committed.is_set() and permit.permits(ENTRY) is True, "the revocation did not wait for the call"
            assert world.gate().consent.value == "granted"  # the committed row, read without a lock
        thread.join(15)
        assert committed.is_set() and world.gate().consent.value == "revoked"
        async with permits.permit() as after:
            assert after.consent_granted is False and after.permits(ENTRY) is False

    asyncio.run(scenario())


@pytest.mark.invariant("FAM-P2", "integration")
def test_a_permit_for_a_revoked_or_unknown_child_is_a_token_that_permits_nothing(make_world) -> None:
    world = consenting_world(make_world)
    world.command(CHILD, RevokeConsent())

    async def scenario() -> None:
        async with permits_for(world).permit() as revoked, permits_for(world, child="child-synthetic-9").permit() as unknown:
            assert revoked.permits(ENTRY) is False and unknown.permits(ENTRY) is False
            assert (revoked.consent_status, unknown.consent_status) == ("revoked", "none")

    asyncio.run(scenario())


@pytest.mark.invariant("FAM-P2", "integration")
def test_a_permit_that_is_cancelled_in_the_middle_of_a_call_gives_the_gate_row_back(make_world) -> None:
    world = consenting_world(make_world)

    async def scenario() -> None:
        inside = asyncio.Event()

        async def call() -> None:
            async with permits_for(world).permit():
                inside.set()
                await asyncio.sleep(30)

        task = asyncio.create_task(call())
        await inside.wait()
        assert locked_out(world) is True
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task
        assert await asyncio.to_thread(settled), "the thread that held the permit did not end"

    asyncio.run(scenario())
    assert locked_out(world) is False, "a cancelled call kept the gate row locked"


@pytest.mark.invariant("FAM-P2", "integration")
def test_a_permit_that_is_never_given_back_is_let_go_after_the_longest_hold(make_world) -> None:
    """The gateway died holding a permit: the gate row is not pinned for ever."""
    world = consenting_world(make_world)

    async def scenario() -> None:
        permit = permits_for(world, max_hold_s=0.6).permit()
        await permit.__aenter__()  # entered, and never exited
        assert locked_out(world) is True
        assert await asyncio.to_thread(settled), "the permit that was never given back was never let go"

    asyncio.run(scenario())
    assert locked_out(world) is False


@pytest.mark.invariant("FAM-P2", "integration")
def test_a_gate_that_is_locked_for_longer_than_the_wait_is_unavailable_and_the_row_is_not_pinned_when_it_frees(make_world) -> None:
    """A guardian's change is in the middle of its transaction: no permit is given within `acquire_timeout_s`, nothing is sent, and the
    thread that went on waiting for the row lets it go the moment it gets it."""
    world = consenting_world(make_world)
    holder = world.begin(30, CHILD)
    world.gate_rows.read_exclusive(holder, CHILD)

    async def scenario() -> None:
        permits = permits_for(world, acquire_timeout_s=0.2)
        started = time.monotonic()
        with pytest.raises(GateUnavailable, match="^the child gate could not be read$") as failure:
            async with permits.permit():
                raise AssertionError("a permit was given although the gate could not be read")
        assert 0.15 <= time.monotonic() - started < 5 and isinstance(failure.value.__cause__, TimeoutError)
        holder.rollback()  # the change ends: the waiting thread gets the row, finds the permit given up, and lets it go
        assert await asyncio.to_thread(settled), "the thread that waited for the row did not let it go"
        assert locked_out(world) is False
        async with permits.permit() as next_one:  # the next permit is a permit like any other
            assert next_one.permits(ENTRY) is True

    asyncio.run(scenario())
    assert locked_out(world) is False


@pytest.mark.invariant("FAM-P2", "integration")
def test_a_wait_that_is_cancelled_for_the_gate_lets_the_row_go_when_it_comes(make_world) -> None:
    world = consenting_world(make_world)
    holder = world.begin(30, CHILD)
    world.gate_rows.read_exclusive(holder, CHILD)

    async def scenario() -> None:
        async def call() -> None:
            async with permits_for(world, acquire_timeout_s=30).permit():
                raise AssertionError("a permit was given although the gate was locked")

        task = asyncio.create_task(call())
        await asyncio.sleep(0.2)
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task
        holder.rollback()
        assert await asyncio.to_thread(settled), "the thread whose wait was cancelled did not let the row go"

    asyncio.run(scenario())
    assert locked_out(world) is False


@pytest.mark.invariant("FAM-P2", "integration")
def test_the_end_of_a_block_does_not_wait_for_a_transaction_that_is_slow_to_end_longer_than_the_release_wait() -> None:
    """The tutor is stopped through this block (the barge-in cancels the stream, and the connection's lock is held while it ends): a
    database that is slow to commit must not hold the child's voice on, and the transaction ends by itself in its own thread."""
    ended = threading.Event()

    class SlowToEnd:
        @contextmanager
        def transaction(self):
            try:
                yield GateToken(True, frozenset({"core"}), 1, frozenset({ENTRY.hash}))
            finally:
                time.sleep(1.5)  # the commit takes its time
                ended.set()

    async def scenario() -> float:
        permits = GatePermits(SlowToEnd(), release_wait_s=0.2)  # type: ignore[arg-type]
        async with permits.permit() as permit:
            assert permit.permits(ENTRY) is True
            started = time.monotonic()
        return time.monotonic() - started

    elapsed = asyncio.run(scenario())
    assert 0.15 <= elapsed < 1.0, "the block waited for the whole of a slow commit"
    assert ended.wait(10), "the transaction never ended"


@pytest.mark.invariant("FAM-P2", "integration")
def test_a_transaction_that_cannot_even_begin_is_unavailable_and_says_nothing_of_why() -> None:
    class Down:
        def transaction(self):
            raise ConnectionError("the database is away at 10.0.0.7")

    async def scenario() -> None:
        with pytest.raises(GateUnavailable, match="^the child gate could not be read$") as failure:
            async with GatePermits(Down()).permit():  # type: ignore[arg-type]
                raise AssertionError("a permit was given although no transaction could begin")
        assert isinstance(failure.value.__cause__, ConnectionError)

    asyncio.run(scenario())


def test_the_longest_hold_and_the_longest_waits_are_positive() -> None:
    world = World()
    for bad in (0, -1.0):
        with pytest.raises(ValueError, match="^the longest hold of a permit is positive$"):
            permits_for(world, max_hold_s=bad)
        with pytest.raises(ValueError, match="^the longest wait for a permit is positive$"):
            permits_for(world, acquire_timeout_s=bad)
        with pytest.raises(ValueError, match="^the longest wait for a permit's transaction to end is positive$"):
            permits_for(world, release_wait_s=bad)
