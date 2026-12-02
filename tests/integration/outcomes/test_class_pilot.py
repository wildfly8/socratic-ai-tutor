"""The class pilot through the application layer, in memory and against a real PostgreSQL 16 (specs/008-outcomes OUT-D30 to OUT-D32; T060 to T062): the class
protocol and register services (OUT-I1 and OUT-I3 with the class as the unit), `held_out_for_class` in the class assembler's start transaction (OUT-P1 S5),
a late joiner, the class session in the exposure index, and `003`'s group plans against the class held-out set (GS-GRP-14). Synthetic data only."""

from __future__ import annotations

import asyncio
import dataclasses
import os

import pytest

from arkacademy.curriculum.contracts import words as plan_words
from arkacademy.curriculum.domain.group import group_view
from arkacademy.curriculum.domain.group_seed import seed_group_plan
from arkacademy.outcomes.application.exposure import NO_RESEARCH_CONSENT, NOT_ACTIVE, NOT_ENROLLED
from arkacademy.outcomes.domain import class_protocol as CP
from arkacademy.outcomes.domain import class_register as CR
from arkacademy.outcomes.domain.exposure import Exposure
from arkacademy.outcomes.domain.owner import OwnerAction
from arkacademy.outcomes.domain.protocol import Status
from arkacademy.outcomes.domain.words import WordRef, WordSets
from arkacademy.shared.result import Rejection
from tests.integration.outcomes.class_fakes import ClassPilot, class_id
from tests.integration.outcomes.harness import World, child, run
from tests.integration.outcomes.pilot import A_IDS, ALL, B_IDS, C_IDS, WINDOW_DAY, ids
from tests.integration.outcomes.test_postgres_store import migrated_store
from tests.property.outcomes.strategies import owner, synthetic_class_content

PLANS = {"plan-a": frozenset(A_IDS), "plan-b": frozenset(B_IDS), "plan-c": frozenset(C_IDS), "plan-ac": frozenset(A_IDS | C_IDS)}
PG = pytest.mark.skipif(os.environ.get("HYPOTHESIS_PROFILE") == "mutants", reason="the mutation runs use the in-memory store")


async def worlds(kind: str, pg_database=None) -> World:
    return World() if kind == "memory" else World(store=await migrated_store(pg_database))


def both(test):  # type: ignore[no-untyped-def]
    """Run a scenario over the in-memory store and over PostgreSQL."""
    def memory() -> None:
        run(test(World()))

    @PG
    def postgres(pg_database) -> None:  # type: ignore[no-untyped-def]
        async def scenario() -> None:
            await test(World(store=await migrated_store(pg_database)))

        run(scenario())

    return memory, postgres


# --- the class protocol and the class register -------------------------------------------------------------------------------------


async def scenario_protocol_and_register(world: World) -> None:
    pilot = ClassPilot(world)
    assert await pilot.protocol.current() is None and await pilot.register.register() is None
    assert (await pilot.register.open_register()) == Rejection("no_such_protocol", "the class protocol is not drafted")
    drafted = await pilot.protocol.draft(pilot.content)
    assert isinstance(drafted, CP.ClassProtocolState) and drafted.status is Status.DRAFT
    assert await pilot.protocol.edit(dataclasses.replace(pilot.content, randomization_seed=12)) != Rejection("x")
    assert await pilot.protocol.edit(pilot.content) is not None
    assert (await pilot.protocol.lock(None)).code == "owner_word_required"
    assert (await pilot.protocol.lock(owner(OwnerAction.LOCK_PROTOCOL))).code == "owner_word_required"  # the home protocol's word is not the class's
    assert (await pilot.register.open_register()).code == "protocol_not_locked"
    locked = await pilot.protocol.lock(owner(OwnerAction.LOCK_CLASS_PROTOCOL))
    assert locked.status is Status.LOCKED and locked.locked_hash == CP.content_hash(pilot.content)
    assert await pilot.protocol.current() == locked  # read back from the store
    assert (await pilot.protocol.edit(dataclasses.replace(pilot.content, randomization_seed=13))).code == "protocol_locked"
    opened = await pilot.register.open_register()
    assert isinstance(opened, CR.ClassRegister) and opened.protocol_hash == locked.locked_hash
    assert await pilot.register.open_register() == opened
    assert (await pilot.register.enroll_class("k1", None)).code == "owner_word_required"
    assert (await pilot.register.enroll_class("not an id", owner(OwnerAction.ENROLL_CLASS))).code == "invalid_request"
    assert (await pilot.register.withdraw_class("not an id", "teacher")).code == "invalid_request"
    assert (await pilot.register.withdraw_class("k1", "not a reason")).code == "invalid_request"
    for n in range(1, 5):
        register = await pilot.enroll_class(n)
        assert register.of(class_id(n)).arm == pilot.content.randomization[n - 1]
    assert (await pilot.register.enroll_class(class_id(1), owner(OwnerAction.ENROLL_CLASS))).code == "already_enrolled"
    register = await pilot.register.withdraw_class(class_id(2), "teacher")
    assert register.of(class_id(2)).status is CR.ClassStatus.WITHDRAWN and register.next_seq == 5
    assert await pilot.register.register() == register
    closed = await pilot.protocol.close()
    assert closed.status is Status.CLOSED


async def scenario_enrollment_races(world: World) -> None:
    pilot = ClassPilot(world)
    await pilot.lock()
    from arkacademy.outcomes.domain.owner import OwnerAction as OA

    results = await asyncio.gather(*(pilot.register.enroll_class(class_id(n), owner(OA.ENROLL_CLASS)) for n in range(1, 7)))
    assert all(isinstance(r, CR.ClassRegister) for r in results)
    register = await pilot.register.register()
    assert sorted(c.seq for c in register.classes) == [1, 2, 3, 4, 5, 6]  # two entries never share a number
    assert [c.arm for c in register.classes] == [pilot.content.randomization[c.seq - 1] for c in register.classes]
    assert len({c.class_id for c in register.classes}) == 6


memory_a, postgres_a = both(scenario_protocol_and_register)
memory_b, postgres_b = both(scenario_enrollment_races)


@pytest.mark.invariant("OUT-I1", "integration")
def test_the_class_protocol_and_register_services_in_memory() -> None:
    memory_a()


@pytest.mark.invariant("OUT-I1", "integration")
def test_the_class_protocol_and_register_services_on_postgres(pg_database) -> None:
    postgres_a(pg_database)


@pytest.mark.invariant("OUT-I3", "integration")
def test_concurrent_class_entries_take_distinct_numbers_and_the_arm_of_their_number_in_memory() -> None:
    memory_b()


@pytest.mark.invariant("OUT-I3", "integration")
def test_concurrent_class_entries_take_distinct_numbers_and_the_arm_of_their_number_on_postgres(pg_database) -> None:
    postgres_b(pg_database)


# --- held_out_for_class in the start transaction -----------------------------------------------------------------------------------------


async def scenario_class_held_out(world: World) -> None:
    await world.lock()
    await world.enroll_cohort(4)  # children 1 and 4 are taught A (held out of B); children 2 and 3 are taught B (held out of A)
    pilot = ClassPilot(world)
    await pilot.lock()
    service = world.held_out
    assert await service.held_out_for_class([]) == frozenset() and await service.held_out_for_class(["child-stranger"]) == frozenset()
    assert ids(await service.held_out_for_class([child(1)])) == B_IDS
    assert ids(await service.held_out_for_class([child(1), child(4)])) == B_IDS
    assert ids(await service.held_out_for_class([child(1), child(2)])) == A_IDS | B_IDS  # the union, not the first child's set
    assert ids(await service.held_out_for_class([child(2), child(1)])) == A_IDS | B_IDS
    assert ids(await service.held_out_for_class([], "A")) == B_IDS and ids(await service.held_out_for_class([], "B")) == A_IDS  # the other arm's words
    assert ids(await service.held_out_for_class([child(1)], "A")) == B_IDS and ids(await service.held_out_for_class([child(1)], "B")) == A_IDS | B_IDS
    assert ids(world.sync_held_out.held_out_for_class([child(1), child(2)])) == A_IDS | B_IDS if world.sync_held_out else True
    world.go_to(WINDOW_DAY)
    assert (await world.window.run_for(child(1))).status.value == "opened"
    assert ids(await service.held_out_for_class([child(1)])) == A_IDS | B_IDS  # child 1's window: U and T
    assert ids(await service.held_out_for_class([child(2)])) == A_IDS  # nothing cached: child 2's window is not open
    if world.sync_held_out:
        assert ids(world.sync_held_out.held_out_for_class([child(1)])) == A_IDS | B_IDS
    await world.enrollment.withdraw(child(1), "guardian")
    assert await service.held_out_for_class([child(1)]) == frozenset()  # a child who left holds nothing out


async def scenario_class_assembler(world: World) -> None:
    await world.lock()
    await world.enroll_cohort(4)
    pilot = ClassPilot(world)
    await pilot.lock()
    assembler = pilot.assembler
    only_a = await assembler.start("k-a", [child(1), child(4)], "A", PLANS)  # Lumi facilitates A; B is the teacher's; both children are held out of B
    assert only_a is not None and only_a.plan_id == "plan-a" and only_a.held_out == B_IDS and only_a.plan_words == A_IDS
    mixed = await assembler.start("k-mix", [child(1), child(2)], "A", PLANS)  # child 2 is held out of A, child 1 of B: only set C is left
    assert mixed is not None and mixed.plan_id == "plan-c" and mixed.held_out == A_IDS | B_IDS
    assert await assembler.start("k-none", [child(1), child(2)], "A", {"plan-a": frozenset(A_IDS), "plan-b": frozenset(B_IDS)}) is None
    stranger = await assembler.start("k-s", ["child-stranger"], None, PLANS)
    assert stranger is not None and stranger.plan_id == "plan-a" and stranger.held_out == frozenset()
    for word in ALL:
        assert assembler.say(only_a, [word]) is (word not in B_IDS)
    assert not set(only_a.said) & B_IDS
    assert assembler.say(mixed, ["w-06", "w-00"]) is False and assembler.say(mixed, ["w-06"]) is True
    # a late joiner
    assert await assembler.join(only_a, child(1)) is True  # child 1 is held out of B only: the activity is A
    assert await assembler.join(only_a, child(2)) is False and only_a.stayed_with_teacher == [child(2)]  # child 2 is held out of A: the activity is A
    assert child(2) not in only_a.roster and only_a.held_out == B_IDS
    open_class = await assembler.start("k-open", [child(1)], None, {"plan-b0": frozenset({"w-00", "w-01"})})
    assert open_class is not None and open_class.held_out == B_IDS
    assert await assembler.join(open_class, child(2)) is False  # child 2 is held out of A
    assert await assembler.join(open_class, child(3)) is False
    assert await assembler.join(open_class, child(4)) is True and open_class.held_out == B_IDS and child(4) in open_class.roster
    wide = await assembler.start("k-wide", [], None, {"plan-c": frozenset(C_IDS)})
    assert wide is not None and wide.held_out == frozenset()
    assert await assembler.join(wide, child(2)) is True and wide.held_out == A_IDS  # the joiner's own set joins the concealed: said words stay clear of it
    assert assembler.say(wide, ["w-00"]) is False and assembler.say(wide, ["w-07"]) is True


async def scenario_exposure(world: World) -> None:
    await world.lock()
    await world.enroll_cohort(3)
    world.gate.set(child(3), granted=False)
    pilot = ClassPilot(world)
    await pilot.lock()
    lesson = await pilot.assembler.start("k-exp", [child(1), child(2), child(3), "child-stranger"], None, {"plan-c": frozenset(C_IDS)})
    assert lesson is not None and lesson.plan_words == C_IDS
    world.clock.advance(60)
    outcome = await pilot.consumer.apply(lesson.fact())
    assert outcome == {child(1): "applied", child(2): "applied", child(3): NO_RESEARCH_CONSENT, "child-stranger": NOT_ENROLLED}
    ledger = await world.store_ledger(child(1))
    assert [s.session_id for s in ledger.sessions] == ["class.k-exp"] and ledger.sessions[0].words == C_IDS
    assert Exposure(ledger.sessions).spaced("w-06", world.clock.now()) is False  # an open class is exposure now (OUT-I4 S1)
    assert await world.store_ledger(child(3)) is not None and (await world.store_ledger(child(3))).sessions == ()
    assert await pilot.consumer.apply(lesson.fact()) == {child(1): "duplicate", child(2): "duplicate", child(3): NO_RESEARCH_CONSENT,
                                                         "child-stranger": NOT_ENROLLED}
    world.clock.advance(3600)
    pilot.assembler.close(lesson)
    assert (await pilot.consumer.apply(lesson.fact()))[child(1)] == "applied"  # the close was not known before
    closed = (await world.store_ledger(child(1))).sessions[0]
    assert closed.closed_at == lesson.closed_at
    assert Exposure((closed,)).spaced("w-06", lesson.closed_at + __import__("datetime").timedelta(days=6)) is False
    assert Exposure((closed,)).spaced("w-06", lesson.closed_at + __import__("datetime").timedelta(days=7)) is True
    assert (await pilot.consumer.apply(lesson.fact()))[child(1)] == "duplicate"
    # a child who left the pilot gets nothing written
    await world.enrollment.withdraw(child(2), "guardian")
    other = await pilot.assembler.start("k-exp2", [child(1), child(2)], None, {"plan-c": frozenset(C_IDS)})
    assert (await pilot.consumer.apply(other.fact()))[child(2)] == NOT_ACTIVE
    assert (await world.store_ledger(child(2))).sessions[0].session_id == "class.k-exp"  # what was written before the withdrawal stays
    assert pilot.consumer.counts["applied"] >= 3 and pilot.consumer.counts[NOT_ACTIVE] == 1
    # a conflicting record of the same session: the first stands
    changed = dataclasses.replace(lesson.fact(), words=frozenset({"w-00"}))
    assert (await pilot.consumer.apply(changed))[child(1)] == "conflict"
    assert (await world.store_ledger(child(1))).sessions[0].words == C_IDS


memory_c, postgres_c = both(scenario_class_held_out)
memory_d, postgres_d = both(scenario_class_assembler)
memory_e, postgres_e = both(scenario_exposure)


@pytest.mark.invariant("OUT-P1", "integration")
def test_the_class_held_out_set_in_memory() -> None:
    memory_c()


@pytest.mark.invariant("OUT-P1", "integration")
def test_the_class_held_out_set_on_postgres(pg_database) -> None:
    postgres_c(pg_database)


@pytest.mark.invariant("OUT-P1", "integration")
def test_the_class_assembler_plans_outside_the_union_freezes_it_and_checks_a_late_joiner_in_memory() -> None:
    memory_d()


@pytest.mark.invariant("OUT-P1", "integration")
def test_the_class_assembler_plans_outside_the_union_freezes_it_and_checks_a_late_joiner_on_postgres(pg_database) -> None:
    postgres_d(pg_database)


@pytest.mark.invariant("OUT-I4", "integration")
def test_a_class_session_is_exposure_for_each_enrolled_child_in_memory() -> None:
    memory_e()


@pytest.mark.invariant("OUT-I4", "integration")
def test_a_class_session_is_exposure_for_each_enrolled_child_on_postgres(pg_database) -> None:
    postgres_e(pg_database)


# --- the roster's locks, in ascending order ----------------------------------------------------------------------------------------------


def test_the_rosters_share_locks_are_taken_in_ascending_learner_order_before_anything_is_read() -> None:
    class Recording:
        def __init__(self, inner) -> None:  # type: ignore[no-untyped-def]
            self.inner, self.calls = inner, []

        def begin(self):  # type: ignore[no-untyped-def]
            outer = self

            class Context:
                async def __aenter__(self):  # type: ignore[no-untyped-def]
                    self.cm = outer.inner.begin()
                    self.tx = await self.cm.__aenter__()
                    return Spy(self.tx, outer.calls)

                async def __aexit__(self, *exc):  # type: ignore[no-untyped-def]
                    return await self.cm.__aexit__(*exc)

            return Context()

    class Spy:
        def __init__(self, tx, calls) -> None:  # type: ignore[no-untyped-def]
            self._tx, self._calls = tx, calls

        def __getattr__(self, name):  # type: ignore[no-untyped-def]
            target = getattr(self._tx, name)
            if name not in {"lock_child", "read", "enrollment_of"}:
                return target

            async def wrapped(*args, **kwargs):  # type: ignore[no-untyped-def]
                self._calls.append((name, args[0] if args else None, kwargs.get("exclusive")))
                return await target(*args, **kwargs)

            return wrapped

    async def scenario() -> None:
        from arkacademy.outcomes.application.held_out import HeldOutService

        world = World()
        await world.lock()
        await world.enroll_cohort(3)
        spy = Recording(world.store)
        service = HeldOutService(spy)
        await service.held_out_for_class([child(3), child(1), child(2), child(1)])
        locks = [c for c in spy.calls if c[0] == "lock_child"]
        assert locks == [("lock_child", child(n), False) for n in (1, 2, 3)]  # shared, ascending, once each
        first_read = next(i for i, c in enumerate(spy.calls) if c[0] in {"read", "enrollment_of"})
        assert all(c[0] == "lock_child" for c in spy.calls[:first_read]) and first_read == 3  # every lock before the first read

    run(scenario())


# --- 003's group plans against the class held-out set (GS-GRP-14) -----------------------------------------------------------------------


GW = WordSets(a=(WordRef("gw-banana", 1), WordRef("gw-apple", 1)), b=(WordRef("gw-brave", 1), WordRef("gw-kind", 1)))


def published(twin: str):
    return group_view(seed_group_plan(twin), plan_id=f"seed-group-{twin.lower()}", version=1)


def test_the_seed_group_plans_name_exactly_the_words_of_their_twin() -> None:
    assert {r.item_id for r in plan_words(published("A"))} == {w.item_id for w in GW.a}
    assert {r.item_id for r in plan_words(published("B"))} == {w.item_id for w in GW.b}


async def gw_world(world: World, home_arms: tuple[str, ...]) -> tuple[ClassPilot, list[str]]:
    world.content = dataclasses.replace(world.content, word_sets=GW)
    await world.lock()
    pilot = ClassPilot(world, content=dataclasses.replace(synthetic_class_content(), word_sets=GW))
    await pilot.lock()
    children = []
    for n, arm in enumerate(home_arms, start=1):
        if arm != world.content.randomization[n - 1]:
            raise AssertionError("the synthetic list is ABBA...")
        await world.enroll(n)
        children.append(child(n))
    return pilot, children


@pytest.mark.invariant("OUT-P1", "golden")
def test_golden_a_class_never_gets_a_group_plan_with_a_held_out_word() -> None:
    """GS-GRP-14: Lumi facilitates twin A in the class, so twin B's words are the teacher's and held out; and a roster child held out of A (taught B at
    home) leaves no seed plan at all."""
    async def scenario() -> None:
        world = World()
        pilot, _children = await gw_world(world, ("A", "B", "B", "A"))  # children 1 and 4 are taught A at home, children 2 and 3 are taught B
        plans = {f"seed-group-{t.lower()}": frozenset(r.item_id for r in plan_words(published(t))) for t in "AB"}
        facilitated = await pilot.assembler.start("k-a", [child(1), child(4)], "A", plans)
        assert facilitated is not None and facilitated.plan_id == "seed-group-a" and facilitated.held_out == {w.item_id for w in GW.b}
        assert not facilitated.plan_words & facilitated.held_out
        other = await pilot.assembler.start("k-b", [child(2), child(3)], "B", plans)
        assert other is not None and other.plan_id == "seed-group-b"
        assert await pilot.assembler.start("k-x", [child(1), child(2)], "A", plans) is None  # child 2 is held out of twin A's words
        assert await pilot.assembler.start("k-y", [child(1)], "B", plans) is None  # twin B is held out of child 1 and twin A is the other arm's
        for word in sorted(plans["seed-group-b"]):
            assert pilot.assembler.say(facilitated, [word]) is False  # no facilitator utterance names a held-out word

    run(scenario())
