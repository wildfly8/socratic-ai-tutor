"""The assessment's backend: items from `003`'s assessment questions, the scripted session, scoring over ports (specs/008-outcomes FR-OUT-4,
OUT-D2, OUT-D10, OUT-D21, OUT-D29; invariants OUT-I2 and OUT-I4; T032, T102). The code still says `learner_id` where the learner's id
is meant.

The screens (`web/`) and the voice channel are not here: they call this service, which says what the tutor says next and records what the
learner did. Each call is one transaction that holds the learner's lock exclusively. A *delayed* item is prompted only on the exposure index
read in that very transaction: the ledger of the consumer, merged with `001`'s own session index for the last seven days, which wins
(OUT-I4 S3); nothing is given if the index cannot be read.

Items come from `curriculum.contracts`: `AssessmentPort.assessment_questions` for the protocol's pinned inquiries and
`CurriculumPort.inquiries` for the guiding questions of their lessons. A test is made of the questions of the claims that the protocol
froze in its sets A and B (`build_items`): for each claim, as many `choice` and `explain` questions as `questions_per_claim` asks, in the
locked order of this learner and this test (`order_items`). What `003` lacks or gets wrong is a typed `Rejection`, never a guess: a
question missing, of another version than the pinned one, of a claim that the protocol does not assess, or worded as a guiding question of
a lesson (`assets_incomplete`, `assets_version_mismatch`, `assets_wrong_set`, `lesson_questions_in_assessment`); a stem that states a
concealed term of its claim is refused by the aggregate (`stem_leaks`). The stem is said as `003` published it, with a verdict of its own;
no instruction line is built here (OUT-D21), so the acknowledgements stay the only lines of this context.
"""

from __future__ import annotations

from collections.abc import Sequence
from datetime import timedelta
from fractions import Fraction
from typing import cast

from socratic_ai_tutor.curriculum.contracts import AssessmentPort, AssessmentQuestion, CurriculumPort, UnknownInquiry
from socratic_ai_tutor.outcomes.domain import assessment as A
from socratic_ai_tutor.outcomes.domain import enrollment as E
from socratic_ai_tutor.outcomes.domain import protocol as P
from socratic_ai_tutor.outcomes.domain.claims import AssessedClaim, ClaimKey
from socratic_ai_tutor.outcomes.domain.exposure import Exposure
from socratic_ai_tutor.outcomes.domain.protocol import ProtocolContent
from socratic_ai_tutor.outcomes.domain.schedule import MIN_EXPOSURE_GAP_DAYS, AssessmentKind
from socratic_ai_tutor.shared.clock import Clock
from socratic_ai_tutor.shared.ids import IdGenerator
from socratic_ai_tutor.shared.learnerdata import RedactedText
from socratic_ai_tutor.shared.lexicon import normalize
from socratic_ai_tutor.shared.result import Rejection

from .ports import (
    PILOT_PROTOCOL_ID,
    PILOT_REGISTER_ID,
    LessonIndex,
    OutcomesTransaction,
    OutcomesUnitOfWork,
    RubricMatcher,
    assessment_stream,
    protocol_stream,
    register_stream,
)
from .refs import inquiry_pin, inquiry_ref

INVALID = Rejection("invalid_request", "the request is malformed")


async def sessions_of(tx: OutcomesTransaction, learner_id: str) -> list[A.AssessmentSession]:
    """The assessment sessions of one learner, from their streams. A learner id may hold a colon (`shared.ids`), so the streams that begin
    with `assessment:<learner>:` can be another learner's (`kid-a` and `kid-a:b`): a session counts only for the learner it names."""
    found = []
    for stream in await tx.streams(f"assessment:{learner_id}:"):
        session = A.fold(await tx.read(stream))
        if session is not None and session.learner_id == learner_id:
            found.append(session)
    return found


def _item(question: AssessmentQuestion, claim: AssessedClaim) -> A.Item:
    """One question as an item of the claim the protocol froze; the concealed terms are those of the protocol and of `003`."""
    concealed = tuple(dict.fromkeys((*claim.concealed, *question.concealed)))
    if question.format == "choice":
        options = tuple(A.Option(option.option_id, option.text.text, option.correct) for option in question.options)
        return A.Item(question.question_id, claim.ref, A.Format.CHOICE, question.text.text, options=options, concealed=concealed)
    rubric = tuple(A.Element(element.element_id, element.accepts) for element in question.rubric)
    return A.Item(question.question_id, claim.ref, A.Format.EXPLAIN, question.text.text, rubric=rubric, concealed=concealed)


def build_items(content: ProtocolContent, questions: Sequence[AssessmentQuestion],
                guiding: frozenset[str]) -> tuple[A.Item, ...] | Rejection:
    """The probes of one test from the protocol's frozen claims and `003`'s questions of the pinned inquiries: for each assessed claim of A
    and then of B, `questions_per_claim` questions of each format, in the port's order. `guiding` are the normalized texts of the guiding
    questions of the lessons of those inquiries. Anything missing or wrong is a typed refusal."""
    wanted = {claim.key: claim for claim in content.item_sets.assessed()}
    pinned = {claim.ref.inquiry for claim in wanted.values()}
    by_claim: dict[ClaimKey, list[AssessmentQuestion]] = {key: [] for key in wanted}
    for question in questions:
        if inquiry_pin(question.inquiry) not in pinned:  # another version, or another inquiry, than the one the protocol pinned
            return Rejection("assets_version_mismatch", "a question is not of the inquiry version the protocol pinned")
        key = ClaimKey(question.inquiry.inquiry_id, question.claim_id)
        if key not in by_claim:
            return Rejection("assets_wrong_set", "a question is of a claim that the protocol does not assess")
        by_claim[key].append(question)
    per = content.questions_per_claim
    items: list[A.Item] = []
    for claim in (*content.item_sets.a, *content.item_sets.b):
        mine = by_claim[claim.key]
        choices = [question for question in mine if question.format == "choice"][: per.choice]
        explains = [question for question in mine if question.format == "explain"][: per.explain]
        if len(choices) < per.choice or len(explains) < per.explain:
            return Rejection("assets_incomplete", "an assessed claim lacks the questions the protocol asks")
        if any(normalize(question.text.text) in guiding for question in (*choices, *explains)):
            return Rejection("lesson_questions_in_assessment", "an assessment question is a guiding question of a lesson")
        items.extend(_item(question, claim) for question in (*choices, *explains))
    return tuple(items)


class AssessmentService:
    def __init__(self, uow: OutcomesUnitOfWork, assets: AssessmentPort, curriculum: CurriculumPort, lessons: LessonIndex,
                 matcher: RubricMatcher, ids: IdGenerator, clock: Clock, *, protocol_id: str = PILOT_PROTOCOL_ID,
                 register_id: str = PILOT_REGISTER_ID) -> None:
        self._uow, self._assets, self._curriculum, self._lessons = uow, assets, curriculum, lessons
        self._matcher, self._ids, self._clock = matcher, ids, clock
        self._protocol_id, self._register_id = protocol_id, register_id

    async def _protocol(self, tx: OutcomesTransaction) -> P.ProtocolState | None:
        protocol = P.fold(await tx.read(protocol_stream(self._protocol_id)))
        return protocol if protocol is not None and protocol.status is P.Status.LOCKED else None

    async def begin(self, learner_id: str, kind: AssessmentKind) -> A.AssessmentSession | Rejection:
        async with self._uow.begin() as tx:
            try:
                await tx.lock_learner(learner_id, exclusive=True)
            except ValueError:
                return INVALID
            protocol = await self._protocol(tx)
            enrollment = await tx.enrollment_of(learner_id)
            if protocol is None or protocol.locked_hash is None:
                return Rejection("protocol_not_locked", "an assessment is given under the locked protocol")
            if enrollment is None or enrollment.status is not E.EnrollmentStatus.ACTIVE:
                return Rejection("not_enrolled", "only an active learner of the pilot is assessed")
            now = self._clock.now()
            if not protocol.content.schedule.assessment_allowed(kind, enrollment.enrolled_at, now):
                return Rejection("outside_schedule", "this test is not given today")
            if kind is AssessmentKind.DELAYED and enrollment.window_opened_at is None:
                return Rejection("window_not_open", "the delayed test is given in the delay window")
            for earlier in await sessions_of(tx, learner_id):
                if earlier.kind is kind and earlier.status is not A.Status.WITHDRAWN:
                    ended = earlier.status is A.Status.ENDED
                    return Rejection("already_assessed" if ended else "session_running",
                                     "the learner has this test already" if ended else "a session of this test is open")
            refs = [inquiry_ref(pin) for pin in dict.fromkeys(claim.ref.inquiry for claim in protocol.content.item_sets.assessed())]
            try:
                questions = self._assets.assessment_questions(refs)
                guiding = frozenset(normalize(question.text.text) for inquiry in self._curriculum.inquiries(refs)
                                    for question in inquiry.questions)
            except UnknownInquiry:
                return Rejection("assets_incomplete", "an assessed inquiry is not published")
            built = build_items(protocol.content, questions, guiding)
            if isinstance(built, Rejection):
                return built
            session_id = self._ids.new()
            if ":" in session_id:  # a stream is `assessment:<learner>:<session>`: a session id with a colon could name another stream
                return INVALID
            command = A.Begin(session_id, learner_id, kind, A.order_items(built, protocol.locked_hash, enrollment.seq, kind), now)
            outcome = A.decide(None, command)
            if isinstance(outcome, Rejection):
                return outcome
            await tx.append(assessment_stream(learner_id, session_id), outcome, learner_id=learner_id)
            return cast(A.AssessmentSession, A.fold(outcome))

    async def _load(
        self, tx: OutcomesTransaction, learner_id: str, session_id: str
    ) -> tuple[str, list[object], A.AssessmentSession | None]:
        stream = assessment_stream(learner_id, session_id)
        log = list(await tx.read(stream))
        return stream, log, A.fold(cast(list[A.Event], log))

    async def _commit(self, tx: OutcomesTransaction, stream: str, learner_id: str, command: A.Command,
                      state: A.AssessmentSession | None) -> tuple[A.Event, ...] | Rejection:
        outcome = A.decide(state, command)
        if isinstance(outcome, Rejection):
            return outcome
        await tx.append(stream, outcome, learner_id=learner_id)
        return outcome

    async def prompt(self, learner_id: str, session_id: str) -> A.Prompted | Rejection:
        """The next thing to say: the item's stem. A delayed item is given on the exposure index of this transaction (OUT-I4)."""
        async with self._uow.begin() as tx:
            try:
                await tx.lock_learner(learner_id, exclusive=True)
                stream, _log, state = await self._load(tx, learner_id, session_id)
            except ValueError:
                return INVALID
            if state is None:
                return Rejection("no_such_session", "the session has not begun")
            now = self._clock.now()
            exposure = None
            if state.kind is AssessmentKind.DELAYED:
                since = now - timedelta(days=MIN_EXPOSURE_GAP_DAYS)
                exposure = Exposure.merged(await self._lessons.sessions(tx, learner_id, since), (await tx.ledger(learner_id)).sessions)
            outcome = await self._commit(tx, stream, learner_id, A.Prompt(state.cursor, now, exposure), state)
            return outcome if isinstance(outcome, Rejection) else cast(A.Prompted, outcome[0])

    async def repeat(self, learner_id: str, session_id: str) -> A.Repeated | Rejection:
        async with self._uow.begin() as tx:
            try:
                await tx.lock_learner(learner_id, exclusive=True)
                stream, _log, state = await self._load(tx, learner_id, session_id)
            except ValueError:
                return INVALID
            if state is None:
                return Rejection("no_such_session", "the session has not begun")
            outcome = await self._commit(tx, stream, learner_id, A.Repeat(state.cursor, self._clock.now()), state)
            return outcome if isinstance(outcome, Rejection) else cast(A.Repeated, outcome[0])

    def _response(self, item: A.Item, index: int, outcome: A.Outcome, choice_id: str | None, transcript: RedactedText | None) -> A.Response:
        """What the learner did, with its score. A `choice` answer scores 1 if the option picked is the one that holds, an `explain` answer
        the share of the rubric that the matcher finds in the words. An answer that cannot be scored is built as it was given, with
        score 0, and the aggregate refuses it (`response_does_not_fit`)."""
        if outcome is not A.Outcome.ANSWERED:
            return A.Response(index, outcome, choice_id, transcript)
        if item.format is A.Format.CHOICE:
            option = next((o for o in item.options if o.option_id == choice_id), None)
            return A.Response(index, outcome, choice_id, transcript, score=Fraction(1 if option is not None and option.correct else 0))
        if transcript is None:
            return A.Response(index, outcome, choice_id, transcript)
        match = self._matcher.grade(transcript, item)
        return A.Response(index, outcome, choice_id, transcript, match.found, Fraction(len(match.found), len(item.rubric)), match.grade)

    async def respond(self, learner_id: str, session_id: str, *, choice_id: str | None = None, transcript: RedactedText | None = None,
                      outcome: A.Outcome = A.Outcome.ANSWERED) -> A.Acknowledged | Rejection:
        """Record what the learner did for the item being asked, and say the neutral acknowledgement, in one transaction. A `choice` answer
        is an option, an `explain` one the learner's words, which the matcher scores; a learner who refuses or says nothing has none."""
        async with self._uow.begin() as tx:
            try:
                await tx.lock_learner(learner_id, exclusive=True)
                stream, log, state = await self._load(tx, learner_id, session_id)
            except ValueError:
                return INVALID
            if state is None:
                return Rejection("no_such_session", "the session has not begun")
            if state.status is not A.Status.RUNNING or state.cursor >= len(state.items):
                return Rejection("no_open_prompt", "a response answers the item being asked")
            response = self._response(state.items[state.cursor], state.cursor, outcome, choice_id, transcript)
            now = self._clock.now()
            recorded = A.decide(state, A.RecordResponse(response, now))
            if isinstance(recorded, Rejection):
                return recorded
            state = cast(A.AssessmentSession, A.fold([*cast(list[A.Event], log), *recorded]))
            said = cast(tuple[A.Event, ...], A.decide(state, A.Acknowledge(response.index, now)))  # follows the response just recorded
            await tx.append(stream, [*recorded, *said], learner_id=learner_id)
            return cast(A.Acknowledged, said[0])

    async def end(self, learner_id: str, session_id: str) -> A.AssessmentSession | Rejection:
        """End the session once every item has a response; the end of the delayed test completes the enrollment (the held-out claims are
        released only afterwards, OUT-P1 S1)."""
        async with self._uow.begin() as tx:
            try:
                await tx.lock_register()
                await tx.lock_learner(learner_id, exclusive=True)
                stream, log, state = await self._load(tx, learner_id, session_id)
            except ValueError:
                return INVALID
            if state is None:
                return Rejection("no_such_session", "the session has not begun")
            now = self._clock.now()
            ended = A.decide(state, A.End(now))
            if isinstance(ended, Rejection):
                return ended
            completed: tuple[E.Event, ...] = ()
            if state.kind is AssessmentKind.DELAYED:
                protocol = await self._protocol(tx)
                register_log = list(await tx.read(register_stream(self._register_id)))
                outcome = E.decide(E.fold(register_log), E.Complete(learner_id, now), cast(P.ProtocolState, protocol))
                if isinstance(outcome, Rejection):  # the delayed test ends only if the enrollment can complete: all or nothing
                    return outcome
                completed = outcome
            await tx.append(stream, ended, learner_id=learner_id)
            if completed:
                await tx.append(register_stream(self._register_id), completed)
            return cast(A.AssessmentSession, A.fold([*cast(list[A.Event], log), *ended]))

    async def withdraw(self, learner_id: str, session_id: str, reason: str = "learner_stopped") -> A.AssessmentSession | Rejection:
        """The learner stops: the session is withdrawn, incomplete, never scored (the right to stop at any time, OUT-D8)."""
        async with self._uow.begin() as tx:
            try:
                await tx.lock_learner(learner_id, exclusive=True)
                stream, log, state = await self._load(tx, learner_id, session_id)
                command = A.Withdraw(reason, self._clock.now())
            except ValueError:
                return INVALID
            if state is None:
                return Rejection("no_such_session", "the session has not begun")
            outcome = await self._commit(tx, stream, learner_id, command, state)
            return outcome if isinstance(outcome, Rejection) else cast(A.AssessmentSession, A.fold([*cast(list[A.Event], log), *outcome]))
