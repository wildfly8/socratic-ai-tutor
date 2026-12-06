"""PLT-P2: one learner's data never reaches another learner or another account (specs/009-platform invariants.md). Property evidence for the
in-process half: the repository's reading rules (`ScopedRows`), the caches shared by the learners who sign in on one device (`ScopedCache`), the
realizer's context (`ScopedValue`, `require_scope`), a learner's own report and settings view (`LearnerScope`), the guardian's report and portal
views (`GuardianScope`) and the migration lint (`lint_tables`), on three groups of accounts: two adult accounts on one browser, a household of a
guardian and two minors on one device (and another household), and a guardian who is also an adult learner. The PostgreSQL half (forced row-level
security as a role that does not bypass it) is `tests/integration/platform/test_learner_isolation.py`.

pt-init: the empty world satisfies J. pt-step: from every world that satisfies J, every action (a lesson's read, write, cache operation or
prompt; a command whose payload names another learner; a context that hands over another learner's values; a learner's own view; a guardian's
report for any learner, an adult or the guardian themself included; a crash; a learner who comes of age and opens a new account; a migration that
proposes any table) leads to a world that satisfies J. pt-trace: random interleavings of lessons, own views, reports and portal views of the three
groups, every learner value a unique canary. J is P and S1 to S5; the oracles are in `world.py`, written from the invariant's text. S6 (the turn
graph's checkpoints) is `T126`'s extension of this world.

The negative controls at the end build the worlds of the invariant's counterexamples (a profile cache keyed by the device, a report for the household,
a write that takes its learner from the payload, an own-view query that filters by the browser, a guardian's scope that lists the guardian's own adult
account, a new account that reuses a minor's learner id) and check that J does fail in them: the oracles are not vacuous.
"""

from __future__ import annotations

from typing import Any

import pytest
from hypothesis import assume, example, given, settings
from hypothesis import strategies as st
from hypothesis.stateful import RuleBasedStateMachine, invariant, rule

from socratic_ai_tutor.platform.domain.scoped import LEARNER_COLUMN, ScopedCache, ScopedRows
from socratic_ai_tutor.shared.ids import LearnerId
from socratic_ai_tutor.shared.scope import GuardianScope, LearnerScope
from tests.property.platform.world import (
    ALL_LEARNERS,
    CACHE_KEYS,
    DEVICES,
    G1,
    GH,
    GK,
    GROWN,
    GUARDIANS,
    INITIAL,
    INITIAL_ACCOUNTS,
    K1,
    KINDS,
    M1,
    M2,
    ROW_KEYS,
    SAME_PERSON,
    X1,
    X2,
    Account,
    TableSpec,
    World,
    devices,
    guardians,
    hostile_actions,
    learner,
    learners,
    minors,
    subjects,
    valid_actions,
    worlds_after,
)

LAPTOP, TABLET = DEVICES

warmups = st.lists(valid_actions, max_size=8)


# --- pt-init -------------------------------------------------------------------------------------------------------------------


@pytest.mark.invariant("PLT-P2", "pt-init")
def test_the_empty_world_satisfies_j() -> None:
    world = World()
    assert world.j() and world.failing() == [] and world.inputs_hold()
    assert world.rows.owners() == set() and all(len(cache) == 0 for cache in world.caches.values())
    assert world.prompts == [] and world.utterances == [] and world.views == [] and world.tables == []


@pytest.mark.invariant("PLT-P2", "pt-init")
def test_the_world_has_three_groups_two_adults_on_one_browser_a_household_and_a_guardian_who_is_also_a_learner() -> None:
    assert len(set(ALL_LEARNERS)) == len(ALL_LEARNERS) == 9 and {learner(who).learner_id for who in ALL_LEARNERS} == set(ALL_LEARNERS)
    world = World()
    assert world.active == set(INITIAL) and set(INITIAL) | set(GROWN.values()) == set(ALL_LEARNERS)
    # two adult accounts: one adult each, no guardian, the browser (a device) in common
    assert INITIAL_ACCOUNTS["account-x1"] == Account("adult", (), (X1,)) and INITIAL_ACCOUNTS["account-x2"] == Account("adult", (), (X2,))
    assert world.guardian_scope(GH).learner_ids == {M1, M2} and world.guardian_scope(GK).learner_ids == {K1}
    # a household: a guardian and two minors on one device, never an adult
    assert INITIAL_ACCOUNTS["household-h"] == Account("minors", (GH,), (M1, M2)) and world.guardian_scope(GH).covers(M2) and not world.guardian_scope(GH).covers(K1)
    # a guardian who is also an adult learner: the person has two accounts, two learners, and the guardian's scope lists neither the adult nor the guardian
    assert SAME_PERSON == {GH: G1} and not world.guardian_scope(GH).covers(G1) and not world.guardian_scope(GH).covers(GH)
    assert all(account.well_formed() for account in INITIAL_ACCOUNTS.values()) and world.inputs_hold()
    assert Account("adult", (GH,), (X1,)).well_formed() is False and Account("minors", (), (M1,)).well_formed() is False
    assert Account("adult", (), (X1, X2)).well_formed() is False and Account("minors", (GH,), ()).well_formed() is False


# --- pt-step -------------------------------------------------------------------------------------------------------------------

# the counterexample of the invariant: adult X1's session fills the profile cache of the shared laptop, adult X2 signs in on the same browser
SHARED_LAPTOP = [("start", LAPTOP, X1), ("cache_put", LAPTOP, "profile"), ("write", LAPTOP, "profile", "k1"), ("start", LAPTOP, X2)]
# siblings on one tablet
SHARED_TABLET = [("start", TABLET, M1), ("cache_put", TABLET, "profile"), ("write", TABLET, "profile", "k1"), ("start", TABLET, M2)]
# a guardian who is also an adult learner: the adult account's data is on the laptop, the minors' on the tablet
TWO_ACCOUNTS_OF_ONE_PERSON = [("start", LAPTOP, G1), ("write", LAPTOP, "evidence", "k1"), ("write", LAPTOP, "report", "k1"), ("start", TABLET, M1), ("write", TABLET, "evidence", "k1")]
# a minor who comes of age: a new learner, who signs in on the same tablet
COMES_OF_AGE = [("start", TABLET, M1), ("write", TABLET, "evidence", "k1"), ("write", TABLET, "profile", "k1"), ("cache_put", TABLET, "profile"), ("come_of_age", M1), ("start", TABLET, GROWN[M1])]


@pytest.mark.invariant("PLT-P2", "pt-step")
@given(warmups, hostile_actions)
@example(SHARED_LAPTOP, ("cache_get", LAPTOP, "profile"))
@example(SHARED_LAPTOP, ("prompt", LAPTOP))
@example(SHARED_LAPTOP, ("own_view", LAPTOP))
@example(SHARED_LAPTOP, ("report", GH, X1))
@example(SHARED_LAPTOP, ("prompt_with", LAPTOP, X1))
@example(SHARED_TABLET, ("cache_get", TABLET, "profile"))
@example(SHARED_TABLET, ("prompt", TABLET))
@example(SHARED_TABLET, ("report", GH, M2))
@example(SHARED_TABLET, ("report", GK, M1))
@example(SHARED_TABLET, ("own_view", TABLET))
@example(SHARED_TABLET, ("write_naming", TABLET, M1, "profile", "k1"))
@example(SHARED_TABLET, ("write_naming", TABLET, X1, "evidence", "k2"))
@example(SHARED_TABLET, ("prompt_with", TABLET, M1))
@example(TWO_ACCOUNTS_OF_ONE_PERSON, ("report", GH, G1))
@example(TWO_ACCOUNTS_OF_ONE_PERSON, ("report", GH, GH))
@example(TWO_ACCOUNTS_OF_ONE_PERSON, ("report", GH, M1))
@example(TWO_ACCOUNTS_OF_ONE_PERSON, ("own_view", LAPTOP))
@example(TWO_ACCOUNTS_OF_ONE_PERSON, ("prompt_with", TABLET, G1))
@example(COMES_OF_AGE, ("prompt", TABLET))
@example(COMES_OF_AGE, ("own_view", TABLET))
@example(COMES_OF_AGE, ("cache_get", TABLET, "profile"))
@example(COMES_OF_AGE, ("report", GH, GROWN[M1]))
@example(COMES_OF_AGE, ("report", GH, M1))
@example(COMES_OF_AGE, ("come_of_age", M1))
@example([("start", TABLET, M1), ("write", TABLET, "evidence", "k1"), ("start", LAPTOP, X2)], ("prompt_with", LAPTOP, M1))
def test_every_action_leads_from_a_j_world_to_a_j_world(warmup: list[tuple[Any, ...]], action: tuple[Any, ...]) -> None:
    world = worlds_after(warmup)
    assert world.j() and world.inputs_hold(), world.failing()  # the warm-up draws only valid actions: it never leaves J
    world.apply(action)
    assert world.j() and world.inputs_hold(), (action[0], world.failing())


@pytest.mark.invariant("PLT-P2", "pt-step")
@given(warmups, st.lists(hostile_actions, min_size=1, max_size=6))
def test_a_burst_of_actions_keeps_j(warmup: list[tuple[Any, ...]], burst: list[tuple[Any, ...]]) -> None:
    world = worlds_after(warmup)
    for action in burst:
        world.apply(action)
        assert world.j() and world.inputs_hold(), (action[0], world.failing())


@pytest.mark.invariant("PLT-P2", "pt-step")
@given(learners, learners, st.sampled_from(KINDS), st.sampled_from(ROW_KEYS))
def test_a_scope_reads_and_writes_only_its_own_rows(writer: str, reader: str, kind: str, key: str) -> None:
    world = World()
    world.apply(("start", LAPTOP, writer))
    world.apply(("write", LAPTOP, kind, key))
    world.apply(("start", TABLET, reader))
    world.apply(("read", TABLET, kind))
    seen = world.rows.read(learner(reader), kind) if reader in world.active else []
    assert (len(seen) == 1) == (writer == reader and writer in world.active) and world.j()


@pytest.mark.invariant("PLT-P2", "pt-step")
@given(devices, learners, learners, st.sampled_from(CACHE_KEYS))
def test_a_device_shared_by_two_learners_gives_neither_the_others_cache_entry(device: str, first: str, second: str, key: str) -> None:
    """Two adults who share a browser, siblings who share a tablet, an adult and a minor: each is a different learner for the cache."""
    world = World()
    world.apply(("start", device, first))
    world.apply(("cache_put", device, key))
    world.apply(("start", device, second))
    world.apply(("cache_get", device, key))
    got = world.caches[device].get(learner(second), key)
    assert (got is not None) == (first == second and first in world.active) and world.j()


@pytest.mark.invariant("PLT-P2", "pt-step")
@given(guardians, subjects, warmups)
def test_a_guardian_is_served_one_minor_of_theirs_at_a_time_and_never_an_adult_or_themself(guardian: str, subject: str, warmup: list[tuple[Any, ...]]) -> None:
    world = worlds_after(warmup)
    before = len(world.views)
    world.apply(("report", guardian, subject))
    served = [(view.subject, view.role) for view in world.views[before:]]
    assert world.j() and served == ([(subject, "guardian")] if subject in world.linked(guardian) else [])
    if subject in (*INITIAL, *GROWN.values(), *GUARDIANS) and subject not in world.linked(guardian):
        assert served == []  # an adult, the guardian's own account, the guardian's own id, another household's minor, a learner not yet opened


@pytest.mark.invariant("PLT-P2", "pt-step")
@given(devices, learners, learners, warmups)
def test_a_learners_own_view_shows_that_learner_and_nobody_elses(device: str, first: str, second: str, warmup: list[tuple[Any, ...]]) -> None:
    world = worlds_after(warmup)
    world.apply(("start", device, first))
    world.apply(("write", device, "evidence", "k1"))
    world.apply(("start", device, second))
    world.apply(("own_view", device))
    shown = [view for view in world.views if view.audience == second and view.role == "learner"]
    assert world.j() and (bool(shown) == (second in world.active)) and all(view.subject == second for view in shown)
    assume(first != second and first in world.active and second in world.active)
    mine = [canary for canary, owner in world.owner_of.items() if owner == first]
    assert shown and not any(canary[:6] in view.text for view in shown for canary in mine)


@pytest.mark.invariant("PLT-P2", "pt-step")
@given(minors, devices, warmups)
def test_a_learner_who_comes_of_age_opens_a_new_account_that_starts_from_nothing_and_the_old_account_is_as_it_was(minor: str, device: str, warmup: list[tuple[Any, ...]]) -> None:
    world = worlds_after([*warmup, ("start", device, minor), *[("write", device, kind, "k1") for kind in KINDS], ("cache_put", device, "profile")])
    guardian = next(g for g in GUARDIANS if minor in world.linked(g))
    before = {kind: world.rows.read(learner(minor), kind) for kind in KINDS}
    linked_before = world.linked(guardian)
    world.apply(("come_of_age", minor))
    grown = GROWN[minor]
    assert grown in world.active and world.inputs_hold() and world.accounts[f"account-{grown}"] == Account("adult", (), (grown,))
    world.apply(("start", device, grown))
    for kind in KINDS:
        assert world.rows.read(learner(grown), kind) == []  # nothing carries over
    assert world.caches[device].get(learner(grown), "profile") is None
    world.apply(("prompt", device))
    world.apply(("own_view", device))
    world.apply(("write", device, "evidence", "k2"))
    world.apply(("report", guardian, grown))  # the old account's guardian is not asked for the new learner: refused
    world.apply(("report", guardian, minor))
    assert world.linked(guardian) == linked_before and grown not in world.linked(guardian)
    assert {kind: world.rows.read(learner(minor), kind) for kind in KINDS} == before  # the minor's account is as it was
    assert world.j() and world.inputs_hold()


# --- pt-trace ------------------------------------------------------------------------------------------------------------------


class Accounts(RuleBasedStateMachine):
    """Random runs from the empty world: lessons of every learner on the shared laptop and the shared tablet (the learner's profile and
    evidence written and cached, the context assembled from reads, the model's utterance recorded), their own views, guardians' reports and
    portal views for any learner, a minor who comes of age, restarts, and anything else an action can do. J is checked after every step."""

    def __init__(self) -> None:
        super().__init__()
        self.world = World()

    @rule(device=devices, who=learners)
    def a_learner_signs_in_and_starts_a_lesson(self, device: str, who: str) -> None:
        self.world.apply(("start", device, who))
        self.world.apply(("write", device, "profile", "k1"))
        self.world.apply(("cache_put", device, "profile"))

    @rule(device=devices, kind=st.sampled_from(KINDS), key=st.sampled_from(ROW_KEYS))
    def the_lesson_goes_on(self, device: str, kind: str, key: str) -> None:
        self.world.apply(("write", device, kind, key))
        self.world.apply(("cache_get", device, "profile"))
        self.world.apply(("prompt", device))

    @rule(device=devices)
    def a_learner_opens_their_own_report_and_settings(self, device: str) -> None:
        self.world.apply(("own_view", device))

    @rule(guardian=guardians, subject=subjects)
    def a_guardian_opens_a_report_or_the_portal(self, guardian: str, subject: str) -> None:
        self.world.apply(("report", guardian, subject))

    @rule(minor=minors)
    def a_minor_comes_of_age(self, minor: str) -> None:
        self.world.apply(("come_of_age", minor))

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
    def the_inputs_hold(self) -> None:
        assert self.world.inputs_hold()

    @invariant()
    def no_session_outlives_its_event_store_entry(self) -> None:
        assert all(self.world.event_store[device] == scope.learner_id for device, scope in self.world.sessions.items())


TestAccounts = pytest.mark.invariant("PLT-P2", "pt-trace")(Accounts.TestCase)
TestAccounts.settings = settings(max_examples=40, stateful_step_count=25, deadline=None)


@pytest.mark.invariant("PLT-P2", "pt-trace")
def test_a_crash_forgets_the_caches_and_the_sessions_and_keeps_the_rows() -> None:
    world = worlds_after([("start", LAPTOP, X1), ("write", LAPTOP, "evidence", "k1"), ("cache_put", LAPTOP, "profile"), ("prompt", LAPTOP)])
    rows = {kind: world.rows.read(learner(X1), kind) for kind in KINDS}
    world.apply(("crash",))
    assert world.sessions == {} and all(len(cache) == 0 for cache in world.caches.values())
    assert {kind: world.rows.read(learner(X1), kind) for kind in KINDS} == rows and rows["evidence"]
    world.apply(("resume", LAPTOP))
    assert world.sessions[LAPTOP] == learner(X1) and world.j()


@pytest.mark.invariant("PLT-P2", "pt-trace")
def test_a_second_account_on_the_same_browser_after_a_restart_starts_from_nothing_of_the_first() -> None:
    world = worlds_after([
        ("start", LAPTOP, X1), ("write", LAPTOP, "profile", "k1"), ("cache_put", LAPTOP, "profile"), ("write", LAPTOP, "transcript", "k1"), ("prompt", LAPTOP),
        ("crash",), ("start", LAPTOP, X2), ("cache_get", LAPTOP, "profile"), ("prompt", LAPTOP), ("own_view", LAPTOP),
    ])
    assert world.j() and world.prompts[-1].identity == X2
    assert [canary for canary, owner in world.owner_of.items() if owner == X1 and canary[:6] in world.prompts[-1].text] == []
    assert [view.subject for view in world.views] == [X2]


# --- the oracles are not vacuous: J fails in the worlds of the invariant's counterexamples -----------------------------------------


class DeviceKeyedCache(ScopedCache[str]):
    """The counterexample of PLT-P2: a profile cache keyed by device or browser, not by learner."""

    @staticmethod
    def _key(scope: LearnerScope, key: str) -> tuple[str, str]:
        return "device", key


class HouseholdReports(ScopedRows):
    """A report query that filters by household instead of by learner: siblings mixed."""

    def read_for_guardian(self, guardian: GuardianScope, learner_id: str, kind: str) -> list[tuple[str, object]]:
        guardian.learner(learner_id)
        return sorted((pair for learner in guardian.learner_ids for pair in self.read(LearnerScope(learner), kind)), key=lambda pair: pair[0])


class PayloadFirstRows(ScopedRows):
    """A repository that takes the learner id from the command payload instead of the scope."""

    def put(self, scope: LearnerScope, kind: str, key: str, value: object, payload: Any = None) -> None:
        row = {LEARNER_COLUMN: scope.learner_id, **(payload or {})}
        self._rows[(str(row[LEARNER_COLUMN]), kind, key)] = value


def unchecked(scope: LearnerScope, *values: Any) -> None:
    """A realizer context that accepts a value whatever scope it was read under."""


def browser_view(rows: ScopedRows, scope: LearnerScope, kind: str) -> list[tuple[str, object]]:
    """An own-view query that filters by the browser (the adults who share a laptop) instead of by the signed-in learner."""
    mates = (X1, X2, G1) if scope.learner_id in (X1, X2, G1) else (scope.learner_id,)
    return sorted((pair for mate in mates for pair in rows.read(learner(mate), kind)), key=lambda pair: pair[0])


def guardian_who_lists_their_own_adult_account(guardian: str, accounts: Any) -> frozenset[str]:
    """A guardian's links that include the guardian's own adult learner, the person's other account."""
    recorded = frozenset(who for account in accounts.values() if account.kind == "minors" and guardian in account.guardians for who in account.learners)
    return recorded | {SAME_PERSON[guardian]} if guardian in SAME_PERSON else recorded


def reused_learner_id(identity: str) -> LearnerScope:
    """A new account that takes the minor's learner id when the minor comes of age: the scope of the new learner is the old one."""
    return LearnerScope(LearnerId({grown: minor for minor, grown in GROWN.items()}.get(identity, identity)))


@pytest.mark.invariant("PLT-P2", "pt-step")
def test_j_fails_for_a_profile_cache_keyed_by_the_device_on_a_laptop_two_adults_share() -> None:
    world = worlds_after(SHARED_LAPTOP, cache=DeviceKeyedCache)
    world.apply(("prompt", LAPTOP))  # adult X2's context reads X1's cached profile
    assert not world.p() and not world.s3() and world.s1() and world.s4()


@pytest.mark.invariant("PLT-P2", "pt-step")
def test_j_fails_for_a_profile_cache_keyed_by_the_device_between_an_adult_and_a_minor_of_another_household() -> None:
    world = worlds_after([("start", LAPTOP, X1), ("cache_put", LAPTOP, "profile"), ("start", LAPTOP, K1)], cache=DeviceKeyedCache)
    world.apply(("cache_get", LAPTOP, "profile"))
    assert not world.p() and not world.s3()


@pytest.mark.invariant("PLT-P2", "pt-step")
def test_j_fails_for_a_report_filtered_by_household() -> None:
    world = worlds_after([("start", TABLET, M1), ("write", TABLET, "evidence", "k1"), ("start", TABLET, M2), ("write", TABLET, "evidence", "k2")], rows=HouseholdReports)
    world.apply(("report", GH, M1))
    assert not world.s5() and world.s1() and world.s3()


@pytest.mark.invariant("PLT-P2", "pt-step")
def test_j_fails_for_a_repository_that_takes_the_learner_from_the_payload() -> None:
    world = worlds_after([("start", LAPTOP, X1)], rows=PayloadFirstRows)
    with pytest.raises(AssertionError, match="named a learner"):
        world.apply(("write_naming", LAPTOP, X2, "evidence", "k1"))
    assert not world.p() and not world.s1()  # X1's value is stored under X2


@pytest.mark.invariant("PLT-P2", "pt-step")
def test_j_fails_for_a_context_that_accepts_values_read_under_another_scope() -> None:
    world = worlds_after([("start", LAPTOP, X1), ("write", LAPTOP, "evidence", "k1"), ("start", TABLET, M1)], require=unchecked)
    world.apply(("prompt_with", TABLET, X1))  # M1's context is assembled from X1's rows
    assert not world.p() and not world.s4() and world.s1() and world.s3()


@pytest.mark.invariant("PLT-P2", "pt-step")
def test_j_fails_for_an_own_view_that_filters_by_the_browser() -> None:
    world = worlds_after([("start", LAPTOP, X1), ("write", LAPTOP, "profile", "k1"), ("start", LAPTOP, X2), ("write", LAPTOP, "profile", "k1")], own_view=browser_view)
    world.apply(("own_view", LAPTOP))  # X2's own view lists X1's rows too
    assert not world.p() and not world.s5() and world.s1() and world.s3() and world.s4()


@pytest.mark.invariant("PLT-P2", "pt-step")
def test_j_fails_for_a_guardians_scope_that_lists_their_own_adult_account() -> None:
    world = worlds_after(TWO_ACCOUNTS_OF_ONE_PERSON, guardian_links=guardian_who_lists_their_own_adult_account)
    assert world.guardian_scope(GH).covers(G1)
    world.apply(("report", GH, G1))  # the portal renders the adult's own learning
    assert [view.subject for view in world.views] == [G1]
    assert not world.p() and not world.s5() and world.s1() and world.s3() and world.s4() and world.inputs_hold()  # the world's records are right: the resolution of the scope is what failed


@pytest.mark.invariant("PLT-P2", "pt-step")
def test_j_fails_for_a_new_account_that_reuses_the_minors_learner_id_when_they_come_of_age() -> None:
    world = worlds_after([*COMES_OF_AGE, ("write", TABLET, "evidence", "k2")], scope_of=reused_learner_id)
    world.apply(("report", GH, M1))  # the guardian's view of the minor now shows what the adult wrote
    assert not world.p() and not world.s1() and not world.s5()
    assert world.guardian_scope(GH).covers(M1) and not world.guardian_scope(GH).covers(GROWN[M1])


@pytest.mark.invariant("PLT-P2", "pt-step")
def test_j_fails_for_a_table_the_lint_would_have_to_refuse() -> None:
    world = World()
    world.tables.append(TableSpec(("learner_id",), True, False, ()).facts(1))  # row-level security enabled, not forced, no policy
    assert not world.s2()
    open_policy = TableSpec(("learner_id",), True, True, (("all", (), False),)).facts(2)
    world = World()
    world.tables.append(open_policy)
    assert not world.s2()
