"""FAM-I2 through the application layer with a clock: a lesson that spans midnight in the learner's own zone, a limit that changes,
a day at a time, a minor and an adult."""

from __future__ import annotations

from datetime import UTC, date, datetime

import pytest

from socratic_ai_tutor.family.application.consent import ConsentDone
from socratic_ai_tutor.family.contracts import GateGrant, GateRefusal
from socratic_ai_tutor.family.domain.band import AgeBand
from socratic_ai_tutor.family.domain.learner_gate import LedgerDay, SetDailyLimit
from tests.fixtures.family.world import LEARNER, World


def start(world: World, session: str, reserve: int = 720, learner: str = LEARNER):
    with world.begin(learner_id=learner) as tx:
        return world.gates.acquire_for_start(tx, learner, session, reserve)


def close(world: World, session: str, used: int, learner: str = LEARNER) -> None:
    with world.begin(learner_id=learner) as tx:
        assert world.gates.release(tx, learner, session, used) is None


def granted_minor_in(world: World, zone: str) -> str:
    """A minor whose guardian declared `zone`, with consent granted through the use case."""
    scope, (learner,) = world.family(time_zone=zone)
    granted = world.consent.grant(scope, learner, world.request())
    assert isinstance(granted, ConsentDone), granted
    return learner


def granted_adult_in(world: World, zone: str) -> str:
    """An adult who declared `zone`, with their own consent granted through the use case (their authenticated session)."""
    me = world.adult(time_zone=zone)
    session = world.self_verifier.open_session(me.learner_id)
    granted = world.consent.grant(me, me.learner_id, world.request(evidence=session))
    assert isinstance(granted, ConsentDone), granted
    return me.learner_id


@pytest.mark.invariant("FAM-I2", "integration")
@pytest.mark.parametrize("band", [AgeBand.MINOR, AgeBand.ADULT])
def test_a_lesson_spanning_midnight_in_the_learners_zone_charges_the_day_it_started_on(make_world, band: AgeBand) -> None:
    world = make_world(start=datetime(2027, 1, 18, 14, 50, tzinfo=UTC))  # 23:50 on the 18th in Tokyo (the zone the account declared)
    learner = granted_minor_in(world, "Asia/Tokyo") if band is AgeBand.MINOR else granted_adult_in(world, "Asia/Tokyo")
    limit = world.gate(learner).limit_setting_s
    grant = start(world, "session-synthetic-1", 12 * 60, learner)
    assert isinstance(grant, GateGrant) and grant.day == date(2027, 1, 18)
    world.clock.advance(20 * 60)  # 00:10 on the 19th in Tokyo, 15:10 on the 18th in UTC
    close(world, "session-synthetic-1", 12 * 60, learner)
    assert world.gate(learner).ledger == (LedgerDay(date(2027, 1, 18), limit, 720),)  # nothing is charged to the 19th
    second = start(world, "session-synthetic-2", 12 * 60, learner)
    assert isinstance(second, GateGrant) and second.day == date(2027, 1, 19) and second.budget_s == 720  # the new day has its whole limit
    assert world.gate(learner).ledger[-1] == LedgerDay(date(2027, 1, 19), limit, 0)


@pytest.mark.invariant("FAM-I2", "integration")
def test_a_learner_in_los_angeles_is_on_the_17th_when_it_is_the_18th_in_utc(make_world) -> None:
    world = make_world()  # 00:00 UTC on the 18th is 16:00 on the 17th in Los Angeles
    learner = granted_minor_in(world, "America/Los_Angeles")
    grant = start(world, "session-synthetic-1", 600, learner)
    assert isinstance(grant, GateGrant) and grant.day == date(2027, 1, 17)
    close(world, "session-synthetic-1", 600, learner)
    world.clock.advance(8 * 3600)  # 08:00 UTC is midnight in Los Angeles: the next day, whose limit is whole again
    second = start(world, "session-synthetic-2", 600, learner)
    assert isinstance(second, GateGrant) and second.day == date(2027, 1, 18) and second.budget_s == 600
    assert [row.day for row in world.gate(learner).ledger] == [date(2027, 1, 17), date(2027, 1, 18)]


@pytest.mark.invariant("FAM-I2", "integration")
def test_a_learner_with_no_declared_zone_is_on_the_utc_day(make_world) -> None:
    world = make_world(start=datetime(2027, 1, 18, 23, 50, tzinfo=UTC))
    world.granted_learner()  # a gate with no household and no profile: the day is the UTC day (FAM-D37)
    grant = start(world, "session-synthetic-1", 12 * 60)
    assert isinstance(grant, GateGrant) and grant.day == date(2027, 1, 18)
    world.clock.advance(20 * 60)
    close(world, "session-synthetic-1", 12 * 60)
    second = start(world, "session-synthetic-2", 12 * 60)
    assert isinstance(second, GateGrant) and second.day == date(2027, 1, 19) and second.budget_s == 720


@pytest.mark.invariant("FAM-I2", "integration")
def test_gs_consent_02_the_daily_limit_nearly_used(make_world) -> None:
    world = make_world()
    world.granted_learner()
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
    scope, (learner,) = world.family()
    world.consent.grant(scope, learner, world.request())
    scope = world.household.guardian_scope(scope.guardian_id)
    with world.begin(learner_id=learner) as tx:
        world.gates.apply(tx, learner, SetDailyLimit(scope, 3600, date(2027, 1, 18)))
    with world.begin(learner_id=learner) as tx:
        today = world.gates.acquire_for_start(tx, learner, "session-synthetic-1", 3000)
    assert today.budget_s == 1200  # today keeps the 20 minutes it had when the guardian changed the setting
    with world.begin(learner_id=learner) as tx:
        world.gates.release(tx, learner, "session-synthetic-1", 1200)
    world.clock.advance(24 * 3600)
    with world.begin(learner_id=learner) as tx:
        tomorrow = world.gates.acquire_for_start(tx, learner, "session-synthetic-2", 3000)
    assert tomorrow.budget_s == 3000 and world.gate(learner).limit_s(date(2027, 1, 19)) == 3600


@pytest.mark.invariant("FAM-I2", "integration")
def test_a_lesson_that_overruns_its_reservation_is_charged_no_more_than_it_reserved(make_world) -> None:
    world = make_world()
    world.granted_learner()
    start(world, "session-synthetic-1", 600)
    close(world, "session-synthetic-1", 5000)  # the closing utterance ran long
    assert world.gate().ledger == (LedgerDay(date(2027, 1, 18), 1200, 600),)
    assert start(world, "session-synthetic-2", 1200).budget_s == 600
