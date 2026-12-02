"""The outcomes services wired to the in-memory store and the fakes of their neighbours, for the application-level tests: the protocol, the
register, the assessment, the exposure consumer, the held-out service with `001`'s reference assembler, the delay-window job, the snapshot and
the decision. Synthetic data only."""

from __future__ import annotations

import asyncio
from datetime import datetime
from typing import Any

from arkacademy.outcomes.adapters.memory import InMemoryHeldOut, InMemoryOutcomesStore
from arkacademy.outcomes.application.assessment_service import AssessmentService
from arkacademy.outcomes.application.decision_service import DecisionService
from arkacademy.outcomes.application.enrollment_service import EnrollmentService
from arkacademy.outcomes.application.exposure import ExposureConsumer
from arkacademy.outcomes.application.held_out import HeldOutService
from arkacademy.outcomes.application.offers import OfferService
from arkacademy.outcomes.application.protocol_service import ProtocolService
from arkacademy.outcomes.application.snapshot import SnapshotExporter
from arkacademy.outcomes.application.surveys import SurveyService
from arkacademy.outcomes.application.window_job import DelayWindowJob
from arkacademy.outcomes.domain import assessment as A
from arkacademy.outcomes.domain import enrollment as E
from arkacademy.outcomes.domain import protocol as P
from arkacademy.outcomes.domain.owner import OwnerAction, OwnerWord
from arkacademy.outcomes.domain.schedule import AssessmentKind
from arkacademy.shared.childdata import RedactedText
from arkacademy.shared.clock import ManualClock
from arkacademy.shared.ids import SequentialIds
from tests.integration.outcomes.fakes import (
    FakeAssets,
    FakeCosts,
    FakeFacts,
    FakeGate,
    FakeMatcher,
    FakeTutoring,
    ReferenceAnalysis,
    ReferenceAssembler,
    lexeme_of,
)
from tests.property.outcomes.strategies import at, owner, synthetic_content


def run(coroutine: Any) -> Any:
    return asyncio.run(coroutine)


def child(n: int) -> str:
    return f"child-synthetic-{n}"


class World:
    """Everything a pilot needs, in memory. `store` can be any `OutcomesUnitOfWork` (the PostgreSQL one in the integration tests)."""

    def __init__(self, *, size: int = 3, blocks: tuple[str, ...] = ("ABBA", "BAAB") * 3, target: int = 8, store: Any = None,
                 analysis: ReferenceAnalysis | None = None) -> None:
        self.clock = ManualClock(at())
        self.store = store if store is not None else InMemoryOutcomesStore()
        self.gate = FakeGate()
        self.ids = SequentialIds("id")
        self.tutoring = FakeTutoring(self.clock)
        self.content = synthetic_content(size=size, blocks=blocks, target=target)
        self.protocol = ProtocolService(self.store, self.clock)
        self.enrollment = EnrollmentService(self.store, self.gate, self.ids, self.clock)
        self.held_out = HeldOutService(self.store)
        self.sync_held_out = InMemoryHeldOut(self.store) if isinstance(self.store, InMemoryOutcomesStore) else None
        self.assembler = ReferenceAssembler(self.store, self.held_out, self.tutoring, self.clock)
        self.window = DelayWindowJob(self.store, self.tutoring, self.tutoring, self.clock)
        sets = self.content.word_sets
        self.assets = FakeAssets([(w.item_id, w.version) for w in sets.a], [(w.item_id, w.version) for w in sets.b])
        self.matcher = FakeMatcher()
        self.assessment = AssessmentService(self.store, self.assets, self.assets, self.tutoring, self.matcher, self.ids, self.clock)
        self.consumer = ExposureConsumer(self.store, self.gate)
        self.facts, self.costs = FakeFacts(), FakeCosts()
        self.exporter = SnapshotExporter(self.store, self.facts, self.costs, self.clock)
        self.analysis = analysis or ReferenceAnalysis()
        self.decisions = DecisionService(self.store, self.exporter, self.analysis, self.clock)
        self.offers = OfferService(self.store, self.clock)
        self.surveys = SurveyService(self.store, self.gate, self.clock)

    # --- time --------------------------------------------------------------------------------------------------------------

    def go_to(self, when: datetime) -> None:
        self.clock.advance((when - self.clock.now()).total_seconds())

    # --- the pilot's steps --------------------------------------------------------------------------------------------------

    async def lock(self) -> P.ProtocolState:
        drafted = await self.protocol.draft(self.content)
        assert not hasattr(drafted, "code"), drafted
        locked = await self.protocol.lock(owner(OwnerAction.LOCK_PROTOCOL))
        assert isinstance(locked, P.ProtocolState) and locked.status is P.Status.LOCKED, locked
        opened = await self.enrollment.open_register()
        assert isinstance(opened, E.EnrollmentRegister), opened
        return locked

    async def enroll(self, n: int, *, word: OwnerWord | None = None) -> E.Enrollment:
        result = await self.enrollment.enroll(child(n), age_months=60, placement_ok=True, stratum="typical",
                                              assent_at=self.clock.now(), word=word or owner(OwnerAction.ENROLL))
        assert isinstance(result, E.Enrollment), result
        return result

    async def enroll_cohort(self, count: int) -> list[E.Enrollment]:
        return [await self.enroll(n) for n in range(1, count + 1)]

    async def store_ledger(self, child_id: str):  # the child's ledger as the store holds it
        async with self.store.begin() as tx:
            return await tx.ledger(child_id)

    async def register(self) -> E.EnrollmentRegister:
        found = await self.enrollment.register()
        assert found is not None
        return found


async def inject(world: World, spec) -> None:
    """Put a generated pilot (`strategies.PilotSpec`) into a world that has locked its protocol: the register's log as the commands would have
    written it, the lessons in `001`'s fake, and the clock at the world's `now`. Nothing here goes through `decide`: the state is J by the
    oracle's rules, not by the code under test."""
    from arkacademy.outcomes.domain.exposure import SessionFact
    from tests.integration.outcomes.fakes import Lesson

    events: list[object] = []
    for learner in spec.learners:
        events.append(E.Enrolled(learner.n, child(learner.n), f"participant-{learner.n}", learner.arm, "typical", 1, learner.enrolled_at,
                                 "owner-msg-1", learner.enrolled_at))
        if learner.window_at is not None:
            events.append(E.DelayWindowOpened(child(learner.n), learner.window_at))
        if learner.end_kind == "completed":
            events.append(E.EnrollmentCompleted(child(learner.n), learner.end_at))
        elif learner.end_kind == "withdrawn":
            events.append(E.Withdrawn(child(learner.n), "guardian", learner.end_at))
        for lesson in learner.lessons:
            session_id = world.tutoring.new_id()
            fact = SessionFact(session_id, frozenset(lesson.planned), lesson.held_out, lesson.start, lesson.closed_at)
            world.tutoring.lessons[session_id] = Lesson(child(learner.n), fact, lesson.planned, list(lesson.said), lesson.held_out)
    async with world.store.begin() as tx:
        known = list(await tx.read("register:register-2027"))
        assert E.fold([*known, *events]) is not None  # the log is one the register's commands could have produced
        await tx.append("register:register-2027", events)
    world.go_to(spec.now)


async def sit(world: World, who: str, kind: AssessmentKind, *, answers: Any = lambda item: "right") -> A.AssessmentSession:
    """The child sits a whole test through the service: prompt, answer, acknowledgement, until every item is done; then it ends."""
    session = await world.assessment.begin(who, kind)
    assert isinstance(session, A.AssessmentSession), session
    for index, item in enumerate(session.items):
        world.clock.advance(20)
        prompted = await world.assessment.prompt(who, session.session_id)
        assert isinstance(prompted, A.Prompted) and prompted.index == index and prompted.text == item.prompt, prompted
        world.clock.advance(10)
        kind_of_answer = answers(item)
        if kind_of_answer == "silence":
            acknowledged = await world.assessment.respond(who, session.session_id, outcome=A.Outcome.NO_RESPONSE)
        elif item.item_type is A.ItemType.RECEPTIVE:
            pick = item.target_id if kind_of_answer == "right" else next(c for c in item.choices if c != item.target_id)
            acknowledged = await world.assessment.respond(who, session.session_id, choice_id=pick)
        else:
            said = lexeme_of(item.word.item_id) if kind_of_answer == "right" else "something else"
            acknowledged = await world.assessment.respond(who, session.session_id, transcript=RedactedText(said))
        assert isinstance(acknowledged, A.Acknowledged) and acknowledged.index == index and acknowledged.text == A.ack_text(index), acknowledged
    ended = await world.assessment.end(who, session.session_id)
    assert isinstance(ended, A.AssessmentSession), ended
    return ended


PRE_DAY = at(days=1)  # 2027-01-12 in Seoul: inside the enrollment week
POST_DAY = at(days=21)  # 2027-02-01: the immediate post-test and the day the delay window opens
DELAYED_DAY = at(days=29)  # 2027-02-09: the delayed post-test


async def ready(world: World, count: int = 2) -> None:
    await world.lock()
    await world.enroll_cohort(count)


async def delayed_ready(world: World) -> A.AssessmentSession:
    """Two children enrolled and the first one's delay window open, on the day of the delayed test."""
    await ready(world)
    world.go_to(at(days=21))  # 2027-02-01: the delay window opens
    result = await world.window.run_for(child(1))
    assert result.status.value == "opened", result
    world.go_to(DELAYED_DAY)
    session = await world.assessment.begin(child(1), AssessmentKind.DELAYED)
    assert isinstance(session, A.AssessmentSession), session
    return session
