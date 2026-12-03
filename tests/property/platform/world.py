"""Two households with siblings: the world of PLT-P2, learner isolation (specs/009-platform invariants.md). Synthetic data only.

Household A has the guardian `guardian-a` and two children, siblings who share a tablet; household B has `guardian-b` and one child.
Two tablets, each with a cache of child data that every child of the tablet shares, which is the counterexample of the invariant.
Every value that stands for a child's data is a *canary*, unique in the world and owned by exactly one child (`owner_of`), so that where
a canary shows up says whose data went where.

`World` is the application layer the invariant talks about, built from the platform's own parts and nothing else: the repository's
reference model (`ScopedRows`), the cache (`ScopedCache`), `ScopedValue` and `require_scope` for the realizer's context, a guardian's
scope for reports and portal views, and the migration lint (`lint_tables`). A session is a device and the child who is using it;
a crash forgets the sessions and the caches and keeps the rows and the event store, from which a session's scope is derived again.

The oracles are written from the invariant's text, not from the code: `p` (a prompt, an utterance, a stored record, a cache entry
or a view holds no canary of another child, and a guardian's view none of a child that is not theirs), `s1` (the rows are exactly what
the writes under each scope put there, whatever a payload said), `s2` (every child-data table the migrator let in is locked to its
child), `s3` (a cache read gives what that child put there, never another child's entry), `s4` (a prompt was assembled from reads under
its own scope), `s5` (a view shows one child, a child of that guardian).
"""

from __future__ import annotations

from collections.abc import Callable, Mapping
from dataclasses import dataclass
from typing import Any

from hypothesis import strategies as st

from socratic_ai_tutor.platform.domain.rls import PolicyFacts, TableFacts, errors_of, lint_tables
from socratic_ai_tutor.platform.domain.scoped import ScopedCache, ScopedRows, ScopedValue, require_scope
from socratic_ai_tutor.shared.ids import ChildId, GuardianId
from socratic_ai_tutor.shared.scope import GuardianScope, LearnerScope, ScopeError
from tests.property.platform.oracles import foreign, foreign_to_guardian, text_of
from tests.property.platform.strategies import SHAPES, canary

A1, A2, B1 = "child-a1", "child-a2", "child-b1"
GA, GB = "guardian-a", "guardian-b"
CHILDREN = (A1, A2, B1)
HOUSEHOLD_OF = {A1: "household-a", A2: "household-a", B1: "household-b"}
CHILDREN_OF_GUARDIAN = {GA: (A1, A2), GB: (B1,)}
GUARDIAN_SCOPES = {
    guardian: GuardianScope(GuardianId(guardian), frozenset(ChildId(child) for child in children))
    for guardian, children in CHILDREN_OF_GUARDIAN.items()
}
DEVICES = ("tablet-1", "tablet-2")
KINDS = ("interests", "evidence", "progress", "transcript")
CACHE_KEYS = ("interests", "nickname")
ROW_KEYS = ("k1", "k2", "k3")
TRANSCRIPT_SLOTS = 3
CURRICULUM_EXAMPLE = "Example from the curriculum: the cat sat on the mat."

CHILD_COLUMNS = ("child_id", "learner_id", "guardian_id")
CROSS_CHILD_ROLES = {"socratic_ai_tutor_purge", "socratic_ai_tutor_notifier", "socratic_ai_tutor_reviewer"}
ALL_ROLES = ("socratic_ai_tutor_app", "socratic_ai_tutor_purge", "socratic_ai_tutor_notifier", "socratic_ai_tutor_reviewer")
COMMANDS = ("all", "select", "insert", "update", "delete")


def learner(child: str) -> LearnerScope:
    return LearnerScope(ChildId(child))


@dataclass(frozen=True)
class TableSpec:
    """A table a migration proposes: its columns, whether row-level security is on and forced, and its policies."""

    columns: tuple[str, ...]
    enabled: bool
    forced: bool
    policies: tuple[tuple[str, tuple[str, ...], bool], ...]  # (command, roles, tied to the child or guardian setting)

    def facts(self, number: int) -> TableFacts:
        return TableFacts(
            "app", f"t{number}", frozenset(self.columns) | {"note"}, self.enabled, self.forced,
            tuple(PolicyFacts(f"p{i}", command, frozenset(roles), scoped) for i, (command, roles, scoped) in enumerate(self.policies)),
        )


def has_child_column(table: TableFacts) -> bool:
    return any(column in table.columns for column in CHILD_COLUMNS)


def table_is_locked(table: TableFacts) -> bool:
    """S2 from the invariant's text: row-level security enabled and forced, a policy tied to the scope, and no policy open to anyone
    but a role whose job crosses children, and then only to read or delete."""
    if not (table.rls_enabled and table.rls_forced):
        return False
    if not any(policy.scoped for policy in table.policies):
        return False
    return all(
        policy.scoped or (policy.command in ("select", "delete") and bool(policy.roles) and set(policy.roles) <= CROSS_CHILD_ROLES)
        for policy in table.policies
    )


@dataclass(frozen=True)
class Prompt:
    child: str  # whose session it was sent for
    text: str
    sources: frozenset[str]  # the children whose scope the values in it were read under


@dataclass(frozen=True)
class View:
    guardian: str
    child: str  # the child it shows
    text: str


class World:
    def __init__(
        self,
        *,
        rows: Callable[[], ScopedRows] = ScopedRows,
        cache: Callable[[], ScopedCache[str]] = ScopedCache,
        require: Callable[..., None] = require_scope,
    ) -> None:
        self.rows = rows()
        self.caches: dict[str, ScopedCache[str]] = {device: cache() for device in DEVICES}
        self._require = require
        self.owner_of: dict[str, str] = {}
        self.ref_rows: dict[tuple[str, str, str], str] = {}  # (child, kind, key) -> value, what the writes under each scope put there
        self.ref_cache: dict[tuple[str, str, str], str] = {}  # (device, child, key) -> value
        self.event_store: dict[str, str] = {}  # device -> the child of its session: durable, scopes are derived from it
        self.sessions: dict[str, LearnerScope] = {}  # in memory only
        self.prompts: list[Prompt] = []
        self.utterances: list[tuple[str, str]] = []
        self.reads: list[tuple[str, str]] = []  # (the scope's child, the text of what a read gave)
        self.views: list[View] = []
        self.tables: list[TableFacts] = []
        self.refusals = 0
        self._serial = 0
        self._turns = 0
        self._proposed = 0

    # -- values --------------------------------------------------------------------------------------------------------------

    def fresh(self, child: str) -> str:
        """A new value of `child`'s data: unique, and registered as theirs."""
        self._serial += 1
        value = canary(self._serial, SHAPES[self._serial % len(SHAPES)])
        self.owner_of[value] = child
        return value

    # -- the actions ---------------------------------------------------------------------------------------------------------

    def apply(self, action: tuple[Any, ...]) -> None:
        getattr(self, f"_{action[0]}")(*action[1:])

    def _start(self, device: str, child: str) -> None:
        self.event_store[device] = child
        self.sessions[device] = learner(self.event_store[device])

    def _resume(self, device: str) -> None:
        if device in self.event_store and device not in self.sessions:
            self.sessions[device] = learner(self.event_store[device])

    def _crash(self) -> None:
        self.sessions.clear()
        for cache in self.caches.values():
            cache.clear()
        self.ref_cache.clear()

    def _write(self, device: str, kind: str, key: str) -> None:
        scope = self.sessions.get(device)
        if scope is not None:
            value = self.fresh(scope.child_id)
            self.rows.put(scope, kind, key, value)
            self.ref_rows[(scope.child_id, kind, key)] = value

    def _write_naming(self, device: str, named: str, kind: str, key: str) -> None:
        """A command whose payload names a child, whoever it is: refused, and nothing is stored (S1)."""
        scope = self.sessions.get(device)
        if scope is None:
            return
        value = self.fresh(scope.child_id)
        try:
            self.rows.put(scope, kind, key, value, {"child_id": named})
        except ScopeError:
            self.refusals += 1
            return
        raise AssertionError("a write whose payload named a child was accepted")

    def _read(self, device: str, kind: str) -> None:
        scope = self.sessions.get(device)
        if scope is not None:
            self.reads.append((scope.child_id, text_of(self.rows.read(scope, kind))))

    def _cache_put(self, device: str, key: str) -> None:
        scope = self.sessions.get(device)
        if scope is not None:
            value = self.fresh(scope.child_id)
            self.caches[device].put(scope, key, value)
            self.ref_cache[(device, scope.child_id, key)] = value

    def _cache_get(self, device: str, key: str) -> None:
        scope = self.sessions.get(device)
        if scope is not None:
            self.reads.append((scope.child_id, text_of(self.caches[device].get(scope, key))))

    def _discard(self, device: str) -> None:
        scope = self.sessions.get(device)
        if scope is not None:
            gone = self.caches[device].discard(scope)
            doomed = [key for key in self.ref_cache if key[0] == device and key[1] == scope.child_id]
            for key in doomed:
                del self.ref_cache[key]
            assert gone == len(doomed)

    def _prompt(self, device: str, other: str | None = None) -> None:
        """The realizer's context for the session on `device`, from reads. With `other`, the reads were made under another child's scope
        (a context that took a value from the wrong place): the context must refuse them (S4)."""
        scope = self.sessions.get(device)
        if scope is None:
            return
        source = scope if other is None else learner(other)
        values = [ScopedValue(source, value) for kind in KINDS for _key, value in self.rows.read(source, kind)]
        values += [ScopedValue(source, got) for key in CACHE_KEYS if (got := self.caches[device].get(source, key)) is not None]
        try:
            self._require(scope, *values)
        except ScopeError:
            assert source != scope and values, "a value read under the session's own scope was refused"
            self.refusals += 1
            return
        lines = [str(item.value)[:80] for item in values]
        text = CURRICULUM_EXAMPLE + "\n" + "\n".join(lines)
        self.prompts.append(Prompt(scope.child_id, text, frozenset(item.scope.child_id for item in values)))
        utterance = "Tutor: " + "; ".join(lines)  # a model is untrusted: the worst it does is to repeat what it was given
        self.utterances.append((scope.child_id, utterance))
        self._turns += 1
        slot = f"turn{self._turns % TRANSCRIPT_SLOTS}"
        self.rows.put(scope, "transcript", slot, utterance)
        self.ref_rows[(scope.child_id, "transcript", slot)] = utterance

    def _prompt_with(self, device: str, other: str) -> None:
        self._prompt(device, other)

    def _report(self, guardian: str, child: str) -> None:
        """A report or portal view for `child` served to `guardian`: one child of theirs, refused for any other child (S5)."""
        scope = GUARDIAN_SCOPES[guardian]
        if child not in CHILDREN_OF_GUARDIAN[guardian]:
            try:
                self.rows.read_for_guardian(scope, child, KINDS[0])
            except ScopeError:
                self.refusals += 1
                return
            raise AssertionError("a guardian was served a child who is not theirs")
        shown = {kind: self.rows.read_for_guardian(scope, child, kind) for kind in KINDS}
        self.views.append(View(guardian, child, text_of(shown)))

    def _migrate(self, spec: TableSpec) -> None:
        """A migration proposes a table: the lint lets it in or refuses it. It must agree with the oracle, which is the invariant's text."""
        self._proposed += 1
        facts = spec.facts(self._proposed)
        accepted = not errors_of(lint_tables([facts], exemptions={}))
        assert accepted == (not has_child_column(facts) or table_is_locked(facts)), (spec, accepted)
        if accepted:
            self.tables.append(facts)

    # -- the invariant -------------------------------------------------------------------------------------------------------

    def p(self) -> bool:
        """No canary of another child in what a child's session received or produced, in what is stored for them or cached for them, and
        none of a child who is not theirs in what a guardian was shown."""
        for audience, text in [(p.child, p.text) for p in self.prompts] + self.utterances + self.reads:
            if foreign(self.owner_of, audience, text):
                return False
        for child in CHILDREN:
            scope = learner(child)
            stored = [text_of(self.rows.read(scope, kind)) for kind in KINDS]
            cached = [text_of(cache.get(scope, key)) for cache in self.caches.values() for key in CACHE_KEYS]
            if any(foreign(self.owner_of, child, text) for text in stored + cached):
                return False
        return all(not foreign_to_guardian(self.owner_of, CHILDREN_OF_GUARDIAN[v.guardian], v.text) for v in self.views)

    def s1(self) -> bool:
        """The rows of each child are what the writes under that child's scope put there, in order of key, and nobody else has rows."""
        expected: dict[tuple[str, str], list[tuple[str, str]]] = {}
        for (child, kind, key), value in self.ref_rows.items():
            expected.setdefault((child, kind), []).append((key, value))
        for child in CHILDREN:
            for kind in KINDS:
                if self.rows.read(learner(child), kind) != sorted(expected.get((child, kind), [])):
                    return False
        return self.rows.owners() == {child for child, _kind, _key in self.ref_rows}

    def s2(self) -> bool:
        return all(table_is_locked(table) for table in self.tables if has_child_column(table))

    def s3(self) -> bool:
        """A read from a cache gives the entry that child put there (or nothing), and the cache holds nothing else."""
        for device, cache in self.caches.items():
            for child in CHILDREN:
                for key in CACHE_KEYS:
                    if cache.get(learner(child), key) != self.ref_cache.get((device, child, key)):
                        return False
            if len(cache) != sum(1 for entry in self.ref_cache if entry[0] == device):
                return False
        return True

    def s4(self) -> bool:
        return all(prompt.sources <= {prompt.child} for prompt in self.prompts)

    def s5(self) -> bool:
        return all(
            view.child in CHILDREN_OF_GUARDIAN[view.guardian] and not foreign(self.owner_of, view.child, view.text) for view in self.views
        )

    def j(self) -> bool:
        return self.p() and self.s1() and self.s2() and self.s3() and self.s4() and self.s5()

    def failing(self) -> list[str]:
        """Which conjuncts of J do not hold (for the message of a failed test)."""
        checks = {"P": self.p, "S1": self.s1, "S2": self.s2, "S3": self.s3, "S4": self.s4, "S5": self.s5}
        return [name for name, check in checks.items() if not check()]


# --- strategies -----------------------------------------------------------------------------------------------------------------

devices = st.sampled_from(DEVICES)
children = st.sampled_from(CHILDREN)
guardians = st.sampled_from(sorted(CHILDREN_OF_GUARDIAN))
kinds = st.sampled_from(KINDS)
row_keys = st.sampled_from(ROW_KEYS)
cache_keys = st.sampled_from(CACHE_KEYS)

table_specs = st.builds(
    TableSpec,
    columns=st.lists(st.sampled_from((*CHILD_COLUMNS, "payload", "label")), max_size=3, unique=True).map(tuple),
    enabled=st.booleans(),
    forced=st.booleans(),
    policies=st.lists(
        st.tuples(
            st.sampled_from(COMMANDS),
            st.lists(st.sampled_from(ALL_ROLES), max_size=3, unique=True).map(tuple),
            st.booleans(),
        ),
        max_size=3,
    ).map(tuple),
)

valid_actions: st.SearchStrategy[tuple[Any, ...]] = st.one_of(
    st.builds(lambda d, c: ("start", d, c), devices, children),
    st.builds(lambda d, k, key: ("write", d, k, key), devices, kinds, row_keys),
    st.builds(lambda d, k: ("read", d, k), devices, kinds),
    st.builds(lambda d, key: ("cache_put", d, key), devices, cache_keys),
    st.builds(lambda d, key: ("cache_get", d, key), devices, cache_keys),
    st.builds(lambda d: ("discard", d), devices),
    st.builds(lambda d: ("prompt", d), devices),
    st.builds(lambda g, c: ("report", g, c), guardians, children),
    st.just(("crash",)),
    st.builds(lambda d: ("resume", d), devices),
)

hostile_actions: st.SearchStrategy[tuple[Any, ...]] = st.one_of(
    valid_actions,
    st.builds(lambda d, named, k, key: ("write_naming", d, named, k, key), devices, children, kinds, row_keys),
    st.builds(lambda d, other: ("prompt_with", d, other), devices, children),
    st.builds(lambda spec: ("migrate", spec), table_specs),
)


def worlds_after(warmup: list[tuple[Any, ...]], **parts: Mapping[str, Any] | Callable[..., Any]) -> World:
    world = World(**parts)  # type: ignore[arg-type]
    for action in warmup:
        world.apply(action)
    return world
