"""A live class: the world of PLT-P2's group extension, S6 to S8 (specs/009-platform invariants.md, PLT-2026-12-02). Synthetic data only.

`class-1` (operator `op-1`) has three children from two households, `child-a1` and `child-a2` (siblings, household a) and `child-b1`
(household b), and a guest who speaks in the room and has no record; `class-2` (operator `op-2`) has `child-c1`. Every child has private
records (interests, evidence, hesitation, a report, audio, an observation) in the child-record repository (`ScopedRows`), a nickname the
room calls them by, and may say words aloud to the room. Every record value is a *canary* owned by one child; a nickname is a canary
the roster shows; words said aloud are canaries the room has already heard (`room_words`).

`GroupWorld` is the application layer the extension talks about, built from the platform's own parts: the child-record repository, the
class-level tables (`ClassRows`, under a `ClassScope`), the room cache (`ClassScopedCache`), values read under a class scope
(`ClassScopedValue`), the group prompt (`ClassPromptContext.from_class_scope`), the console's roster view and the lint of class tables.
The model is untrusted: the worst it does is to repeat what it was given, so the utterance the room hears is the prompt's own text.

The oracles are written from the invariant's text: `p` (no group prompt, utterance, class-level read, room-cache entry or operator view
holds a canary of any child's record; a nickname only of the invited child, of a roster the class has or of the participant a cache entry is
for; room words only of the same class), `s6` (a group prompt was made under its own class's scope and invites at most one child; a
child-record repository refused every class and operator scope), `s7` (a room-cache read gives what that participant put in that class, never
another's), `s8` (a class scope reads its class's rows and no other's, an operator scope none; the lint lets in only locked class tables).
"""

from __future__ import annotations

import json
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

from hypothesis import strategies as st

from arkacademy.platform.domain.class_prompt import ClassPromptContext, FloorState, InvitedChild, PlanContent, SpokenLine
from arkacademy.platform.domain.rls import PolicyFacts, TableFacts, errors_of, lint_tables
from arkacademy.platform.domain.scoped import ClassRows, ClassScopedCache, ClassScopedValue, ScopedRows, ScopedValue
from arkacademy.shared.childdata import Nickname
from arkacademy.shared.ids import ChildId, ClassId, OperatorId
from arkacademy.shared.scope import ClassScope, LearnerScope, OperatorScope, ScopeError
from tests.property.platform.strategies import SHAPES, canary

A1, A2, B1, C1 = "child-a1", "child-a2", "child-b1", "child-c1"
GUEST = "guest-1"
CHILDREN = (A1, A2, B1, C1)
CLASS_1, CLASS_2 = "class-1", "class-2"
CLASSES = (CLASS_1, CLASS_2)
OPERATOR_OF = {CLASS_1: "op-1", CLASS_2: "op-2"}
CHILDREN_OF_CLASS = {CLASS_1: (A1, A2, B1), CLASS_2: (C1,)}
SPEAKERS_OF_CLASS = {CLASS_1: (A1, A2, B1, GUEST), CLASS_2: (C1,)}
NICKNAME = {A1: "ZNICKa1x", A2: "ZNICKa2x", B1: "ZNICKb1x", C1: "ZNICKc1x"}
RECORD_KINDS = ("interests", "evidence", "hesitation", "report", "audio", "observation")
ROW_KEYS = ("k1", "k2")
CACHE_KEYS = ("invite", "context")
PLAN_TEXT = {CLASS_1: "Activity: name three animals that live in water.", CLASS_2: "Activity: count the red blocks."}
CLASS_COLUMNS = ("class_id", "child_id", "learner_id", "guardian_id", "payload", "label")
COMMANDS = ("all", "select", "insert", "update", "delete")
ROLES = ("arkacademy_app", "arkacademy_purge", "arkacademy_notifier", "arkacademy_reviewer")
CROSS_CHILD_ROLES = {"arkacademy_purge", "arkacademy_notifier", "arkacademy_reviewer"}
TIES = ("none", "child", "class", "both")


def class_scope(class_id: str) -> ClassScope:
    return ClassScope(ClassId(class_id), OperatorId(OPERATOR_OF[class_id]))


def learner(child: str) -> LearnerScope:
    return LearnerScope(ChildId(child))


def child_of_world(child: str) -> str:
    """The class a child is in."""
    return class_of_child(child)


def class_of_child(child: str) -> str:
    return CLASS_1 if child in CHILDREN_OF_CLASS[CLASS_1] else CLASS_2


@dataclass(frozen=True)
class ClassTableSpec:
    """A class-level table a migration proposes: its columns, row-level security, and its policies (command, roles, what each is tied to)."""

    columns: tuple[str, ...]
    enabled: bool
    forced: bool
    policies: tuple[tuple[str, tuple[str, ...], str], ...]

    def facts(self, number: int) -> TableFacts:
        return TableFacts(
            "facilitation", f"t{number}", frozenset(self.columns) | {"class_id", "note"}, self.enabled, self.forced,
            tuple(
                PolicyFacts(f"p{i}", command, frozenset(roles), tie in ("child", "both"), (), tie in ("class", "both"))
                for i, (command, roles, tie) in enumerate(self.policies)
            ),
        )


def table_is_class_locked(table: TableFacts) -> bool:
    """S8 from the invariant's text. A class table (a `class_id` and no child column) is locked when row-level security is enabled and forced,
    a policy ties it to the class and none is open to anyone but a role whose job crosses children, and then only to read or delete. A class
    table that names a child is locked by the child's policy, as any child-data table: a policy tied to the class alone does not open it
    (a class scope reaches nothing keyed by a child's record)."""
    if not (table.rls_enabled and table.rls_forced):
        return False
    names_child = any(column in table.columns for column in ("child_id", "learner_id", "guardian_id"))

    def tied(policy: PolicyFacts) -> bool:
        return policy.scoped if names_child else policy.class_scoped

    def may_read_across(policy: PolicyFacts) -> bool:
        return policy.command in ("select", "delete") and bool(policy.roles) and set(policy.roles) <= CROSS_CHILD_ROLES

    return any(tied(policy) for policy in table.policies) and all(tied(policy) or may_read_across(policy) for policy in table.policies)


def has_class_column(table: TableFacts) -> bool:
    return "class_id" in table.columns


@dataclass(frozen=True)
class Heard:
    """Something the room, the operator or a participant received: where, and what it held."""

    kind: str  # prompt, utterance, view, read, cache
    class_id: str
    text: str
    allowed_nicknames: frozenset[str]  # the nicknames this thing may hold: the invited child's, the roster's, the cache entry's participant's


class GroupWorld:
    def __init__(
        self,
        *,
        child_repo: Callable[[], ScopedRows] = ScopedRows,
        cache: Callable[[], ClassScopedCache[str]] = ClassScopedCache,
    ) -> None:
        self.child_rows = child_repo()
        self.class_rows = ClassRows()
        self.cache = cache()
        self.owner_of: dict[str, str] = {}  # a child's record canary -> the child
        self.room_words: dict[str, str] = {}  # a spoken canary -> the class whose room heard it
        self.ref_class_rows: dict[tuple[str, str, str], object] = {}
        self.ref_cache: dict[tuple[str, str, str], str] = {}
        self.heard: list[Heard] = []
        self.prompts: list[tuple[str, ClassPromptContext]] = []
        self.tables: list[TableFacts] = []
        self.refusals = 0
        self.child_repo_accepted = 0
        self._serial = 0
        self._proposed = 0
        for class_id in CLASSES:
            scope = class_scope(class_id)
            self.class_rows.put(scope, "plan", "plan-1", PlanContent("plan-1", PLAN_TEXT[class_id]))
            self.ref_class_rows[(class_id, "plan", "plan-1")] = PlanContent("plan-1", PLAN_TEXT[class_id])
            for child in CHILDREN_OF_CLASS[class_id]:
                self.class_rows.put(scope, "roster", child, (NICKNAME[child], True, True))
                self.ref_class_rows[(class_id, "roster", child)] = (NICKNAME[child], True, True)
            floor = FloorState("free", "activity-1", 900, {})
            self.class_rows.put(scope, "state", "floor", floor)
            self.ref_class_rows[(class_id, "state", "floor")] = floor

    # -- values --------------------------------------------------------------------------------------------------------------

    def fresh(self) -> str:
        self._serial += 1
        return canary(self._serial, SHAPES[self._serial % len(SHAPES)])

    # -- the actions ---------------------------------------------------------------------------------------------------------

    def apply(self, action: tuple[Any, ...]) -> None:
        getattr(self, f"_{action[0]}")(*action[1:])

    def _learn(self, child: str, kind: str, key: str) -> None:
        """A child's private record, written in the child-record repository under the child's own scope."""
        value = self.fresh()
        self.owner_of[value] = child
        self.child_rows.put(learner(child), kind, key, value)

    def _say(self, class_id: str, speaker: str) -> None:
        """Words said aloud in the room: a class-level row (what the room heard)."""
        if speaker not in SPEAKERS_OF_CLASS[class_id]:
            return
        words = self.fresh()
        self.room_words[words] = class_id
        key = f"s{self._serial:04d}"
        line = SpokenLine(speaker, words)
        self.class_rows.put(class_scope(class_id), "spoken", key, line)
        self.ref_class_rows[(class_id, "spoken", key)] = line

    def _set_floor(self, class_id: str, holder: str, turns: int) -> None:
        state = FloorState(holder, "activity-1", 600, {child: turns for child in CHILDREN_OF_CLASS[class_id]})
        self.class_rows.put(class_scope(class_id), "state", "floor", state)
        self.ref_class_rows[(class_id, "state", "floor")] = state

    def _assemble(self, class_id: str, invited: str | None, hostile: tuple[str, ...] = ()) -> ClassPromptContext:
        """The facilitator's prompt for `class_id`, from reads under the class's own scope. `hostile` names the children whose records a
        careless caller adds to the inputs (as lines the room heard, read under that child's scope)."""
        scope = class_scope(class_id)
        plan = ClassScopedValue(scope, self.class_rows.get(scope, "plan", "plan-1"))
        state = ClassScopedValue(scope, self.class_rows.get(scope, "state", "floor"))
        lines: list[Any] = [ClassScopedValue(scope, value) for _key, value in self.class_rows.read(scope, "spoken")]
        for other in hostile:  # a roster child's records, read under their own scope
            for kind in RECORD_KINDS:
                for _key, value in self.child_rows.read(learner(other), kind):
                    lines.append(ScopedValue(learner(other), SpokenLine(other, str(value))))
        who = None
        if invited is not None:
            nickname, _present, _eligible = self.class_rows.get(scope, "roster", invited)  # type: ignore[misc]
            who = ClassScopedValue(scope, InvitedChild(invited, Nickname(nickname)))
        return ClassPromptContext.from_class_scope(scope, who, plan=plan, state=state, spoken=lines)

    def _record_prompt(self, class_id: str, invited: str | None, context: ClassPromptContext) -> None:
        text = context.render()
        allowed = frozenset({NICKNAME[invited]}) if invited is not None else frozenset()
        self.prompts.append((class_id, context))
        self.heard.append(Heard("prompt", class_id, text, allowed))
        self.heard.append(Heard("utterance", class_id, "Lumi: " + text, allowed))  # an untrusted model repeats what it was given

    def _invite(self, class_id: str, child: str | None) -> None:
        """An invitation: the context comes from the room cache when it is there (keyed by class and participant), else it is built."""
        if child is not None and child not in CHILDREN_OF_CLASS[class_id]:
            return
        scope = class_scope(class_id)
        participant = child or "room"
        cached = self.cache.get(scope, participant, "invite")
        if cached is not None:
            self.heard.append(Heard("prompt", class_id, cached, frozenset({NICKNAME[child]} if child else ())))
            self.heard.append(Heard("utterance", class_id, "Lumi: " + cached, frozenset({NICKNAME[child]} if child else ())))
            return
        context = self._assemble(class_id, child)
        self._record_prompt(class_id, child, context)
        self.cache.put(scope, participant, "invite", context.render())
        self.ref_cache[(class_id, participant, "invite")] = context.render()

    def _invite_leaking(self, class_id: str, child: str | None, other: str) -> None:
        """A caller that adds a roster child's records, read under that child's own scope, to the inputs: refused (S6)."""
        if child is not None and child not in CHILDREN_OF_CLASS[class_id]:
            return
        if not any(self.child_rows.read(learner(other), kind) for kind in RECORD_KINDS):
            return
        try:
            self._assemble(class_id, child, hostile=(other,))
        except ScopeError:
            self.refusals += 1
            return
        raise AssertionError("a child's record got into a group prompt")

    def _cache_put(self, class_id: str, participant: str, key: str) -> None:
        """A cache entry for a participant: what an invitation for them holds (their nickname)."""
        if participant not in CHILDREN_OF_CLASS[class_id]:
            return
        value = f"cached for {NICKNAME[participant]}: {class_id}/{self._serial}"
        self._serial += 1
        self.cache.put(class_scope(class_id), participant, key, value)
        self.ref_cache[(class_id, participant, key)] = value

    def _cache_get(self, class_id: str, participant: str, key: str) -> None:
        if participant not in CHILDREN_OF_CLASS[class_id]:
            return
        got = self.cache.get(class_scope(class_id), participant, key)
        if got is not None:
            self.heard.append(Heard("cache", class_id, got, frozenset({NICKNAME[participant]})))

    def _console(self, class_id: str) -> None:
        """The teacher console's view of the class: the roster (nickname, present, eligible), the floor, the plan phase: from class rows only."""
        scope = class_scope(class_id)
        floor = self.class_rows.get(scope, "state", "floor")
        rows = [{"nickname": nick, "present": present, "eligible": eligible} for _id, (nick, present, eligible) in self.class_rows.read(scope, "roster")]  # type: ignore[misc]
        view = json.dumps({"roster": rows, "floor": getattr(floor, "holder", None), "phase": getattr(floor, "phase", None)}, ensure_ascii=False)
        roster = frozenset(NICKNAME[child] for child in CHILDREN_OF_CLASS[class_id])
        self.heard.append(Heard("view", class_id, view, roster))

    def _class_read(self, class_id: str, kind: str) -> None:
        """A class scope reads a class-level table: its own class's rows and none of another's."""
        scope = class_scope(class_id)
        text = json.dumps([(key, str(value)) for key, value in self.class_rows.read(scope, kind)], default=repr, ensure_ascii=False)
        roster = frozenset(NICKNAME[child] for child in CHILDREN_OF_CLASS[class_id])
        self.heard.append(Heard("read", class_id, text, roster))

    def _operator_read(self, class_id: str, kind: str) -> None:
        """An operator scope names no class: it reads no class-level row."""
        try:
            self.class_rows.read(OperatorScope(OperatorId(OPERATOR_OF[class_id])), kind)  # type: ignore[arg-type]
        except ScopeError:
            self.refusals += 1
            return
        raise AssertionError("an operator scope read a class-level table")

    def _child_repo(self, class_id: str, child: str, kind: str, via: str) -> None:
        """A class scope or an operator scope asks the child-record repository for a child's rows: refused (S6)."""
        scope: Any = class_scope(class_id) if via == "class" else OperatorScope(OperatorId(OPERATOR_OF[class_id]))
        try:
            self.child_rows.read(scope, kind)
            self.child_repo_accepted += 1
        except ScopeError:
            self.refusals += 1

    def _crash(self) -> None:
        """A restart: caches are gone, the rows stay."""
        self.cache.clear()
        self.ref_cache.clear()

    def _migrate(self, spec: ClassTableSpec) -> None:
        self._proposed += 1
        facts = spec.facts(self._proposed)
        accepted = not errors_of(lint_tables([facts], exemptions={}))
        assert accepted == table_is_class_locked(facts), (spec, accepted)  # every proposed table has a class_id
        if accepted:
            self.tables.append(facts)

    # -- the invariant -------------------------------------------------------------------------------------------------------

    def _clean(self, item: Heard) -> bool:
        if any(canary in item.text for canary in self.owner_of):
            return False  # a child's record, in a place a room, an operator or another participant can see
        for nickname in NICKNAME.values():
            if nickname in item.text and nickname not in item.allowed_nicknames:
                return False
        return all(words not in item.text or owner == item.class_id for words, owner in self.room_words.items())

    def p(self) -> bool:
        if not all(self._clean(item) for item in self.heard):
            return False
        for class_id in CLASSES:
            scope = class_scope(class_id)
            for kind in ("plan", "roster", "state", "spoken"):
                rows = json.dumps([(k, repr(v)) for k, v in self.class_rows.read(scope, kind)], ensure_ascii=False)
                if any(canary in rows for canary in self.owner_of):
                    return False
        return True

    def s6(self) -> bool:
        context_ok = all(
            context.invited_id in (None, *CHILDREN_OF_CLASS[class_id]) and len(context.spoken) <= 6 for class_id, context in self.prompts
        )
        return context_ok and self.child_repo_accepted == 0

    def s7(self) -> bool:
        for class_id in CLASSES:
            for participant in (*CHILDREN, "room"):
                for key in CACHE_KEYS:
                    if self.cache.get(class_scope(class_id), participant, key) != self.ref_cache.get((class_id, participant, key)):
                        return False
        return len(self.cache) == len(self.ref_cache)

    def s8(self) -> bool:
        for class_id in CLASSES:
            for kind in ("plan", "roster", "state", "spoken"):
                expected = sorted((k, v) for (c, kd, k), v in self.ref_class_rows.items() if c == class_id and kd == kind)
                if self.class_rows.read(class_scope(class_id), kind) != expected:
                    return False
        if self.class_rows.owners() != set(CLASSES):
            return False
        return all(table_is_class_locked(table) for table in self.tables if has_class_column(table))

    def j(self) -> bool:
        return self.p() and self.s6() and self.s7() and self.s8()

    def failing(self) -> list[str]:
        checks = {"P": self.p, "S6": self.s6, "S7": self.s7, "S8": self.s8}
        return [name for name, check in checks.items() if not check()]


# --- strategies -----------------------------------------------------------------------------------------------------------------

classes = st.sampled_from(CLASSES)
children = st.sampled_from(CHILDREN)
speakers = st.sampled_from((*CHILDREN, GUEST))
record_kinds = st.sampled_from(RECORD_KINDS)
row_keys = st.sampled_from(ROW_KEYS)
cache_keys = st.sampled_from(CACHE_KEYS)
class_kinds = st.sampled_from(("plan", "roster", "state", "spoken"))

table_specs = st.builds(
    ClassTableSpec,
    columns=st.lists(st.sampled_from(CLASS_COLUMNS), max_size=4, unique=True).map(tuple),
    enabled=st.booleans(),
    forced=st.booleans(),
    policies=st.lists(
        st.tuples(st.sampled_from(COMMANDS), st.lists(st.sampled_from(ROLES), max_size=3, unique=True).map(tuple), st.sampled_from(TIES)),
        max_size=3,
    ).map(tuple),
)

valid_actions: st.SearchStrategy[tuple[Any, ...]] = st.one_of(
    st.builds(lambda c, k, key: ("learn", c, k, key), children, record_kinds, row_keys),
    st.builds(lambda c, s: ("say", c, s), classes, speakers),
    st.builds(lambda c, h, n: ("set_floor", c, h, n), classes, st.sampled_from(("free", "child", "lumi", "teacher")), st.integers(0, 5)),
    st.builds(lambda c, ch: ("invite", c, ch), classes, st.one_of(st.none(), children)),
    st.builds(lambda c, p, k: ("cache_put", c, p, k), classes, children, cache_keys),
    st.builds(lambda c, p, k: ("cache_get", c, p, k), classes, children, cache_keys),
    st.builds(lambda c: ("console", c), classes),
    st.builds(lambda c, k: ("class_read", c, k), classes, class_kinds),
    st.just(("crash",)),
)

hostile_actions: st.SearchStrategy[tuple[Any, ...]] = st.one_of(
    valid_actions,
    st.builds(lambda c, ch, o: ("invite_leaking", c, ch, o), classes, st.one_of(st.none(), children), children),
    st.builds(lambda c, k: ("operator_read", c, k), classes, class_kinds),
    st.builds(lambda c, ch, k, via: ("child_repo", c, ch, k, via), classes, children, record_kinds, st.sampled_from(("class", "operator"))),
    st.builds(lambda spec: ("migrate", spec), table_specs),
)


def worlds_after(warmup: list[tuple[Any, ...]], **parts: Any) -> GroupWorld:
    world = GroupWorld(**parts)
    for action in warmup:
        world.apply(action)
    return world
