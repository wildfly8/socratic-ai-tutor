"""OUT-P1: no enrolled learner meets a held-out claim in a session before the delayed test, or a taught claim in the delay window
(specs/008-outcomes invariants.md). A process invariant over the enrollment, the held-out query, `001`'s session assembler and concealment, and
the delay-window job.

The world is the real held-out service, delay-window job and in-memory store, with `001`'s reference assembler (`tests/integration/outcomes/fakes.py`)
and a fake session index. J (P and S1 to S4) is `oracles.jp1`, written from the text of invariants.md:

- P: (a) before a learner's delayed test is complete, no session has a claim of U in its plan or states one; (b) in the learner's delay window, nor
  a claim of T;
- S1: `held_out` is U until the delayed test is complete, plus T in the delay window, read in the start transaction and never cached;
- S2: the session freezes it as `heldOut` and conceals it;
- S3: the window opens only after every open session that does not conceal all of T has been ended;
- S4: assignments never change (OUT-I3).

pt-step starts from worlds built from the oracle's rules and applies any session start, statement, close, delay-window job (with ending that fails),
completion, withdrawal and passing of time. pt-trace runs the same actions from Init with a ghost record of when each window opened.
"""

from __future__ import annotations

from datetime import timedelta

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st
from hypothesis.stateful import RuleBasedStateMachine, invariant, precondition, rule

from socratic_ai_tutor.outcomes.application.window_job import WindowStatus
from socratic_ai_tutor.outcomes.domain import enrollment as E
from tests.integration.outcomes.harness import World, inject, person, run
from tests.property.outcomes import oracles
from tests.property.outcomes.strategies import ALL_CLAIMS, WINDOW_AT, arm_claims, pilot_specs

actions = st.one_of(
    st.tuples(st.just("start"), st.integers(1, 4), st.lists(st.sampled_from(ALL_CLAIMS), unique=True, min_size=1, max_size=8)),
    st.tuples(st.just("say"), st.integers(0, 20), st.lists(st.sampled_from(ALL_CLAIMS), unique=True, min_size=1, max_size=4)),
    st.tuples(st.just("close"), st.integers(0, 20)),
    st.tuples(st.just("window"), st.integers(1, 4), st.booleans()),
    st.tuples(st.just("complete"), st.integers(1, 4)),
    st.tuples(st.just("withdraw"), st.integers(1, 4)),
    st.tuples(st.just("wait"), st.integers(1, 40)),
)


async def verify(world: World) -> None:
    register = await world.register()
    assert oracles.jp1(world.content, register, list(world.tutoring.lessons.values())), "a forbidden claim met an enrolled learner"
    for e in register.enrollments:  # S1: the service gives what the schedule says, now
        taught, held = arm_claims(e.arm)
        expected = frozenset() if e.status is not E.EnrollmentStatus.ACTIVE else held | (taught if e.window_opened_at is not None else frozenset())
        wanted = {oracles.pair(claim) for claim in expected}
        assert {oracles.key_of(ref) for ref in await world.held_out.held_out(person(e.seq))} == wanted
        assert {oracles.key_of(ref) for ref in world.sync_held_out.held_out(person(e.seq))} == wanted
    for e0, e1 in zip(world.assignments, register.enrollments, strict=False):  # S4: assignments never change
        assert (e0.seq, e0.arm) == (e1.seq, e1.arm)


async def act(world: World, action: tuple) -> None:
    name = action[0]
    world.clock.advance(1)  # nothing ties: every action takes a second
    lessons = list(world.tutoring.lessons.values())
    if name == "start":
        await world.assembler.start(person(action[1]), list(action[2]))
    elif name == "say" and lessons:
        lesson = lessons[action[1] % len(lessons)]
        if lesson.fact.closed_at is None:
            world.assembler.say(lesson, "an utterance", list(action[2]))
    elif name == "close" and lessons:
        world.tutoring.close(lessons[action[1] % len(lessons)].fact.session_id)
    elif name == "window":
        open_lessons = [lesson for lesson in lessons if lesson.learner_id == person(action[1]) and lesson.fact.closed_at is None]
        world.tutoring.fail_ending = {open_lessons[0].fact.session_id} if action[2] and open_lessons else set()
        result = await world.window.run_for(person(action[1]))
        if world.tutoring.fail_ending:  # a typed failure keeps the window shut for the learner
            assert result.status in (WindowStatus.BLOCKED, WindowStatus.SKIPPED, WindowStatus.ALREADY_OPEN)
        world.tutoring.fail_ending = set()
    elif name == "complete":
        await world.enrollment.complete(person(action[1]))
    elif name == "withdraw":
        await world.enrollment.withdraw(person(action[1]), "learner_stopped")
    elif name == "wait":
        world.clock.advance(action[1] * 3600)


async def fresh(spec=None, *, wait_until_window: bool = False) -> World:
    world = World()
    await world.lock()
    if spec is not None:
        await inject(world, spec)
    else:
        await world.enroll_cohort(4)
    if wait_until_window and world.clock.now() < WINDOW_AT:
        world.go_to(WINDOW_AT)
    world.assignments = list((await world.register()).enrollments)
    return world


# --- pt-init ---------------------------------------------------------------------------------------------------------------------


@pytest.mark.invariant("OUT-P1", "pt-init")
def test_a_pilot_with_no_session_satisfies_j() -> None:
    async def scenario() -> None:
        world = await fresh()
        assert world.tutoring.lessons == {} and oracles.jp1(world.content, await world.register(), [])
        await verify(world)  # nobody is held out of anything they have not been enrolled for; each learner is held out of U

    run(scenario())


# --- pt-step ---------------------------------------------------------------------------------------------------------------------


@pytest.mark.invariant("OUT-P1", "pt-step")
@settings(max_examples=40, deadline=None)
@given(pilot_specs(), actions)
def test_every_action_preserves_j(spec, action) -> None:
    async def scenario() -> None:
        world = await fresh(spec)
        await verify(world)  # the generator draws only J states
        await act(world, action)
        await verify(world)

    run(scenario())


@pytest.mark.invariant("OUT-P1", "pt-step")
@settings(max_examples=40, deadline=None)
@given(pilot_specs(), st.lists(actions, min_size=1, max_size=7))
def test_a_burst_of_actions_preserves_j(spec, burst) -> None:
    async def scenario() -> None:
        world = await fresh(spec)
        for action in burst:
            await act(world, action)
            await verify(world)

    run(scenario())


@pytest.mark.invariant("OUT-P1", "pt-step")
@settings(max_examples=40, deadline=None)
@given(pilot_specs(max_people=2), st.lists(st.sampled_from(ALL_CLAIMS), unique=True, min_size=3, max_size=8))
def test_a_session_started_after_the_window_opens_conceals_all_of_t_even_if_one_started_before_it_read_less(spec, candidates) -> None:
    """The counterexample to induction: an assembler that caches the held-out set at a learner's first session. Whatever was read for an earlier
    session, the session started now is planned from the set as it stands now."""
    async def scenario() -> None:
        world = await fresh(spec)
        register = await world.register()
        for e in register.enrollments:
            if e.status is not E.EnrollmentStatus.ACTIVE:
                continue
            world.clock.advance(1)
            lesson = await world.assembler.start(person(e.seq), candidates)
            taught, held = arm_claims(e.arm)
            expected = held | (taught if e.window_opened_at is not None else frozenset())
            assert lesson.held_out == expected and not set(lesson.planned) & expected
        await verify(world)

    run(scenario())


@pytest.mark.invariant("OUT-P1", "pt-step")
@settings(max_examples=40, deadline=None)
@given(pilot_specs(max_people=2))
def test_the_window_never_opens_while_a_session_that_could_state_a_taught_claim_is_open(spec) -> None:
    async def scenario() -> None:
        world = await fresh(spec, wait_until_window=True)
        world.clock.advance(3600)
        for n in range(1, len(spec.people) + 1):
            open_before = [lesson for lesson in world.tutoring.lessons.values() if lesson.learner_id == person(n) and lesson.fact.closed_at is None]
            if open_before:
                world.tutoring.fail_ending = {open_before[0].fact.session_id}
            await world.window.run_for(person(n))
            world.tutoring.fail_ending = set()
            e = (await world.register()).of(person(n))
            taught, _ = arm_claims(e.arm)
            if e.window_opened_at is not None and e.status is E.EnrollmentStatus.ACTIVE:
                still = [lesson for lesson in world.tutoring.lessons.values() if lesson.learner_id == person(n) and lesson.fact.closed_at is None
                         and not taught <= lesson.held_out and lesson.fact.started_at < e.window_opened_at]
                assert still == []  # S3
        await verify(world)

    run(scenario())


# --- pt-trace --------------------------------------------------------------------------------------------------------------------


class HeldOutTrace(RuleBasedStateMachine):
    """Random session starts, statements, pauses (a session left open), closes, window jobs, completions and withdrawals across a cohort of four,
    from Init. The ghost record is every enrollment's arm as it was handed out and when its window really opened."""

    def __init__(self) -> None:
        super().__init__()
        self.world = run(fresh())
        self.ghost_window: dict[int, object] = {}

    def _act(self, action: tuple) -> None:
        run(act(self.world, action))
        register = run(self.world.register())
        for e in register.enrollments:
            if e.window_opened_at is not None:
                assert self.ghost_window.setdefault(e.seq, e.window_opened_at) == e.window_opened_at  # a window opens once, never moves

    @rule(n=st.integers(1, 4), claims=st.lists(st.sampled_from(ALL_CLAIMS), unique=True, min_size=1, max_size=8))
    def a_session_starts(self, n, claims) -> None:
        self._act(("start", n, claims))

    @rule(i=st.integers(0, 20), claims=st.lists(st.sampled_from(ALL_CLAIMS), unique=True, min_size=1, max_size=4))
    def the_tutor_states_claims(self, i, claims) -> None:
        self._act(("say", i, claims))

    @rule(i=st.integers(0, 20))
    def a_session_closes(self, i) -> None:
        self._act(("close", i))

    @precondition(lambda self: self.world.clock.now() >= WINDOW_AT - timedelta(hours=3))
    @rule(n=st.integers(1, 4), fail=st.booleans())
    def the_window_job_runs(self, n, fail) -> None:
        self._act(("window", n, fail))

    @rule(n=st.integers(1, 4))
    def the_delayed_test_is_complete(self, n) -> None:
        self._act(("complete", n))

    @rule(n=st.integers(1, 4))
    def a_learner_withdraws(self, n) -> None:
        self._act(("withdraw", n))

    @rule(hours=st.integers(1, 120))
    def time_passes(self, hours) -> None:
        self._act(("wait", hours))

    @invariant()
    def j_holds(self) -> None:
        run(verify(self.world))


TestHeldOutTrace = HeldOutTrace.TestCase
TestHeldOutTrace.settings = settings(max_examples=20, stateful_step_count=20, deadline=None)
TestHeldOutTrace.pytestmark = [pytest.mark.invariant("OUT-P1", "pt-trace")]
