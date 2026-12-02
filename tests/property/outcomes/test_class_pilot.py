"""The class pilot's invariants, read with the class as the unit (specs/008-outcomes OUT-I1, OUT-I3, OUT-P1 S5; T060, T061): the class protocol's lock never
changes the content it locked, a class's arm is the locked list's entry at its never-reused number, and no group activity of a class has a word of the class
held-out set in its plan or says one, whatever the roster, the arms, the windows and the late joiners. The home pilot's evidence is untouched
(`test_protocol_lock.py`, `test_assignment.py`, `test_held_out.py`). The oracles of `oracles.py` restate the rules from the text. Synthetic data only."""

from __future__ import annotations

import dataclasses

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st
from hypothesis.stateful import RuleBasedStateMachine, invariant, rule

from arkacademy.outcomes.domain import class_protocol as CP
from arkacademy.outcomes.domain import class_register as CR
from arkacademy.outcomes.domain.owner import OwnerAction
from arkacademy.outcomes.domain.protocol import Status
from arkacademy.shared.result import Rejection
from tests.integration.outcomes.class_fakes import ClassPilot
from tests.integration.outcomes.harness import World, child, inject, run
from tests.property.outcomes import oracles
from tests.property.outcomes.strategies import ALL_WORDS, WINDOW_AT, at, owner, pilot_specs, synthetic_class_content

A_WORDS, B_WORDS = set(ALL_WORDS[:3]), set(ALL_WORDS[3:6])
BLOCKS = ("AABB", "ABAB", "ABBA", "BAAB", "BABA", "BBAA")


@st.composite
def class_contents(draw, *, lockable: bool = True):
    blocks = tuple(draw(st.lists(st.sampled_from(BLOCKS), min_size=1, max_size=6)))
    content = synthetic_class_content(blocks=blocks, target=4 * len(blocks), seed=draw(st.integers(0, 50)))
    return content if lockable else dataclasses.replace(content, admission=dataclasses.replace(content.admission, ratified=False))


def protocol_commands():
    return st.one_of(
        class_contents(lockable=True).map(CP.Edit), class_contents(lockable=False).map(CP.Edit),
        st.sampled_from([OwnerAction.LOCK_CLASS_PROTOCOL, OwnerAction.LOCK_PROTOCOL, None]).map(lambda a: CP.Lock(None if a is None else owner(a), at())),
        st.just(CP.Close(at(1))))


def apply(state, command):
    outcome = CP.decide(state, command)
    if isinstance(outcome, Rejection):
        return state, outcome
    for event in outcome:
        state = CP.evolve(state, event)
    return state, outcome


def j1_class(state: CP.ClassProtocolState) -> bool:
    """OUT-I1 with the class as the unit: after the lock hash(content) = lockedHash; a draft has no lock fields."""
    if state.status is Status.DRAFT:
        return state.locked_hash is None and state.locked_ref is None
    return state.locked_hash == oracles.oracle_hash(state.content) and state.locked_ref is not None


# --- OUT-I1 ------------------------------------------------------------------------------------------------------------------------


@pytest.mark.invariant("OUT-I1", "pt-init")
@given(class_contents())
def test_a_drafted_class_protocol_satisfies_j(content) -> None:
    state, _ = apply(None, CP.Draft("class-pilot", content))
    assert state.status is Status.DRAFT and j1_class(state)


@pytest.mark.invariant("OUT-I1", "pt-step")
@settings(max_examples=60, deadline=None)
@given(class_contents(), st.lists(protocol_commands(), max_size=6), protocol_commands())
def test_every_class_protocol_command_preserves_j_and_never_changes_the_locked_content(content, history, command) -> None:
    state, _ = apply(None, CP.Draft("class-pilot", content))
    for earlier in history:
        state, _ = apply(state, earlier)
    assert j1_class(state)
    after, outcome = apply(state, command)
    assert j1_class(after)
    if state.status is not Status.DRAFT:
        assert after.content == state.content and after.locked_hash == state.locked_hash  # nothing after the lock changes it
    if isinstance(command, CP.Lock) and state.status is Status.DRAFT and after.status is Status.LOCKED:
        word_ok = command.word is not None and command.word.action is OwnerAction.LOCK_CLASS_PROTOCOL
        assert word_ok and state.content.lock_problems() == () and after.locked_hash == oracles.oracle_hash(state.content)  # the owner's word and complete content
    if isinstance(command, CP.Edit) and state.status is not Status.DRAFT:
        assert isinstance(outcome, Rejection) and outcome.code == "protocol_locked"


class ClassProtocolTrace(RuleBasedStateMachine):
    def __init__(self) -> None:
        super().__init__()
        self.state, _ = apply(None, CP.Draft("class-pilot", synthetic_class_content()))
        self.ghost_hash: str | None = None
        self.log: list = [CP.ClassProtocolDrafted("class-pilot", self.state.content)]

    @rule(command=protocol_commands())
    def step(self, command) -> None:
        before = self.state
        self.state, outcome = apply(before, command)
        if not isinstance(outcome, Rejection):
            self.log.extend(outcome)
        if self.state.status is not Status.DRAFT and self.ghost_hash is None:
            self.ghost_hash = self.state.locked_hash
        assert self.ghost_hash is None or self.state.locked_hash == self.ghost_hash  # the hash never changes once locked

    @invariant()
    def j(self) -> None:
        assert j1_class(self.state) and CP.fold(self.log) == self.state  # O4: the log folds back to the same state


@pytest.mark.invariant("OUT-I1", "pt-trace")
@settings(max_examples=30, stateful_step_count=15, deadline=None)
@given(st.data())
def test_class_protocol_traces_from_init_keep_the_lock(data) -> None:
    machine = ClassProtocolTrace()
    try:
        for _ in range(data.draw(st.integers(1, 12))):
            machine.step(data.draw(protocol_commands()))
            machine.j()
    finally:
        machine.teardown()


# --- OUT-I3 ------------------------------------------------------------------------------------------------------------------------


def locked_class_state(content) -> CP.ClassProtocolState:
    state, _ = apply(None, CP.Draft("class-pilot", content))
    state, outcome = apply(state, CP.Lock(owner(OwnerAction.LOCK_CLASS_PROTOCOL), at()))
    assert state.status is Status.LOCKED, outcome
    return state


def register_commands(count: int):
    return st.one_of(
        st.integers(1, count).map(lambda n: CR.EnrollClass(f"class-{n}", owner(OwnerAction.ENROLL_CLASS), at())),
        st.integers(1, count).map(lambda n: CR.EnrollClass(f"class-{n}", None, at())),
        st.integers(1, count).map(lambda n: CR.WithdrawClass(f"class-{n}", "teacher", at(1))))


def step_register(register, command, protocol):
    outcome = CR.decide(register, command, protocol)
    if isinstance(outcome, Rejection):
        return register, outcome
    for event in outcome:
        register = CR.evolve(register, event)
    return register, outcome


@pytest.mark.invariant("OUT-I3", "pt-init")
@given(class_contents())
def test_a_class_register_opened_under_a_locked_protocol_satisfies_j(content) -> None:
    protocol = locked_class_state(content)
    register, _ = step_register(None, CR.OpenClassRegister("class-register"), protocol)
    assert register.classes == () and register.next_seq == 1 and oracles.class_arm_ok(protocol.content.randomization, register.classes)


@pytest.mark.invariant("OUT-I3", "pt-step")
@settings(max_examples=60, deadline=None)
@given(class_contents(), st.lists(register_commands(12), max_size=14), register_commands(12))
def test_every_class_register_command_preserves_j_and_changes_no_assignment(content, history, command) -> None:
    protocol = locked_class_state(content)
    arms = protocol.content.randomization
    register, _ = step_register(None, CR.OpenClassRegister("class-register"), protocol)
    for earlier in history:
        register, _ = step_register(register, earlier, protocol)
    assert oracles.class_arm_ok(arms, register.classes)
    after, outcome = step_register(register, command, protocol)
    assert oracles.class_arm_ok(arms, after.classes)
    for before, now in zip(register.classes, after.classes, strict=False):
        assert (before.seq, before.class_id, before.arm) == (now.seq, now.class_id, now.arm)  # no command changes a number, a class or an arm
    assert after.next_seq == 1 + max([c.seq for c in after.classes], default=0)  # a number is never reused
    if isinstance(command, CR.EnrollClass):
        accepted = (command.word is not None and command.word.action is OwnerAction.ENROLL_CLASS and register.of(command.class_id) is None
                    and register.next_seq <= len(arms))
        assert (not isinstance(outcome, Rejection)) is accepted


class ClassRegisterTrace(RuleBasedStateMachine):
    def __init__(self) -> None:
        super().__init__()
        self.protocol = locked_class_state(synthetic_class_content())
        self.register, _ = step_register(None, CR.OpenClassRegister("class-register"), self.protocol)
        self.ghost: dict[str, tuple[int, str]] = {}
        self.log: list = [CR.ClassRegisterOpened("class-register", self.protocol.locked_hash)]

    @rule(command=register_commands(10))
    def step(self, command) -> None:
        self.register, outcome = step_register(self.register, command, self.protocol)
        if not isinstance(outcome, Rejection):
            self.log.extend(outcome)
        for c in self.register.classes:
            assert self.ghost.setdefault(c.class_id, (c.seq, c.arm)) == (c.seq, c.arm)  # the arm handed out is the arm kept

    @invariant()
    def j(self) -> None:
        assert oracles.class_arm_ok(self.protocol.content.randomization, self.register.classes) and CR.fold(self.log) == self.register


@pytest.mark.invariant("OUT-I3", "pt-trace")
@settings(max_examples=30, stateful_step_count=15, deadline=None)
@given(st.data())
def test_class_register_traces_from_init_keep_every_arm(data) -> None:
    machine = ClassRegisterTrace()
    try:
        for _ in range(data.draw(st.integers(1, 14))):
            machine.step(data.draw(register_commands(10)))
            machine.j()
    finally:
        machine.teardown()


# --- OUT-P1 S5 ---------------------------------------------------------------------------------------------------------------------


PLANS = {"plan-a": frozenset(A_WORDS), "plan-b": frozenset(B_WORDS), "plan-c": frozenset(ALL_WORDS[6:]), "plan-ac": frozenset(A_WORDS | set(ALL_WORDS[6:])),
         "plan-mix": frozenset({"w-00", "w-03", "w-06"}), "plan-one": frozenset({"w-01"})}

actions = st.one_of(
    st.tuples(st.just("start"), st.lists(st.integers(1, 4), unique=True, max_size=4), st.sampled_from([None, "A", "B"]),
              st.lists(st.sampled_from(sorted(PLANS)), unique=True, min_size=1, max_size=6)),
    st.tuples(st.just("join"), st.integers(0, 5), st.integers(1, 4)),
    st.tuples(st.just("say"), st.integers(0, 5), st.lists(st.sampled_from(ALL_WORDS), unique=True, min_size=1, max_size=3)),
    st.tuples(st.just("close"), st.integers(0, 5)),
    st.tuples(st.just("window"), st.integers(1, 4)),
    st.tuples(st.just("withdraw"), st.integers(1, 4)),
    st.tuples(st.just("wait"), st.integers(1, 30)))


class ClassWorld:
    """A pilot world, a class pilot over it and a ghost record of what H(K) was at each class's start and after each admitted joiner."""

    def __init__(self, world: World, pilot: ClassPilot) -> None:
        self.world, self.pilot = world, pilot
        self.ghost_h: dict[str, set[str]] = {}
        self.ghost_roster: dict[str, set[str]] = {}
        self.ghost_arm: dict[str, str | None] = {}
        self.said: dict[str, list[str]] = {}
        self.counter = 0


async def fresh(spec=None, *, wait: bool = False) -> ClassWorld:
    world = World()
    await world.lock()
    if spec is not None:
        await inject(world, spec)
    else:
        await world.enroll_cohort(4)
    if wait and world.clock.now() < WINDOW_AT:
        world.go_to(WINDOW_AT)
    pilot = ClassPilot(world)
    await pilot.lock()
    return ClassWorld(world, pilot)


async def verify(cw: ClassWorld) -> None:
    register = await cw.world.register()
    for class_id, lesson in cw.pilot.assembler.classes.items():
        h = cw.ghost_h[class_id]
        assert not set(lesson.plan_words) & h, "a word of H(K) is in a group activity"  # (c) the plan
        assert not set(lesson.said) & h, "the facilitator said a word of H(K)"  # (c) the utterances
        assert h <= set(lesson.held_out)  # S5: H(K) as the oracle computed it is frozen into the class and concealed
    for child_id in (child(n) for n in range(1, 5)):  # the port gives what the text says, now, for any roster
        for roster in ([child_id], [child(1), child_id], [child(n) for n in range(1, 5)]):
            for arm in (None, "A", "B"):
                expected = oracles.class_h(register, set(roster), arm, A_WORDS, B_WORDS)
                assert {r.item_id for r in await cw.world.held_out.held_out_for_class(roster, arm)} == expected
                assert {r.item_id for r in cw.world.sync_held_out.held_out_for_class(roster, arm)} == expected


async def act(cw: ClassWorld, action: tuple) -> None:
    world, assembler = cw.world, cw.pilot.assembler
    name = action[0]
    world.clock.advance(1)
    lessons = list(assembler.classes.values())
    if name == "start":
        roster = [child(n) for n in action[1]]
        cw.counter += 1
        class_id = f"class-{cw.counter}"
        register = await world.register()
        h = oracles.class_h(register, set(roster), action[2], A_WORDS, B_WORDS)
        lesson = await assembler.start(class_id, roster, action[2], {name: PLANS[name] for name in action[3]})
        usable = [name for name in sorted(action[3]) if not PLANS[name] & h]
        assert (lesson is None) == (not usable)  # a class gets a plan exactly when some plan is outside H(K)
        if lesson is not None:
            assert lesson.plan_id == usable[0]
            cw.ghost_h[class_id], cw.ghost_roster[class_id] = h, set(roster)
    elif name == "join" and lessons:
        lesson = lessons[action[1] % len(lessons)]
        if lesson.closed_at is None and child(action[2]) not in lesson.roster:
            register = await world.register()
            mine = oracles.class_h(register, {child(action[2])}, None, A_WORDS, B_WORDS)
            admitted = await assembler.join(lesson, child(action[2]))
            assert admitted is (not (lesson.plan_words & mine))  # offered the activity only if their held-out words are not in it
            if admitted:
                cw.ghost_h[lesson.class_id] |= mine
    elif name == "say" and lessons:
        lesson = lessons[action[1] % len(lessons)]
        if lesson.closed_at is None:
            assembler.say(lesson, action[2])
    elif name == "close" and lessons:
        assembler.close(lessons[action[1] % len(lessons)])
    elif name == "window":
        await world.window.run_for(child(action[1]))
    elif name == "withdraw":
        await world.enrollment.withdraw(child(action[1]), "guardian")
    elif name == "wait":
        world.clock.advance(action[1] * 3600)


# --- pt-init -----------------------------------------------------------------------------------------------------------------------


@pytest.mark.invariant("OUT-P1", "pt-init")
def test_a_pilot_with_no_class_satisfies_the_class_rule() -> None:
    async def scenario() -> None:
        cw = await fresh()
        assert cw.pilot.assembler.classes == {}
        await verify(cw)

    run(scenario())


# --- pt-step -----------------------------------------------------------------------------------------------------------------------


@pytest.mark.invariant("OUT-P1", "pt-step")
@settings(max_examples=40, deadline=None)
@given(pilot_specs(), actions)
def test_every_action_preserves_the_class_rule(spec, action) -> None:
    async def scenario() -> None:
        cw = await fresh(spec)
        await verify(cw)
        await act(cw, action)
        await verify(cw)

    run(scenario())


@pytest.mark.invariant("OUT-P1", "pt-step")
@settings(max_examples=40, deadline=None)
@given(pilot_specs(), st.lists(actions, min_size=1, max_size=8))
def test_a_burst_of_actions_preserves_the_class_rule(spec, burst) -> None:
    async def scenario() -> None:
        cw = await fresh(spec)
        for action in burst:
            await act(cw, action)
            await verify(cw)

    run(scenario())


@pytest.mark.invariant("OUT-P1", "pt-step")
@settings(max_examples=40, deadline=None)
@given(pilot_specs(max_learners=4))
def test_a_roster_of_two_learners_is_held_out_of_the_words_of_both_not_the_first_only(spec) -> None:
    """The counterexample to induction: a class assembler that computes H(K) from the first learner's set only, or caches it at the class start. A
    roster of two learners with different arms leaves only the set C for the plan, whichever of them is first."""
    async def scenario() -> None:
        cw = await fresh(spec)
        register = await cw.world.register()
        active = [e for e in register.enrollments if e.status.value == "Active"]
        for first in active:
            for second in active:
                if first.arm == second.arm:
                    continue
                cw.world.clock.advance(1)
                roster = [child(first.seq), child(second.seq)]
                lesson = await cw.pilot.assembler.start(f"class-pair-{first.seq}-{second.seq}", roster, None, PLANS)
                h = oracles.class_h(register, set(roster), None, A_WORDS, B_WORDS)
                assert lesson is not None and not lesson.plan_words & h and lesson.held_out == h
                assert lesson.plan_words <= set(ALL_WORDS[6:])  # only set C is safe for both
        await verify_roster_only(cw)

    run(scenario())


async def verify_roster_only(cw: ClassWorld) -> None:
    register = await cw.world.register()
    for e in register.enrollments:
        assert {r.item_id for r in await cw.world.held_out.held_out_for_class([child(e.seq)])} == oracles.class_h(register, {child(e.seq)}, None, A_WORDS, B_WORDS)


# --- pt-trace ----------------------------------------------------------------------------------------------------------------------


class ClassTrace(RuleBasedStateMachine):
    """Random class starts, late joiners, utterances, closes, window jobs, withdrawals and passing of time across a cohort of four, from Init."""

    def __init__(self) -> None:
        super().__init__()
        self.cw = run(fresh())

    @rule(action=actions)
    def step(self, action) -> None:
        run(act(self.cw, action))
        run(verify(self.cw))


@pytest.mark.invariant("OUT-P1", "pt-trace")
@settings(max_examples=25, stateful_step_count=14, deadline=None)
@given(st.data())
def test_class_traces_from_init_never_meet_a_held_out_word(data) -> None:
    machine = ClassTrace()
    try:
        for _ in range(data.draw(st.integers(1, 14))):
            machine.step(data.draw(actions))
    finally:
        machine.teardown()
