"""The snapshot export and the descriptive dashboard (specs/008-outcomes FR-OUT-7, FR-OUT-8, OUT-I5 S1; T035, T036).

`tables` reads the pilot's data as it stands in one transaction: this context's own (the register's enrollments, the scored assessments,
the survey responses, the offers) and its neighbours' facts through ports (`001`'s lessons and latencies, `005`'s incidents, `007`'s
reviews, `009`'s cost exports). Every row names a child by the participant key, never by the child's id (rows.py). `export` freezes
that into a `Snapshot`, content-addressed and stored once; the dashboard shows the same rows through the descriptive metrics only,
and so cannot show the learning endpoint or willingness to pay before the snapshot (no interim analysis, FR-OUT-9).
"""

from __future__ import annotations

from arkacademy.outcomes.domain import assessment as A
from arkacademy.outcomes.domain import enrollment as E
from arkacademy.outcomes.domain import offer as O
from arkacademy.outcomes.domain import protocol as P
from arkacademy.outcomes.domain import survey as S
from arkacademy.outcomes.domain.metrics import Dashboard, dashboard
from arkacademy.outcomes.domain.rows import AssessmentRow, EnrollmentRow, OfferRow, SnapshotTables, SurveyRow
from arkacademy.outcomes.domain.snapshot import Snapshot
from arkacademy.shared.clock import Clock
from arkacademy.shared.result import Rejection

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
    taught = {word.item_id for word in content.word_sets.taught(enrollment.arm)}
    rows: list[AssessmentRow] = []
    for stream in await tx.streams(f"assessment:{enrollment.child_id}:"):
        session = A.fold(await tx.read(stream))
        if session is None:
            continue
        rows.extend(AssessmentRow(enrollment.participant_key, session.kind.value, "taught" if score.word.item_id in taught else "held_out",
                                  score.item_type.value, score.word.item_id, score.index, score.correct) for score in session.scores())
    return rows


async def _survey_rows(tx: OutcomesTransaction, enrollment: E.Enrollment) -> list[SurveyRow]:
    log = await tx.read(survey_stream(enrollment.child_id))
    return [S.to_row(enrollment.participant_key, S.INSTRUMENTS[event.instrument_id], dict(event.answers)) for event in log]


async def _offer_rows(tx: OutcomesTransaction, enrollment: E.Enrollment) -> list[OfferRow]:
    offer = O.fold(await tx.read(offer_stream(enrollment.child_id)))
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
        participants = {e.child_id: e.participant_key for e in enrollments}
        assessments: list[AssessmentRow] = []
        surveys: list[SurveyRow] = []
        offers: list[OfferRow] = []
        for enrollment in enrollments:
            assessments.extend(await _assessment_rows(tx, enrollment, content))
            surveys.extend(await _survey_rows(tx, enrollment))
            offers.extend(await _offer_rows(tx, enrollment))
        return SnapshotTables(
            enrollments=tuple(EnrollmentRow(e.participant_key, e.arm, e.stratum, e.status.value.lower()) for e in enrollments),
            lessons=await self._facts.lessons(participants), latencies_ms=await self._facts.latencies_ms(participants),
            incidents=await self._facts.incidents(participants), reviews=await self._facts.reviews(),
            assessments=tuple(assessments), surveys=tuple(surveys), offers=tuple(offers),
            costs=await self._costs.lines(content.schedule.teaching.start, content.schedule.delayed_post.end))

    async def export(self) -> Snapshot | Rejection:
        """Freeze the data: build the snapshot from the live tables and store it under its hash (storing it again changes nothing)."""
        async with self._uow.begin() as tx:
            protocol = P.fold(await tx.read(protocol_stream(self._protocol_id)))
            if protocol is None or protocol.status is P.Status.DRAFT or protocol.locked_hash is None:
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
