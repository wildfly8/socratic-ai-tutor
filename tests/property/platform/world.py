"""Three groups of accounts: the world of PLT-P2, learner isolation (specs/009-platform invariants.md). Synthetic data only.

*Two adult accounts on one browser*: `learner-x1` and `learner-x2` are adults, each the only learner of an account with no guardian, who sign in in
turn on the shared laptop (a browser, an organisation or an email domain says nothing about who is whom). *A household*: `guardian-h` and two minors,
`learner-m1` and `learner-m2`, who share a tablet; another household, `guardian-k` with `learner-k1`, so that a guardian of one household is also
asked for a minor of another. *A guardian who is also an adult learner*: the person behind `guardian-h` has an adult account of their own,
`learner-g1`, a different learner from the minors they are linked to and in no guardian's scope (PLT-D36). A learner who comes of age opens a new
account: `learner-m1-adult` and the like are new learners that exist only after `come_of_age`, with nothing of the minor's account, which stays as it
was, with its guardian (A10). Any learner may sign in on any device. Two devices, each with a cache of learner data that every learner who signs in
on it shares, which is the counterexample of the invariant.

Every value that stands for a learner's data is a *canary*, unique in the world and owned by exactly one learner (`owner_of`), so that where a canary
shows up says whose data went where.

`World` is the application layer the invariant talks about, built from the platform's own parts and nothing else: the repository's reference model
(`ScopedRows`), the cache (`ScopedCache`), `ScopedValue` and `require_scope` for the realizer's context, a guardian's scope for reports and portal
views, a learner's own scope for their own report and settings view, and the migration lint (`lint_tables`). A session is a device and the learner who
is using it; a crash forgets the sessions and the caches and keeps the rows and the event store, from which a session's scope is derived again.

The oracles are written from the invariant's text, not from the code: `p` (a prompt, an utterance, a stored record, a cache entry or a view holds no
canary of another learner, and a guardian's view none of a learner who is not a minor of theirs), `s1` (the rows are exactly what the writes under each
scope put there, whatever a payload said), `s2` (every learner-data table the migrator let in is locked to its learner), `s3` (a cache read gives what
that learner put there, never another learner's entry), `s4` (a prompt was assembled from reads under its own scope), `s5` (a view shows one learner:
the signed-in learner themself, or a minor of that guardian). `inputs_hold` states the assumptions the world relies on (A10): an account is one adult
and no guardian, or minors and a guardian, never mixed, and its kind never changes.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping
from dataclasses import dataclass
from typing import Any

from hypothesis import strategies as st

from socratic_ai_tutor.platform.domain.rls import PolicyFacts, TableFacts, errors_of, lint_tables
from socratic_ai_tutor.platform.domain.scoped import ScopedCache, ScopedRows, ScopedValue, require_scope
from socratic_ai_tutor.shared.ids import GuardianId, LearnerId
from socratic_ai_tutor.shared.scope import GuardianScope, LearnerScope, ScopeError
from tests.property.platform.oracles import foreign, foreign_to_guardian, text_of
from tests.property.platform.strategies import SHAPES, canary

X1, X2, G1 = "learner-x1", "learner-x2", "learner-g1"  # adults: two who share a browser, and the guardian's own account
M1, M2, K1 = "learner-m1", "learner-m2", "learner-k1"  # minors: siblings of one household, and a minor of another
GROWN = {M1: "learner-m1-adult", M2: "learner-m2-adult", K1: "learner-k1-adult"}  # the new learner of the account a minor opens at 18
GH, GK = "guardian-h", "guardian-k"
INITIAL = (X1, X2, G1, M1, M2, K1)
ALL_LEARNERS = (*INITIAL, *GROWN.values())
GUARDIANS = (GH, GK)
SAME_PERSON = {GH: G1}  # the person behind a guardian who is also an adult learner: two accounts, two learners
DEVICES = ("laptop-1", "tablet-1")
KINDS = ("profile", "evidence", "progress", "transcript", "report")
CACHE_KEYS = ("profile", "nickname")
ROW_KEYS = ("k1", "k2", "k3")
TRANSCRIPT_SLOTS = 3
CURRICULUM_EXAMPLE = "Example from the curriculum: the cat sat on the mat."

LEARNER_COLUMNS = ("learner_id", "guardian_id")  # the columns the lint reads (`rls.SCOPE_COLUMNS`), under their physical names
CROSS_LEARNER_ROLES = {"socratic_ai_tutor_purge", "socratic_ai_tutor_notifier", "socratic_ai_tutor_reviewer"}
ALL_ROLES = ("socratic_ai_tutor_app", "socratic_ai_tutor_purge", "socratic_ai_tutor_notifier", "socratic_ai_tutor_reviewer")
COMMANDS = ("all", "select", "insert", "update", "delete")


def learner(identity: str) -> LearnerScope:
    return LearnerScope(LearnerId(identity))


@dataclass(frozen=True)
class Account:
    """An account holds either one adult learner and no guardian, or minors and at least one guardian, never both (`004` data model, AC2)."""

    kind: str  # "adult" or "minors"
    guardians: tuple[str, ...]
    learners: tuple[str, ...]

    def well_formed(self) -> bool:
        if self.kind == "adult":
            return not self.guardians and len(self.learners) == 1
        return self.kind == "minors" and bool(self.guardians) and bool(self.learners)


INITIAL_ACCOUNTS = {
    "account-x1": Account("adult", (), (X1,)),
    "account-x2": Account("adult", (), (X2,)),
    "account-g1": Account("adult", (), (G1,)),
    "household-h": Account("minors", (GH,), (M1, M2)),
    "household-k": Account("minors", (GK,), (K1,)),
}


def default_scope_of(identity: str) -> LearnerScope:
    """The scope a session derives from its learner: the learner's own, whoever else has signed in on the device."""
    return learner(identity)


def own_rows(rows: ScopedRows, scope: LearnerScope, kind: str) -> list[tuple[str, object]]:
    """What a learner's own report or settings view reads: the signed-in learner's rows, under their own scope (S5)."""
    return rows.read(scope, kind)


@dataclass(frozen=True)
class TableSpec:
    """A table a migration proposes: its columns, whether row-level security is on and forced, and its policies."""

    columns: tuple[str, ...]
    enabled: bool
    forced: bool
    policies: tuple[tuple[str, tuple[str, ...], bool], ...]  # (command, roles, tied to the learner or guardian setting)

    def facts(self, number: int) -> TableFacts:
        return TableFacts(
            "app", f"t{number}", frozenset(self.columns) | {"note"}, self.enabled, self.forced,
            tuple(PolicyFacts(f"p{i}", command, frozenset(roles), scoped) for i, (command, roles, scoped) in enumerate(self.policies)),
        )


def has_learner_column(table: TableFacts) -> bool:
    return any(column in table.columns for column in LEARNER_COLUMNS)


def table_is_locked(table: TableFacts) -> bool:
    """S2 from the invariant's text: row-level security enabled and forced, a policy tied to the scope, and no policy open to anyone
    but a role whose job crosses learners, and then only to read or delete."""
    if not (table.rls_enabled and table.rls_forced):
        return False
    if not any(policy.scoped for policy in table.policies):
        return False
    return all(
        policy.scoped or (policy.command in ("select", "delete") and bool(policy.roles) and set(policy.roles) <= CROSS_LEARNER_ROLES)
        for policy in table.policies
    )


@dataclass(frozen=True)
class Prompt:
    identity: str  # whose session it was sent for
    scope_id: str  # the scope that session ran under
    text: str
    sources: frozenset[str]  # the learners whose scope the values in it were read under


@dataclass(frozen=True)
class View:
    audience: str  # who it was served to: a learner (their own view) or a guardian (a portal view)
    role: str  # "learner" or "guardian"
    subject: str  # the learner it shows
    text: str


class World:
    def __init__(
        self,
        *,
        rows: Callable[[], ScopedRows] = ScopedRows,
        cache: Callable[[], ScopedCache[str]] = ScopedCache,
        require: Callable[..., None] = require_scope,
        scope_of: Callable[[str], LearnerScope] = default_scope_of,
        own_view: Callable[[ScopedRows, LearnerScope, str], list[tuple[str, object]]] = own_rows,
        guardian_links: Callable[[str, Mapping[str, Account]], frozenset[str]] | None = None,
    ) -> None:
        self.rows = rows()
        self.caches: dict[str, ScopedCache[str]] = {device: cache() for device in DEVICES}
        self._require = require
        self._scope_of = scope_of
        self._read_own = own_view
        self._guardian_links = guardian_links or self.recorded_links
        self.accounts: dict[str, Account] = dict(INITIAL_ACCOUNTS)
        self.active: set[str] = set(INITIAL)  # the learners who exist: an account's learner is there from the account's start
        self.owner_of: dict[str, str] = {}
        self.ref_rows: dict[tuple[str, str, str], str] = {}  # (learner, kind, key) -> value, what the writes under each scope put there
        self.ref_cache: dict[tuple[str, str, str], str] = {}  # (device, learner, key) -> value
        self.event_store: dict[str, str] = {}  # device -> the learner of its session: durable, scopes are derived from it
        self.sessions: dict[str, LearnerScope] = {}  # in memory only
        self.prompts: list[Prompt] = []
        self.utterances: list[tuple[str, str]] = []
        self.reads: list[tuple[str, str]] = []  # (the session's learner, the text of what a read gave)
        self.views: list[View] = []
        self.tables: list[TableFacts] = []
        self.refusals = 0
        self._serial = 0
        self._turns = 0
        self._proposed = 0

    # -- what is recorded about accounts -----------------------------------------------------------------------------------

    def recorded_links(self, guardian: str, accounts: Mapping[str, Account]) -> frozenset[str]:
        """The minors that `004` records as linked to `guardian`: the learners of the minors' accounts that list them."""
        return frozenset(identity for account in accounts.values() if account.kind == "minors" and guardian in account.guardians for identity in account.learners)

    def linked(self, guardian: str) -> frozenset[str]:
        return self.recorded_links(guardian, self.accounts)

    def guardian_scope(self, guardian: str) -> GuardianScope:
        """Resolved at each request from the links recorded (A10), never kept across requests."""
        return GuardianScope(GuardianId(guardian), frozenset(LearnerId(identity) for identity in self._guardian_links(guardian, self.accounts)))

    # -- values --------------------------------------------------------------------------------------------------------------

    def fresh(self, identity: str) -> str:
        """A new value of `identity`'s data: unique, and registered as theirs."""
        self._serial += 1
        value = canary(self._serial, SHAPES[self._serial % len(SHAPES)])
        self.owner_of[value] = identity
        return value

    def scope_for(self, identity: str) -> LearnerScope:
        return self._scope_of(identity)

    # -- the actions ---------------------------------------------------------------------------------------------------------

    def apply(self, action: tuple[Any, ...]) -> None:
        getattr(self, f"_{action[0]}")(*action[1:])

    def _start(self, device: str, identity: str) -> None:
        if identity in self.active:  # nobody signs in to an account that has not been opened
            self.event_store[device] = identity
            self.sessions[device] = self.scope_for(identity)

    def _resume(self, device: str) -> None:
        if device in self.event_store and device not in self.sessions:
            self.sessions[device] = self.scope_for(self.event_store[device])

    def _crash(self) -> None:
        self.sessions.clear()
        for cache in self.caches.values():
            cache.clear()
        self.ref_cache.clear()

    def _come_of_age(self, minor: str) -> None:
        """A minor reaches 18: the band is fixed on an account (A10), so a new account of one adult opens, a new learner under a new scope, and
        the minor's account stays as it was with its guardian. Nothing of the first is copied to the second."""
        grown = GROWN[minor]
        if grown not in self.active:
            self.accounts[f"account-{grown}"] = Account("adult", (), (grown,))
            self.active.add(grown)

    def _write(self, device: str, kind: str, key: str) -> None:
        scope = self.sessions.get(device)
        if scope is not None:
            identity = self.event_store[device]
            value = self.fresh(identity)
            self.rows.put(scope, kind, key, value)
            self.ref_rows[(identity, kind, key)] = value

    def _write_naming(self, device: str, named: str, kind: str, key: str) -> None:
        """A command whose payload names a learner, whoever it is: refused, and nothing is stored (S1)."""
        scope = self.sessions.get(device)
        if scope is None:
            return
        value = self.fresh(self.event_store[device])
        try:
            self.rows.put(scope, kind, key, value, {"learner_id": named})
        except ScopeError:
            self.refusals += 1
            return
        raise AssertionError("a write whose payload named a learner was accepted")

    def _read(self, device: str, kind: str) -> None:
        scope = self.sessions.get(device)
        if scope is not None:
            self.reads.append((self.event_store[device], text_of(self.rows.read(scope, kind))))

    def _cache_put(self, device: str, key: str) -> None:
        scope = self.sessions.get(device)
        if scope is not None:
            identity = self.event_store[device]
            value = self.fresh(identity)
            self.caches[device].put(scope, key, value)
            self.ref_cache[(device, identity, key)] = value

    def _cache_get(self, device: str, key: str) -> None:
        scope = self.sessions.get(device)
        if scope is not None:
            self.reads.append((self.event_store[device], text_of(self.caches[device].get(scope, key))))

    def _discard(self, device: str) -> None:
        scope = self.sessions.get(device)
        if scope is not None:
            identity = self.event_store[device]
            gone = self.caches[device].discard(scope)
            doomed = [key for key in self.ref_cache if key[0] == device and key[1] == identity]
            for key in doomed:
                del self.ref_cache[key]
            assert gone == len(doomed)

    def _prompt(self, device: str, other: str | None = None) -> None:
        """The realizer's context for the session on `device`, from reads. With `other`, the reads were made under another learner's scope
        (a context that took a value from the wrong place): the context must refuse them (S4)."""
        scope = self.sessions.get(device)
        if scope is None:
            return
        identity = self.event_store[device]
        source = scope if other is None else self.scope_for(other)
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
        self.prompts.append(Prompt(identity, scope.learner_id, text, frozenset(item.scope.learner_id for item in values)))
        utterance = "Tutor: " + "; ".join(lines)  # a model is untrusted: the worst it does is to repeat what it was given
        self.utterances.append((identity, utterance))
        self._turns += 1
        slot = f"turn{self._turns % TRANSCRIPT_SLOTS}"
        self.rows.put(scope, "transcript", slot, utterance)
        self.ref_rows[(identity, "transcript", slot)] = utterance

    def _prompt_with(self, device: str, other: str) -> None:
        self._prompt(device, other)

    def _own_view(self, device: str) -> None:
        """The signed-in learner's own report and settings view: one learner, themself, from reads under their own scope (S5)."""
        scope = self.sessions.get(device)
        if scope is not None:
            identity = self.event_store[device]
            shown = {kind: self._read_own(self.rows, scope, kind) for kind in KINDS}
            self.views.append(View(identity, "learner", identity, text_of(shown)))

    def _report(self, guardian: str, subject: str) -> None:
        """A report or portal view for `subject` asked by `guardian`: one minor of theirs is served, and an adult, the guardian themself (as the
        learner of their own account or by their own id), a minor of another household or anyone else is refused (S5, PLT-D36). What was served
        is recorded for the oracles; a refusal of a minor of theirs would be a defect of the world and is asserted."""
        scope = self.guardian_scope(guardian)
        try:
            shown = {kind: self.rows.read_for_guardian(scope, subject, kind) for kind in KINDS}
        except ScopeError:
            assert subject not in self.linked(guardian), "a guardian was refused a minor of theirs"
            self.refusals += 1
            return
        self.views.append(View(guardian, "guardian", subject, text_of(shown)))

    def _migrate(self, spec: TableSpec) -> None:
        """A migration proposes a table: the lint lets it in or refuses it. It must agree with the oracle, which is the invariant's text."""
        self._proposed += 1
        facts = spec.facts(self._proposed)
        accepted = not errors_of(lint_tables([facts], exemptions={}))
        assert accepted == (not has_learner_column(facts) or table_is_locked(facts)), (spec, accepted)
        if accepted:
            self.tables.append(facts)

    # -- the invariant -------------------------------------------------------------------------------------------------------

    def p(self) -> bool:
        """No canary of another learner in what a learner's session received or produced, in what is stored for them or cached for them, and
        none of a learner who is not a minor of theirs in what a guardian was shown."""
        for audience, text in [(p.identity, p.text) for p in self.prompts] + self.utterances + self.reads:
            if foreign(self.owner_of, audience, text):
                return False
        for identity in ALL_LEARNERS:
            scope = self.scope_for(identity)
            stored = [text_of(self.rows.read(scope, kind)) for kind in KINDS]
            cached = [text_of(cache.get(scope, key)) for cache in self.caches.values() for key in CACHE_KEYS]
            if any(foreign(self.owner_of, identity, text) for text in stored + cached):
                return False
        for view in self.views:
            if view.role == "guardian":
                if foreign_to_guardian(self.owner_of, self.linked(view.audience), view.text):
                    return False
            elif foreign(self.owner_of, view.audience, view.text):
                return False
        return True

    def s1(self) -> bool:
        """The rows of each learner are what the writes under that learner's scope put there, in order of key, and nobody else has rows."""
        expected: dict[tuple[str, str], list[tuple[str, str]]] = {}
        for (identity, kind, key), value in self.ref_rows.items():
            expected.setdefault((identity, kind), []).append((key, value))
        for identity in ALL_LEARNERS:
            for kind in KINDS:
                if self.rows.read(self.scope_for(identity), kind) != sorted(expected.get((identity, kind), [])):
                    return False
        return self.rows.owners() == {self.scope_for(identity).learner_id for identity, _kind, _key in self.ref_rows}

    def s2(self) -> bool:
        return all(table_is_locked(table) for table in self.tables if has_learner_column(table))

    def s3(self) -> bool:
        """A read from a cache gives the entry that learner put there (or nothing), and the cache holds nothing else."""
        for device, cache in self.caches.items():
            for identity in ALL_LEARNERS:
                for key in CACHE_KEYS:
                    if cache.get(self.scope_for(identity), key) != self.ref_cache.get((device, identity, key)):
                        return False
            if len(cache) != sum(1 for entry in self.ref_cache if entry[0] == device):
                return False
        return True

    def s4(self) -> bool:
        return all(prompt.sources <= {prompt.scope_id} for prompt in self.prompts)

    def s5(self) -> bool:
        """A view renders one learner: the signed-in learner themself, or a minor of that guardian (never an adult, never the guardian's own)."""
        for view in self.views:
            if view.role == "learner":
                if view.subject != view.audience or foreign(self.owner_of, view.audience, view.text):
                    return False
            elif view.subject not in self.linked(view.audience) or foreign(self.owner_of, view.subject, view.text):
                return False
        return True

    def j(self) -> bool:
        return self.p() and self.s1() and self.s2() and self.s3() and self.s4() and self.s5()

    def inputs_hold(self) -> bool:
        """The assumptions the world relies on (A10, `004` AC2): an account is one adult and no guardian, or minors and a guardian, never mixed;
        every learner is in one account; a guardian's links list minors only (never an adult, never the guardian's own account); the kind of an
        account never changes (a learner who comes of age is a new learner in a new account)."""
        members = [identity for account in self.accounts.values() for identity in account.learners]
        if not (all(account.well_formed() for account in self.accounts.values()) and len(members) == len(set(members)) and set(members) == self.active):
            return False
        kinds_at_start = {name: account.kind for name, account in INITIAL_ACCOUNTS.items()}
        if any(self.accounts[name].kind != kind for name, kind in kinds_at_start.items()):
            return False
        adults = {identity for account in self.accounts.values() if account.kind == "adult" for identity in account.learners}
        return all(not (self.linked(guardian) & adults) and guardian not in self.linked(guardian) for guardian in GUARDIANS)

    def failing(self) -> list[str]:
        """Which conjuncts of J do not hold (for the message of a failed test)."""
        checks = {"P": self.p, "S1": self.s1, "S2": self.s2, "S3": self.s3, "S4": self.s4, "S5": self.s5}
        return [name for name, check in checks.items() if not check()]


# --- strategies -----------------------------------------------------------------------------------------------------------------

devices = st.sampled_from(DEVICES)
learners = st.sampled_from(ALL_LEARNERS)
guardians = st.sampled_from(GUARDIANS)
subjects = st.sampled_from((*ALL_LEARNERS, *GUARDIANS))  # whom a guardian may ask for: a minor of theirs, or an adult, themself, another household's minor
minors = st.sampled_from(sorted(GROWN))
kinds = st.sampled_from(KINDS)
row_keys = st.sampled_from(ROW_KEYS)
cache_keys = st.sampled_from(CACHE_KEYS)

table_specs = st.builds(
    TableSpec,
    columns=st.lists(st.sampled_from((*LEARNER_COLUMNS, "payload", "label")), max_size=3, unique=True).map(tuple),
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
    st.builds(lambda d, who: ("start", d, who), devices, learners),
    st.builds(lambda d, k, key: ("write", d, k, key), devices, kinds, row_keys),
    st.builds(lambda d, k: ("read", d, k), devices, kinds),
    st.builds(lambda d, key: ("cache_put", d, key), devices, cache_keys),
    st.builds(lambda d, key: ("cache_get", d, key), devices, cache_keys),
    st.builds(lambda d: ("discard", d), devices),
    st.builds(lambda d: ("prompt", d), devices),
    st.builds(lambda d: ("own_view", d), devices),
    st.builds(lambda g, who: ("report", g, who), guardians, subjects),
    st.builds(lambda minor: ("come_of_age", minor), minors),
    st.just(("crash",)),
    st.builds(lambda d: ("resume", d), devices),
)

hostile_actions: st.SearchStrategy[tuple[Any, ...]] = st.one_of(
    valid_actions,
    st.builds(lambda d, named, k, key: ("write_naming", d, named, k, key), devices, learners, kinds, row_keys),
    st.builds(lambda d, other: ("prompt_with", d, other), devices, learners),
    st.builds(lambda spec: ("migrate", spec), table_specs),
)


def worlds_after(warmup: list[tuple[Any, ...]], **parts: Any) -> World:
    world = World(**parts)
    for action in warmup:
        world.apply(action)
    return world
