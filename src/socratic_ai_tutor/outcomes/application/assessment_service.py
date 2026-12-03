"""The assessment's backend: items from `003`'s assessment assets, the scripted session, scoring over ports (specs/008-outcomes FR-OUT-4,
OUT-D2, OUT-D10; invariants OUT-I2 and OUT-I4; T032).

The screens (`web/`) and the voice channel are not here: they call this service, which says what the tutor says next and records what the
child did. Each call is one transaction that holds the child's lock exclusively. A *delayed* item is prompted only on the exposure index
read in that very transaction: the ledger of the consumer, merged with `001`'s own session index for the last seven days, which wins
(OUT-I4 S3); nothing is given if the index cannot be read.

Items come from `curriculum.contracts` (`AssessmentPort` for the pictures and the expressive prompt, `CurriculumPort.items` for the word's
leak spec and lexeme) and are built from the protocol's locked word lists: two receptive sets per word (assessment pictures only,
CUR-D6) and one expressive description, in the locked order of this child and this test (`order_items`). What an asset lacks is a typed
`Rejection`, never a guess: a receptive prompt names the word in English (the lexeme of the published item); a Korean instruction line
is not in `AssessmentAssets` and is not built (spec.md, OUT-D21).
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from datetime import timedelta
from typing import cast

from socratic_ai_tutor.curriculum.contracts import AssessmentAssets, AssessmentPort, CurriculumPort, ItemRef, PublishedItem, UnknownItem
from socratic_ai_tutor.outcomes.domain import assessment as A
from socratic_ai_tutor.outcomes.domain import enrollment as E
from socratic_ai_tutor.outcomes.domain import protocol as P
from socratic_ai_tutor.outcomes.domain.exposure import Exposure
from socratic_ai_tutor.outcomes.domain.protocol import ProtocolContent
from socratic_ai_tutor.outcomes.domain.schedule import MIN_EXPOSURE_GAP_DAYS, AssessmentKind
from socratic_ai_tutor.shared.childdata import RedactedText
from socratic_ai_tutor.shared.clock import Clock
from socratic_ai_tutor.shared.ids import IdGenerator
from socratic_ai_tutor.shared.result import Rejection

from .ports import (
    PILOT_PROTOCOL_ID,
    PILOT_REGISTER_ID,
    ExpressiveMatcher,
    LessonIndex,
    OutcomesTransaction,
    OutcomesUnitOfWork,
    assessment_stream,
    protocol_stream,
    register_stream,
)

RECEPTIVE_PROMPT = "Which picture shows {word}?"  # draft wording: the child hears it, so `005` pre-approves it before use (TUT-P1)
ASSESSMENT_USAGE = "assessment"
INVALID = Rejection("invalid_request", "the request is malformed")


async def sessions_of(tx: OutcomesTransaction, child_id: str) -> list[A.AssessmentSession]:
    """The assessment sessions of one child, from their streams. A child id may hold a colon (`shared.ids`), so the streams that begin with
    `assessment:<child>:` can be another child's (`kid-a` and `kid-a:b`): a session counts only for the child it names."""
    found = []
    for stream in await tx.streams(f"assessment:{child_id}:"):
        session = A.fold(await tx.read(stream))
        if session is not None and session.child_id == child_id:
            found.append(session)
    return found


def build_items(content: ProtocolContent, entries: Sequence[AssessmentAssets],
                published: Mapping[str, PublishedItem]) -> tuple[A.Item, ...] | Rejection:
    """The probes of one test from the protocol's locked words and `003`'s assets: for each assessed word, `receptive_sets_per_word`
    four-picture sets and one expressive description. Anything missing or wrong is a typed refusal."""
    items: list[A.Item] = []
    for set_name, words in (("A", content.word_sets.a), ("B", content.word_sets.b)):
        for word in words:
            # `003` gives an entry for every published version of an item: the test is made of the version the protocol pinned, and only it
            named = [e for e in entries if e.item_ref.item_id == word.item_id]
            mine = [e for e in named if e.item_ref.version == word.version]
            known = published.get(word.item_id)
            if known is None or not named:
                return Rejection("assets_incomplete", "an assessed word lacks its published item or its picture sets")
            if not mine or known.ref.version != word.version:
                return Rejection("assets_version_mismatch", "the assets are not those of the version the protocol pinned")
            if len(mine) < content.receptive_sets_per_word:
                return Rejection("assets_incomplete", "an assessed word lacks its published item or its picture sets")
            if any(e.word_set != set_name for e in mine):
                return Rejection("assets_wrong_set", "an asset belongs to another word set than the protocol's")
            if any(picture.usage != ASSESSMENT_USAGE for e in mine for picture in e.choices):
                return Rejection("lesson_pictures_in_assessment", "an assessment uses assessment pictures only")
            described = next((e for e in mine if e.prompt is not None), None)
            if described is None or described.prompt is None:
                return Rejection("assets_incomplete", "an assessed word lacks its expressive description")
            for entry in mine[:content.receptive_sets_per_word]:
                items.append(A.Item(word, A.ItemType.RECEPTIVE, RECEPTIVE_PROMPT.format(word=known.leak_spec.lexeme),
                                    tuple(picture.asset_id for picture in entry.choices), entry.target_id))
            items.append(A.Item(word, A.ItemType.EXPRESSIVE, described.prompt, leak_spec=known.leak_spec))
    return tuple(items)


class AssessmentService:
    def __init__(self, uow: OutcomesUnitOfWork, assets: AssessmentPort, curriculum: CurriculumPort, lessons: LessonIndex,
                 matcher: ExpressiveMatcher, ids: IdGenerator, clock: Clock, *, protocol_id: str = PILOT_PROTOCOL_ID,
                 register_id: str = PILOT_REGISTER_ID) -> None:
        self._uow, self._assets, self._curriculum, self._lessons = uow, assets, curriculum, lessons
        self._matcher, self._ids, self._clock = matcher, ids, clock
        self._protocol_id, self._register_id = protocol_id, register_id

    async def _protocol(self, tx: OutcomesTransaction) -> P.ProtocolState | None:
        protocol = P.fold(await tx.read(protocol_stream(self._protocol_id)))
        return protocol if protocol is not None and protocol.status is P.Status.LOCKED else None

    async def begin(self, child_id: str, kind: AssessmentKind) -> A.AssessmentSession | Rejection:
        async with self._uow.begin() as tx:
            try:
                await tx.lock_child(child_id, exclusive=True)
            except ValueError:
                return INVALID
            protocol = await self._protocol(tx)
            enrollment = await tx.enrollment_of(child_id)
            if protocol is None or protocol.locked_hash is None:
                return Rejection("protocol_not_locked", "an assessment is given under the locked protocol")
            if enrollment is None or enrollment.status is not E.EnrollmentStatus.ACTIVE:
                return Rejection("not_enrolled", "only an active child of the pilot is assessed")
            now = self._clock.now()
            if not protocol.content.schedule.assessment_allowed(kind, now):
                return Rejection("outside_schedule", "this test is not given today")
            if kind is AssessmentKind.DELAYED and enrollment.window_opened_at is None:
                return Rejection("window_not_open", "the delayed test is given in the delay window")
            for earlier in await sessions_of(tx, child_id):
                if earlier.kind is kind and earlier.status is not A.Status.WITHDRAWN:
                    ended = earlier.status is A.Status.ENDED
                    return Rejection("already_assessed" if ended else "session_running",
                                     "the child has this test already" if ended else "a session of this test is open")
            refs = [ItemRef(word.item_id, word.version) for word in protocol.content.word_sets.assessed()]
            try:
                entries = [*self._assets.assessment_assets("A"), *self._assets.assessment_assets("B")]
                published = {item.ref.item_id: item for item in self._curriculum.items(refs)}
            except UnknownItem:
                return Rejection("assets_incomplete", "an assessed word is not published")
            built = build_items(protocol.content, entries, published)
            if isinstance(built, Rejection):
                return built
            session_id = self._ids.new()
            if ":" in session_id:  # a stream is `assessment:<child>:<session>`: a session id with a colon could name another child's stream
                return INVALID
            command = A.Begin(session_id, child_id, kind, A.order_items(built, protocol.locked_hash, enrollment.seq, kind), now)
            outcome = A.decide(None, command)
            if isinstance(outcome, Rejection):
                return outcome
            await tx.append(assessment_stream(child_id, session_id), outcome, child_id=child_id)
            return cast(A.AssessmentSession, A.fold(outcome))

    async def _load(self, tx: OutcomesTransaction, child_id: str, session_id: str) -> tuple[str, list[object], A.AssessmentSession | None]:
        stream = assessment_stream(child_id, session_id)
        log = list(await tx.read(stream))
        return stream, log, A.fold(cast(list[A.Event], log))

    async def _commit(self, tx: OutcomesTransaction, stream: str, child_id: str, command: A.Command,
                      state: A.AssessmentSession | None) -> tuple[A.Event, ...] | Rejection:
        outcome = A.decide(state, command)
        if isinstance(outcome, Rejection):
            return outcome
        await tx.append(stream, outcome, child_id=child_id)
        return outcome

    async def prompt(self, child_id: str, session_id: str) -> A.Prompted | Rejection:
        """The next thing to say: the item's prompt. A delayed item is given on the exposure index of this transaction (OUT-I4)."""
        async with self._uow.begin() as tx:
            try:
                await tx.lock_child(child_id, exclusive=True)
                stream, _log, state = await self._load(tx, child_id, session_id)
            except ValueError:
                return INVALID
            if state is None:
                return Rejection("no_such_session", "the session has not begun")
            now = self._clock.now()
            exposure = None
            if state.kind is AssessmentKind.DELAYED:
                since = now - timedelta(days=MIN_EXPOSURE_GAP_DAYS)
                exposure = Exposure.merged(await self._lessons.sessions(tx, child_id, since), (await tx.ledger(child_id)).sessions)
            outcome = await self._commit(tx, stream, child_id, A.Prompt(state.cursor, now, exposure), state)
            return outcome if isinstance(outcome, Rejection) else cast(A.Prompted, outcome[0])

    async def repeat(self, child_id: str, session_id: str) -> A.Repeated | Rejection:
        async with self._uow.begin() as tx:
            try:
                await tx.lock_child(child_id, exclusive=True)
                stream, _log, state = await self._load(tx, child_id, session_id)
            except ValueError:
                return INVALID
            if state is None:
                return Rejection("no_such_session", "the session has not begun")
            outcome = await self._commit(tx, stream, child_id, A.Repeat(state.cursor, self._clock.now()), state)
            return outcome if isinstance(outcome, Rejection) else cast(A.Repeated, outcome[0])

    async def respond(self, child_id: str, session_id: str, *, choice_id: str | None = None, transcript: RedactedText | None = None,
                      outcome: A.Outcome = A.Outcome.ANSWERED) -> A.Acknowledged | Rejection:
        """Record what the child did for the item being asked, and say the neutral acknowledgement, in one transaction. A receptive
        answer is a picture, an expressive one a transcript that the matcher grades; a child who refuses or says nothing has no answer."""
        async with self._uow.begin() as tx:
            try:
                await tx.lock_child(child_id, exclusive=True)
                stream, log, state = await self._load(tx, child_id, session_id)
            except ValueError:
                return INVALID
            if state is None:
                return Rejection("no_such_session", "the session has not begun")
            if state.status is not A.Status.RUNNING or state.cursor >= len(state.items):
                return Rejection("no_open_prompt", "a response answers the item being asked")
            item = state.items[state.cursor]
            grade = self._matcher.grade(transcript, item) if transcript is not None and item.item_type is A.ItemType.EXPRESSIVE else None
            response = A.Response(state.cursor, outcome, choice_id, transcript, grade)
            now = self._clock.now()
            recorded = A.decide(state, A.RecordResponse(response, now))
            if isinstance(recorded, Rejection):
                return recorded
            state = cast(A.AssessmentSession, A.fold([*cast(list[A.Event], log), *recorded]))
            said = cast(tuple[A.Event, ...], A.decide(state, A.Acknowledge(response.index, now)))  # follows the response just recorded
            await tx.append(stream, [*recorded, *said], child_id=child_id)
            return cast(A.Acknowledged, said[0])

    async def end(self, child_id: str, session_id: str) -> A.AssessmentSession | Rejection:
        """End the session once every item has a response; the end of the delayed test completes the enrollment (the held-out words are
        released only afterwards, OUT-P1 S1)."""
        async with self._uow.begin() as tx:
            try:
                await tx.lock_register()
                await tx.lock_child(child_id, exclusive=True)
                stream, log, state = await self._load(tx, child_id, session_id)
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
                outcome = E.decide(E.fold(register_log), E.Complete(child_id, now), cast(P.ProtocolState, protocol))
                if isinstance(outcome, Rejection):  # the delayed test ends only if the enrollment can complete: all or nothing
                    return outcome
                completed = outcome
            await tx.append(stream, ended, child_id=child_id)
            if completed:
                await tx.append(register_stream(self._register_id), completed)
            return cast(A.AssessmentSession, A.fold([*cast(list[A.Event], log), *ended]))

    async def withdraw(self, child_id: str, session_id: str, reason: str = "child_stopped") -> A.AssessmentSession | Rejection:
        """The child stops: the session is withdrawn, incomplete, never scored (the right to stop at any time, OUT-D8)."""
        async with self._uow.begin() as tx:
            try:
                await tx.lock_child(child_id, exclusive=True)
                stream, log, state = await self._load(tx, child_id, session_id)
                command = A.Withdraw(reason, self._clock.now())
            except ValueError:
                return INVALID
            if state is None:
                return Rejection("no_such_session", "the session has not begun")
            outcome = await self._commit(tx, stream, child_id, command, state)
            return outcome if isinstance(outcome, Rejection) else cast(A.AssessmentSession, A.fold([*cast(list[A.Event], log), *outcome]))
