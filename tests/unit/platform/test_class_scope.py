"""PLT-P2 S6 to S8, the group extension (specs/009-platform PLT-D30, FR-PLT-18): a class's scope reaches the class's own rows and no child's
record; a value, a cache entry and a prompt of a class are keyed and checked by the class and the participant. Synthetic data only."""

from __future__ import annotations

import dataclasses
from typing import Any

import pytest

from arkacademy.platform.domain.class_prompt import (
    FIELDS,
    MAX_SPOKEN,
    ClassPromptContext,
    FloorState,
    InvitedChild,
    PlanContent,
    SpokenLine,
)
from arkacademy.platform.domain.scoped import (
    APP_CLASS,
    ClassRows,
    ClassScopedCache,
    ClassScopedValue,
    ScopedCache,
    ScopedRows,
    ScopedValue,
    bind_row,
    child_of,
    class_setting,
    require_class_scope,
    scope_setting,
)
from arkacademy.shared.childdata import Interests, Nickname
from arkacademy.shared.scope import ClassScope, GuardianScope, LearnerScope, OperatorScope, ScopeError

C1 = ClassScope("class-1", "op-1")  # type: ignore[arg-type]
C2 = ClassScope("class-2", "op-2")  # type: ignore[arg-type]
OP = OperatorScope("op-1")  # type: ignore[arg-type]
A1 = LearnerScope("child-a1")  # type: ignore[arg-type]
GUARDIAN = GuardianScope("guardian-a", frozenset({"child-a1"}))  # type: ignore[arg-type]
REFUSED = "^a class operator's scope reaches no child's record$"


# --- S6: a child-record repository refuses a class or an operator scope ----------------------------------------------------------


@pytest.mark.invariant("PLT-P2", "unit")
@pytest.mark.parametrize("scope", [C1, OP])
def test_a_child_record_repository_refuses_a_class_scope_and_an_operator_scope(scope: Any) -> None:
    rows, cache = ScopedRows(), ScopedCache[str]()
    for call in (
        lambda: rows.put(scope, "interests", "k1", "x"),
        lambda: rows.get(scope, "interests", "k1"),
        lambda: rows.read(scope, "interests"),
        lambda: cache.get(scope, "interests"),
        lambda: cache.put(scope, "interests", "x"),
        lambda: cache.discard(scope),
        lambda: bind_row(scope, {}),
        lambda: scope_setting(scope),
        lambda: child_of(scope),
    ):
        with pytest.raises(ScopeError, match=REFUSED):
            call()
    assert rows.owners() == set() and len(cache) == 0


@pytest.mark.invariant("PLT-P2", "unit")
def test_what_a_child_record_repository_accepts_is_a_learner_scope_and_nothing_else() -> None:
    assert child_of(A1) == "child-a1"
    with pytest.raises(ScopeError, match="^a read is made under a LearnerScope$"):
        child_of(GUARDIAN)
    with pytest.raises(ScopeError, match="^a read is made under a LearnerScope$"):
        child_of("child-a1")
    with pytest.raises(ScopeError, match="^a read is made under a LearnerScope$"):
        ScopedCache[str]().get(GUARDIAN, "k")  # type: ignore[arg-type]


def test_the_class_setting_is_app_class_id_and_only_a_class_scope_has_one() -> None:
    assert APP_CLASS == "app.class_id"
    assert class_setting(C1) == ("app.class_id", "class-1")
    for bad in (OP, A1, GUARDIAN, "class-1", None):
        with pytest.raises(ScopeError, match="^a class-level table is reached under a ClassScope$"):
            class_setting(bad)  # type: ignore[arg-type]


# --- S6: values read under a class scope --------------------------------------------------------------------------------------


@pytest.mark.invariant("PLT-P2", "unit")
def test_a_value_read_under_another_scope_is_refused_by_a_class() -> None:
    own, other = ClassScopedValue(C1, "plan"), ClassScopedValue(C2, "plan")
    require_class_scope(C1, own, own)
    require_class_scope(C1)
    for bad in (other, ScopedValue(A1, "interests"), "plan", None):
        with pytest.raises(ScopeError, match="^a value read under another scope$"):
            require_class_scope(C1, own, bad)
    # the same class under another operator is another scope: a teacher's own classes only
    with pytest.raises(ScopeError, match="^a value read under another scope$"):
        require_class_scope(C1, ClassScopedValue(ClassScope("class-1", "op-2"), "plan"))  # type: ignore[arg-type]


def test_a_class_scoped_value_shows_no_content_in_its_repr() -> None:
    value = ClassScopedValue(C1, "the room heard canary-zebra")
    assert "canary-zebra" not in repr(value) and repr(value) == f"ClassScopedValue(scope={C1!r})"


# --- S7: the cache of class data -----------------------------------------------------------------------------------------------


@pytest.mark.invariant("PLT-P2", "unit")
def test_a_class_cache_is_keyed_by_class_participant_and_name() -> None:
    cache = ClassScopedCache[str]()
    cache.put(C1, "child-a1", "invite", "for a1")
    cache.put(C1, "child-a2", "invite", "for a2")
    cache.put(C1, "child-a1", "nickname", "n a1")
    cache.put(C2, "child-a1", "invite", "class 2's a1")
    assert cache.get(C1, "child-a1", "invite") == "for a1"
    assert cache.get(C1, "child-a2", "invite") == "for a2"
    assert cache.get(C1, "child-a1", "nickname") == "n a1"
    assert cache.get(C2, "child-a1", "invite") == "class 2's a1"
    assert cache.get(C2, "child-a2", "invite") is None and cache.get(C1, "child-b1", "invite") is None
    assert cache.get(ClassScope("class-1", "op-9"), "child-a1", "invite") == "for a1"  # the key is the class: the operator is who may ask  # type: ignore[arg-type]
    assert len(cache) == 4


@pytest.mark.invariant("PLT-P2", "unit")
def test_a_class_cache_is_read_only_under_a_class_scope() -> None:
    cache = ClassScopedCache[str]()
    for bad in (OP, A1, GUARDIAN, None):
        with pytest.raises(ScopeError, match="^a class-level table is reached under a ClassScope$"):
            cache.get(bad, "child-a1", "invite")  # type: ignore[arg-type]
        with pytest.raises(ScopeError, match="^a class-level table is reached under a ClassScope$"):
            cache.put(bad, "child-a1", "invite", "x")  # type: ignore[arg-type]
        with pytest.raises(ScopeError, match="^a class-level table is reached under a ClassScope$"):
            cache.discard(bad)  # type: ignore[arg-type]
    for call in (lambda: cache.get(C1, "bad id", "k"), lambda: cache.get(C1, "p-1", "bad key")):
        with pytest.raises(ValueError, match="^(a participant id|a cache key) is a short identifier$"):
            call()
    with pytest.raises(ValueError, match="^a participant id is a short identifier$"):
        cache.discard(C1, "bad id")


def test_discarding_forgets_a_participant_or_the_whole_class_and_a_restart_forgets_everything() -> None:
    cache = ClassScopedCache[str]()
    for scope, participant in ((C1, "p-1"), (C1, "p-1"), (C1, "p-2"), (C2, "p-1")):
        cache.put(scope, participant, f"k{len(cache)}", "v")
    assert len(cache) == 4
    assert cache.discard(C1, "p-1") == 2 and len(cache) == 2
    assert cache.get(C1, "p-2", "k2") == "v" and cache.get(C2, "p-1", "k3") == "v"
    assert cache.discard(C1) == 1 and cache.discard(C1) == 0 and len(cache) == 1
    cache.clear()
    assert len(cache) == 0


# --- S8: the reference model of a class-level table -------------------------------------------------------------------------------


@pytest.mark.invariant("PLT-P2", "unit")
def test_a_class_scope_reads_its_own_classs_rows_and_no_other() -> None:
    rows = ClassRows()
    rows.put(C1, "floor", "r1", "child:p-1")
    rows.put(C1, "floor", "r0", "free")
    rows.put(C1, "phase", "p", "warmup")
    rows.put(C2, "floor", "r1", "teacher")
    assert rows.read(C1, "floor") == [("r0", "free"), ("r1", "child:p-1")]
    assert rows.read(C2, "floor") == [("r1", "teacher")] and rows.read(C2, "phase") == []
    assert rows.get(C1, "floor", "r1") == "child:p-1" and rows.get(C2, "phase", "p") is None
    assert rows.owners() == {"class-1", "class-2"}
    rows.clear()
    assert rows.owners() == set()


@pytest.mark.invariant("PLT-P2", "unit")
@pytest.mark.parametrize("scope", [OP, A1, GUARDIAN, None])
def test_an_operator_scope_a_learner_scope_and_a_guardian_scope_reach_no_class_row(scope: Any) -> None:
    rows = ClassRows()
    rows.put(C1, "floor", "r1", "free")
    for call in (lambda: rows.put(scope, "floor", "r1", "x"), lambda: rows.get(scope, "floor", "r1"), lambda: rows.read(scope, "floor")):
        with pytest.raises(ScopeError, match="^a class-level table is reached under a ClassScope$"):
            call()
    assert rows.read(C1, "floor") == [("r1", "free")]


# --- S6: the group prompt -------------------------------------------------------------------------------------------------------


PLAN = ClassScopedValue(C1, PlanContent("plan-7", "Activity: name three animals that live in water."))
STATE = ClassScopedValue(C1, FloorState("free", "activity-2", 600, {"child-a2": 1, "child-a1": 2}))
SAID = [ClassScopedValue(C1, SpokenLine("child-a1", f"a line number {n}")) for n in range(8)]
INVITED = ClassScopedValue(C1, InvitedChild("child-a2", Nickname("Mimi")))


def prompt(**changes: Any) -> ClassPromptContext:
    arguments: dict[str, Any] = {"plan": PLAN, "state": STATE, "spoken": SAID[:2], **changes}
    return ClassPromptContext.from_class_scope(C1, INVITED, **arguments)


@pytest.mark.invariant("PLT-P2", "unit")
def test_a_group_prompts_context_has_exactly_the_allow_listed_fields_and_none_of_a_learners() -> None:
    assert FIELDS == (
        "plan_ref", "plan_text", "holder", "phase", "time_left_s", "turn_counts", "spoken", "invited_id", "invited_nickname",
    )
    assert ClassPromptContext.__slots__ == FIELDS
    forbidden = ("evidence", "error", "hesitation", "interest", "report", "audio", "observation", "progress", "transcript", "household")
    assert not [name for name in FIELDS if any(word in name for word in forbidden)]
    assert tuple(name for name in ClassPromptContext.__slots__) == FIELDS
    context = prompt()
    assert (context.plan_ref, context.holder, context.phase, context.time_left_s) == ("plan-7", "free", "activity-2", 600)
    assert context.turn_counts == (("child-a1", 2), ("child-a2", 1))
    assert context.invited_id == "child-a2" and context.invited_nickname == Nickname("Mimi")
    assert [line.text for line in context.spoken] == ["a line number 0", "a line number 1"]


@pytest.mark.invariant("PLT-P2", "unit")
def test_a_group_prompt_is_built_only_by_from_class_scope() -> None:
    with pytest.raises(TypeError, match="^a ClassPromptContext is built only by ClassPromptContext.from_class_scope$"):
        ClassPromptContext(object(), plan_text="x")
    with pytest.raises(TypeError, match="^a ClassPromptContext is built only by ClassPromptContext.from_class_scope$"):
        ClassPromptContext(None)
    with pytest.raises(AttributeError, match="^a group prompt's context is immutable$"):
        prompt().plan_text = "other"  # type: ignore[misc]
    assert not dataclasses.is_dataclass(ClassPromptContext)


@pytest.mark.invariant("PLT-P2", "unit")
def test_values_read_under_another_scope_or_a_childs_records_cannot_get_into_a_group_prompt() -> None:
    elsewhere = ClassScopedValue(C2, SpokenLine("child-b1", "words of another class"))
    childs = ScopedValue(A1, SpokenLine("child-a1", "interests: canary-trains"))
    other_plan = ClassScopedValue(C2, PlanContent("plan-9", "another class's plan"))
    for changes in (
        {"spoken": [*SAID[:1], elsewhere]},
        {"spoken": [*SAID[:1], childs]},
        {"spoken": ["a bare string"]},
        {"plan": other_plan},
        {"plan": PlanContent("plan-7", "a bare plan")},
        {"state": ScopedValue(A1, STATE.value)},
    ):
        with pytest.raises(ScopeError, match="^a value read under another scope$"):
            prompt(**changes)
    with pytest.raises(ScopeError, match="^a value read under another scope$"):
        ClassPromptContext.from_class_scope(C1, ClassScopedValue(C2, InvitedChild("child-b1", Nickname("Bo"))), plan=PLAN, state=STATE)
    with pytest.raises(ScopeError, match="^a value read under another scope$"):
        ClassPromptContext.from_class_scope(C1, ScopedValue(A1, Interests(("trains",))), plan=PLAN, state=STATE)  # type: ignore[arg-type]


@pytest.mark.invariant("PLT-P2", "unit")
def test_the_values_must_be_what_a_group_prompt_takes() -> None:
    with pytest.raises(ValueError, match="^a group prompt is built under a ClassScope$"):
        ClassPromptContext.from_class_scope(OP, None, plan=PLAN, state=STATE)  # type: ignore[arg-type]
    with pytest.raises(ValueError, match="^a group prompt takes the plan's content and the room's floor state$"):
        ClassPromptContext.from_class_scope(C1, None, plan=ClassScopedValue(C1, "text"), state=STATE)  # type: ignore[arg-type]
    with pytest.raises(ValueError, match="^a group prompt takes the plan's content and the room's floor state$"):
        ClassPromptContext.from_class_scope(C1, None, plan=PLAN, state=ClassScopedValue(C1, {"holder": "free"}))  # type: ignore[arg-type]
    with pytest.raises(ValueError, match="^what the room heard is a list of spoken lines$"):
        prompt(spoken=[ClassScopedValue(C1, "interests: canary-trains")])
    with pytest.raises(ValueError, match="^the invited child is an InvitedChild$"):
        ClassPromptContext.from_class_scope(C1, ClassScopedValue(C1, "Mimi"), plan=PLAN, state=STATE)  # type: ignore[arg-type]


@pytest.mark.invariant("PLT-P2", "unit")
def test_only_the_last_few_spoken_lines_are_carried_and_nobody_is_invited_by_default() -> None:
    assert MAX_SPOKEN == 6
    context = ClassPromptContext.from_class_scope(C1, None, plan=PLAN, state=STATE, spoken=SAID)
    assert [line.text for line in context.spoken] == [f"a line number {n}" for n in range(2, 8)]
    assert context.invited_id is None and context.invited_nickname is None
    assert "Invite" not in context.render()
    assert ClassPromptContext.from_class_scope(C1, None, plan=PLAN, state=STATE).spoken == ()


@pytest.mark.invariant("PLT-P2", "unit")
def test_the_rendered_prompt_holds_the_allow_listed_content_and_only_the_invited_nickname() -> None:
    text = prompt().render()
    assert text == (
        "Plan plan-7\nActivity: name three animals that live in water.\nFloor: free; phase activity-2; 600 seconds left\n"
        "Turns so far: child-a1=2, child-a2=1\nThe room just heard:\n- child-a1: a line number 0\n- child-a1: a line number 1\n"
        "Invite Mimi to speak."
    )
    bare = ClassPromptContext.from_class_scope(
        C1, None, plan=PLAN, state=ClassScopedValue(C1, FloorState("lumi", "intro", 0, {}))
    ).render()
    assert bare == "Plan plan-7\nActivity: name three animals that live in water.\nFloor: lumi; phase intro; 0 seconds left"
    assert "Mimi" not in repr(prompt()) and repr(prompt()) == "<ClassPromptContext spoken=2 invited=True>"
    assert repr(ClassPromptContext.from_class_scope(C1, None, plan=PLAN, state=STATE)) == "<ClassPromptContext spoken=0 invited=False>"


def test_the_inputs_of_a_group_prompt_are_checked() -> None:
    cases: list[tuple[Any, str]] = [
        (lambda: PlanContent("bad id", "x"), "^a plan reference is a short identifier$"),
        (lambda: PlanContent("plan-1", " "), "^plan content is a non-empty text of at most 4000 characters$"),
        (lambda: PlanContent("plan-1", "x" * 4001), "^plan content is a non-empty text of at most 4000 characters$"),
        (lambda: PlanContent("plan-1", None), "^plan content is a non-empty text of at most 4000 characters$"),
        (lambda: FloorState("student", "p-1", 1, {}), "^the floor is held by no one, a child, Lumi or a teacher$"),
        (lambda: FloorState("free", "bad phase", 1, {}), "^a phase is a short identifier$"),
        (lambda: FloorState("free", "p-1", -1, {}), "^time left is a non-negative number of seconds$"),
        (lambda: FloorState("free", "p-1", True, {}), "^time left is a non-negative number of seconds$"),
        (lambda: FloorState("free", "p-1", 1, {"bad id": 1}), "^a participant id is a short identifier$"),
        (lambda: FloorState("free", "p-1", 1, {"p-1": -1}), "^a turn count is a non-negative integer$"),
        (lambda: FloorState("free", "p-1", 1, {"p-1": True}), "^a turn count is a non-negative integer$"),
        (lambda: SpokenLine("bad id", "x"), "^a participant id is a short identifier$"),
        (lambda: SpokenLine("p-1", ""), "^a spoken line is a non-empty text of at most 4000 characters$"),
        (lambda: InvitedChild("bad id", Nickname("Mimi")), "^a participant id is a short identifier$"),
        (lambda: InvitedChild("p-1", "Mimi"), "^a nickname is a Nickname$"),
    ]
    for build, message in cases:
        with pytest.raises(ValueError, match=message):
            build()
    assert FloorState("child", "p-1", 0, {"p-1": 0}).turn_counts == {"p-1": 0}
    assert PlanContent("plan-1", "x" * 4000).text == "x" * 4000
