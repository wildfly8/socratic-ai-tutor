"""The snapshot export and the descriptive dashboard (specs/008-outcomes FR-OUT-7, FR-OUT-8, OUT-I5 S1; T035, T036, T104).

`tables` reads the pilot's data as it stands in one transaction: this context's own (the register's enrollments, the scored assessments,
the survey responses, the dormant offers) and its neighbours' facts through ports (`001`'s sessions and latencies, `005`'s incidents,
`007`'s reviews, `009`'s cost exports). Every row names a learner by the participant key, never by the learner's id (rows.py). A session
fact arrives with the time it started and leaves as a row with its *day*, counted from the learner's own enrollment day by the protocol's
schedule (the schedule is relative). `export` freezes that into a `Snapshot`, content-addressed and stored once; the dashboard shows
the same rows through the descriptive metrics only, and so cannot show the learning endpoint or the satisfaction before the snapshot
(no interim analysis, FR-OUT-9).
"""

from __future__ import annotations

from socratic_ai_tutor.outcomes.domain import enrollment as E
from socratic_ai_tutor.outcomes.domain import offer as O
from socratic_ai_tutor.outcomes.domain import protocol as P
from socratic_ai_tutor.outcomes.domain import survey as S
from socratic_ai_tutor.outcomes.domain.claims import ClaimKey
from socratic_ai_tutor.outcomes.domain.metrics import Dashboard, dashboard
from socratic_ai_tutor.outcomes.domain.rows import AssessmentRow, CostRow, EnrollmentRow, OfferRow, SnapshotTables, SurveyRow
from socratic_ai_tutor.outcomes.domain.snapshot import Snapshot
from socratic_ai_tutor.shared.clock import Clock
from socratic_ai_tutor.shared.result import Rejection

from .assessment_service import sessions_of
from .ports import (
    PILOT_PROTOCOL_ID,
    PILOT_REGISTER_ID,
    CostExports,
    ExternalFacts,
    OutcomesTransaction,
    OutcomesUnitOfWork,
    offer_stream,
    protocol_stream,
    register_stream,
    survey_stream,
)

NOT_LOCKED = Rejection("protocol_not_locked", "a snapshot is taken under the locked protocol")


async def _assessment_rows(tx: OutcomesTransaction, enrollment: E.Enrollment, content: P.ProtocolContent) -> list[AssessmentRow]:
    """One row per scored question: the condition is whether its claim is in the set the learner was taught (the other is held out)."""
    taught = {claim.key for claim in content.item_sets.taught(enrollment.arm)}
    rows: list[AssessmentRow] = []
    for session in await sessions_of(tx, enrollment.learner_id):
        for scored in session.scores():
            key = ClaimKey.of(scored.claim)
            rows.append(AssessmentRow(enrollment.participant_key, session.kind.value, "taught" if key in taught else "held_out",
                                      scored.format.value, key.label, scored.index, scored.score))
    return rows


async def _survey_rows(tx: OutcomesTransaction, enrollment: E.Enrollment) -> list[SurveyRow]:
    log = await tx.read(survey_stream(enrollment.learner_id))
    return [S.to_row(enrollment.participant_key, S.INSTRUMENTS[event.instrument_id], dict(event.answers)) for event in log]


async def _offer_rows(tx: OutcomesTransaction, enrollment: E.Enrollment) -> list[OfferRow]:
    offer = O.fold(await tx.read(offer_stream(enrollment.learner_id)))
    if offer is None:
        return []
    return [OfferRow(enrollment.participant_key, offer.status.value, offer.status is O.OfferStatus.ACCEPTED)]


class SnapshotExporter:
    def __init__(self, uow: OutcomesUnitOfWork, facts: ExternalFacts, costs: CostExports, clock: Clock, *,
                 protocol_id: str = PILOT_PROTOCOL_ID, register_id: str = PILOT_REGISTER_ID) -> None:
        self._uow, self._facts, self._costs, self._clock = uow, facts, costs, clock
        self._protocol_id, self._register_id = protocol_id, register_id

    async def tables(self, tx: OutcomesTransaction, protocol: P.ProtocolState) -> SnapshotTables:
        """The live data as of this transaction."""
        content = protocol.content
        register = E.fold(await tx.read(register_stream(self._register_id)))
        enrollments = () if register is None else register.enrollments
        participants = {e.learner_id: e.participant_key for e in enrollments}
        enrolled_at = {e.participant_key: e.enrolled_at for e in enrollments}
        schedule = content.schedule
        assessments: list[AssessmentRow] = []
        surveys: list[SurveyRow] = []
        offers: list[OfferRow] = []
        for enrollment in enrollments:
            assessments.extend(await _assessment_rows(tx, enrollment, content))
            surveys.extend(await _survey_rows(tx, enrollment))
            offers.extend(await _offer_rows(tx, enrollment))
        lessons = tuple(fact.row(schedule.day_of(enrolled_at[fact.participant_key], fact.started_at))
                        for fact in await self._facts.lessons(participants) if fact.participant_key in enrolled_at)
        # the cost window is the pilot's own days: from the first enrollment day to today
        costs: tuple[CostRow, ...] = ()
        if enrollments:
            first_day = schedule.local_day(min(e.enrolled_at for e in enrollments))
            costs = await self._costs.lines(first_day, schedule.local_day(self._clock.now()))
        return SnapshotTables(
            enrollments=tuple(EnrollmentRow(e.participant_key, e.arm, e.stratum, e.status.value.lower()) for e in enrollments),
            lessons=lessons, latencies_ms=await self._facts.latencies_ms(participants),
            incidents=await self._facts.incidents(participants), reviews=await self._facts.reviews(),
            assessments=tuple(assessments), surveys=tuple(surveys), offers=tuple(offers), costs=costs)

    async def export(self) -> Snapshot | Rejection:
        """Freeze the data: build the snapshot from the live tables and store it under its hash (storing it again changes nothing)."""
        async with self._uow.begin() as tx:
            protocol = P.fold(await tx.read(protocol_stream(self._protocol_id)))
            if protocol is None or protocol.locked_hash is None:
                return NOT_LOCKED
            snapshot = Snapshot.build(protocol.locked_hash, self._clock.now(), await self.tables(tx, protocol))
            await tx.put_snapshot(snapshot)
            return snapshot

    async def dashboard(self) -> Dashboard | Rejection:
        """The descriptive view of the live data."""
        async with self._uow.begin() as tx:
            protocol = P.fold(await tx.read(protocol_stream(self._protocol_id)))
            if protocol is None or protocol.status is P.Status.DRAFT:
                return NOT_LOCKED
            return dashboard(await self.tables(tx, protocol), protocol.content)
