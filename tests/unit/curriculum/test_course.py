"""The `Course` aggregate (specs/003-curriculum CUR-I1, data-model.md §8): an ordered list of inquiries and prerequisites that point forward."""

from __future__ import annotations

import pytest

from socratic_ai_tutor.curriculum.domain.course import (
    AddInquiry,
    AddPrerequisite,
    Course,
    InquiryAdded,
    InquiryMoved,
    InquiryRemoved,
    MoveInquiry,
    PrerequisiteAdded,
    PrerequisiteRemoved,
    RemoveInquiry,
    RemovePrerequisite,
    apply,
    decide,
    evolve,
)
from socratic_ai_tutor.shared.result import Rejection


def course(*members: str, edges: tuple[tuple[str, str], ...] = ()) -> Course:
    return Course("course-1", tuple(members), frozenset(edges))


def done(state: Course, command: object) -> Course:
    outcome = apply(state, command)  # type: ignore[arg-type]
    assert not isinstance(outcome, Rejection), outcome
    return outcome[0]


def refused(state: Course, command: object) -> str:
    outcome = apply(state, command)  # type: ignore[arg-type]
    assert isinstance(outcome, Rejection), outcome
    return outcome.code


# --- values --------------------------------------------------------------------------------------------------------------------


def test_a_course_starts_empty_and_names_the_position_of_a_member() -> None:
    empty = Course("course-1")
    assert empty.members == () and empty.prerequisites == frozenset() and empty.position("a") is None
    assert course("a", "b", "c").position("c") == 2


@pytest.mark.parametrize("bad", ["", " ", "has space", "x" * 101, None, 3])
def test_a_course_and_its_commands_refuse_an_id_that_is_not_an_identifier(bad: object) -> None:
    with pytest.raises(ValueError):
        Course(bad)  # type: ignore[arg-type]
    for make in (lambda: AddInquiry(bad, 0), lambda: RemoveInquiry(bad), lambda: MoveInquiry(bad, 0),  # type: ignore[arg-type]
                 lambda: AddPrerequisite(bad, "a"), lambda: AddPrerequisite("a", bad), lambda: RemovePrerequisite(bad, "a")):  # type: ignore[arg-type]
        with pytest.raises(ValueError):
            make()


@pytest.mark.parametrize("bad", [True, 1.5, "1", None])
def test_a_position_is_an_integer(bad: object) -> None:
    with pytest.raises(ValueError):
        AddInquiry("a", bad)  # type: ignore[arg-type]
    with pytest.raises(ValueError):
        MoveInquiry("a", bad)  # type: ignore[arg-type]


# --- AddInquiry and RemoveInquiry --------------------------------------------------------------------------------------------------


def test_an_inquiry_is_inserted_at_a_position_and_the_others_keep_their_relative_order() -> None:
    state = done(course(), AddInquiry("a", 0))
    state = done(state, AddInquiry("c", 1))
    state = done(state, AddInquiry("b", 1))
    state = done(state, AddInquiry("z", 0))
    assert state.members == ("z", "a", "b", "c")
    assert decide(course("a"), AddInquiry("b", 1)) == (InquiryAdded("b", 1),)


def test_an_inquiry_already_in_the_course_or_at_a_position_outside_it_is_refused() -> None:
    assert refused(course("a"), AddInquiry("a", 0)) == "inquiry_exists"
    assert refused(course("a"), AddInquiry("b", 2)) == "bad_position"
    assert refused(course("a"), AddInquiry("b", -1)) == "bad_position"
    assert apply(course("a"), AddInquiry("b", 1)) is not None  # the end of the course is a position


def test_an_inquiry_is_removed_when_no_prerequisite_names_it() -> None:
    assert done(course("a", "b"), RemoveInquiry("a")).members == ("b",)
    assert decide(course("a"), RemoveInquiry("a")) == (InquiryRemoved("a"),)


def test_an_inquiry_that_a_prerequisite_names_cannot_be_removed_so_no_edge_names_a_non_member() -> None:
    state = course("a", "b", "c", edges=(("a", "b"),))
    assert refused(state, RemoveInquiry("a")) == "has_edges"
    assert refused(state, RemoveInquiry("b")) == "has_edges"
    assert done(state, RemoveInquiry("c")).members == ("a", "b")
    assert refused(state, RemoveInquiry("zz")) == "unknown_inquiry"
    freed = done(state, RemovePrerequisite("a", "b"))
    assert done(freed, RemoveInquiry("a")).members == ("b", "c")


# --- MoveInquiry -------------------------------------------------------------------------------------------------------------------


def test_an_inquiry_moves_to_a_position_among_the_others() -> None:
    assert done(course("a", "b", "c"), MoveInquiry("a", 2)).members == ("b", "c", "a")
    assert done(course("a", "b", "c"), MoveInquiry("c", 0)).members == ("c", "a", "b")
    assert decide(course("a", "b"), MoveInquiry("a", 1)) == (InquiryMoved("a", 1),)


def test_a_move_to_the_same_position_changes_nothing_and_outside_the_course_is_refused() -> None:
    state = course("a", "b", "c")
    assert decide(state, MoveInquiry("b", 1)) == ()
    assert apply(state, MoveInquiry("b", 1)) == (state, ())
    assert refused(state, MoveInquiry("b", 3)) == "bad_position"
    assert refused(state, MoveInquiry("b", -1)) == "bad_position"
    assert refused(state, MoveInquiry("zz", 0)) == "unknown_inquiry"


@pytest.mark.invariant("CUR-I1", "unit")
def test_a_move_that_puts_a_prerequisite_after_the_inquiry_it_is_for_is_refused() -> None:
    state = course("a", "b", "c", edges=(("a", "b"),))
    assert refused(state, MoveInquiry("a", 2)) == "order"
    assert refused(state, MoveInquiry("b", 0)) == "order"
    assert refused(state, MoveInquiry("a", 1)) == "order"  # b would then come first
    assert done(state, MoveInquiry("c", 0)).members == ("c", "a", "b")  # an inquiry no edge touches moves anywhere


@pytest.mark.invariant("CUR-I1", "unit")
def test_a_move_that_keeps_every_edge_pointing_forward_is_allowed() -> None:
    state = course("a", "b", "c", edges=(("a", "c"),))
    assert done(state, MoveInquiry("b", 2)).members == ("a", "c", "b")
    assert done(state, MoveInquiry("b", 0)).members == ("b", "a", "c")


# --- AddPrerequisite and RemovePrerequisite ----------------------------------------------------------------------------------------


@pytest.mark.invariant("CUR-I1", "unit")
def test_a_prerequisite_points_forward_between_members() -> None:
    state = done(course("a", "b", "c"), AddPrerequisite("a", "c"))
    assert state.prerequisites == {("a", "c")}
    assert decide(course("a", "b"), AddPrerequisite("a", "b")) == (PrerequisiteAdded("a", "b"),)


@pytest.mark.invariant("CUR-I1", "unit")
def test_a_prerequisite_on_an_inquiry_that_is_not_a_member_is_refused() -> None:
    state = course("a", "b")
    assert refused(state, AddPrerequisite("a", "zz")) == "unknown_inquiry"
    assert refused(state, AddPrerequisite("zz", "b")) == "unknown_inquiry"
    assert refused(state, AddPrerequisite("zz", "yy")) == "unknown_inquiry"


@pytest.mark.invariant("CUR-I1", "unit")
def test_a_prerequisite_that_points_backward_is_refused_as_order() -> None:
    assert refused(course("a", "b"), AddPrerequisite("b", "a")) == "order"


@pytest.mark.invariant("CUR-I1", "unit")
def test_a_three_inquiry_cycle_is_refused_with_the_reason_cycle() -> None:
    state = course("a", "b", "c", edges=(("a", "b"), ("b", "c")))
    assert refused(state, AddPrerequisite("c", "a")) == "cycle"
    assert refused(course("a"), AddPrerequisite("a", "a")) == "cycle"  # an inquiry reaches itself
    assert refused(course("a", "b", edges=(("a", "b"),)), AddPrerequisite("b", "a")) == "cycle"  # reason: cycle comes before order


@pytest.mark.invariant("CUR-I1", "unit")
def test_a_cycle_is_found_through_a_chain_longer_than_one_edge() -> None:
    chain = tuple((str(i), str(i + 1)) for i in range(6))
    state = course(*[str(i) for i in range(7)], edges=chain)
    assert refused(state, AddPrerequisite("6", "0")) == "cycle"
    assert done(state, AddPrerequisite("0", "6")).prerequisites == frozenset(chain) | {("0", "6")}


@pytest.mark.invariant("CUR-I1", "unit")
def test_the_guard_looks_at_the_edges_the_course_has_now_not_at_those_it_had_when_the_question_was_last_asked() -> None:
    state = course("a", "b", "c")
    assert refused(state, AddPrerequisite("c", "a")) == "order"  # no edge yet: not a cycle, only backward
    state = done(done(state, AddPrerequisite("a", "b")), AddPrerequisite("b", "c"))
    assert refused(state, AddPrerequisite("c", "a")) == "cycle"  # the same question, now a cycle
    state = done(done(state, RemovePrerequisite("a", "b")), RemovePrerequisite("b", "c"))
    assert refused(state, AddPrerequisite("c", "a")) == "order"  # and not a cycle again once the chain is gone
    assert done(state, AddPrerequisite("a", "c")).prerequisites == frozenset({("a", "c")})


def test_adding_a_prerequisite_that_exists_or_removing_one_that_does_not_changes_nothing() -> None:
    state = course("a", "b", edges=(("a", "b"),))
    assert apply(state, AddPrerequisite("a", "b")) == (state, ())
    assert apply(course("a", "b"), RemovePrerequisite("a", "b")) == (course("a", "b"), ())


def test_a_prerequisite_is_removed_and_the_order_of_the_members_stays() -> None:
    state = course("a", "b", "c", edges=(("a", "b"), ("b", "c")))
    freed = done(state, RemovePrerequisite("a", "b"))
    assert freed.members == state.members and freed.prerequisites == {("b", "c")}
    assert decide(state, RemovePrerequisite("a", "b")) == (PrerequisiteRemoved("a", "b"),)


# --- evolve ------------------------------------------------------------------------------------------------------------------------


def test_evolve_applies_each_event_and_replaying_the_events_gives_the_same_course() -> None:
    state = course()
    log = []
    for command in (AddInquiry("a", 0), AddInquiry("b", 1), AddInquiry("c", 1), AddPrerequisite("a", "b"), MoveInquiry("c", 2),
                    RemovePrerequisite("a", "b"), RemoveInquiry("a")):
        outcome = apply(state, command)
        assert not isinstance(outcome, Rejection), command
        state = outcome[0]
        log += outcome[1]
    replayed = course()
    for event in log:
        replayed = evolve(replayed, event)
    assert replayed == state and state.members == ("b", "c")  # a, c, b; then c moves behind b; then a goes


def test_the_events_carry_a_versioned_type_reference() -> None:
    assert {InquiryAdded.type_ref, InquiryRemoved.type_ref, InquiryMoved.type_ref, PrerequisiteAdded.type_ref, PrerequisiteRemoved.type_ref} == {
        "InquiryAdded@v1", "InquiryRemoved@v1", "InquiryMoved@v1", "PrerequisiteAdded@v1", "PrerequisiteRemoved@v1",
    }


def test_a_refused_command_leaves_the_course_as_it_was() -> None:
    state = course("a", "b", edges=(("a", "b"),))
    for command in (AddInquiry("a", 0), RemoveInquiry("a"), MoveInquiry("a", 1), AddPrerequisite("b", "a")):
        assert isinstance(apply(state, command), Rejection)
    assert state == course("a", "b", edges=(("a", "b"),))
