"""`Course`: prerequisites that stay acyclic and respected by the course order (003-curriculum CUR-I1).

Words are item ids. The examples are the spec's: a three-word cycle is refused; a move that breaks an edge is refused.
"""

from __future__ import annotations

import re

import pytest

from socratic_ai_tutor.curriculum.domain.course import (
    AddPlan,
    AddPrerequisite,
    Course,
    CoursePlan,
    MovePlan,
    PlanAdded,
    PlanMoved,
    PrerequisiteAdded,
    PrerequisiteRemoved,
    RemovePrerequisite,
    apply,
    decide,
    evolve,
)
from socratic_ai_tutor.shared.result import Rejection


def refused(outcome: object, code: str, detail: str) -> None:
    assert outcome == Rejection(code, detail), outcome


def built(*plans: tuple[str, tuple[str, ...]], edges: tuple[tuple[str, str], ...] = ()) -> Course:
    course = Course("course-1")
    for index, (plan_id, words) in enumerate(plans):
        course, _ = apply(course, AddPlan(plan_id, words, index))
    for first, then in edges:
        course, _ = apply(course, AddPrerequisite(first, then))
    return course


THREE = built(("p1", ("a",)), ("p2", ("b",)), ("p3", ("c",)))


@pytest.mark.invariant("CUR-I1", "unit")
def test_a_prerequisite_that_would_close_a_three_word_cycle_is_refused() -> None:
    course = built(("p1", ("a",)), ("p2", ("b",)), ("p3", ("c",)), edges=(("a", "b"), ("b", "c")))
    refused(decide(course, AddPrerequisite("c", "a")), "cycle", "that prerequisite would make a cycle")
    refused(decide(course, AddPrerequisite("b", "a")), "cycle", "that prerequisite would make a cycle")
    refused(decide(course, AddPrerequisite("a", "a")), "cycle", "that prerequisite would make a cycle")
    assert isinstance(decide(course, AddPrerequisite("a", "c")), tuple)  # forward, and not yet an edge


@pytest.mark.invariant("CUR-I1", "unit")
def test_a_move_that_breaks_an_edge_is_refused_and_one_that_keeps_every_edge_is_accepted() -> None:
    course = built(("p1", ("a",)), ("p2", ("b",)), ("p3", ("c",)), edges=(("a", "b"), ("b", "c")))
    detail = "a prerequisite would come after the word it is for"
    refused(decide(course, MovePlan("p1", 1)), "order", detail)
    refused(decide(course, MovePlan("p1", 2)), "order", detail)
    refused(decide(course, MovePlan("p3", 0)), "order", detail)
    refused(decide(course, MovePlan("p2", 0)), "order", detail)
    loose = built(("p1", ("a",)), ("p2", ("b",)), ("p3", ("c",)), edges=(("a", "b"),))
    moved, events = apply(loose, MovePlan("p3", 0))
    assert [p.plan_id for p in moved.plans] == ["p3", "p1", "p2"] and events == (PlanMoved("p3", 0),)


@pytest.mark.invariant("CUR-I1", "unit")
def test_a_prerequisite_must_be_introduced_earlier_by_another_plan() -> None:
    detail = "a prerequisite must be introduced before the word it is for"
    refused(decide(THREE, AddPrerequisite("b", "a")), "order", detail)
    twins = built(("p1", ("a", "b")), ("p2", ("c",)))
    refused(decide(twins, AddPrerequisite("a", "b")), "order", detail)  # the same plan: not strictly earlier
    assert isinstance(decide(twins, AddPrerequisite("a", "c")), tuple) and isinstance(decide(twins, AddPrerequisite("b", "c")), tuple)


def test_both_words_must_be_introduced_by_the_course() -> None:
    detail = "both words must be introduced by plans of the course"
    refused(decide(THREE, AddPrerequisite("a", "x")), "unknown_word", detail)
    refused(decide(THREE, AddPrerequisite("x", "c")), "unknown_word", detail)
    refused(decide(THREE, AddPrerequisite("x", "y")), "unknown_word", detail)


def test_adding_a_prerequisite_twice_and_removing_one_that_is_not_there_change_nothing() -> None:
    course, events = apply(THREE, AddPrerequisite("a", "b"))
    assert course.prerequisites == frozenset({("a", "b")}) and events == (PrerequisiteAdded("a", "b"),)
    assert decide(course, AddPrerequisite("a", "b")) == ()
    assert decide(course, RemovePrerequisite("b", "c")) == ()
    removed, events = apply(course, RemovePrerequisite("a", "b"))
    assert removed == THREE and events == (PrerequisiteRemoved("a", "b"),)
    assert PrerequisiteAdded("a", "b").type_ref == "PrerequisiteAdded@v1" and PrerequisiteRemoved("a", "b").type_ref == (
        "PrerequisiteRemoved@v1")


def test_a_plan_is_added_at_a_position_and_introduces_each_word_once() -> None:
    course, events = apply(THREE, AddPlan("p4", ("d", "e"), 1))
    assert [p.plan_id for p in course.plans] == ["p1", "p4", "p2", "p3"] and course.plans[1] == CoursePlan("p4", ("d", "e"))
    assert events == (PlanAdded("p4", ("d", "e"), 1),) and events[0].type_ref == "PlanAdded@v1"
    assert [p.plan_id for p in apply(THREE, AddPlan("p0", (), 0))[0].plans] == ["p0", "p1", "p2", "p3"]
    assert [p.plan_id for p in apply(THREE, AddPlan("p4", (), 3))[0].plans] == ["p1", "p2", "p3", "p4"]
    refused(decide(THREE, AddPlan("p1", ("z",), 0)), "plan_exists", "that plan is already in the course")
    refused(decide(THREE, AddPlan("p4", ("a",), 0)), "word_introduced", "a word is introduced by one plan only")
    refused(decide(THREE, AddPlan("p4", ("d", "d"), 0)), "word_introduced", "a word is introduced by one plan only")
    refused(decide(THREE, AddPlan("p4", (), -1)), "bad_position", "the position is outside the course")
    refused(decide(THREE, AddPlan("p4", (), 4)), "bad_position", "the position is outside the course")


def test_a_plan_moves_to_a_position_of_the_course_and_staying_put_changes_nothing() -> None:
    refused(decide(THREE, MovePlan("p9", 0)), "unknown_plan", "that plan is not in the course")
    refused(decide(THREE, MovePlan("p1", -1)), "bad_position", "the position is outside the course")
    refused(decide(THREE, MovePlan("p1", 3)), "bad_position", "the position is outside the course")
    assert decide(THREE, MovePlan("p2", 1)) == ()
    moved, events = apply(THREE, MovePlan("p1", 2))
    assert [p.plan_id for p in moved.plans] == ["p2", "p3", "p1"] and events[0].type_ref == "PlanMoved@v1"
    back, _ = apply(moved, MovePlan("p1", 0))
    assert back == THREE


def test_a_review_plan_introduces_no_word() -> None:
    course = built(("p1", ("a",)), ("review-1", ()), ("p2", ("b",)), edges=(("a", "b"),))
    assert course.introducer("a") == "p1" and course.introducer("zzz") is None
    assert course.position("review-1") == 1 and course.position("nothing") is None
    moved, _ = apply(course, MovePlan("review-1", 2))
    assert [p.plan_id for p in moved.plans] == ["p1", "p2", "review-1"]


@pytest.mark.parametrize(
    ("build", "message"),
    [
        (lambda: Course("has space"), "a course id is a short identifier"),
        (lambda: CoursePlan("has space", ()), "a plan id is a short identifier"),
        (lambda: CoursePlan("p1", ("a", "has space")), "a word id is a short identifier"),
        (lambda: CoursePlan("p1", ("a", "a")), "a plan introduces a word once"),
        (lambda: AddPlan("p1", ("a",), "0"), "a position is an integer"),
        (lambda: AddPlan("p1", ("a",), True), "a position is an integer"),
        (lambda: MovePlan("p1", 1.5), "a position is an integer"),
        (lambda: AddPlan("has space", (), 0), "a plan id is a short identifier"),
        (lambda: AddPlan("p1", ("has space",), 0), "a word id is a short identifier"),
        (lambda: MovePlan("has space", 0), "a plan id is a short identifier"),
        (lambda: AddPrerequisite("a", "has space"), "a word id is a short identifier"),
        (lambda: AddPrerequisite("has space", "a"), "a word id is a short identifier"),
        (lambda: RemovePrerequisite("has space", "a"), "a word id is a short identifier"),
        (lambda: RemovePrerequisite("a", "has space"), "a word id is a short identifier"),
    ],
)
def test_invalid_course_values_cannot_be_built(build, message: str) -> None:
    with pytest.raises(ValueError, match=f"^{re.escape(message)}$"):
        build()


def test_replaying_the_events_gives_the_same_course() -> None:
    course, log = Course("course-1"), []
    for command in (AddPlan("p1", ("a",), 0), AddPlan("p2", ("b",), 1), AddPrerequisite("a", "b"), AddPlan("p3", ("c",), 0),
                    MovePlan("p3", 2), RemovePrerequisite("a", "b"), AddPrerequisite("b", "c")):
        course, events = apply(course, command)
        log += events
    rebuilt = Course("course-1")
    for event in log:
        rebuilt = evolve(rebuilt, event)
    assert rebuilt == course and [p.plan_id for p in course.plans] == ["p1", "p2", "p3"]


def test_lists_given_to_a_plan_or_a_command_become_tuples() -> None:
    assert CoursePlan("p1", ["a", "b"]).introduces == ("a", "b") and AddPlan("p1", ["a", "b"], 0).introduces == ("a", "b")
    assert apply(Course("course-1"), AddPlan("p1", ["a", "b"], 0))[0].plans == (CoursePlan("p1", ("a", "b")),)


def test_the_guards_read_the_state_they_are_given_and_finish_on_a_state_no_command_could_make() -> None:
    # edges inside one plan and a cycle between two words: a corrupted course; the guards still answer, and strictly
    corrupt = Course("course-1", (CoursePlan("p1", ("a", "b")), CoursePlan("p2", ("c",))), frozenset({("a", "b"), ("b", "a")}))
    refused(decide(corrupt, AddPrerequisite("c", "a")), "order", "a prerequisite must be introduced before the word it is for")
    refused(decide(corrupt, MovePlan("p2", 0)), "order", "a prerequisite would come after the word it is for")  # same-plan edges are not strictly ordered
    assert decide(corrupt, AddPrerequisite("a", "c")) == (PrerequisiteAdded("a", "c"),)
    refused(decide(corrupt, AddPrerequisite("a", "a")), "cycle", "that prerequisite would make a cycle")
