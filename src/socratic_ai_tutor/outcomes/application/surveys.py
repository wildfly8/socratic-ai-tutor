"""Learner surveys: the learner's responses, kept with their pilot record (specs/008-outcomes FR-OUT-6; T034, T105).

A response is accepted only from a learner who is in the pilot (active or completed) and whose consent still covers research (read under
the gate's share lock, FAM-P1), validated against the instrument, and kept once per instrument. The open answers stay with the response
and never reach a snapshot (`survey.to_row`). No instrument asks about a price (OUT-D12).
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import cast

from socratic_ai_tutor.outcomes.domain import enrollment as E
from socratic_ai_tutor.outcomes.domain import survey as S
from socratic_ai_tutor.shared.clock import Clock
from socratic_ai_tutor.shared.result import Rejection

from .ports import ChildGateReader, OutcomesUnitOfWork, consent_from_token, survey_stream

INVALID = Rejection("invalid_request", "the request is malformed")


class SurveyService:
    def __init__(self, uow: OutcomesUnitOfWork, gate: ChildGateReader, clock: Clock) -> None:
        self._uow, self._gate, self._clock = uow, gate, clock

    async def submit(self, child_id: str, instrument_id: str, answers: Mapping[str, object]) -> S.SurveySubmitted | Rejection:
        async with self._uow.begin() as tx:
            try:
                await tx.lock_child(child_id, exclusive=True)
            except ValueError:
                return INVALID
            enrollment = await tx.enrollment_of(child_id)
            if enrollment is None or enrollment.status is E.EnrollmentStatus.WITHDRAWN:
                return Rejection("not_enrolled", "only a learner of the pilot answers its surveys")
            if not consent_from_token(await self._gate.token(child_id)).covers_research():
                return Rejection("research_consent_missing", "consent with the core and research scopes is required")
            log = tuple(cast(list[S.SurveySubmitted], await tx.read(survey_stream(child_id))))
            outcome = S.submit(log, instrument_id, answers, self._clock.now())
            if isinstance(outcome, Rejection):
                return outcome
            await tx.append(survey_stream(child_id), outcome, child_id=child_id)
            return outcome[0] if outcome else next(e for e in log if e.instrument_id == instrument_id)
