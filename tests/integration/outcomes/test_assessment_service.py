"""OUT-I2 and OUT-I4 through the application layer: a whole assessment from `003`'s questions to its scores, and the delayed test's spacing on the
exposure index of its own transaction (specs/008-outcomes invariants.md, Integration). In-memory store and the fakes of the neighbours."""

from __future__ import annotations

import asyncio
from collections import Counter
from dataclasses import replace
from datetime import timedelta
from fractions import Fraction

import pytest

from socratic_ai_tutor.curriculum.contracts import fallback
from socratic_ai_tutor.outcomes.domain import assessment as A
from socratic_ai_tutor.outcomes.domain import protocol as P
from socratic_ai_tutor.outcomes.domain.claims import ClaimKey
from socratic_ai_tutor.outcomes.domain.exposure import SessionFact
from socratic_ai_tutor.outcomes.domain.schedule import AssessmentKind
from socratic_ai_tutor.shared.learnerdata import RedactedText
from socratic_ai_tutor.shared.result import Rejection
from tests.integration.outcomes.fakes import Lesson
from tests.integration.outcomes.harness import DELAYED_DAY, PRE_DAY, World, delayed_ready, person, ready, run, sit
from tests.property.outcomes import oracles
from tests.property.outcomes.strategies import ALL_CLAIMS, at

ASSESSED = ALL_CLAIMS[:6]  # the claims of the sets A and B: the claims of the inquiries of set C are only taught


@pytest.mark.invariant("OUT-I2", "integration")
def test_an_assessment_through_the_service_records_every_item_and_scores_it() -> None:
    async def scenario() -> None:
        world = World()
        await ready(world)
        world.go_to(PRE_DAY)
        ended = await sit(world, person(1), AssessmentKind.PRE, answers=lambda item: "right")
        assert ended.status is A.Status.ENDED and len(ended.responses) == len(ended.items) == 18 and oracles.j2(ended)
        assert [r.index for r in ended.responses] == list(range(18)) and all(m.text in A.ACKS for m in ended.moves if isinstance(m, A.Acknowledged))
        assert [s.score for s in ended.scores()] == [Fraction(1)] * 18 and not any(s.needs_review for s in ended.scores())
        # every line the tutor said was a question as `003` published it or one of the neutral acknowledgements (a test that gives no feedback)
        said = [m.text for m in ended.moves if isinstance(m, (A.Prompted, A.Repeated, A.Acknowledged))]
        assert set(said) <= {item.prompt for item in ended.items} | set(A.ACKS)
        # the store keeps the log from which the session is rebuilt
        stream = f"assessment:{person(1)}:{ended.session_id}"
        assert A.fold(world.store.peek(stream)) == ended

    run(scenario())


@pytest.mark.invariant("OUT-I2", "integration")
def test_the_tutor_says_the_same_to_a_learner_who_is_right_wrong_or_silent() -> None:
    """The same learner, in three worlds that differ only in how they answer: every word the tutor says is identical."""
    async def spoken(how: str) -> list[tuple[str, str | None]]:
        world = World()
        await ready(world)
        world.go_to(PRE_DAY)
        session = await sit(world, person(1), AssessmentKind.PRE, answers=lambda item: how)
        return [(type(m).__name__, getattr(m, "text", None)) for m in session.moves]

    right, wrong, silent = run(spoken("right")), run(spoken("wrong")), run(spoken("silence"))
    assert right == wrong == silent
    assert [text for name, text in right if name == "Acknowledged"] == [A.ack_text(i) for i in range(18)]


@pytest.mark.invariant("OUT-I2", "integration")
def test_the_items_are_the_protocols_claims_with_the_questions_it_asked_for_in_the_locked_order_of_the_learner_and_the_test() -> None:
    async def scenario() -> None:
        world = World()
        await ready(world)
        world.go_to(PRE_DAY)
        first = await world.assessment.begin(person(1), AssessmentKind.PRE)
        second = await world.assessment.begin(person(2), AssessmentKind.PRE)
        assert isinstance(first, A.AssessmentSession) and isinstance(second, A.AssessmentSession)
        assert sorted(first.items, key=repr) == sorted(second.items, key=repr)  # the same probes for every learner
        assert first.items != second.items  # in an order that is each learner's own
        locked = (await world.protocol.current()).locked_hash
        assert first.items == A.order_items(first.items, locked, 1, AssessmentKind.PRE)
        assert second.items == A.order_items(second.items, locked, 2, AssessmentKind.PRE)
        # a learner who stops can sit the test again, in the same order
        await world.assessment.withdraw(person(1), first.session_id)
        again = await world.assessment.begin(person(1), AssessmentKind.PRE)
        assert again.items == first.items and again.session_id != first.session_id

    run(scenario())


@pytest.mark.invariant("OUT-I2", "integration")
def test_a_test_asks_each_claim_of_the_two_sets_two_choice_questions_and_one_explain_question_whatever_else_003_offers() -> None:
    async def scenario() -> None:
        world = World()
        await ready(world)
        world.go_to(PRE_DAY)
        world.assets.choices, world.assets.explains = 3, 2  # `003` has more questions of each claim than the protocol asks for
        session = await world.assessment.begin(person(1), AssessmentKind.PRE)
        assert isinstance(session, A.AssessmentSession) and len(session.items) == 18
        per_claim = Counter((item.claim_key, item.format) for item in session.items)
        assert per_claim == {(claim, form): n for claim in ASSESSED for form, n in ((A.Format.CHOICE, 2), (A.Format.EXPLAIN, 1))}
        assert {item.question_id for item in session.items} == {f"{claim.claim_id}-{kind}{k}" for claim in ASSESSED
                                                                for kind, count in (("c", 2), ("e", 1)) for k in range(count)}
        for item in session.items:  # the question is said as `003` published it, about the claim it names, and its stem does not state the claim
            assert item.claim.inquiry.inquiry_id == item.claim_key.inquiry_id and not A.stem_leaks(item) and item.concealed
            assert not item.problems()

    run(scenario())


@pytest.mark.invariant("OUT-I2", "integration")
def test_an_explain_answer_is_scored_by_the_matcher_and_a_doubtful_one_is_flagged_for_a_reader_who_is_blind_to_condition() -> None:
    async def scenario() -> None:
        world = World()
        await ready(world)
        world.go_to(PRE_DAY)
        session = await world.assessment.begin(person(1), AssessmentKind.PRE)
        words = ["I would say first element and second element", "I would say first element and then I am not sure", "nothing like it at all",
                 "first element", "I think the Second Element, mostly", "I do not know"]
        said: list[str] = []
        for item in session.items:
            world.clock.advance(5)
            await world.assessment.prompt(person(1), session.session_id)
            if item.format is A.Format.EXPLAIN:
                said.append(words[len(said)])
                await world.assessment.respond(person(1), session.session_id, transcript=RedactedText(said[-1]))
            else:
                await world.assessment.respond(person(1), session.session_id, outcome=A.Outcome.REFUSED)
        ended = await world.assessment.end(person(1), session.session_id)
        scored = [s for s in ended.scores() if s.format is A.Format.EXPLAIN]
        half = Fraction(1, 2)
        assert len(said) == 6 and [(s.score, s.needs_review) for s in scored] == [
            (1, False),  # both elements, in words
            (half, False),  # the first only, said at length
            (0, True),  # no element found: the matcher may be wrong, so a person reads it
            (half, True),  # an element found, in too few words to be sure
            (half, False),  # case and punctuation do not matter
            (0, True)]
        recorded = {r.index: r for r in ended.responses}
        assert [recorded[s.index].found for s in scored] == [("e1", "e2"), ("e1",), (), ("e1",), ("e2",), ()]
        assert all(s.score == 0 and not s.needs_review for s in ended.scores() if s.format is A.Format.CHOICE)  # refused is wrong, and not doubtful

    run(scenario())


@pytest.mark.invariant("OUT-I2", "integration")
def test_the_assessment_is_refused_without_a_locked_protocol_an_enrollment_or_the_day() -> None:
    async def scenario() -> None:
        world = World()
        assert await world.assessment.begin(person(1), AssessmentKind.PRE) == Rejection(
            "protocol_not_locked", "an assessment is given under the locked protocol")
        await ready(world)
        world.go_to(PRE_DAY)
        assert await world.assessment.begin(person(9), AssessmentKind.PRE) == Rejection(
            "not_enrolled", "only an active learner of the pilot is assessed")
        assert (await world.assessment.begin("not an id", AssessmentKind.PRE)).code == "invalid_request"
        assert await world.assessment.begin(person(1), AssessmentKind.POST) == Rejection("outside_schedule", "this test is not given today")
        first = await world.assessment.begin(person(1), AssessmentKind.PRE)
        assert await world.assessment.begin(person(1), AssessmentKind.PRE) == Rejection("session_running", "a session of this test is open")
        await sit_rest(world, first)
        assert await world.assessment.begin(person(1), AssessmentKind.PRE) == Rejection("already_assessed", "the learner has this test already")
        world.go_to(at(days=8))  # day 8: teaching has started and the pre-test day is over
        assert await world.assessment.begin(person(2), AssessmentKind.PRE) == Rejection("outside_schedule", "this test is not given today")
        world.go_to(DELAYED_DAY)
        assert await world.assessment.begin(person(1), AssessmentKind.DELAYED) == Rejection(
            "window_not_open", "the delayed test is given in the delay window")

    run(scenario())


@pytest.mark.invariant("OUT-I2", "integration")
def test_a_closed_protocol_gives_no_assessment_even_on_the_days_that_the_schedule_names() -> None:
    """`Close` ends the protocol and releases the confinement (OUT-Q14: it is not a pause): the pre-test of an active learner on its day is refused as
    one without a lock is, because an assessment is given under the locked protocol."""
    async def scenario() -> None:
        world = World()
        await ready(world)
        world.go_to(PRE_DAY)
        assert (await world.protocol.close()).status is P.Status.CLOSED
        assert await world.assessment.begin(person(1), AssessmentKind.PRE) == Rejection(
            "protocol_not_locked", "an assessment is given under the locked protocol")

    run(scenario())


async def sit_rest(world: World, session: A.AssessmentSession) -> None:
    for _ in session.items:
        world.clock.advance(5)
        await world.assessment.prompt(session.learner_id, session.session_id)
        await world.assessment.respond(session.learner_id, session.session_id, outcome=A.Outcome.NO_RESPONSE)
    await world.assessment.end(session.learner_id, session.session_id)


@pytest.mark.invariant("OUT-I2", "integration")
def test_a_learner_who_stops_withdraws_the_session_and_nothing_is_scored() -> None:
    async def scenario() -> None:
        world = World()
        await ready(world)
        world.go_to(PRE_DAY)
        session = await world.assessment.begin(person(1), AssessmentKind.PRE)
        await world.assessment.prompt(person(1), session.session_id)
        repeated = await world.assessment.repeat(person(1), session.session_id)
        assert isinstance(repeated, A.Repeated) and repeated.text == session.items[0].prompt
        assert (await world.assessment.repeat(person(1), session.session_id)).code == "repeat_used"
        withdrawn = await world.assessment.withdraw(person(1), session.session_id)
        assert withdrawn.status is A.Status.WITHDRAWN and withdrawn.scores() == ()
        assert (await world.assessment.prompt(person(1), session.session_id)).code == "session_over"
        assert (await world.assessment.respond(person(1), session.session_id, outcome=A.Outcome.REFUSED)).code == "no_open_prompt"
        assert (await world.assessment.end(person(1), session.session_id)).code == "session_over"
        assert (await world.assessment.prompt(person(1), "id-missing")).code == "no_such_session"
        assert (await world.assessment.withdraw("not an id", "x")).code == "invalid_request"

    run(scenario())


def assessment_streams(world: World) -> list[str]:
    return [name for name in world.store.logs if name.startswith("assessment:")]


@pytest.mark.invariant("OUT-I2", "integration")
def test_questions_that_are_not_what_the_protocol_pinned_are_refused_with_a_typed_failure_and_nothing_is_written() -> None:
    async def scenario() -> None:
        world = World()
        await ready(world)
        world.go_to(PRE_DAY)
        first = ALL_CLAIMS[0]
        world.assets.drop = {first}  # a claim has no questions
        assert await world.assessment.begin(person(1), AssessmentKind.PRE) == Rejection(
            "assets_incomplete", "an assessed claim lacks the questions the protocol asks")
        world.assets.drop = set()
        world.assets.explains = 0  # a claim has no `explain` question
        assert (await world.assessment.begin(person(1), AssessmentKind.PRE)).code == "assets_incomplete"
        world.assets.explains, world.assets.choices = 1, 1  # and one `choice` question where two are asked
        assert (await world.assessment.begin(person(1), AssessmentKind.PRE)).code == "assets_incomplete"
        world.assets.choices = 2
        world.assets.version_shift = 1  # questions of another version than the one the protocol pinned
        assert await world.assessment.begin(person(1), AssessmentKind.PRE) == Rejection(
            "assets_version_mismatch", "a question is not of the inquiry version the protocol pinned")
        world.assets.version_shift = 0
        world.assets.extra_claim = True  # a question of a claim that the protocol does not assess
        assert await world.assessment.begin(person(1), AssessmentKind.PRE) == Rejection(
            "assets_wrong_set", "a question is of a claim that the protocol does not assess")
        world.assets.extra_claim = False
        world.assets.copy_lesson_question = True  # a question worded as a guiding question of a lesson
        assert await world.assessment.begin(person(1), AssessmentKind.PRE) == Rejection(
            "lesson_questions_in_assessment", "an assessment question is a guiding question of a lesson")
        world.assets.copy_lesson_question = False
        assert not assessment_streams(world)  # a refusal writes nothing
        assert isinstance(await world.assessment.begin(person(1), AssessmentKind.PRE), A.AssessmentSession)  # and the next try is a fresh one

    run(scenario())


@pytest.mark.invariant("OUT-I2", "integration")
def test_an_inquiry_that_is_not_published_or_a_stem_that_states_its_claim_refuses_the_session_before_it_begins() -> None:
    async def scenario() -> None:
        world = World()
        await ready(world)
        world.go_to(PRE_DAY)
        world.assets.unpublished = {"inq-a1"}
        assert await world.assessment.begin(person(1), AssessmentKind.PRE) == Rejection("assets_incomplete", "an assessed inquiry is not published")
        world.assets.unpublished = set()
        asked = world.assets.assessment_questions

        def leaking(refs):  # `003`'s question that says the claim's own term: the stem would give the answer away
            found = asked(refs)
            return [replace(found[0], text=fallback("Why is validity a property of arguments?")), *found[1:]]

        world.assets.assessment_questions = leaking
        assert await world.assessment.begin(person(1), AssessmentKind.PRE) == Rejection(
            "stem_leaks", "a question's stem states a concealed term of its own claim")

        def without_rubric(refs):  # an `explain` question that has no rubric cannot be scored
            return [replace(q, rubric=()) if q.format == "explain" else q for q in asked(refs)]

        world.assets.assessment_questions = without_rubric
        assert await world.assessment.begin(person(1), AssessmentKind.PRE) == Rejection(
            "item_malformed", "an item is not a well-formed choice or explain question")
        assert not assessment_streams(world)
        world.assets.assessment_questions = asked
        assert isinstance(await world.assessment.begin(person(1), AssessmentKind.PRE), A.AssessmentSession)

    run(scenario())


@pytest.mark.invariant("OUT-I2", "integration")
def test_a_call_for_a_malformed_learner_or_a_session_that_has_not_begun_is_a_typed_refusal() -> None:
    async def scenario() -> None:
        world = World()
        await ready(world)
        world.go_to(PRE_DAY)
        calls = {
            "prompt": lambda who, session: world.assessment.prompt(who, session),
            "repeat": lambda who, session: world.assessment.repeat(who, session),
            "respond": lambda who, session: world.assessment.respond(who, session, outcome=A.Outcome.REFUSED),
            "end": lambda who, session: world.assessment.end(who, session),
            "withdraw": lambda who, session: world.assessment.withdraw(who, session),
        }
        for name, call in calls.items():
            assert await call("not an id", "id-1") == Rejection("invalid_request", "the request is malformed"), name
            for session_id in ("id-missing", "not a session id"):  # a session is looked up by name, and no such name was ever begun
                assert await call(person(1), session_id) == Rejection("no_such_session", "the session has not begun"), (name, session_id)
        assert not assessment_streams(world)

    run(scenario())


@pytest.mark.invariant("OUT-I2", "integration")
def test_a_response_before_the_prompt_or_one_the_item_cannot_have_is_refused_and_writes_nothing() -> None:
    async def scenario() -> None:
        world = World()
        await ready(world)
        world.go_to(PRE_DAY)
        session = await world.assessment.begin(person(1), AssessmentKind.PRE)
        stream = f"assessment:{person(1)}:{session.session_id}"
        no_prompt = Rejection("no_open_prompt", "a response answers the item being asked")
        assert await world.assessment.respond(person(1), session.session_id, outcome=A.Outcome.REFUSED) == no_prompt  # nothing was asked yet
        await world.assessment.prompt(person(1), session.session_id)
        written = len(world.store.peek(stream))
        item = session.items[0]
        impossible = [{"choice_id": "not-one-of-the-options"}, {"transcript": RedactedText("a few words")}, {}] if item.format is A.Format.CHOICE \
            else [{"choice_id": "o0"}, {}]
        for response in impossible:  # an option the item does not offer, words for a choice item, an answer that is none
            assert await world.assessment.respond(person(1), session.session_id, **response) == Rejection(
                "response_does_not_fit", "the response is not one this item can have"), response
        assert len(world.store.peek(stream)) == written  # none of them was kept
        assert isinstance(await world.assessment.respond(person(1), session.session_id, outcome=A.Outcome.NO_RESPONSE), A.Acknowledged)

    run(scenario())


# --- the delayed test and OUT-I4 ----------------------------------------------------------------------------------------------


@pytest.mark.invariant("OUT-I4", "integration")
def test_the_delayed_test_runs_on_an_index_with_no_lesson_in_its_window_and_completes_the_enrollment() -> None:
    async def scenario() -> None:
        world = World()
        session = await delayed_ready(world)
        for index, _item in enumerate(session.items):
            world.clock.advance(10)
            prompted = await world.assessment.prompt(person(1), session.session_id)
            assert isinstance(prompted, A.Prompted) and prompted.index == index
            await world.assessment.respond(person(1), session.session_id, outcome=A.Outcome.NO_RESPONSE)
        ended = await world.assessment.end(person(1), session.session_id)
        assert ended.status is A.Status.ENDED and oracles.j4(ended, [])
        enrollment = (await world.register()).of(person(1))
        assert enrollment.status.value == "Completed" and await world.held_out.held_out(person(1)) == frozenset()  # released only afterwards

    run(scenario())


@pytest.mark.invariant("OUT-I4", "integration")
def test_the_delayed_test_of_a_learner_who_withdrew_meanwhile_neither_ends_nor_completes_the_enrollment() -> None:
    """All or nothing: the delayed test ends in the same transaction that completes the enrollment, and a withdrawn enrollment does not complete."""
    async def scenario() -> None:
        world = World()
        session = await delayed_ready(world)
        for _ in session.items:
            world.clock.advance(10)
            await world.assessment.prompt(person(1), session.session_id)
            await world.assessment.respond(person(1), session.session_id, outcome=A.Outcome.NO_RESPONSE)
        await world.enrollment.withdraw(person(1), "learner_stopped")
        assert await world.assessment.end(person(1), session.session_id) == Rejection("withdrawn", "the learner withdrew")
        kept = A.fold(world.store.peek(f"assessment:{person(1)}:{session.session_id}"))
        assert kept.status is A.Status.RUNNING and len(kept.responses) == len(kept.items)  # it stays as it was: running, fully answered
        assert (await world.register()).of(person(1)).status.value == "Withdrawn"
        assert (await world.assessment.withdraw(person(1), session.session_id)).status is A.Status.WITHDRAWN  # the learner can still stop it

    run(scenario())


@pytest.mark.invariant("OUT-I4", "integration")
def test_a_lesson_that_the_ledger_has_not_heard_of_still_postpones_the_item() -> None:
    """S3: the administration reads `001`'s own session index in its transaction, so a ledger that lags (here it is empty) hides nothing."""
    async def scenario() -> None:
        world = World()
        session = await delayed_ready(world)
        claim = session.items[0].claim_key
        now = world.clock.now()
        for closed_days_ago, due in ((6, False), (7, True)):
            world.tutoring.lessons[f"lesson-x{closed_days_ago}"] = Lesson(person(1), SessionFact(
                f"lesson-x{closed_days_ago}", frozenset({claim}), frozenset(), now - timedelta(days=9), now - timedelta(days=closed_days_ago)), (claim,))
            attempt = await world.assessment.prompt(person(1), session.session_id)
            assert isinstance(attempt, A.Prompted) is due, (closed_days_ago, attempt)
            if due:
                break
            del world.tutoring.lessons[f"lesson-x{closed_days_ago}"]
        assert (await world.assessment.prompt(person(1), session.session_id)).code == "prompt_not_due"  # the item that was given is answered first

    run(scenario())


@pytest.mark.invariant("OUT-I4", "integration")
def test_a_paused_lesson_that_has_the_claim_postpones_the_item_however_long_it_has_been_paused() -> None:
    async def scenario() -> None:
        world = World()
        session = await delayed_ready(world)
        claim = session.items[0].claim_key
        now = world.clock.now()
        world.tutoring.lessons["lesson-paused"] = Lesson(
            person(1), SessionFact("lesson-paused", frozenset({claim}), frozenset(), now - timedelta(days=30)), (claim,))
        refusal = await world.assessment.prompt(person(1), session.session_id)
        assert refusal == Rejection("delayed_item_too_soon", "the claim was exposed less than seven days ago")
        world.tutoring.close("lesson-paused")  # it resumes, finishes, and closes now: still not seven days
        assert (await world.assessment.prompt(person(1), session.session_id)).code == "delayed_item_too_soon"
        world.clock.advance(7 * 86400)
        assert isinstance(await world.assessment.prompt(person(1), session.session_id), A.Prompted)

    run(scenario())


@pytest.mark.invariant("OUT-I4", "integration")
def test_an_exposure_of_another_claim_does_not_postpone_the_item() -> None:
    """The spacing is per claim: a lesson that states a claim of the other set, an hour ago, leaves an item of this claim due."""
    async def scenario() -> None:
        world = World()
        session = await delayed_ready(world)
        claim = session.items[0].claim_key
        other = next(candidate for candidate in ALL_CLAIMS if candidate != claim)
        now = world.clock.now()
        world.tutoring.lessons["lesson-other"] = Lesson(
            person(1), SessionFact("lesson-other", frozenset({other}), frozenset(), now - timedelta(hours=2), now - timedelta(hours=1)), (other,))
        assert isinstance(await world.assessment.prompt(person(1), session.session_id), A.Prompted)
        assert (await world.assessment.respond(person(1), session.session_id, outcome=A.Outcome.NO_RESPONSE)).index == 0

    run(scenario())


@pytest.mark.invariant("OUT-I4", "integration")
def test_an_administration_and_a_lesson_start_for_the_same_learner_do_not_interleave() -> None:
    """The administration holds the learner's lock exclusively from its read of the index to its commit; a lesson's start, which reads the
    held-out set under the lock shared, waits for it, so no lesson can start between the read and the commit."""
    async def scenario() -> None:
        world = World()
        session = await delayed_ready(world)
        claim = session.items[0].claim_key
        order: list[str] = []
        original = world.tutoring.sessions

        async def slow_sessions(tx, learner_id, since):
            found = await original(tx, learner_id, since)
            order.append("administration read the index")
            await asyncio.sleep(0.05)  # a lesson tries to start meanwhile
            return found

        world.tutoring.sessions = slow_sessions

        async def lesson_start() -> None:
            await asyncio.sleep(0.01)
            order.append("lesson start begins")
            lesson = await world.assembler.start(person(1), [claim, ClaimKey("inq-x", "c9")])
            order.append("lesson start read the held-out set")
            assert claim not in lesson.planned  # concealed in the window, whoever was first

        async def administration() -> None:
            outcome = await world.assessment.prompt(person(1), session.session_id)
            order.append("administration committed")
            assert isinstance(outcome, A.Prompted)

        await asyncio.gather(administration(), lesson_start())
        assert order == ["administration read the index", "lesson start begins", "administration committed", "lesson start read the held-out set"]

    run(scenario())
