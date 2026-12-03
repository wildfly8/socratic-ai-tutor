"""CUR-I1: prerequisites are acyclic and respected by the course order (003-curriculum invariants.md).

pt-init: the empty course satisfies J. pt-step: from every course that satisfies J and nothing else, every command, valid or
not, leaves J true and does what the spec says, checked against a plain model (`oracles.model_step`) that includes the exact
reason for a refusal. pt-trace: random runs from Init with a ghost model kept outside the implementation, and the log of
events replays to the same course (O4).
"""

from __future__ import annotations

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st
from hypothesis.stateful import RuleBasedStateMachine, invariant, rule

from socratic_ai_tutor.curriculum.domain.course import (
    AddPlan,
    AddPrerequisite,
    Course,
    MovePlan,
    RemovePrerequisite,
    apply,
    decide,
    evolve,
)
from socratic_ai_tutor.shared.result import Rejection
from tests.property.curriculum.oracles import i1_p, model_step
from tests.property.curriculum.strategies import COURSE_PLAN_IDS, COURSE_WORDS, course_commands, j1_courses


def as_model(course: Course) -> tuple[list, set]:
    return [(plan.plan_id, plan.introduces) for plan in course.plans], set(course.prerequisites)


def check_step(course: Course, command) -> Course:
    """Apply `command`; the result must be what the model says, and J must hold. Returns the new course."""
    plans, edges = as_model(course)
    expected = model_step(plans, edges, command)
    outcome = apply(course, command)
    if expected[0] == "refused":
        assert isinstance(outcome, Rejection) and outcome.code == expected[1], (command, outcome, expected)
        return course
    assert not isinstance(outcome, Rejection), (command, outcome)
    new, events = outcome
    assert as_model(new) == (expected[1], expected[2]), (command, new, expected)
    if expected[1] == plans and expected[2] == edges:
        assert events == () and new == course  # a command that changes nothing emits nothing
    assert i1_p(new), (command, new)
    return new


@pytest.mark.invariant("CUR-I1", "pt-init")
@given(st.text(alphabet="abc-_", min_size=1, max_size=8))
def test_the_empty_course_satisfies_j(course_id: str) -> None:
    course = Course(course_id)
    assert course.plans == () and course.prerequisites == frozenset() and i1_p(course)


@pytest.mark.invariant("CUR-I1", "pt-step")
@given(st.data())
def test_every_command_from_a_state_that_satisfies_j_keeps_j_and_does_what_the_spec_says(data: st.DataObject) -> None:
    course = data.draw(j1_courses())
    assert i1_p(course)  # the generator draws only J states
    check_step(course, data.draw(course_commands(course)))


@pytest.mark.invariant("CUR-I1", "pt-step")
@given(st.data())
def test_a_burst_of_commands_keeps_j(data: st.DataObject) -> None:
    course = data.draw(j1_courses())
    for _ in range(data.draw(st.integers(1, 6))):
        course = check_step(course, data.draw(course_commands(course)))


@pytest.mark.invariant("CUR-I1", "pt-step")
@given(j1_courses())
def test_a_refused_command_never_changes_the_course_and_nothing_is_accepted_that_breaks_j(course: Course) -> None:
    """Every prerequisite between introduced words is either accepted into a J course or refused with the right reason."""
    words = [word for plan in course.plans for word in plan.introduces]
    for first in words:
        for then in words:
            outcome = decide(course, AddPrerequisite(first, then))
            if isinstance(outcome, Rejection):
                assert outcome.code in ("cycle", "order")
            else:
                assert i1_p(apply(course, AddPrerequisite(first, then))[0])


class CourseTrace(RuleBasedStateMachine):
    """Random runs from Init. `plans` and `edges` are the ghost model; `log` is every event the implementation returned."""

    def __init__(self) -> None:
        super().__init__()
        self.course = Course("course-1")
        self.plans: list[tuple[str, tuple[str, ...]]] = []
        self.edges: set[tuple[str, str]] = set()
        self.log: list = []

    def run(self, command) -> None:
        expected = model_step(self.plans, self.edges, command)
        outcome = apply(self.course, command)
        if expected[0] == "refused":
            assert isinstance(outcome, Rejection) and outcome.code == expected[1]
            return
        assert not isinstance(outcome, Rejection), outcome
        self.course, events = outcome
        self.log += events
        self.plans, self.edges = expected[1], expected[2]

    @rule(plan=st.sampled_from(COURSE_PLAN_IDS), words=st.lists(st.sampled_from(COURSE_WORDS), max_size=3).map(tuple),
          index=st.integers(-1, 6))
    def add_plan(self, plan, words, index) -> None:
        self.run(AddPlan(plan, words, index))

    @rule(plan=st.sampled_from(COURSE_PLAN_IDS), index=st.integers(-1, 6))
    def move_plan(self, plan, index) -> None:
        self.run(MovePlan(plan, index))

    @rule(first=st.sampled_from(COURSE_WORDS), then=st.sampled_from(COURSE_WORDS))
    def add_prerequisite(self, first, then) -> None:
        self.run(AddPrerequisite(first, then))

    @rule(first=st.sampled_from(COURSE_WORDS), then=st.sampled_from(COURSE_WORDS))
    def remove_prerequisite(self, first, then) -> None:
        self.run(RemovePrerequisite(first, then))

    @invariant()
    def j_holds_and_the_ghost_agrees(self) -> None:
        assert i1_p(self.course)
        assert as_model(self.course) == (self.plans, self.edges)

    @invariant()
    def the_log_replays_to_the_same_course(self) -> None:
        rebuilt = Course("course-1")
        for event in self.log:
            rebuilt = evolve(rebuilt, event)
        assert rebuilt == self.course


TestCourseTrace = CourseTrace.TestCase
TestCourseTrace.settings = settings(max_examples=60, stateful_step_count=30, deadline=None)
TestCourseTrace.pytestmark = [pytest.mark.invariant("CUR-I1", "pt-trace")]


@pytest.mark.invariant("CUR-I1", "pt-step")
@given(st.data())
def test_a_cycle_is_refused_as_a_cycle_whatever_the_distance(data: st.DataObject) -> None:
    """A chain of any length closed by one more edge: refused, and the reason is the cycle, not the order."""
    length = data.draw(st.integers(2, 6))
    plans = [(f"p{n}", (f"w{n}",)) for n in range(length)]
    course = Course("course-1")
    for index, (plan_id, words) in enumerate(plans):
        course, _ = apply(course, AddPlan(plan_id, words, index))
    for n in range(length - 1):
        course, _ = apply(course, AddPrerequisite(f"w{n}", f"w{n + 1}"))
    last = data.draw(st.integers(1, length - 1))
    earlier = data.draw(st.integers(0, last - 1))
    outcome = decide(course, AddPrerequisite(f"w{last}", f"w{earlier}"))
    assert outcome == Rejection("cycle", "that prerequisite would make a cycle")
