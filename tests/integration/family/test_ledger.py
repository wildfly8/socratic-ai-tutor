"""FAM-I2 through the application layer with a clock: a lesson that spans midnight, a limit that changes, a day at a time."""

from __future__ import annotations

from datetime import date, datetime, timezone

import pytest

from arkacademy.family.contracts import GateGrant, GateRefusal
from arkacademy.family.domain.child_gate import LedgerDay, SetDailyLimit
from tests.fixtures.family.world import CHILD, World


def start(world: World, session: str, reserve: int = 720):
    with world.begin() as tx:
        return world.gates.acquire_for_start(tx, CHILD, session, reserve)


def close(world: World, session: str, used: int) -> None:
    with world.begin() as tx:
        assert world.gates.release(tx, CHILD, session, used) is None


@pytest.mark.invariant("FAM-I2", "integration")
def test_a_lesson_spanning_midnight_charges_the_day_it_started_on(make_world) -> None:
    world = make_world(start=datetime(2027, 1, 18, 14, 50, tzinfo=timezone.utc))  # 23:50 on the 18th in Seoul
    world.granted_child()
    grant = start(world, "session-synthetic-1", 12 * 60)
    assert isinstance(grant, GateGrant) and grant.day == date(2027, 1, 18)
    world.clock.advance(20 * 60)  # 00:10 on the 19th
    close(world, "session-synthetic-1", 12 * 60)
    ledger = world.gate().ledger
    assert ledger == (LedgerDay(date(2027, 1, 18), 1200, 720),)  # nothing is charged to the 19th
    second = start(world, "session-synthetic-2", 12 * 60)
    assert second.day == date(2027, 1, 19) and second.budget_s == 720  # the new day has its whole limit
    assert world.gate().ledger[-1] == LedgerDay(date(2027, 1, 19), 1200, 0)


@pytest.mark.invariant("FAM-I2", "integration")
def test_gs_consent_02_the_daily_limit_nearly_used(make_world) -> None:
    world = make_world()
    world.granted_child()
    assert start(world, "session-synthetic-1", 15 * 60).budget_s == 900
    close(world, "session-synthetic-1", 15 * 60)
    grant = start(world, "session-synthetic-2")
    assert grant.budget_s == 300  # 20 minutes a day, 15 used: a 5-minute budget
    close(world, "session-synthetic-2", 4 * 60 + 10)  # 50 seconds left
    assert start(world, "session-synthetic-3") == GateRefusal("no-minutes-left")  # under 3 minutes: no lesson starts
    world.clock.advance(24 * 3600)
    assert start(world, "session-synthetic-3").budget_s == 720


@pytest.mark.invariant("FAM-I2", "integration")
def test_a_new_limit_applies_from_the_next_local_day_even_when_set_before_todays_first_lesson(make_world) -> None:
    world = make_world()
    scope, (child,) = world.family()
    world.consent.grant(scope, child, world.request())
    scope = world.household.guardian_scope(scope.guardian_id)
    with world.begin(child_id=child) as tx:
        world.gates.apply(tx, child, SetDailyLimit(scope, 3600, date(2027, 1, 18)))
    with world.begin(child_id=child) as tx:
        today = world.gates.acquire_for_start(tx, child, "session-synthetic-1", 3000)
    assert today.budget_s == 1200  # today keeps the 20 minutes it had when the guardian changed the setting
    with world.begin(child_id=child) as tx:
        world.gates.release(tx, child, "session-synthetic-1", 1200)
    world.clock.advance(24 * 3600)
    with world.begin(child_id=child) as tx:
        tomorrow = world.gates.acquire_for_start(tx, child, "session-synthetic-2", 3000)
    assert tomorrow.budget_s == 3000 and world.gate(child).limit_s(date(2027, 1, 19)) == 3600


@pytest.mark.invariant("FAM-I2", "integration")
def test_a_lesson_that_overruns_its_reservation_is_charged_no_more_than_it_reserved(make_world) -> None:
    world = make_world()
    world.granted_child()
    start(world, "session-synthetic-1", 600)
    close(world, "session-synthetic-1", 5000)  # the closing utterance ran long
    assert world.gate().ledger == (LedgerDay(date(2027, 1, 18), 1200, 600),)
    assert start(world, "session-synthetic-2", 1200).budget_s == 600
