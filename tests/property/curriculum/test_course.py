"""CUR-I1: prerequisites are acyclic and respected by the course order (specs/003-curriculum invariants.md).

pt-init: the empty course satisfies J. pt-step: from every course that satisfies J and nothing else (a random DAG over some of six inquiries, with
an order that every edge respects), every command, valid or not, leaves J true and does what the spec says, checked against a plain model
(`oracles.model_step`, with its own transitive closure) that includes the exact reason for a refusal. pt-trace: random runs from Init with a ghost
model kept outside the implementation, and the log of events replays to the same course (O4).
"""

from __future__ import annotations

import itertools

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st
from hypothesis.stateful import RuleBasedStateMachine, invariant, rule

from socratic_ai_tutor.curriculum.domain.course import (
    AddInquiry,
    AddPrerequisite,
    Course,
    MoveInquiry,
    RemoveInquiry,
    RemovePrerequisite,
    apply,
    decide,
    evolve,
)
from socratic_ai_tutor.shared.result import Rejection
from tests.property.curriculum.oracles import closure, i1_p, model_step
from tests.property.curriculum.strategies import POOL, course_commands, j1_courses


def j1(course: Course) -> bool:
    return i1_p(course.members, course.prerequisites)


def check_step(course: Course, command) -> Course:
    """Apply `command`; the result must be what the model says, and J must hold. Returns the new course."""
    members, edges = list(course.members), set(course.prerequisites)
    expected = model_step(members, edges, command)
    outcome = apply(course, command)
    if expected[0] == "refused":
        assert isinstance(outcome, Rejection) and outcome.code == expected[1], (command, outcome, expected)
        return course
    assert not isinstance(outcome, Rejection), (command, outcome)
    new, events = outcome
    assert (list(new.members), set(new.prerequisites)) == (expected[1], expected[2]), (command, new, expected)
    if expected[1] == members and expected[2] == edges:
        assert events == () and new == course  # a command that changes nothing emits nothing
    else:
        assert len(events) == 1
    assert j1(new), (command, new)
    return new


@pytest.mark.invariant("CUR-I1", "pt-init")
@given(st.text(alphabet="abc-_", min_size=1, max_size=8))
def test_the_empty_course_satisfies_j(course_id: str) -> None:
    course = Course(course_id)
    assert course.members == () and course.prerequisites == frozenset() and j1(course)


@pytest.mark.invariant("CUR-I1", "pt-step")
@given(st.data())
def test_every_command_from_a_state_that_satisfies_j_keeps_j_and_does_what_the_spec_says(data: st.DataObject) -> None:
    course = data.draw(j1_courses())
    assert j1(course)  # the generator draws only J states
    check_step(course, data.draw(course_commands(course)))


@pytest.mark.invariant("CUR-I1", "pt-step")
@given(st.data())
def test_a_burst_of_commands_keeps_j(data: st.DataObject) -> None:
    """Several commands in a row on one course: what a guard decided about one command must not be remembered for the next."""
    course = data.draw(j1_courses())
    for _ in range(data.draw(st.integers(1, 8))):
        course = check_step(course, data.draw(course_commands(course)))


@pytest.mark.invariant("CUR-I1", "pt-step")
@given(j1_courses())
def test_every_prerequisite_between_two_inquiries_is_accepted_or_refused_for_the_right_reason(course: Course) -> None:
    """Every pair of the pool, exhaustively: accepted into a J course, or refused as unknown, cycle or order, and the reason is the model's."""
    for first, then in itertools.product(POOL, POOL):
        command = AddPrerequisite(first, then)
        outcome = decide(course, command)
        expected = model_step(list(course.members), set(course.prerequisites), command)
        if expected[0] == "refused":
            assert isinstance(outcome, Rejection) and outcome.code == expected[1], (first, then)
            assert outcome.code in ("unknown_inquiry", "cycle", "order")
        else:
            assert not isinstance(outcome, Rejection)
            assert j1(apply(course, command)[0])


@pytest.mark.invariant("CUR-I1", "pt-step")
@given(j1_courses())
def test_every_move_of_every_inquiry_to_every_position_is_accepted_only_if_every_edge_still_points_forward(course: Course) -> None:
    for inquiry, at in itertools.product(course.members, range(-1, len(course.members) + 1)):
        command = MoveInquiry(inquiry, at)
        expected = model_step(list(course.members), set(course.prerequisites), command)
        outcome = apply(course, command)
        if expected[0] == "refused":
            assert isinstance(outcome, Rejection) and outcome.code == expected[1], (inquiry, at)
        else:
            assert not isinstance(outcome, Rejection) and j1(outcome[0]), (inquiry, at)


@pytest.mark.invariant("CUR-I1", "pt-step")
@given(j1_courses())
def test_an_inquiry_is_removed_only_when_no_prerequisite_names_it(course: Course) -> None:
    for inquiry in POOL:
        outcome = apply(course, RemoveInquiry(inquiry))
        named = any(inquiry in edge for edge in course.prerequisites)
        if inquiry not in course.members:
            assert isinstance(outcome, Rejection) and outcome.code == "unknown_inquiry"
        elif named:
            assert isinstance(outcome, Rejection) and outcome.code == "has_edges"
        else:
            assert not isinstance(outcome, Rejection) and inquiry not in outcome[0].members and j1(outcome[0])


@pytest.mark.invariant("CUR-I1", "pt-step")
@given(j1_courses(), st.data())
def test_inserting_an_inquiry_keeps_the_relative_order_of_the_others(course: Course, data: st.DataObject) -> None:
    newcomers = [inquiry for inquiry in POOL if inquiry not in course.members]
    if not newcomers:
        return
    inquiry, at = data.draw(st.sampled_from(newcomers)), data.draw(st.integers(0, len(course.members)))
    new = apply(course, AddInquiry(inquiry, at))[0]
    assert [m for m in new.members if m != inquiry] == list(course.members) and new.members[at] == inquiry
    assert new.prerequisites == course.prerequisites and j1(new)


@pytest.mark.invariant("CUR-I1", "pt-step")
@given(st.data())
def test_a_cycle_is_refused_as_a_cycle_whatever_the_distance(data: st.DataObject) -> None:
    """A chain of any length closed by one more edge: refused, and the reason is the cycle, not the order."""
    length = data.draw(st.integers(2, 6))
    course = Course("course-1", tuple(POOL[:length]), frozenset((POOL[n], POOL[n + 1]) for n in range(length - 1)))
    last = data.draw(st.integers(1, length - 1))
    earlier = data.draw(st.integers(0, last - 1))
    outcome = decide(course, AddPrerequisite(POOL[last], POOL[earlier]))
    assert outcome == Rejection("cycle", "that prerequisite would make a cycle")
    assert (POOL[earlier], POOL[last]) in closure(course.prerequisites)  # the model agrees that the closing edge would close one


@pytest.mark.invariant("CUR-I1", "pt-step")
@given(j1_courses())
def test_a_refusal_is_not_remembered_when_the_edges_change(course: Course) -> None:
    """The same question asked again after an edge was added or removed gets the answer for the edges as they are now."""
    for first, then in itertools.product(course.members, course.members):
        command = AddPrerequisite(first, then)
        before = decide(course, command)
        grown = apply(course, AddPrerequisite(then, first))
        if not isinstance(grown, Rejection):
            after = decide(grown[0], command)
            expected = model_step(list(grown[0].members), set(grown[0].prerequisites), command)
            assert isinstance(after, Rejection) == (expected[0] == "refused")
        assert isinstance(before, Rejection) == (model_step(list(course.members), set(course.prerequisites), command)[0] == "refused")


class CourseTrace(RuleBasedStateMachine):
    """Random runs from Init. `members` and `edges` are the ghost model; `log` is every event the implementation returned."""

    def __init__(self) -> None:
        super().__init__()
        self.course = Course("course-1")
        self.members: list[str] = []
        self.edges: set[tuple[str, str]] = set()
        self.log: list = []

    def run(self, command) -> None:
        expected = model_step(self.members, self.edges, command)
        outcome = apply(self.course, command)
        if expected[0] == "refused":
            assert isinstance(outcome, Rejection) and outcome.code == expected[1], (command, outcome, expected)
            return
        assert not isinstance(outcome, Rejection), outcome
        self.course, events = outcome
        self.log += events
        self.members, self.edges = expected[1], expected[2]

    @rule(inquiry=st.sampled_from(POOL), at=st.integers(-1, 7))
    def add_inquiry(self, inquiry, at) -> None:
        self.run(AddInquiry(inquiry, at))

    @rule(inquiry=st.sampled_from(POOL))
    def remove_inquiry(self, inquiry) -> None:
        self.run(RemoveInquiry(inquiry))

    @rule(inquiry=st.sampled_from(POOL), at=st.integers(-1, 7))
    def move_inquiry(self, inquiry, at) -> None:
        self.run(MoveInquiry(inquiry, at))

    @rule(first=st.sampled_from(POOL), then=st.sampled_from(POOL))
    def add_prerequisite(self, first, then) -> None:
        self.run(AddPrerequisite(first, then))

    @rule(first=st.sampled_from(POOL), then=st.sampled_from(POOL))
    def remove_prerequisite(self, first, then) -> None:
        self.run(RemovePrerequisite(first, then))

    @invariant()
    def j_holds_and_the_ghost_agrees(self) -> None:
        assert j1(self.course)
        assert (list(self.course.members), set(self.course.prerequisites)) == (self.members, self.edges)

    @invariant()
    def the_log_replays_to_the_same_course(self) -> None:
        rebuilt = Course("course-1")
        for event in self.log:
            rebuilt = evolve(rebuilt, event)
        assert rebuilt == self.course


TestCourseTrace = CourseTrace.TestCase
TestCourseTrace.settings = settings(max_examples=60, stateful_step_count=30, deadline=None)
TestCourseTrace.pytestmark = [pytest.mark.invariant("CUR-I1", "pt-trace")]
