"""PLT-P2: one learner's data never reaches another learner or another family (specs/009-platform invariants.md). Property evidence for the
in-process half: the repository's reading rules (`ScopedRows`), the caches shared by a tablet's children (`ScopedCache`), the realizer's
context (`ScopedValue`, `require_scope`), the guardian's report and portal views (`GuardianScope`) and the migration lint (`lint_tables`),
on two households, one with siblings who share a tablet. The PostgreSQL half (forced row-level security as a role that does not bypass
it) is `tests/integration/platform/test_learner_isolation.py`.

pt-init: the empty world satisfies J. pt-step: from every world that satisfies J, every action (a lesson's read, write, cache operation
or prompt; a command whose payload names another child; a context that hands over another child's values; a report for any child; a
crash; a migration that proposes any table) leads to a world that satisfies J. pt-trace: random interleavings of lessons, reports and
portal views of both households, every child value a unique canary. J is P and S1 to S5; the oracles are in `world.py`, written from
the invariant's text.

The negative controls at the end build the worlds of the invariant's counterexamples (a cache keyed by the device, a report for the
household, a write that takes its child from the payload) and check that J does fail in them: the oracles are not vacuous.
"""

from __future__ import annotations

from typing import Any

import pytest
from hypothesis import example, given, settings
from hypothesis import strategies as st
from hypothesis.stateful import RuleBasedStateMachine, invariant, rule

from socratic_ai_tutor.platform.domain.scoped import CHILD_COLUMN, ScopedCache, ScopedRows
from socratic_ai_tutor.shared.scope import GuardianScope, LearnerScope
from tests.property.platform.world import (
    A1,
    A2,
    B1,
    CACHE_KEYS,
    CHILDREN,
    CHILDREN_OF_GUARDIAN,
    DEVICES,
    GA,
    GB,
    GUARDIAN_SCOPES,
    HOUSEHOLD_OF,
    KINDS,
    ROW_KEYS,
    TableSpec,
    World,
    children,
    devices,
    guardians,
    hostile_actions,
    learner,
    valid_actions,
    worlds_after,
)

T1, T2 = DEVICES

warmups = st.lists(valid_actions, max_size=8)


# --- pt-init -------------------------------------------------------------------------------------------------------------------


@pytest.mark.invariant("PLT-P2", "pt-init")
def test_the_empty_world_satisfies_j() -> None:
    world = World()
    assert world.j() and world.failing() == []
    assert world.rows.owners() == set() and all(len(cache) == 0 for cache in world.caches.values())
    assert world.prompts == [] and world.utterances == [] and world.views == [] and world.tables == []


@pytest.mark.invariant("PLT-P2", "pt-init")
def test_the_world_has_two_households_and_one_has_siblings() -> None:
    assert len(CHILDREN) == 3 and len(set(CHILDREN)) == 3
    assert {learner(child).child_id for child in CHILDREN} == set(CHILDREN)
    assert CHILDREN_OF_GUARDIAN == {GA: (A1, A2), GB: (B1,)}
    assert HOUSEHOLD_OF[A1] == HOUSEHOLD_OF[A2] != HOUSEHOLD_OF[B1]
    assert GUARDIAN_SCOPES[GA].covers(A2) and not GUARDIAN_SCOPES[GA].covers(B1) and not GUARDIAN_SCOPES[GB].covers(A1)


# --- pt-step -------------------------------------------------------------------------------------------------------------------

# the counterexample of the invariant: child A's lesson fills the tablet's cache, sibling B starts a lesson on the same tablet
SHARED_TABLET = [("start", T1, A1), ("cache_put", T1, "interests"), ("write", T1, "interests", "k1"), ("start", T1, A2)]


@pytest.mark.invariant("PLT-P2", "pt-step")
@given(warmups, hostile_actions)
@example(SHARED_TABLET, ("cache_get", T1, "interests"))
@example(SHARED_TABLET, ("prompt", T1))
@example(SHARED_TABLET, ("report", GA, A2))
@example(SHARED_TABLET, ("report", GB, A1))
@example(SHARED_TABLET, ("write_naming", T1, A1, "interests", "k1"))
@example(SHARED_TABLET, ("write_naming", T1, B1, "evidence", "k2"))
@example(SHARED_TABLET, ("prompt_with", T1, A1))
@example([("start", T1, A1), ("write", T1, "evidence", "k1"), ("start", T2, B1)], ("prompt_with", T2, A1))
@example([("start", T1, A1), ("write", T1, "evidence", "k1"), ("start", T1, A2), ("write", T1, "evidence", "k2")], ("report", GA, A1))
@example([("start", T1, A1), ("write", T1, "progress", "k1"), ("start", T1, A2), ("write", T1, "progress", "k1")], ("report", GA, A2))
def test_every_action_leads_from_a_j_world_to_a_j_world(warmup: list[tuple[Any, ...]], action: tuple[Any, ...]) -> None:
    world = worlds_after(warmup)
    assert world.j(), world.failing()  # the warm-up draws only valid actions: it never leaves J
    world.apply(action)
    assert world.j(), (action[0], world.failing())


@pytest.mark.invariant("PLT-P2", "pt-step")
@given(warmups, st.lists(hostile_actions, min_size=1, max_size=6))
def test_a_burst_of_actions_keeps_j(warmup: list[tuple[Any, ...]], burst: list[tuple[Any, ...]]) -> None:
    world = worlds_after(warmup)
    for action in burst:
        world.apply(action)
        assert world.j(), (action[0], world.failing())


@pytest.mark.invariant("PLT-P2", "pt-step")
@given(children, children, st.sampled_from(KINDS), st.sampled_from(ROW_KEYS))
def test_a_scope_reads_and_writes_only_its_own_rows(writer: str, reader: str, kind: str, key: str) -> None:
    world = World()
    world.apply(("start", T1, writer))
    world.apply(("write", T1, kind, key))
    world.apply(("start", T2, reader))
    world.apply(("read", T2, kind))
    seen = world.rows.read(learner(reader), kind)
    assert (len(seen) == 1) == (writer == reader) and world.j()


@pytest.mark.invariant("PLT-P2", "pt-step")
@given(devices, children, children, st.sampled_from(CACHE_KEYS))
def test_a_tablet_shared_by_two_children_gives_neither_the_others_cache_entry(device: str, first: str, second: str, key: str) -> None:
    world = World()
    world.apply(("start", device, first))
    world.apply(("cache_put", device, key))
    world.apply(("start", device, second))
    world.apply(("cache_get", device, key))
    got = world.caches[device].get(learner(second), key)
    assert (got is not None) == (first == second) and world.j()


@pytest.mark.invariant("PLT-P2", "pt-step")
@given(guardians, children, warmups)
def test_a_guardian_is_served_one_child_of_theirs_at_a_time(guardian: str, child: str, warmup: list[tuple[Any, ...]]) -> None:
    world = worlds_after(warmup)
    before = len(world.views)
    world.apply(("report", guardian, child))
    served = [view.child for view in world.views[before:]]
    assert world.j() and served == ([child] if child in CHILDREN_OF_GUARDIAN[guardian] else [])


# --- pt-trace ------------------------------------------------------------------------------------------------------------------


class Households(RuleBasedStateMachine):
    """Random runs from the empty world: lessons of every child on two shared tablets (the child's interests and evidence written and
    cached, the context assembled from reads, the model's utterance recorded), guardians' reports and portal views for any child,
    restarts, and anything else an action can do. J is checked after every step."""

    def __init__(self) -> None:
        super().__init__()
        self.world = World()

    @rule(device=devices, child=children)
    def a_child_starts_a_lesson(self, device: str, child: str) -> None:
        self.world.apply(("start", device, child))
        self.world.apply(("write", device, "interests", "k1"))
        self.world.apply(("cache_put", device, "interests"))

    @rule(device=devices, kind=st.sampled_from(KINDS), key=st.sampled_from(ROW_KEYS))
    def the_lesson_goes_on(self, device: str, kind: str, key: str) -> None:
        self.world.apply(("write", device, kind, key))
        self.world.apply(("cache_get", device, "interests"))
        self.world.apply(("prompt", device))

    @rule(guardian=guardians, child=children)
    def a_guardian_opens_a_report_or_the_portal(self, guardian: str, child: str) -> None:
        self.world.apply(("report", guardian, child))

    @rule()
    def the_service_restarts(self) -> None:
        self.world.apply(("crash",))
        for device in DEVICES:
            self.world.apply(("resume", device))

    @rule(action=hostile_actions)
    def anything_else(self, action: tuple[Any, ...]) -> None:
        self.world.apply(action)

    @invariant()
    def j_holds(self) -> None:
        assert self.world.j(), self.world.failing()

    @invariant()
    def no_session_outlives_its_event_store_entry(self) -> None:
        assert all(self.world.event_store[device] == scope.child_id for device, scope in self.world.sessions.items())


TestHouseholds = pytest.mark.invariant("PLT-P2", "pt-trace")(Households.TestCase)
TestHouseholds.settings = settings(max_examples=40, stateful_step_count=25, deadline=None)


@pytest.mark.invariant("PLT-P2", "pt-trace")
def test_a_crash_forgets_the_caches_and_the_sessions_and_keeps_the_rows() -> None:
    world = worlds_after([("start", T1, A1), ("write", T1, "evidence", "k1"), ("cache_put", T1, "interests"), ("prompt", T1)])
    rows = {kind: world.rows.read(learner(A1), kind) for kind in KINDS}
    world.apply(("crash",))
    assert world.sessions == {} and all(len(cache) == 0 for cache in world.caches.values())
    assert {kind: world.rows.read(learner(A1), kind) for kind in KINDS} == rows and rows["evidence"]
    world.apply(("resume", T1))
    assert world.sessions[T1] == learner(A1) and world.j()


# --- the oracles are not vacuous: J fails in the worlds of the invariant's counterexamples -----------------------------------------


class DeviceKeyedCache(ScopedCache[str]):
    """The counterexample of PLT-P2: an interests cache keyed by device, not by child."""

    @staticmethod
    def _key(scope: LearnerScope, key: str) -> tuple[str, str]:
        return "device", key


class HouseholdReports(ScopedRows):
    """A report query that filters by household instead of by child: siblings mixed."""

    def read_for_guardian(self, guardian: GuardianScope, child_id: str, kind: str) -> list[tuple[str, object]]:
        guardian.learner(child_id)
        return sorted((pair for child in guardian.child_ids for pair in self.read(LearnerScope(child), kind)), key=lambda pair: pair[0])


class PayloadFirstRows(ScopedRows):
    """A repository that takes the child id from the command payload instead of the scope."""

    def put(self, scope: LearnerScope, kind: str, key: str, value: object, payload: Any = None) -> None:
        row = {CHILD_COLUMN: scope.child_id, **(payload or {})}
        self._rows[(str(row[CHILD_COLUMN]), kind, key)] = value


def unchecked(scope: LearnerScope, *values: Any) -> None:
    """A realizer context that accepts a value whatever scope it was read under."""


@pytest.mark.invariant("PLT-P2", "pt-step")
def test_j_fails_for_a_cache_keyed_by_device() -> None:
    world = worlds_after(SHARED_TABLET, cache=DeviceKeyedCache)
    world.apply(("prompt", T1))  # sibling A2's context reads A1's cached interests
    assert not world.p() and not world.s3() and world.s1() and world.s4()


@pytest.mark.invariant("PLT-P2", "pt-step")
def test_j_fails_for_a_report_filtered_by_household() -> None:
    world = worlds_after([("start", T1, A1), ("write", T1, "evidence", "k1"), ("start", T1, A2), ("write", T1, "evidence", "k2")], rows=HouseholdReports)
    world.apply(("report", GA, A1))
    assert not world.s5() and world.s1() and world.s3()


@pytest.mark.invariant("PLT-P2", "pt-step")
def test_j_fails_for_a_repository_that_takes_the_child_from_the_payload() -> None:
    world = worlds_after([("start", T1, A1)], rows=PayloadFirstRows)
    with pytest.raises(AssertionError, match="named a child"):
        world.apply(("write_naming", T1, B1, "evidence", "k1"))
    assert not world.p() and not world.s1()  # A1's value is stored under B1


@pytest.mark.invariant("PLT-P2", "pt-step")
def test_j_fails_for_a_context_that_accepts_values_read_under_another_scope() -> None:
    world = worlds_after([("start", T1, A1), ("write", T1, "evidence", "k1"), ("start", T2, B1)], require=unchecked)
    world.apply(("prompt_with", T2, A1))  # B1's context is assembled from A1's rows
    assert not world.p() and not world.s4() and world.s1() and world.s3()


@pytest.mark.invariant("PLT-P2", "pt-step")
def test_j_fails_for_a_table_the_lint_would_have_to_refuse() -> None:
    world = World()
    world.tables.append(TableSpec(("child_id",), True, False, ()).facts(1))  # row-level security enabled, not forced, no policy
    assert not world.s2()
    open_policy = TableSpec(("learner_id",), True, True, (("all", (), False),)).facts(2)
    world = World()
    world.tables.append(open_policy)
    assert not world.s2()
