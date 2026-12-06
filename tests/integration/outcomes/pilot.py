"""A simulated pilot schedule for four learners, as a function over any world (in-memory or PostgreSQL): enrollment, teaching with paused
sessions, the delay window, set C sessions only, the delayed test a week later, and the release of the claims, with OUT-P1's J checked after
every stage (specs/008-outcomes invariants.md OUT-P1, Integration). Synthetic data only.

Days are counted from the learners' enrollment day (all four are enrolled at once): teaching on days 3, 7 and 12, the delay window on day 15,
the delayed test on day 22. Nothing here contacts anyone: the owner's word is the one a test constructs."""

from __future__ import annotations

from datetime import date

from socratic_ai_tutor.outcomes.application.refs import claim_key
from socratic_ai_tutor.outcomes.domain import assessment as A
from socratic_ai_tutor.outcomes.domain.claims import ClaimKey
from socratic_ai_tutor.outcomes.domain.rows import CostRow, ReviewRow
from socratic_ai_tutor.outcomes.domain.schedule import AssessmentKind
from socratic_ai_tutor.shared.result import Rejection
from tests.integration.outcomes.fakes import Lesson, lesson_fact
from tests.integration.outcomes.harness import DELAYED_DAY, POST_DAY, PRE_DAY, World, person, sit
from tests.property.outcomes import oracles
from tests.property.outcomes.strategies import ALL_CLAIMS, at

A_CLAIMS, B_CLAIMS, C_CLAIMS = set(ALL_CLAIMS[:3]), set(ALL_CLAIMS[3:6]), set(ALL_CLAIMS[6:])  # the claims of A, of B and of C's inquiries
WINDOW_DAY = POST_DAY  # day 15: the delay window opens, and the immediate post-test is given


def keys(refs) -> set[ClaimKey]:
    """The claims of a held-out answer, which is `003`'s references, as the claims the tests compare: by inquiry id and claim id."""
    return {claim_key(ref) for ref in refs}


async def teach(world: World, who: str, *, say_everything: bool = True) -> Lesson:
    """A session in which the tutor plans and tries to state every claim: the assembler keeps out the ones that are held out."""
    lesson = await world.assembler.start(who, ALL_CLAIMS)
    if say_everything:
        for claim in ALL_CLAIMS:
            world.assembler.say(lesson, f"the claim {claim.label}", [claim])
    return lesson


async def simulated_pilot(world: World) -> None:
    await world.lock()
    cohort = await world.enroll_cohort(4)
    assert [e.arm for e in cohort] == ["A", "B", "B", "A"]
    lessons: list[Lesson] = []

    async def verify() -> None:
        register = await world.register()
        assert oracles.jp1(world.content, register, list(world.tutoring.lessons.values())), "a held-out claim met an enrolled learner"

    # teaching window: three sessions a learner on days 3, 7 and 12, the last left paused when teaching ends
    for day in (3, 7, 12):
        world.go_to(at(days=day))
        for n in range(1, 5):
            world.clock.advance(1)
            lessons.append(await teach(world, person(n)))
            if day != 12:
                world.tutoring.close(lessons[-1].fact.session_id)
        await verify()
    paused = [lesson for lesson in lessons if lesson.fact.closed_at is None]
    assert len(paused) == 4  # the last day's sessions are still open when teaching ends
    # the delay window opens on day 15: the job ends the paused sessions first
    world.go_to(WINDOW_DAY)
    world.clock.advance(1)
    results = await world.window.run_all()
    assert all(r.status.value == "opened" and len(r.ended) == 1 for r in results)
    await verify()
    for n in range(1, 5):  # sessions in the window: set C only
        world.clock.advance(1)
        window_lesson = await teach(world, person(n))
        assert set(window_lesson.planned) == C_CLAIMS and set(window_lesson.said) == C_CLAIMS
        world.tutoring.close(window_lesson.fact.session_id)
    await verify()
    # the delayed test, a week after the last exposure (the paused sessions were ended on day 15); each learner completes it
    world.go_to(DELAYED_DAY)
    world.clock.advance(3600)
    for n in range(1, 5):
        session = await world.assessment.begin(person(n), AssessmentKind.DELAYED)
        assert isinstance(session, A.AssessmentSession), session
        for _ in session.items:
            world.clock.advance(5)
            assert isinstance(await world.assessment.prompt(person(n), session.session_id), A.Prompted)
            await world.assessment.respond(person(n), session.session_id, outcome=A.Outcome.NO_RESPONSE)
        assert (await world.assessment.end(person(n), session.session_id)).status is A.Status.ENDED
    await verify()
    # the claims are released only now
    for n in range(1, 5):
        assert await world.held_out.held_out(person(n)) == frozenset()
    world.clock.advance(1)
    free = await teach(world, person(1))
    assert set(free.planned) == set(ALL_CLAIMS) and set(free.said) == set(ALL_CLAIMS)
    await verify()


async def run_pilot(world: World, learners: int = 4) -> list[str]:
    """Enrollment, the pre-test (every question wrong), the immediate and the delayed post-test (the taught claims right, the held-out ones wrong),
    the end survey and the neighbours' facts: a pilot in which the tutor worked. It returns the participant keys."""
    await world.lock()
    cohort = await world.enroll_cohort(learners)
    keys = [e.participant_key for e in cohort]
    world.go_to(PRE_DAY)
    for n in range(1, learners + 1):
        await sit(world, person(n), AssessmentKind.PRE, answers=lambda item: "wrong")
    for n in range(1, learners + 1):  # the neighbours' facts: sessions on three days each, a resume, quick turns, clean reviews
        world.facts.lesson_facts[person(n)] = [lesson_fact("completed", started_at=at(days=day), resumes=1 if day == 3 else 0,
                                                           independent=2, explained=1) for day in (3, 7, 12)]
        world.facts.latency_samples[person(n)] = [700, 900, 1200]
    world.facts.review_rows = [ReviewRow(graded=100, rubric_2a_at_least_3=92, premature_reveals=2, withheld_help=3)]
    world.costs.rows = [CostRow("session", "model-vendor", "model", 8_000_000, date(2027, 1, 20)),
                        CostRow("session", "speech-vendor", "speech", 2_000_000, date(2027, 1, 21))]

    def taught_right(taught: set[ClaimKey]):
        return lambda item: "right" if item.claim_key in taught else "wrong"

    world.go_to(POST_DAY)
    for n in range(1, learners + 1):
        taught = {claim.key for claim in world.content.item_sets.taught(cohort[n - 1].arm)}
        await sit(world, person(n), AssessmentKind.POST, answers=taught_right(taught))
        world.clock.advance(1)
        await world.window.run_for(person(n))
    world.go_to(DELAYED_DAY)
    for n in range(1, learners + 1):
        taught = {claim.key for claim in world.content.item_sets.taught(cohort[n - 1].arm)}
        await sit(world, person(n), AssessmentKind.DELAYED, answers=taught_right(taught))
        answers = {"satisfaction": 5, "would_continue": True, "recommend": 10, "outside_exposure": False}
        assert not isinstance(await world.surveys.submit(person(n), "end", answers), Rejection)
    return keys
