"""Learner surveys and the interview guide, as data and scoring (specs/008-outcomes FR-OUT-6, SC-OUT-6; T034, T105).

An instrument says which questions exist, of which kind and whether they are required; it holds no wording. The text that a learner
reads is an asset that the owner approves, so a question names its wording by a reference (`wording_ref`) and this repository carries no
learner-facing text (OUT-D20). The week-one survey asks about satisfaction and continuing; the end-of-pilot survey adds the
recommendation and whether the learner met the assessed topics elsewhere (the exposure sensitivity check, OUT-D11). The price questions of
the earlier protocol are withdrawn with the willingness-to-pay measures (OUT-D12, 2026-12-03): nothing here asks a learner about a price.

`validate` answers with problem codes that never quote an answer. `submit` is the survey log's one command: a learner submits an
instrument once (a repeat of the same answers is a no-op).
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from datetime import datetime
from enum import Enum

from socratic_ai_tutor.shared.result import Rejection

from .rows import SurveyRow

MAX_OPEN_ANSWER = 2000


class QType(Enum):
    LIKERT5 = "likert5"  # 1 to 5
    YES_NO = "yes_no"
    SCALE10 = "scale10"  # 0 to 10
    FLAG = "flag"  # yes or no, about the learner's exposure to the assessed topics elsewhere
    OPEN = "open"  # free text: kept with the response, never analysed, never in a snapshot


@dataclass(frozen=True)
class Question:
    qid: str
    qtype: QType
    wording_ref: str  # where the approved wording lives; the question has no text here
    required: bool = True


@dataclass(frozen=True)
class Instrument:
    instrument_id: str
    questions: tuple[Question, ...]


WEEK1 = Instrument("week1", (
    Question("satisfaction", QType.LIKERT5, "survey.week1.satisfaction"),
    Question("would_continue", QType.YES_NO, "survey.week1.would_continue"),
    Question("open_feedback", QType.OPEN, "survey.week1.open_feedback", required=False),
))

END = Instrument("end", (
    Question("satisfaction", QType.LIKERT5, "survey.end.satisfaction"),
    Question("would_continue", QType.YES_NO, "survey.end.would_continue"),
    Question("recommend", QType.SCALE10, "survey.end.recommend"),
    Question("outside_exposure", QType.FLAG, "survey.end.outside_exposure"),
    Question("open_feedback", QType.OPEN, "survey.end.open_feedback", required=False),
))

INSTRUMENTS = {instrument.instrument_id: instrument for instrument in (WEEK1, END)}

# The interview guide: ten learner interviews (FR-OUT-6); topics by key, wording elsewhere. There is no topic about a price.
LEARNER_INTERVIEW_TOPICS = (
    "first_impressions", "explaining_in_my_own_words", "fit_with_my_routine", "safety_and_trust", "what_i_understood",
    "topics_met_elsewhere", "what_to_change",
)


def _int(value: object) -> int | None:
    return value if isinstance(value, int) and not isinstance(value, bool) else None


def _bool(value: object) -> bool | None:
    return value if isinstance(value, bool) else None


def _valid(question: Question, answer: object) -> bool:
    if question.qtype is QType.LIKERT5:
        return isinstance(answer, int) and not isinstance(answer, bool) and 1 <= answer <= 5
    if question.qtype is QType.SCALE10:
        return isinstance(answer, int) and not isinstance(answer, bool) and 0 <= answer <= 10
    if question.qtype is QType.OPEN:
        return isinstance(answer, str) and len(answer) <= MAX_OPEN_ANSWER
    return isinstance(answer, bool)


def validate(instrument: Instrument, answers: Mapping[str, object]) -> tuple[str, ...]:
    """Why these answers are not a response to the instrument, as codes: a required question without an answer, an answer out of its
    range, a question the instrument does not have."""
    problems = []
    known = {question.qid for question in instrument.questions}
    if any(qid not in known for qid in answers):
        problems.append("unknown_question")
    for question in instrument.questions:
        if question.qid not in answers:
            if question.required:
                problems.append(f"{question.qid}:missing")
        elif not _valid(question, answers[question.qid]):
            problems.append(f"{question.qid}:invalid")
    return tuple(problems)


def to_row(participant_key: str, instrument: Instrument, answers: Mapping[str, object]) -> SurveyRow:
    """The analysis row of a valid response (the open answer stays with the response)."""
    return SurveyRow(participant_key, instrument.instrument_id, _int(answers.get("satisfaction")), _bool(answers.get("would_continue")),
                     _int(answers.get("recommend")), _bool(answers.get("outside_exposure")))


@dataclass(frozen=True)
class SurveySubmitted:
    instrument_id: str
    answers: tuple[tuple[str, object], ...]  # by question id
    at: datetime


def submit(
    log: tuple[SurveySubmitted, ...], instrument_id: str, answers: Mapping[str, object], at: datetime
) -> tuple[SurveySubmitted, ...] | Rejection:
    """The survey log's command: the events of a submission, none for a repeat of the same answers, or why it is refused."""
    instrument = INSTRUMENTS.get(instrument_id)
    if instrument is None:
        return Rejection("unknown_instrument", "there is no such survey")
    event = SurveySubmitted(instrument_id, tuple(sorted(answers.items())), at)
    earlier = next((e for e in log if e.instrument_id == instrument_id), None)
    if earlier is not None:
        return () if earlier.answers == event.answers else Rejection("already_submitted", "a survey is answered once")
    problems = validate(instrument, answers)
    if problems:
        return Rejection("answers_invalid", ",".join(problems))
    return (event,)
