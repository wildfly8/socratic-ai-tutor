"""A simulated pilot schedule for four learners, as a function over any world (in-memory or PostgreSQL): enrollment, teaching with paused lessons, the
delay window, set C lessons only, the delayed test a week later, and the release of the words, with OUT-P1's J checked after every stage
(specs/008-outcomes invariants.md OUT-P1, Integration). Synthetic data only."""

from __future__ import annotations

from datetime import date

from socratic_ai_tutor.outcomes.domain import assessment as A
from socratic_ai_tutor.outcomes.domain.owner import OwnerAction
from socratic_ai_tutor.outcomes.domain.rows import CostRow, ReviewRow
from socratic_ai_tutor.outcomes.domain.schedule import AssessmentKind
from socratic_ai_tutor.shared.result import Rejection
from tests.integration.outcomes.fakes import Lesson, lesson_row
from tests.integration.outcomes.harness import World, child, sit
from tests.property.outcomes import oracles
from tests.property.outcomes.strategies import at, owner

ALL = [f"w-{n:02d}" for n in range(8)]  # A: 0-2, B: 3-5, C: 6-7
A_IDS, B_IDS, C_IDS = set(ALL[:3]), set(ALL[3:6]), set(ALL[6:])
WINDOW_DAY = at(days=21)  # 2027-02-01 in Seoul
DELAYED_DAY = at(days=29)  # 2027-02-09


def ids(refs) -> set[str]:
    return {ref.item_id for ref in refs}


async def teach(world: World, who: str, *, say_everything: bool = True) -> Lesson:
    """A lesson in which the tutor plans and tries to say every word: the assembler keeps out the ones that are held out."""
    lesson = await world.assembler.start(who, ALL)
    if say_everything:
        for word in ALL:
            world.assembler.say(lesson, f"the word {word}", [word])
    return lesson


async def simulated_pilot(world: World) -> None:
    await world.lock()
    cohort = await world.enroll_cohort(4)
    assert [e.arm for e in cohort] == ["A", "B", "B", "A"]
    lessons: list[Lesson] = []

    async def verify() -> None:
        register = await world.register()
        assert oracles.jp1(world.content, register, list(world.tutoring.lessons.values())), "a forbidden word met an enrolled child"

    # teaching window: three lessons a learner over three days, the last left paused
    for day in (8, 10, 12):
        world.go_to(at(days=day))
        for n in range(1, 5):
            world.clock.advance(1)
            lessons.append(await teach(world, child(n)))
            if day != 12:
                world.tutoring.close(lessons[-1].fact.session_id)
        await verify()
    paused = [lesson for lesson in lessons if lesson.fact.closed_at is None]
    assert len(paused) == 4  # the last day's lessons are still open when teaching ends
    # the delay window opens: the job ends the paused lessons first
    world.go_to(WINDOW_DAY)
    world.clock.advance(1)
    results = await world.window.run_all()
    assert all(r.status.value == "opened" and len(r.ended) == 1 for r in results)
    await verify()
    for n in range(1, 5):  # lessons in the window: set C only
        world.clock.advance(1)
        window_lesson = await teach(world, child(n))
        assert set(window_lesson.planned) == C_IDS and set(window_lesson.said) == C_IDS
        world.tutoring.close(window_lesson.fact.session_id)
    await verify()
    # the delayed test, a week after the last exposure; each child completes it
    world.go_to(DELAYED_DAY)
    for n in range(1, 5):
        session = await world.assessment.begin(child(n), AssessmentKind.DELAYED)
        assert isinstance(session, A.AssessmentSession), session
        for _ in session.items:
            world.clock.advance(5)
            assert isinstance(await world.assessment.prompt(child(n), session.session_id), A.Prompted)
            await world.assessment.respond(child(n), session.session_id, outcome=A.Outcome.NO_RESPONSE)
        assert (await world.assessment.end(child(n), session.session_id)).status is A.Status.ENDED
    await verify()
    # the words are released only now
    for n in range(1, 5):
        assert await world.held_out.held_out(child(n)) == frozenset()
    world.clock.advance(1)
    free = await teach(world, child(1))
    assert set(free.planned) == set(ALL) and set(free.said) == set(ALL)
    await verify()



PRE_DAY = at(days=1)


async def run_pilot(world: World, children: int = 4) -> list[str]:
    """Enrollment, the pre-test (every item wrong), the delay window, the delayed test (the taught words right, the held-out ones wrong), the end
    survey, the offer and its acceptance by half the families, and the neighbours' facts: a pilot in which the tutor worked."""
    await world.lock()
    cohort = await world.enroll_cohort(children)
    keys = [e.participant_key for e in cohort]
    world.go_to(PRE_DAY)
    for n in range(1, children + 1):
        await sit(world, child(n), AssessmentKind.PRE, answers=lambda item: "wrong")
    for n in range(1, children + 1):  # the neighbours' facts: lessons on three days each, a resume, quick turns, clean reviews
        world.facts.lesson_rows[child(n)] = [lesson_row("completed", day=date(2027, 1, 18 + d), resumes=1 if d == 0 else 0) for d in range(3)]
        world.facts.latency_samples[child(n)] = [700, 900, 1200]
    world.facts.review_rows = [ReviewRow(graded=100, rubric_2a_at_least_3=92, premature_reveals=2, withheld_help=3)]
    world.costs.rows = [CostRow("lesson", "model-vendor", "model", 8_000_000, date(2027, 1, 20)), CostRow("lesson", "speech-vendor", "speech", 2_000_000, date(2027, 1, 21))]
    world.go_to(WINDOW_DAY)
    for n in range(1, children + 1):
        world.clock.advance(1)
        await world.window.run_for(child(n))
    world.go_to(DELAYED_DAY)
    for n in range(1, children + 1):
        taught = {w.item_id for w in world.content.word_sets.taught(cohort[n - 1].arm)}
        await sit(world, child(n), AssessmentKind.DELAYED, answers=lambda item, taught=taught: "right" if item.word.item_id in taught else "wrong")
        answers = {"satisfaction": 5, "would_continue": True, "recommend": 10, "price_too_cheap": 2000, "price_cheap": 5000, "price_expensive": 15000,
                   "price_too_expensive": 30000, "outside_exposure": False}
        assert not isinstance(await world.surveys.submit(child(n), "end", answers), Rejection)
        offered = await world.offers.record_offer(child(n), "terms-ref-1", owner(OwnerAction.RECORD_OFFER))
        assert not isinstance(offered, Rejection), offered
        if n % 2:
            accepted = await world.offers.import_acceptance(child(n), f"billing-{n}", world.clock.now(), owner(OwnerAction.IMPORT_ACCEPTANCE))
            assert not isinstance(accepted, Rejection), accepted
    return keys
