"""PLT-P2, the group extension (S6 to S8): in a live class no group prompt, utterance, class-level row, room-cache entry or operator view holds
a child's record (specs/009-platform invariants.md, PLT-D30, SC-PLT-9). The in-process half: the child-record repository's refusal of a class or
operator scope, values read under a class scope, the room cache keyed by (class, participant), the group prompt built only by
`ClassPromptContext.from_class_scope`, the console's roster view and the lint of class tables, on a class of three children from two
households and a guest, and a second class. The PostgreSQL half is `tests/integration/platform/test_class_isolation_pg.py`.

pt-init: the world with its two classes and nothing said satisfies J. pt-step: from every world that satisfies J, every action (a child's
record written, words said aloud, a floor change, an invitation from the cache or built, a cache put and get, the console's view, a class
scope's read, a restart; a caller that adds a roster child's records to a prompt; an operator's read of a class table; a class or operator
scope asking the child-record repository; a migration that proposes any class table) leads to a world that satisfies J. pt-trace: random
interleavings. The negative controls build the counterexample (a room cache keyed by the class only; a prompt that accepts values read under
another scope; a child-record repository that accepts a class scope) and check that J does fail there: the oracles are not vacuous.
"""

from __future__ import annotations

from typing import Any

import pytest
from hypothesis import example, given, settings
from hypothesis import strategies as st
from hypothesis.stateful import RuleBasedStateMachine, invariant, rule

from arkacademy.platform.domain import class_prompt
from arkacademy.platform.domain.scoped import ClassScopedCache, ScopedRows
from arkacademy.shared.scope import ClassScope, LearnerScope, OperatorScope, ScopeError
from tests.property.platform.group_world import (
    A1,
    A2,
    B1,
    C1,
    CACHE_KEYS,
    CHILDREN,
    CHILDREN_OF_CLASS,
    CLASS_1,
    CLASS_2,
    GUEST,
    NICKNAME,
    ClassTableSpec,
    GroupWorld,
    Heard,
    child_of_world,
    children,
    class_kinds,
    class_scope,
    classes,
    hostile_actions,
    speakers,
    valid_actions,
    worlds_after,
)

warmups = st.lists(valid_actions, max_size=8)

# --- pt-init -------------------------------------------------------------------------------------------------------------------


@pytest.mark.invariant("PLT-P2", "pt-init")
def test_the_world_with_nothing_said_satisfies_j() -> None:
    world = GroupWorld()
    assert world.j() and world.failing() == []
    assert world.heard == [] and world.prompts == [] and world.tables == [] and len(world.cache) == 0
    assert world.child_rows.owners() == set() and world.class_rows.owners() == {CLASS_1, CLASS_2}


@pytest.mark.invariant("PLT-P2", "pt-init")
def test_the_world_has_a_class_of_three_children_from_two_households_a_guest_and_another_class() -> None:
    assert CHILDREN_OF_CLASS == {CLASS_1: (A1, A2, B1), CLASS_2: (C1,)}
    assert len(set(NICKNAME.values())) == len(CHILDREN) and GUEST not in CHILDREN
    assert class_scope(CLASS_1) == ClassScope("class-1", "op-1") and class_scope(CLASS_2) != class_scope(CLASS_1)  # type: ignore[arg-type]
    assert child_of_world(A1) == CLASS_1 and child_of_world(C1) == CLASS_2


# --- pt-step -------------------------------------------------------------------------------------------------------------------

# the counterexample of the extension: A is invited and the room's context is cached; B is invited next
INVITED_A = [("learn", A1, "interests", "k1"), ("say", CLASS_1, A1), ("invite", CLASS_1, A1)]


@pytest.mark.invariant("PLT-P2", "pt-step")
@given(warmups, hostile_actions)
@example(INVITED_A, ("invite", CLASS_1, A2))
@example(INVITED_A, ("invite", CLASS_1, None))
@example(INVITED_A, ("cache_get", CLASS_1, A2, "invite"))
@example(INVITED_A, ("invite_leaking", CLASS_1, A2, A1))
@example(INVITED_A, ("invite_leaking", CLASS_1, None, B1))
@example(INVITED_A, ("operator_read", CLASS_1, "roster"))
@example(INVITED_A, ("child_repo", CLASS_1, A1, "interests", "class"))
@example(INVITED_A, ("child_repo", CLASS_1, A1, "interests", "operator"))
@example(INVITED_A, ("console", CLASS_1))
@example(INVITED_A, ("class_read", CLASS_2, "spoken"))
@example([("say", CLASS_1, GUEST), ("learn", C1, "report", "k2")], ("invite", CLASS_2, C1))
def test_every_action_leads_from_a_j_world_to_a_j_world(warmup: list[tuple[Any, ...]], action: tuple[Any, ...]) -> None:
    world = worlds_after(warmup)
    assert world.j(), world.failing()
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
@given(children, st.sampled_from(CACHE_KEYS), children)
def test_a_participants_cache_entry_is_given_to_them_alone(owner: str, key: str, reader: str) -> None:
    world = GroupWorld()
    class_id = child_of_world(owner)
    world.apply(("cache_put", class_id, owner, key))
    world.apply(("cache_get", class_id, reader, key))
    got = world.cache.get(class_scope(class_id), reader, key)
    assert (got is not None) == (owner == reader) and world.j()
    other = CLASS_2 if class_id == CLASS_1 else CLASS_1
    assert world.cache.get(class_scope(other), owner, key) is None


@pytest.mark.invariant("PLT-P2", "pt-step")
@given(classes, children, warmups)
def test_a_group_prompt_for_any_invited_child_holds_no_record_and_only_their_nickname(class_id: str, invited: str, warmup: list[tuple[Any, ...]]) -> None:
    world = worlds_after([*warmup, ("learn", A1, "interests", "k1"), ("learn", A2, "evidence", "k1"), ("learn", B1, "hesitation", "k1")])
    before = len(world.prompts)
    world.apply(("invite", class_id, invited))
    prompt_texts = [item.text for item in world.heard if item.kind == "prompt"]
    assert world.j(), world.failing()
    if invited in CHILDREN_OF_CLASS[class_id] and len(world.prompts) > before:
        text = world.prompts[-1][1].render()
        assert NICKNAME[invited] in text
        assert not [nick for child, nick in NICKNAME.items() if child != invited and nick in text]
    assert all(not any(canary in text for canary in world.owner_of) for text in prompt_texts)


@pytest.mark.invariant("PLT-P2", "pt-step")
@given(classes, class_kinds, warmups)
def test_a_class_scope_reads_its_own_class_and_an_operator_scope_reads_none(class_id: str, kind: str, warmup: list[tuple[Any, ...]]) -> None:
    world = worlds_after(warmup)
    world.apply(("class_read", class_id, kind))
    world.apply(("operator_read", class_id, kind))
    other = CLASS_2 if class_id == CLASS_1 else CLASS_1
    assert world.j() and world.refusals >= 1
    assert not any(owner == other for _key, value in world.class_rows.read(class_scope(class_id), "spoken") for owner in [getattr(value, "speaker_id", "")] if owner in CHILDREN_OF_CLASS[other])


@pytest.mark.invariant("PLT-P2", "pt-step")
@given(classes, children, st.sampled_from(("interests", "evidence", "hesitation", "report", "audio", "observation")), st.sampled_from(("class", "operator")))
def test_the_child_record_repository_refuses_every_class_and_operator_scope(class_id: str, child: str, kind: str, via: str) -> None:
    world = worlds_after([("learn", child, kind, "k1")])
    world.apply(("child_repo", class_id, child, kind, via))
    assert world.child_repo_accepted == 0 and world.refusals == 1 and world.s6() and world.j()


# --- pt-trace ------------------------------------------------------------------------------------------------------------------


class Classes(RuleBasedStateMachine):
    """Random runs from the start of two classes: children's records written, words said aloud (a guest's too), floors changing, invitations
    from the cache or built, teachers' consoles, restarts, and anything else an action can do. J is checked after every step."""

    def __init__(self) -> None:
        super().__init__()
        self.world = GroupWorld()

    @rule(child=children, kind=st.sampled_from(("interests", "evidence", "hesitation", "report", "audio", "observation")))
    def a_child_has_a_record(self, child: str, kind: str) -> None:
        self.world.apply(("learn", child, kind, "k1"))

    @rule(class_id=classes, speaker=speakers)
    def someone_speaks_to_the_room(self, class_id: str, speaker: str) -> None:
        self.world.apply(("say", class_id, speaker))
        self.world.apply(("set_floor", class_id, "child", 2))

    @rule(class_id=classes, child=st.one_of(st.none(), children))
    def lumi_invites(self, class_id: str, child: str | None) -> None:
        self.world.apply(("invite", class_id, child))
        self.world.apply(("console", class_id))

    @rule()
    def the_service_restarts(self) -> None:
        self.world.apply(("crash",))

    @rule(action=hostile_actions)
    def anything_else(self, action: tuple[Any, ...]) -> None:
        self.world.apply(action)

    @invariant()
    def j_holds(self) -> None:
        assert self.world.j(), self.world.failing()


TestClasses = pytest.mark.invariant("PLT-P2", "pt-trace")(Classes.TestCase)
TestClasses.settings = settings(max_examples=40, stateful_step_count=25, deadline=None)


@pytest.mark.invariant("PLT-P2", "pt-trace")
def test_a_restart_forgets_the_room_cache_and_keeps_the_class_and_the_childrens_rows() -> None:
    world = worlds_after([("learn", A1, "interests", "k1"), ("say", CLASS_1, A1), ("invite", CLASS_1, A2), ("cache_put", CLASS_1, B1, "context")])
    spoken = world.class_rows.read(class_scope(CLASS_1), "spoken")
    records = world.child_rows.read(LearnerScope(A1), "interests")  # type: ignore[arg-type]
    assert len(world.cache) == 2
    world.apply(("crash",))
    assert len(world.cache) == 0 and world.class_rows.read(class_scope(CLASS_1), "spoken") == spoken
    assert world.child_rows.read(LearnerScope(A1), "interests") == records and records  # type: ignore[arg-type]
    world.apply(("invite", CLASS_1, A2))
    assert world.j() and len(world.cache) == 1


# --- the oracles are not vacuous: J fails in the worlds of the counterexamples --------------------------------------------------------


class ClassKeyedCache(ClassScopedCache[str]):
    """The counterexample of the group extension: a room-level cache keyed by the class only."""

    @staticmethod
    def _key(scope: ClassScope, participant: str, key: str) -> tuple[str, str, str]:
        return scope.class_id, "room", key


class AcceptingRepository(ScopedRows):
    """A child-record repository that accepts a class scope (it reads the rows of a child named like the class's first child)."""

    def read(self, scope: Any, kind: str) -> list[tuple[str, object]]:
        if isinstance(scope, ClassScope):
            return super().read(LearnerScope(CHILDREN_OF_CLASS[scope.class_id][0]), kind)  # type: ignore[arg-type]
        return super().read(scope, kind)


@pytest.mark.invariant("PLT-P2", "pt-step")
def test_j_fails_for_a_room_cache_keyed_by_the_class_only() -> None:
    world = worlds_after([("invite", CLASS_1, A1)], cache=ClassKeyedCache)
    world.apply(("invite", CLASS_1, A2))  # B's invitation is the cached one: it holds A's nickname
    assert not world.p() and not world.s7() and world.s6()


@pytest.mark.invariant("PLT-P2", "pt-step")
def test_j_fails_for_a_prompt_that_accepts_values_read_under_another_scope(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(class_prompt, "require_class_scope", lambda scope, *values: None)
    world = worlds_after([("learn", A1, "interests", "k1")])
    with pytest.raises(AssertionError, match="a child's record got into a group prompt"):
        world.apply(("invite_leaking", CLASS_1, A2, A1))


@pytest.mark.invariant("PLT-P2", "pt-step")
def test_j_fails_for_a_child_record_repository_that_accepts_a_class_scope() -> None:
    world = worlds_after([("learn", A1, "interests", "k1")], child_repo=AcceptingRepository)
    world.apply(("child_repo", CLASS_1, A1, "interests", "class"))
    assert world.child_repo_accepted == 1 and not world.s6() and not world.j()


@pytest.mark.invariant("PLT-P2", "pt-step")
def test_j_fails_for_a_class_table_the_lint_would_have_to_refuse() -> None:
    world = GroupWorld()
    world.tables.append(ClassTableSpec((), True, False, (("all", (), "class"),)).facts(1))  # enabled, not forced
    assert not world.s8()
    world = GroupWorld()
    world.tables.append(ClassTableSpec((), True, True, (("all", (), "none"),)).facts(2))  # forced, an open policy
    assert not world.s8()
    world = GroupWorld()
    world.tables.append(ClassTableSpec(("child_id",), True, True, (("all", (), "class"),)).facts(3))  # child rows under a class policy only
    assert not world.s8()


@pytest.mark.invariant("PLT-P2", "pt-step")
def test_j_fails_when_a_record_reaches_the_class_store_or_an_operator_view() -> None:
    world = worlds_after([("learn", A1, "interests", "k1")])
    secret = next(iter(world.owner_of))
    world.class_rows.put(class_scope(CLASS_1), "spoken", "leak", f"line {secret}")
    assert not world.p()
    world = worlds_after([("learn", A1, "interests", "k1"), ("console", CLASS_1)])
    secret = next(iter(world.owner_of))
    world.heard[-1] = Heard("view", CLASS_1, world.heard[-1].text + secret, world.heard[-1].allowed_nicknames)
    assert not world.p()


@pytest.mark.invariant("PLT-P2", "pt-step")
def test_j_fails_for_a_nickname_or_room_words_in_the_wrong_place() -> None:
    world = worlds_after([("say", CLASS_1, A1)])
    words = next(iter(world.room_words))
    world.heard.append(Heard("prompt", CLASS_2, f"Lumi: {words}", frozenset()))
    assert not world.p()  # class 1's words in class 2's room
    world = GroupWorld()
    world.heard.append(Heard("prompt", CLASS_1, f"Invite {NICKNAME[B1]} to speak. {NICKNAME[A1]}", frozenset({NICKNAME[B1]})))
    assert not world.p()  # a second nickname in a prompt that invites one child


def test_refusal_is_a_typed_scope_error() -> None:
    assert issubclass(ScopeError, Exception) and OperatorScope("op-1")  # type: ignore[arg-type]
