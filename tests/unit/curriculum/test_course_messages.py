"""What the `Course` aggregate says when it refuses: the code and the words of every refusal, and what each constructor says of a bad value
(specs/003-curriculum CUR-I1). A refusal is read by a person at the command line, so its detail is part of what is tested."""

from __future__ import annotations

import pytest

from socratic_ai_tutor.curriculum.domain.course import (
    AddInquiry,
    AddPrerequisite,
    Course,
    MoveInquiry,
    PrerequisiteAdded,
    RemoveInquiry,
    RemovePrerequisite,
    decide,
)
from socratic_ai_tutor.shared.result import Rejection

COURSE = Course("course-1", ("a", "b", "c"), frozenset({("a", "b")}))


@pytest.mark.parametrize(("command", "code", "detail"), [
    (AddInquiry("a", 0), "inquiry_exists", "that inquiry is already in the course"),
    (AddInquiry("z", 4), "bad_position", "the position is outside the course"),
    (AddInquiry("z", -1), "bad_position", "the position is outside the course"),
    (RemoveInquiry("z"), "unknown_inquiry", "that inquiry is not in the course"),
    (RemoveInquiry("a"), "has_edges", "a prerequisite still names that inquiry"),
    (RemoveInquiry("b"), "has_edges", "a prerequisite still names that inquiry"),
    (MoveInquiry("z", 0), "unknown_inquiry", "that inquiry is not in the course"),
    (MoveInquiry("c", 3), "bad_position", "the position is outside the course"),
    (MoveInquiry("c", -1), "bad_position", "the position is outside the course"),
    (MoveInquiry("b", 0), "order", "a prerequisite would come after the inquiry it is for"),
    (AddPrerequisite("a", "z"), "unknown_inquiry", "both inquiries must be in the course"),
    (AddPrerequisite("z", "a"), "unknown_inquiry", "both inquiries must be in the course"),
    (AddPrerequisite("b", "a"), "cycle", "that prerequisite would make a cycle"),
    (AddPrerequisite("c", "b"), "order", "a prerequisite must come before the inquiry it is for"),
])
def test_every_refusal_has_its_code_and_its_words(command: object, code: str, detail: str) -> None:
    assert decide(COURSE, command) == Rejection(code, detail)  # type: ignore[arg-type]


def test_the_edges_of_the_positions_are_inside_the_course() -> None:
    assert decide(COURSE, AddInquiry("z", 0)) != Rejection("bad_position", "the position is outside the course")
    assert not isinstance(decide(COURSE, AddInquiry("z", 3)), Rejection)
    assert not isinstance(decide(COURSE, MoveInquiry("c", 2)), Rejection) and decide(COURSE, MoveInquiry("c", 2)) == ()
    assert not isinstance(decide(COURSE, MoveInquiry("c", 0)), Rejection)


def test_a_prerequisite_between_neighbours_is_accepted_and_one_of_an_inquiry_on_itself_is_a_cycle() -> None:
    assert decide(COURSE, AddPrerequisite("b", "c")) == (PrerequisiteAdded("b", "c"),)
    assert decide(COURSE, AddPrerequisite("a", "a")) == Rejection("cycle", "that prerequisite would make a cycle")


def test_a_chain_of_prerequisites_is_followed_to_find_a_cycle() -> None:
    chain = Course("course-1", ("a", "b", "c", "d"), frozenset({("a", "b"), ("b", "c"), ("c", "d")}))
    assert decide(chain, AddPrerequisite("d", "a")) == Rejection("cycle", "that prerequisite would make a cycle")
    assert decide(chain, AddPrerequisite("a", "d")) != Rejection("cycle", "that prerequisite would make a cycle")
    diamond = Course("course-1", ("a", "b", "c", "d"), frozenset({("a", "b"), ("a", "c"), ("b", "d"), ("c", "d")}))
    assert decide(diamond, AddPrerequisite("d", "a")) == Rejection("cycle", "that prerequisite would make a cycle")


def test_moving_a_member_keeps_the_prerequisites_in_order_and_moving_a_free_one_is_allowed() -> None:
    chain = Course("course-1", ("a", "b", "c"), frozenset({("a", "b"), ("b", "c")}))
    assert decide(chain, MoveInquiry("c", 0)) == Rejection("order", "a prerequisite would come after the inquiry it is for")
    assert decide(chain, MoveInquiry("a", 1)) == Rejection("order", "a prerequisite would come after the inquiry it is for")
    assert decide(chain, MoveInquiry("a", 0)) == ()
    free = Course("course-1", ("a", "b", "c"), frozenset({("a", "b")}))
    assert decide(free, MoveInquiry("c", 0)) != ()


@pytest.mark.parametrize(("build", "what"), [
    (lambda: Course("Bad Id"), "a course id is"),
    (lambda: AddInquiry("Bad Id", 0), "an inquiry id is"),
    (lambda: RemoveInquiry("Bad Id"), "an inquiry id is"),
    (lambda: MoveInquiry("Bad Id", 0), "an inquiry id is"),
    (lambda: AddPrerequisite("Bad Id", "a"), "an inquiry id is"),
    (lambda: AddPrerequisite("a", "Bad Id"), "an inquiry id is"),
    (lambda: RemovePrerequisite("Bad Id", "a"), "an inquiry id is"),
    (lambda: RemovePrerequisite("a", "Bad Id"), "an inquiry id is"),
    (lambda: AddInquiry("a", "1"), "a position is an integer"),
    (lambda: MoveInquiry("a", True), "a position is an integer"),
])
def test_a_bad_value_is_refused_with_what_it_is_and_what_is_wrong_with_it(build: object, what: str) -> None:
    with pytest.raises(ValueError) as raised:
        build()  # type: ignore[operator]
    assert str(raised.value).startswith(what)
