"""A learner id may hold a colon (`shared.ids`: letters, digits and `_ . : -`), and a stream is named `assessment:<learner>:<session>`, so the streams of
the learner `kid-a` and the learner `kid-a:b` share a prefix. Nothing of one learner may be read as another's (specs/008-outcomes OUT-I4, OUT-D17,
FR-FAM-7; learner isolation, `009` PLT-P2): the assessment service and the snapshot read a session only if the session's own learner is the one asked
about. Synthetic data only. (The file keeps its name until the coordinator's rename of `learner` to `learner`.)"""

from __future__ import annotations

from fractions import Fraction

from socratic_ai_tutor.outcomes.application.assessment_service import AssessmentService
from socratic_ai_tutor.outcomes.domain import assessment as A
from socratic_ai_tutor.outcomes.domain.owner import OwnerAction
from socratic_ai_tutor.outcomes.domain.schedule import AssessmentKind
from socratic_ai_tutor.shared.result import Rejection
from tests.integration.outcomes.harness import PRE_DAY, World, run, sit
from tests.property.outcomes.strategies import owner

SHORT, LONG = "kid-a", "kid-a:b"  # the second learner's streams begin with the first learner's prefix


async def two_learners(world: World) -> None:
    await world.lock()
    for who in (SHORT, LONG):
        enrolled = await world.enrollment.enroll(who, placement_ok=True, stratum="typical", assent_at=None, word=owner(OwnerAction.ENROLL))
        assert not hasattr(enrolled, "code"), enrolled


def test_a_learner_whose_id_starts_with_another_learners_id_and_a_colon_is_not_taken_for_that_learner_when_a_test_begins() -> None:
    async def scenario() -> None:
        world = World()
        await two_learners(world)
        world.go_to(PRE_DAY)
        await sit(world, LONG, AssessmentKind.PRE)  # `kid-a:b` has had the pre-test: its stream is `assessment:kid-a:b:<session>`
        began = await world.assessment.begin(SHORT, AssessmentKind.PRE)  # `kid-a` has not
        assert isinstance(began, A.AssessmentSession) and began.learner_id == SHORT, began

    run(scenario())


def test_the_snapshot_holds_each_learners_own_assessment_rows_and_no_row_of_a_learner_whose_id_begins_with_it() -> None:
    async def scenario() -> None:
        world = World()
        await two_learners(world)
        world.go_to(PRE_DAY)
        await sit(world, LONG, AssessmentKind.PRE, answers=lambda item: "right")
        await sit(world, SHORT, AssessmentKind.PRE, answers=lambda item: "wrong")
        keys = {e.learner_id: e.participant_key for e in (await world.register()).enrollments}
        snapshot = await world.exporter.export()
        rows = snapshot.tables.assessments
        assert len(rows) == 2 * 18  # eighteen items for each of the two learners, none counted twice
        assert [r.score for r in rows if r.participant_key == keys[LONG]] == [Fraction(1)] * 18
        assert not any(r.score for r in rows if r.participant_key == keys[SHORT])

    run(scenario())


class ColonIds:
    """An id generator whose session id could name another learner's stream (`assessment:kid-a:b:...` is `kid-a:b`'s, and `kid-a`'s with session `b:...`)."""

    def new(self) -> str:
        return "b:session-1"


def test_a_session_id_with_a_colon_is_refused_because_it_could_name_another_learners_stream() -> None:
    async def scenario() -> None:
        world = World()
        await two_learners(world)
        world.go_to(PRE_DAY)
        service = AssessmentService(world.store, world.assets, world.assets, world.tutoring, world.matcher, ColonIds(), world.clock)
        assert await service.begin(SHORT, AssessmentKind.PRE) == Rejection("invalid_request", "the request is malformed")
        async with world.store.begin() as tx:
            assert list(await tx.streams("assessment:")) == []  # nothing was written
        assert isinstance(await world.assessment.begin(SHORT, AssessmentKind.PRE), A.AssessmentSession)  # the service's own ids are fine

    run(scenario())
