"""The `GateReader` of the vision route over `004-family`'s real gate (specs/010-vision T043, VIS-D11; specs/004-family
contracts/gate-port.md): the `GateView` built from `LearnerGate.token`, and the token a partner call takes for its permit. On the
in-memory reference and on a throwaway PostgreSQL 16 (the family context's `make_world`, `tests/integration/family/conftest.py`).

What is checked here is what the swap changed: the view is read in a transaction of the gate's own that ends at once and leaves
no lock behind; the permit is a token of a transaction that stays open, holding the gate's share lock, for exactly one call (a
revocation, which takes the exclusive lock, waits for the call); a token that has ended permits nothing; and a gate that cannot
be read is `GateUnavailable`, which the route turns into a closed camera."""

from __future__ import annotations

import asyncio
import threading
import time

import pytest

from socratic_ai_tutor.family.adapters.locks import LockTimeout
from socratic_ai_tutor.family.contracts import GateToken
from socratic_ai_tutor.family.domain.learner_gate import RevokeConsent, UpdateConsent
from socratic_ai_tutor.vision.adapters.family_gate import FamilyGateReader
from socratic_ai_tutor.vision.adapters.nuance import ENTRY
from socratic_ai_tutor.vision.application.ports import GateUnavailable
from socratic_ai_tutor.vision.domain.session import GateView
from tests.fixtures.family.world import LEARNER, SHOWN, World

CORE_AND_VISION = frozenset({"core", "vision"})
DISCLOSED = SHOWN | {ENTRY.hash}


def reader_for(world: World, *, gate_open=lambda: True, session_epoch=lambda: 7, learner: str = LEARNER, **options) -> FamilyGateReader:
    return FamilyGateReader(world.gates, lambda who: world.begin(30, who), learner, gate_open=gate_open, session_epoch=session_epoch, **options)


def consenting_world(make_world) -> World:
    world = make_world()
    world.granted_learner(scopes=CORE_AND_VISION, disclosure=DISCLOSED)
    return world


def locked_out(world: World) -> bool:
    """Whether a change of consent that may not wait is refused for a lock: someone holds the gate row."""
    try:
        world.command(LEARNER, UpdateConsent(CORE_AND_VISION, DISCLOSED, frozenset()))
    except LockTimeout:
        return True
    return False


@pytest.mark.invariant("VIS-P1", "integration")
def test_the_view_is_built_from_the_gate_token_the_deployments_flag_and_the_session_epoch(make_world) -> None:
    world = consenting_world(make_world)
    view = asyncio.run(reader_for(world).read())
    assert view == GateView(gate_open=True, consent_granted=True, scopes=CORE_AND_VISION, consent_epoch=1, session_epoch=7)
    world.command(LEARNER, UpdateConsent(frozenset({"core"}), DISCLOSED, frozenset()))  # the guardian takes `vision` away
    assert asyncio.run(reader_for(world).read()) == GateView(True, True, frozenset({"core"}), 2, 7)
    world.command(LEARNER, RevokeConsent())
    revoked = asyncio.run(reader_for(world, gate_open=lambda: False, session_epoch=lambda: 8).read())
    assert revoked == GateView(False, False, frozenset(), 3, 8), "a revoked consent carries no scope"


@pytest.mark.invariant("VIS-P1", "integration")
def test_a_learner_without_a_gate_is_a_view_that_passes_nothing(make_world) -> None:
    world = make_world()
    view = asyncio.run(reader_for(world, learner="learner-synthetic-9").read())
    assert view == GateView(True, False, frozenset(), 0, 7)


@pytest.mark.invariant("VIS-P1", "integration")
def test_the_flag_and_the_session_epoch_are_asked_at_every_read_and_never_remembered(make_world) -> None:
    world = consenting_world(make_world)
    flag, epoch = [True, False, True], [1, 2, 2]
    reader = reader_for(world, gate_open=lambda: flag.pop(0), session_epoch=lambda: epoch.pop(0))
    views = [asyncio.run(reader.read()) for _ in range(3)]
    assert [(v.gate_open, v.session_epoch) for v in views] == [(True, 1), (False, 2), (True, 2)]
    assert flag == [] and epoch == []


@pytest.mark.invariant("VIS-P1", "integration")
def test_a_read_leaves_no_lock_on_the_gate_and_its_transaction_has_ended(make_world) -> None:
    world = consenting_world(make_world)
    asyncio.run(reader_for(world).read())
    assert locked_out(world) is False, "the view's transaction still holds the gate row"


@pytest.mark.invariant("VIS-P1", "integration")
def test_the_permit_is_a_token_of_a_transaction_that_stays_open_for_the_block_and_holds_the_gate_row_shared(make_world) -> None:
    world = consenting_world(make_world)

    async def scenario() -> GateToken:
        async with reader_for(world).permit() as permit:
            assert isinstance(permit, GateToken) and permit.current and permit.bound and permit.learner_id == LEARNER
            assert permit.permits(ENTRY, "vision") is True
            assert locked_out(world) is True, "a change of consent got through while a call held its permit"
            assert permit.consent_granted and permit.scopes == CORE_AND_VISION and permit.consent_epoch == 1
            return permit

    permit = asyncio.run(scenario())
    assert permit.current is False and permit.permits(ENTRY, "vision") is False, "a token that has ended must permit nothing"
    assert locked_out(world) is False


@pytest.mark.invariant("VIS-P1", "integration")
def test_a_revocation_waits_for_the_call_that_holds_a_permit_and_the_next_permit_says_revoked(make_world) -> None:
    world = consenting_world(make_world)
    committed = threading.Event()

    def revoke() -> None:
        with world.begin(30, LEARNER) as tx:
            world.gates.apply(tx, LEARNER, RevokeConsent())
        committed.set()

    async def scenario() -> None:
        reader = reader_for(world)
        async with reader.permit() as permit:
            thread = threading.Thread(target=revoke, daemon=True)
            thread.start()
            await asyncio.sleep(0.3)
            assert not committed.is_set() and permit.permits(ENTRY, "vision") is True, "the revocation did not wait for the call"
            assert world.gate().consent.value == "granted"  # the committed row, read without a lock
        thread.join(15)
        assert committed.is_set() and world.gate().consent.value == "revoked"
        async with reader.permit() as after:
            assert after.consent_granted is False and after.permits(ENTRY, "vision") is False

    asyncio.run(scenario())


@pytest.mark.invariant("VIS-P1", "integration")
def test_a_permit_for_a_revoked_or_unknown_learner_is_a_token_that_permits_nothing_and_the_adapter_would_refuse(make_world) -> None:
    world = consenting_world(make_world)
    world.command(LEARNER, RevokeConsent())

    async def scenario() -> None:
        async with reader_for(world).permit() as revoked, reader_for(world, learner="learner-synthetic-9").permit() as unknown:
            assert revoked.permits(ENTRY, "vision") is False and unknown.permits(ENTRY, "vision") is False
            assert (revoked.consent_status, unknown.consent_status) == ("revoked", "none")

    asyncio.run(scenario())


@pytest.mark.invariant("VIS-P1", "integration")
def test_a_permit_that_is_cancelled_in_the_middle_of_a_call_gives_the_gate_row_back(make_world) -> None:
    world = consenting_world(make_world)

    async def scenario() -> None:
        inside = asyncio.Event()

        async def call() -> None:
            async with reader_for(world).permit():
                inside.set()
                await asyncio.sleep(30)

        task = asyncio.create_task(call())
        await inside.wait()
        assert locked_out(world) is True
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task

    asyncio.run(scenario())
    assert locked_out(world) is False, "a cancelled call kept the gate row locked"


@pytest.mark.invariant("VIS-P1", "integration")
def test_a_permit_that_is_never_given_back_is_let_go_after_the_longest_hold(make_world) -> None:
    """The route died holding a permit: the gate row is not pinned for ever."""
    world = consenting_world(make_world)

    async def scenario() -> None:
        reader = reader_for(world, max_hold_s=0.3)
        permit = reader.permit()
        await permit.__aenter__()  # entered, and never exited
        assert locked_out(world) is True
        deadline = time.monotonic() + 10
        while locked_out(world) and time.monotonic() < deadline:
            await asyncio.sleep(0.05)

    asyncio.run(scenario())
    assert locked_out(world) is False


@pytest.mark.invariant("VIS-P1", "integration")
def test_a_gate_that_cannot_be_read_is_unavailable_for_a_view_and_for_a_permit_and_says_nothing_of_why(make_world) -> None:
    world = consenting_world(make_world)
    holder = world.begin(30, LEARNER)
    world.gate_rows.read_exclusive(holder, LEARNER)  # a guardian's change is in the middle of its transaction

    async def scenario() -> None:
        reader = FamilyGateReader(world.gates, lambda who: world.begin(0.2, who), LEARNER, gate_open=lambda: True, session_epoch=lambda: 7)
        with pytest.raises(GateUnavailable, match="^the learner gate could not be read$") as view_failure:
            await reader.read()
        with pytest.raises(GateUnavailable, match="^the learner gate could not be read$"):
            async with reader.permit():
                raise AssertionError("a permit was given although the gate could not be read")
        assert isinstance(view_failure.value.__cause__, LockTimeout)
        holder.rollback()
        assert (await reader.read()).consent_granted is True  # the next read is a read like any other

    asyncio.run(scenario())


@pytest.mark.invariant("VIS-P1", "integration")
def test_a_transaction_that_cannot_even_begin_is_unavailable(make_world) -> None:
    world = consenting_world(make_world)

    def down(_learner):
        raise ConnectionError("the database is away")

    async def scenario() -> None:
        reader = FamilyGateReader(world.gates, down, LEARNER, gate_open=lambda: True, session_epoch=lambda: 7)
        with pytest.raises(GateUnavailable):
            await reader.read()
        with pytest.raises(GateUnavailable):
            async with reader.permit():
                raise AssertionError("a permit was given although no transaction could begin")

    asyncio.run(scenario())


def test_the_longest_hold_of_a_permit_is_positive() -> None:
    world = World()
    for bad in (0, -1.0):
        with pytest.raises(ValueError, match="^the longest hold of a permit is positive$"):
            FamilyGateReader(world.gates, lambda who: world.begin(None, who), LEARNER, gate_open=lambda: True, session_epoch=lambda: 1,
                             max_hold_s=bad)
