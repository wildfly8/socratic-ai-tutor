"""The outcomes services wired to the in-memory store and the fakes of their neighbours, for the application-level tests: the protocol, the
register, the assessment, the exposure consumer, the held-out service with `001`'s reference assembler, the delay-window job, the snapshot and
the decision. Synthetic data only.

Days are counted from the learner's own enrollment day (the schedule is relative): every learner here is enrolled at `at()`, on day 0, which is
the day of the pre-test; `POST_DAY` is day 15, the immediate post-test and the first day of the delay window, and `DELAYED_DAY` is day 22, the
earliest day of the delayed test. The code still says `learner_id` where the learner's id is meant.
"""

from __future__ import annotations

import asyncio
from collections.abc import Callable
from datetime import datetime
from typing import Any

from socratic_ai_tutor.outcomes.adapters.memory import InMemoryHeldOut, InMemoryOutcomesStore
from socratic_ai_tutor.outcomes.application.assessment_service import AssessmentService
from socratic_ai_tutor.outcomes.application.decision_service import DecisionService
from socratic_ai_tutor.outcomes.application.enrollment_service import EnrollmentService
from socratic_ai_tutor.outcomes.application.exposure import ExposureConsumer
from socratic_ai_tutor.outcomes.application.held_out import HeldOutService
from socratic_ai_tutor.outcomes.application.offers import OfferService
from socratic_ai_tutor.outcomes.application.protocol_service import ProtocolService
from socratic_ai_tutor.outcomes.application.rubric import TermRubricMatcher
from socratic_ai_tutor.outcomes.application.snapshot import SnapshotExporter
from socratic_ai_tutor.outcomes.application.surveys import SurveyService
from socratic_ai_tutor.outcomes.application.window_job import DelayWindowJob
from socratic_ai_tutor.outcomes.domain import assessment as A
from socratic_ai_tutor.outcomes.domain import enrollment as E
from socratic_ai_tutor.outcomes.domain import protocol as P
from socratic_ai_tutor.outcomes.domain.owner import OwnerAction, OwnerWord
from socratic_ai_tutor.outcomes.domain.schedule import AssessmentKind
from socratic_ai_tutor.shared.clock import ManualClock
from socratic_ai_tutor.shared.ids import SequentialIds
from socratic_ai_tutor.shared.learnerdata import RedactedText
from tests.integration.outcomes.fakes import (
    FakeAssets,
    FakeCosts,
    FakeFacts,
    FakeGate,
    FakeTutoring,
    Lesson,
    ReferenceAnalysis,
    ReferenceAssembler,
)
from tests.property.outcomes.strategies import PilotSpec, at, owner, synthetic_content


def run(coroutine: Any) -> Any:
    return asyncio.run(coroutine)


def person(n: int) -> str:
    """The id of the n-th synthetic learner."""
    return f"learner-synthetic-{n}"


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
        self.assets = FakeAssets(self.content)
        self.matcher = TermRubricMatcher()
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
        """An adult volunteer enters the pilot on the owner's word (a test constructs the word; nothing in the package does)."""
        result = await self.enrollment.enroll(person(n), placement_ok=True, stratum="typical", assent_at=None,
                                              word=word or owner(OwnerAction.ENROLL))
        assert isinstance(result, E.Enrollment), result
        return result

    async def enroll_cohort(self, count: int) -> list[E.Enrollment]:
        return [await self.enroll(n) for n in range(1, count + 1)]

    async def register(self) -> E.EnrollmentRegister:
        found = await self.enrollment.register()
        assert found is not None
        return found


async def inject(world: World, spec: PilotSpec) -> None:
    """Put a generated pilot (`strategies.PilotSpec`) into a world that has locked its protocol: the register's log as the commands would have
    written it, the lessons in `001`'s fake, and the clock at the world's `now`. Nothing here goes through `decide`: the state is J by the
    oracle's rules, not by the code under test."""
    from socratic_ai_tutor.outcomes.domain.exposure import SessionFact

    events: list[object] = []
    for entry in spec.people:
        who = person(entry.n)
        events.append(E.Enrolled(entry.n, who, f"participant-{entry.n}", entry.arm, "typical", 1, None, "owner-msg-1", entry.enrolled_at))
        if entry.window_at is not None:
            events.append(E.DelayWindowOpened(who, entry.window_at))
        if entry.end_kind == "completed":
            events.append(E.EnrollmentCompleted(who, entry.end_at))
        elif entry.end_kind == "withdrawn":
            events.append(E.Withdrawn(who, "learner_stopped", entry.end_at))
        for lesson in entry.lessons:
            session_id = world.tutoring.new_id()
            fact = SessionFact(session_id, frozenset(lesson.planned), lesson.held_out, lesson.start, lesson.closed_at)
            world.tutoring.lessons[session_id] = Lesson(who, fact, lesson.planned, list(lesson.said), lesson.held_out)
    async with world.store.begin() as tx:
        known = list(await tx.read("register:register-2027"))
        assert E.fold([*known, *events]) is not None  # the log is one the register's commands could have produced
        await tx.append("register:register-2027", events)
    world.go_to(spec.now)


def explain_words(item: A.Item, kind: str) -> str:
    """What a learner says to an `explain` item: `right` states every rubric element, `partial` the first only, `wrong` none."""
    phrases = [element.accepts[0].forms[0] for element in item.rubric]
    if kind == "right":
        return "I would say " + " and ".join(phrases)
    if kind == "partial":
        return "I would say " + phrases[0] + " and then I am not sure"
    return "I do not know about this"


async def sit(world: World, who: str, kind: AssessmentKind, *,
              answers: Callable[[A.Item], str] = lambda item: "right") -> A.AssessmentSession:
    """The learner sits a whole test through the service: prompt, answer, acknowledgement, until every item is done; then it ends. `answers`
    says what the learner does for each item: `right`, `partial` (an `explain` item only), `wrong` or `silence`."""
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
        elif item.format is A.Format.CHOICE:
            pick = next(option.option_id for option in item.options if option.correct == (kind_of_answer == "right"))
            acknowledged = await world.assessment.respond(who, session.session_id, choice_id=pick)
        else:
            acknowledged = await world.assessment.respond(who, session.session_id,
                                                          transcript=RedactedText(explain_words(item, kind_of_answer)))
        assert isinstance(acknowledged, A.Acknowledged) and acknowledged.index == index and acknowledged.text == A.ack_text(index), acknowledged
    ended = await world.assessment.end(who, session.session_id)
    assert isinstance(ended, A.AssessmentSession), ended
    return ended


PRE_DAY = at(hours=2)  # day 0, the enrollment day: the pre-test
POST_DAY = at(days=15)  # day 15, 2027-01-26: the immediate post-test and the day the delay window starts
DELAYED_DAY = at(days=22)  # day 22, 2027-02-02: the earliest delayed test, a week after the last teaching day


async def ready(world: World, count: int = 2) -> None:
    await world.lock()
    await world.enroll_cohort(count)


async def delayed_ready(world: World) -> A.AssessmentSession:
    """Two learners enrolled and the first one's delay window open, on the day of the delayed test."""
    await ready(world)
    world.go_to(POST_DAY)  # the delay window opens on day 15
    result = await world.window.run_for(person(1))
    assert result.status.value == "opened", result
    world.go_to(DELAYED_DAY)
    session = await world.assessment.begin(person(1), AssessmentKind.DELAYED)
    assert isinstance(session, A.AssessmentSession), session
    return session
