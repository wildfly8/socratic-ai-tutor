"""`Course`: the ordered inquiries of a course and the prerequisites between them (specs/003-curriculum CUR-I1, data-model.md §8).

A course lists its inquiries in order. `AddPrerequisite(first, then)` says inquiry `first` is a prerequisite of inquiry `then`
(`first ≺ then`). The invariant: the prerequisites form no cycle, and each one points forward in the course order, strictly
(`pos(first) < pos(then)`), between members of the course.

The guards read the current state, never a cache. Note that the strict order alone already rules out a cycle (every edge climbs a
position); the cycle check gives the precise reason ("cycle") and stays the guard if positions ever stop being strict.
`AddInquiry` needs no order guard: inserting an inquiry keeps the relative order of the members already there, and an edge needs
both its ends to be members, so a new member has none. `RemoveInquiry` is refused while an edge touches the inquiry.
"""

from __future__ import annotations

from dataclasses import dataclass

from socratic_ai_tutor.shared.ids import require_id
from socratic_ai_tutor.shared.result import Rejection

Edge = tuple[str, str]


def _require_position(value: object) -> None:
    if isinstance(value, bool) or not isinstance(value, int):
        raise ValueError("a position is an integer")


@dataclass(frozen=True)
class Course:
    course_id: str
    members: tuple[str, ...] = ()  # inquiry ids in course order
    prerequisites: frozenset[Edge] = frozenset()  # (first, then): `first` is a prerequisite of `then`

    def __post_init__(self) -> None:
        require_id(self.course_id, "a course id")

    def position(self, inquiry_id: str) -> int | None:
        return self.members.index(inquiry_id) if inquiry_id in self.members else None


# commands
@dataclass(frozen=True)
class AddInquiry:
    inquiry_id: str
    at: int

    def __post_init__(self) -> None:
        require_id(self.inquiry_id, "an inquiry id")
        _require_position(self.at)


@dataclass(frozen=True)
class RemoveInquiry:
    inquiry_id: str

    def __post_init__(self) -> None:
        require_id(self.inquiry_id, "an inquiry id")


@dataclass(frozen=True)
class MoveInquiry:
    inquiry_id: str
    at: int

    def __post_init__(self) -> None:
        require_id(self.inquiry_id, "an inquiry id")
        _require_position(self.at)


@dataclass(frozen=True)
class AddPrerequisite:
    first: str
    then: str

    def __post_init__(self) -> None:
        require_id(self.first, "an inquiry id")
        require_id(self.then, "an inquiry id")


@dataclass(frozen=True)
class RemovePrerequisite:
    first: str
    then: str

    def __post_init__(self) -> None:
        require_id(self.first, "an inquiry id")
        require_id(self.then, "an inquiry id")


Command = AddInquiry | RemoveInquiry | MoveInquiry | AddPrerequisite | RemovePrerequisite


# events
@dataclass(frozen=True)
class InquiryAdded:
    inquiry_id: str
    at: int
    type_ref = "InquiryAdded@v1"


@dataclass(frozen=True)
class InquiryRemoved:
    inquiry_id: str
    type_ref = "InquiryRemoved@v1"


@dataclass(frozen=True)
class InquiryMoved:
    inquiry_id: str
    at: int
    type_ref = "InquiryMoved@v1"


@dataclass(frozen=True)
class PrerequisiteAdded:
    first: str
    then: str
    type_ref = "PrerequisiteAdded@v1"


@dataclass(frozen=True)
class PrerequisiteRemoved:
    first: str
    then: str
    type_ref = "PrerequisiteRemoved@v1"


Event = InquiryAdded | InquiryRemoved | InquiryMoved | PrerequisiteAdded | PrerequisiteRemoved


def _reaches(edges: frozenset[Edge], source: str, target: str) -> bool:
    """Whether `target` can be reached from `source` along prerequisites; an inquiry reaches itself."""
    seen: set[str] = set()
    stack = [source]
    while stack:
        inquiry = stack.pop()
        if inquiry == target:
            return True
        if inquiry not in seen:
            seen.add(inquiry)
            stack.extend(then for first, then in edges if first == inquiry)
    return False


def _order_holds(members: tuple[str, ...], edges: frozenset[Edge]) -> bool:
    """Whether every edge joins two members and points to a strictly later one."""
    position = {inquiry: index for index, inquiry in enumerate(members)}
    return all(first in position and then in position and position[first] < position[then] for first, then in edges)


def _moved(members: tuple[str, ...], inquiry_id: str, at: int) -> tuple[str, ...]:
    rest = [member for member in members if member != inquiry_id]
    rest.insert(at, inquiry_id)
    return tuple(rest)


def decide(course: Course, command: Command) -> tuple[Event, ...] | Rejection:
    """What `command` does to the course, or why it is refused (`()` when it would change nothing)."""
    if isinstance(command, AddInquiry):
        if command.inquiry_id in course.members:
            return Rejection("inquiry_exists", "that inquiry is already in the course")
        if not 0 <= command.at <= len(course.members):
            return Rejection("bad_position", "the position is outside the course")
        return (InquiryAdded(command.inquiry_id, command.at),)
    if isinstance(command, RemoveInquiry):
        if command.inquiry_id not in course.members:
            return Rejection("unknown_inquiry", "that inquiry is not in the course")
        if any(command.inquiry_id in edge for edge in course.prerequisites):
            return Rejection("has_edges", "a prerequisite still names that inquiry")
        return (InquiryRemoved(command.inquiry_id),)
    if isinstance(command, MoveInquiry):
        current = course.position(command.inquiry_id)
        if current is None:
            return Rejection("unknown_inquiry", "that inquiry is not in the course")
        if not 0 <= command.at < len(course.members):
            return Rejection("bad_position", "the position is outside the course")
        if command.at == current:
            return ()
        if not _order_holds(_moved(course.members, command.inquiry_id, command.at), course.prerequisites):
            return Rejection("order", "a prerequisite would come after the inquiry it is for")
        return (InquiryMoved(command.inquiry_id, command.at),)
    if isinstance(command, AddPrerequisite):
        first_at, then_at = course.position(command.first), course.position(command.then)
        if first_at is None or then_at is None:
            return Rejection("unknown_inquiry", "both inquiries must be in the course")
        if (command.first, command.then) in course.prerequisites:
            return ()
        if _reaches(course.prerequisites, command.then, command.first):
            return Rejection("cycle", "that prerequisite would make a cycle")
        if not first_at < then_at:
            return Rejection("order", "a prerequisite must come before the inquiry it is for")
        return (PrerequisiteAdded(command.first, command.then),)
    if (command.first, command.then) not in course.prerequisites:
        return ()
    return (PrerequisiteRemoved(command.first, command.then),)


def evolve(course: Course, event: Event) -> Course:
    """The course after `event`."""
    if isinstance(event, InquiryAdded):
        members = list(course.members)
        members.insert(event.at, event.inquiry_id)
        return Course(course.course_id, tuple(members), course.prerequisites)
    if isinstance(event, InquiryRemoved):
        return Course(course.course_id, tuple(member for member in course.members if member != event.inquiry_id), course.prerequisites)
    if isinstance(event, InquiryMoved):
        return Course(course.course_id, _moved(course.members, event.inquiry_id, event.at), course.prerequisites)
    if isinstance(event, PrerequisiteAdded):
        return Course(course.course_id, course.members, course.prerequisites | {(event.first, event.then)})
    return Course(course.course_id, course.members, course.prerequisites - {(event.first, event.then)})


def apply(course: Course, command: Command) -> tuple[Course, tuple[Event, ...]] | Rejection:
    """`decide`, then `evolve` over its events."""
    outcome = decide(course, command)
    if isinstance(outcome, Rejection):
        return outcome
    for event in outcome:
        course = evolve(course, event)
    return course, outcome
