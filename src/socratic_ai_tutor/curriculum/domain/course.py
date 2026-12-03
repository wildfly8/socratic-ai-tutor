"""`Course`: the ordered lesson plans of an age band and the prerequisites between words (specs/003-curriculum CUR-I1).

A course lists its plans in order; each plan introduces some words, and a word is introduced by one plan only. `a ≺ b` (here
`AddPrerequisite(first, then)`) says word `a` is a prerequisite of word `b`. The invariant: the prerequisites form no cycle,
and each one points forward in the course order, strictly (`pos(intro(a)) < pos(intro(b))`).

The guards read the current state, never a cache. Note that the strict order alone already rules out a cycle (every edge
climbs a plan position); the cycle check gives the precise reason ("cycle") and stays the guard if positions ever stop
being strict. `AddPlan` needs no order guard: inserting a plan keeps the relative order of the plans already there, and its
words have no edges because an edge needs both words introduced.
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
class CoursePlan:
    plan_id: str
    introduces: tuple[str, ...] = ()  # item ids of the words this plan teaches for the first time

    def __post_init__(self) -> None:
        require_id(self.plan_id, "a plan id")
        object.__setattr__(self, "introduces", tuple(self.introduces))
        for word in self.introduces:
            require_id(word, "a word id")
        if len(set(self.introduces)) != len(self.introduces):
            raise ValueError("a plan introduces a word once")


@dataclass(frozen=True)
class Course:
    course_id: str
    plans: tuple[CoursePlan, ...] = ()
    prerequisites: frozenset[Edge] = frozenset()  # (first, then): `first` is a prerequisite of `then`

    def __post_init__(self) -> None:
        require_id(self.course_id, "a course id")

    def position(self, plan_id: str) -> int | None:
        return next((index for index, plan in enumerate(self.plans) if plan.plan_id == plan_id), None)

    def introducer(self, word: str) -> str | None:
        """`intro(word)`: the plan that introduces the word."""
        return next((plan.plan_id for plan in self.plans if word in plan.introduces), None)


# commands
@dataclass(frozen=True)
class AddPlan:
    plan_id: str
    introduces: tuple[str, ...]
    index: int

    def __post_init__(self) -> None:
        require_id(self.plan_id, "a plan id")
        object.__setattr__(self, "introduces", tuple(self.introduces))
        for word in self.introduces:
            require_id(word, "a word id")
        _require_position(self.index)


@dataclass(frozen=True)
class MovePlan:
    plan_id: str
    index: int

    def __post_init__(self) -> None:
        require_id(self.plan_id, "a plan id")
        _require_position(self.index)


@dataclass(frozen=True)
class AddPrerequisite:
    first: str
    then: str

    def __post_init__(self) -> None:
        require_id(self.first, "a word id")
        require_id(self.then, "a word id")


@dataclass(frozen=True)
class RemovePrerequisite:
    first: str
    then: str

    def __post_init__(self) -> None:
        require_id(self.first, "a word id")
        require_id(self.then, "a word id")


Command = AddPlan | MovePlan | AddPrerequisite | RemovePrerequisite


# events
@dataclass(frozen=True)
class PlanAdded:
    plan_id: str
    introduces: tuple[str, ...]
    index: int
    type_ref = "PlanAdded@v1"


@dataclass(frozen=True)
class PlanMoved:
    plan_id: str
    index: int
    type_ref = "PlanMoved@v1"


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


Event = PlanAdded | PlanMoved | PrerequisiteAdded | PrerequisiteRemoved


def _reaches(edges: frozenset[Edge], source: str, target: str) -> bool:
    """Whether `target` can be reached from `source` along prerequisites; a word reaches itself."""
    seen: set[str] = set()
    stack = [source]
    while stack:
        word = stack.pop()
        if word == target:
            return True
        if word not in seen:
            seen.add(word)
            stack.extend(then for first, then in edges if first == word)
    return False


def _order_holds(plans: tuple[CoursePlan, ...], edges: frozenset[Edge]) -> bool:
    """Whether every edge points to a word introduced by a strictly later plan."""
    position = {word: index for index, plan in enumerate(plans) for word in plan.introduces}
    return all(first in position and then in position and position[first] < position[then] for first, then in edges)


def _moved(plans: tuple[CoursePlan, ...], plan_id: str, index: int) -> tuple[CoursePlan, ...]:
    moving = next(plan for plan in plans if plan.plan_id == plan_id)
    rest = [plan for plan in plans if plan.plan_id != plan_id]
    rest.insert(index, moving)
    return tuple(rest)


def decide(course: Course, command: Command) -> tuple[Event, ...] | Rejection:
    """What `command` does to the course, or why it is refused (`()` when it would change nothing)."""
    if isinstance(command, AddPlan):
        if course.position(command.plan_id) is not None:
            return Rejection("plan_exists", "that plan is already in the course")
        words = command.introduces
        if len(set(words)) != len(words) or any(course.introducer(word) is not None for word in words):
            return Rejection("word_introduced", "a word is introduced by one plan only")
        if not 0 <= command.index <= len(course.plans):
            return Rejection("bad_position", "the position is outside the course")
        return (PlanAdded(command.plan_id, words, command.index),)
    if isinstance(command, MovePlan):
        current = course.position(command.plan_id)
        if current is None:
            return Rejection("unknown_plan", "that plan is not in the course")
        if not 0 <= command.index < len(course.plans):
            return Rejection("bad_position", "the position is outside the course")
        if command.index == current:
            return ()
        if not _order_holds(_moved(course.plans, command.plan_id, command.index), course.prerequisites):
            return Rejection("order", "a prerequisite would come after the word it is for")
        return (PlanMoved(command.plan_id, command.index),)
    if isinstance(command, AddPrerequisite):
        first_plan, then_plan = course.introducer(command.first), course.introducer(command.then)
        if first_plan is None or then_plan is None:
            return Rejection("unknown_word", "both words must be introduced by plans of the course")
        if (command.first, command.then) in course.prerequisites:
            return ()
        if _reaches(course.prerequisites, command.then, command.first):
            return Rejection("cycle", "that prerequisite would make a cycle")
        if not course.position(first_plan) < course.position(then_plan):  # type: ignore[operator]
            return Rejection("order", "a prerequisite must be introduced before the word it is for")
        return (PrerequisiteAdded(command.first, command.then),)
    if (command.first, command.then) not in course.prerequisites:
        return ()
    return (PrerequisiteRemoved(command.first, command.then),)


def evolve(course: Course, event: Event) -> Course:
    """The course after `event`."""
    if isinstance(event, PlanAdded):
        plans = list(course.plans)
        plans.insert(event.index, CoursePlan(event.plan_id, event.introduces))
        return Course(course.course_id, tuple(plans), course.prerequisites)
    if isinstance(event, PlanMoved):
        return Course(course.course_id, _moved(course.plans, event.plan_id, event.index), course.prerequisites)
    if isinstance(event, PrerequisiteAdded):
        return Course(course.course_id, course.plans, course.prerequisites | {(event.first, event.then)})
    return Course(course.course_id, course.plans, course.prerequisites - {(event.first, event.then)})


def apply(course: Course, command: Command) -> tuple[Course, tuple[Event, ...]] | Rejection:
    """`decide`, then `evolve` over its events."""
    outcome = decide(course, command)
    if isinstance(outcome, Rejection):
        return outcome
    for event in outcome:
        course = evolve(course, event)
    return course, outcome
