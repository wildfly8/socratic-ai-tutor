"""The class pilot's neighbours as fakes, and `011`'s class assembly as far as `008` depends on it (specs/008-outcomes OUT-P1 S5, OUT-D31, T061, T062):
the reference class assembler reads `H(K)` in its start transaction, plans only a plan whose words are outside it, freezes it into the class and
conceals it; a late joiner is offered the running activity only if their held-out words are not among its words. `011`'s real assembler is held to the
same checks (`tests/contract/outcomes/test_class_assembler_contract.py`). Synthetic data only."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from datetime import datetime

from arkacademy.outcomes.application.held_out import HeldOutService
from arkacademy.outcomes.application.ports import OutcomesUnitOfWork
from arkacademy.outcomes.domain.class_exposure import ClassSessionFact, Presence
from arkacademy.outcomes.domain.class_held_out import grown, plan_conflicts
from arkacademy.outcomes.domain.class_metrics import ClassSummary
from arkacademy.shared.clock import Clock


@dataclass
class ClassLesson:
    class_id: str
    arm: str | None
    plan_id: str
    plan_words: frozenset[str]
    held_out: frozenset[str]  # `heldOut` frozen into the class (item ids), grown by an admitted late joiner's own set
    started_at: datetime
    roster: dict[str, datetime] = field(default_factory=dict)  # child id -> when they joined
    left: dict[str, datetime] = field(default_factory=dict)
    closed_at: datetime | None = None
    said: list[str] = field(default_factory=list)  # every word the facilitator said
    stayed_with_teacher: list[str] = field(default_factory=list)  # late joiners not offered the activity

    def fact(self) -> ClassSessionFact:
        return ClassSessionFact(self.class_id, self.plan_words, self.held_out, self.started_at, self.closed_at,
                                tuple(Presence(c, t, self.left.get(c)) for c, t in sorted(self.roster.items())))


class ReferenceClassAssembler:
    """The part of `011`'s class start that `008` depends on."""

    def __init__(self, uow: OutcomesUnitOfWork, held_out: HeldOutService, clock: Clock) -> None:
        self._uow, self._held_out, self._clock = uow, held_out, clock
        self.classes: dict[str, ClassLesson] = {}

    async def start(self, class_id: str, roster: Sequence[str], arm: str | None, plans: Mapping[str, frozenset[str]]) -> ClassLesson | None:
        async with self._uow.begin() as tx:
            held = frozenset(ref.item_id for ref in await self._held_out.held_out_for_class_in(tx, roster, arm))  # in the start transaction
            usable = [name for name in sorted(plans) if not plan_conflicts(plans[name], [_ref(w) for w in held])]
            if not usable:
                return None
            now = self._clock.now()
            lesson = ClassLesson(class_id, arm, usable[0], plans[usable[0]], held, now, {child: now for child in roster})
            self.classes[class_id] = lesson
        return lesson

    async def join(self, lesson: ClassLesson, child_id: str) -> bool:
        """A late joiner: offered the running activity only if none of their held-out words is one of its words; their own set joins the concealed."""
        async with self._uow.begin() as tx:
            mine = frozenset(ref.item_id for ref in await self._held_out.held_out_in(tx, child_id))
            if not await self._held_out.joiner_admitted_in(tx, lesson.plan_words, child_id):
                lesson.stayed_with_teacher.append(child_id)
                return False
            lesson.held_out = frozenset(ref.item_id for ref in grown([_ref(w) for w in lesson.held_out], [_ref(w) for w in mine]))
            lesson.roster[child_id] = self._clock.now()
            return True

    def say(self, lesson: ClassLesson, words: Sequence[str]) -> bool:
        if any(word in lesson.held_out for word in words):
            return False
        lesson.said.extend(words)
        return True

    def close(self, lesson: ClassLesson) -> None:
        lesson.closed_at = self._clock.now()


def _ref(item_id: str):
    from arkacademy.curriculum.contracts import ItemRef

    return ItemRef(item_id, 1)


class FakeClassSessions:
    """`ClassSessions`: `011`'s class sessions by class id."""

    def __init__(self, assembler: ReferenceClassAssembler | None = None) -> None:
        self.facts: dict[str, ClassSessionFact] = {}
        self._assembler = assembler

    async def session(self, class_id: str) -> ClassSessionFact | None:
        if self._assembler is not None and class_id in self._assembler.classes:
            return self._assembler.classes[class_id].fact()
        return self.facts.get(class_id)


class FakeClassSummaries:
    """`ClassSummaries`: the class-level rows by class id; a class it does not hold has no row."""

    def __init__(self, rows: Sequence[ClassSummary] = ()) -> None:
        self.rows = {r.class_id: r for r in rows}

    async def summaries(self, class_ids: Sequence[str]) -> tuple[ClassSummary, ...]:
        return tuple(self.rows[c] for c in class_ids if c in self.rows)


class ClassPilot:
    """The class pilot's services over a world's store, with its reference class assembler and the fakes of `011`."""

    def __init__(self, world, *, content=None) -> None:  # type: ignore[no-untyped-def]
        from arkacademy.outcomes.application.class_exposure import ClassExposureConsumer
        from arkacademy.outcomes.application.class_pilot_service import ClassProtocolService, ClassRegisterService
        from tests.property.outcomes.strategies import synthetic_class_content

        self.world = world
        self.content = content or synthetic_class_content()
        self.protocol = ClassProtocolService(world.store, world.clock)
        self.register = ClassRegisterService(world.store, world.clock)
        self.assembler = ReferenceClassAssembler(world.store, world.held_out, world.clock)
        self.sessions = FakeClassSessions(self.assembler)
        self.consumer = ClassExposureConsumer(world.store, world.gate)

    async def lock(self):  # type: ignore[no-untyped-def]
        from arkacademy.outcomes.domain.owner import OwnerAction
        from tests.property.outcomes.strategies import owner

        drafted = await self.protocol.draft(self.content)
        assert not hasattr(drafted, "code"), drafted
        locked = await self.protocol.lock(owner(OwnerAction.LOCK_CLASS_PROTOCOL))
        assert getattr(locked, "locked_hash", None), locked
        assert not hasattr(await self.register.open_register(), "code")
        return locked

    async def enroll_class(self, n: int):  # type: ignore[no-untyped-def]
        from arkacademy.outcomes.domain.owner import OwnerAction
        from tests.property.outcomes.strategies import owner

        result = await self.register.enroll_class(class_id(n), owner(OwnerAction.ENROLL_CLASS))
        assert not hasattr(result, "code"), result
        return result


def class_id(n: int) -> str:
    return f"class-synthetic-{n}"
