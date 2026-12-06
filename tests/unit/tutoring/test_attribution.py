"""TUT-I3: one open question and response attribution: a reply is attributed to the question it answers, and only a reply to a
prompt of the open question can resolve it (specs/001-tutoring invariants.md; tasks.md T143, T113)."""

from __future__ import annotations

import pytest

from socratic_ai_tutor.shared.result import Rejection
from socratic_ai_tutor.tutoring.domain import (
    Label,
    MoveCommitted,
    MoveType,
    OutcomeKind,
    PhaseKind,
    QuestionResolved,
    Reading,
    ResponseRecorded,
    SessionResumed,
)
from tests.property.tutoring.factories import ERRS, SAYS, Lesson, two_claims_plan

pytestmark = pytest.mark.invariant("TUT-I3", "unit")

M = MoveType


def last(lesson: Lesson, kind: type):
    return next(e for e in reversed(lesson.log) if isinstance(e, kind))


def test_a_late_response_to_an_earlier_prompt_is_rejected() -> None:
    lesson = Lesson().to_question()
    asked = lesson.state.last_prompt.pid  # type: ignore[union-attr]
    lesson.must(lesson.hear(Label.UNCERTAIN))
    lesson.must(lesson.say(M.SCAFFOLD))  # a new prompt: the answer to the first is no longer awaited
    assert lesson.state.last_prompt.pid != asked  # type: ignore[union-attr]
    out = lesson.hear(Label.CLAIM, SAYS["c-validity"], pid=asked)
    assert isinstance(out, Rejection) and out.code == "wrong_prompt"
    assert lesson.state.phase.kind is PhaseKind.AWAIT_ANSWER


def test_a_response_to_a_prompt_that_was_never_made_is_rejected() -> None:
    lesson = Lesson().to_question()
    out = lesson.hear(Label.CLAIM, SAYS["c-validity"], pid="nothing")
    assert isinstance(out, Rejection) and out.code == "wrong_prompt"


def test_a_response_when_nothing_is_awaited_is_rejected() -> None:
    lesson = Lesson()
    out = lesson.hear(Label.CLAIM, pid="c0")  # before any prompt
    assert isinstance(out, Rejection) and out.code == "not_awaiting"
    lesson.to_question()
    lesson.must(lesson.hear(Label.UNCERTAIN))
    out = lesson.hear(Label.UNCERTAIN)  # the first reply is pending: the tutor has not moved
    assert isinstance(out, Rejection) and out.code == "not_awaiting"


def test_the_reply_to_the_question_carries_its_qid() -> None:
    lesson = Lesson().to_question()
    qid = lesson.state.q.qid  # type: ignore[union-attr]
    assert lesson.state.last_prompt.qid == qid  # type: ignore[union-attr]
    lesson.must(lesson.hear(Label.CLAIM, SAYS["c-validity"]))
    assert last(lesson, ResponseRecorded).qid == qid and last(lesson, ResponseRecorded).pid == qid


def test_the_reply_to_a_follow_up_is_attributed_to_its_question() -> None:
    lesson = Lesson().to_question()
    qid = lesson.state.q.qid  # type: ignore[union-attr]
    lesson.must(lesson.hear(Label.CLAIM, ERRS["c-validity"]))  # a known error: a follow-up is offered
    lesson.must(lesson.say(M.PROBE))
    probe = last(lesson, MoveCommitted)
    assert (probe.move, probe.qid, probe.pid) == (M.PROBE, qid, lesson.state.last_prompt.pid)  # type: ignore[union-attr]
    assert probe.pid != qid  # the follow-up is a prompt of its own
    lesson.must(lesson.hear(Label.CLAIM, SAYS["c-validity"]))
    assert (last(lesson, ResponseRecorded).qid, last(lesson, ResponseRecorded).pid) == (qid, probe.pid)
    lesson.must(lesson.say(M.ACKNOWLEDGE))
    resolved = last(lesson, QuestionResolved)
    assert (resolved.qid, resolved.outcome) == (qid, OutcomeKind.ARTICULATED)


@pytest.mark.parametrize("label,words,move", [
    (Label.UNCERTAIN, None, M.SCAFFOLD), (Label.CLAIM, ERRS["c-validity"], M.PROBE), (Label.CLAIM, ERRS["c-validity"], M.CHALLENGE),
    (Label.OFF_TOPIC, None, M.REDIRECT), (Label.SILENCE, None, M.RE_ENGAGE)])
def test_every_prompt_of_the_question_records_its_qid(label, words, move) -> None:
    lesson = Lesson().to_question()
    qid = lesson.state.q.qid  # type: ignore[union-attr]
    lesson.must(lesson.hear(label, *(() if words is None and label is not Label.SILENCE else (words,))))
    lesson.must(lesson.say(move))
    prompt = lesson.state.last_prompt
    assert prompt is not None and prompt.qid == qid and prompt.pid != qid and prompt.move is move
    assert (lesson.state.phase.kind, lesson.state.q.qid) == (PhaseKind.AWAIT_ANSWER, qid)  # type: ignore[union-attr]


def test_the_reply_to_a_check_in_is_recorded_without_a_qid_and_never_credited() -> None:
    lesson = Lesson().to_question()
    lesson.must(lesson.hear(Label.QUESTION))
    lesson.must(lesson.say(M.EXPLAIN))
    explained = last(lesson, QuestionResolved)
    assert explained.outcome is OutcomeKind.EXPLAINED
    check_in = lesson.state.last_prompt
    assert check_in is not None and check_in.qid is None and lesson.state.q is None
    lesson.must(lesson.hear(Label.CLAIM, SAYS["c-validity"], pid=check_in.pid))
    reply = last(lesson, ResponseRecorded)
    assert (reply.qid, reply.reading, reply.grade, reply.found) == (None, None, None, ())  # the words are read against no question
    lesson.must(lesson.say(M.ACKNOWLEDGE))
    acknowledged = last(lesson, MoveCommitted)
    assert acknowledged.move is M.ACKNOWLEDGE and acknowledged.qid is None
    assert [r.outcome for r in lesson.state.resolutions] == [OutcomeKind.EXPLAINED]  # nothing was credited
    assert lesson.state.articulated == frozenset()
    assert lesson.state.released == frozenset({explained.claim})


def test_at_most_one_question_is_open_and_a_second_ask_is_not_offered() -> None:
    lesson = Lesson().to_question()
    out = lesson.say(M.ASK)
    assert isinstance(out, Rejection) and out.code == "move_not_allowed"
    lesson.must(lesson.hear(Label.UNCERTAIN))
    out = lesson.say(M.ASK)
    assert isinstance(out, Rejection) and out.code == "move_not_allowed"


def test_a_new_question_is_named_by_its_own_ask() -> None:
    lesson = Lesson(plan=two_claims_plan())
    lesson.must(lesson.say(M.FRAME))
    lesson.must(lesson.say(M.ASK))
    first = lesson.state.q
    lesson.must(lesson.hear(Label.CLAIM, SAYS["c-validity"]))
    lesson.must(lesson.say(M.ACKNOWLEDGE))
    assert lesson.state.q is None
    lesson.must(lesson.say(M.ASK))
    second = lesson.state.q
    assert first is not None and second is not None and second.qid != first.qid and second.step == first.step + 1
    assert (second.ladder, second.redirects, second.follow, second.frus) == (0, 0, 0, 0)  # a question starts from level zero


def test_a_discarding_resume_returns_to_the_awaited_answer_of_the_open_question() -> None:
    lesson = Lesson().to_question()
    lesson.must(lesson.hear(Label.UNCERTAIN))
    lesson.must(lesson.pause())
    lesson.must(lesson.resume(gap_s=31))  # longer than the plan's 30 s
    assert last(lesson, SessionResumed).discard is True
    s = lesson.state
    assert (s.phase.kind, s.q is not None, s.last_response.stale) == (PhaseKind.AWAIT_ANSWER, True, True)  # type: ignore[union-attr]
    assert s.last_prompt.qid == s.q.qid  # type: ignore[union-attr]


def test_a_discarding_resume_after_the_reply_to_a_check_in_waits_for_no_answer() -> None:
    lesson = Lesson().to_question()
    lesson.must(lesson.hear(Label.QUESTION))
    lesson.must(lesson.say(M.EXPLAIN))
    lesson.must(lesson.hear(Label.CLAIM))
    lesson.must(lesson.resume(gap_s=300))
    s = lesson.state
    assert last(lesson, SessionResumed).discard is True
    assert (s.phase.kind, s.q, s.last_prompt.qid, s.last_response.stale) == (PhaseKind.AWAIT_OPEN, None, None, True)  # type: ignore[union-attr]


def test_a_short_gap_keeps_the_reply() -> None:
    lesson = Lesson().to_question()
    lesson.must(lesson.hear(Label.UNCERTAIN))
    lesson.must(lesson.resume(gap_s=30))  # the gap must be longer than 30 s
    s = lesson.state
    assert last(lesson, SessionResumed).discard is False
    assert (s.phase.kind, s.phase.label, s.last_response.stale) == (PhaseKind.RESPONDED, Label.UNCERTAIN, False)  # type: ignore[union-attr]


def test_the_welcome_re_asks_the_prompt_the_session_awaits_and_the_answer_goes_to_it() -> None:
    lesson = Lesson().to_question()
    qid = lesson.state.q.qid  # type: ignore[union-attr]
    lesson.must(lesson.resume())
    out = lesson.hear(Label.CLAIM, SAYS["c-validity"])
    assert isinstance(out, Rejection) and out.code == "reengage_pending"  # the tutor welcomes the learner back first
    lesson.must(lesson.say(M.RE_ENGAGE))
    welcome = lesson.state.last_prompt
    assert welcome is not None and welcome.qid == qid and welcome.move is M.RE_ENGAGE
    lesson.must(lesson.hear(Label.CLAIM, SAYS["c-validity"], pid=welcome.pid))
    assert last(lesson, ResponseRecorded).qid == qid and last(lesson, ResponseRecorded).reading is Reading.COVERS
    stale = lesson.hear(Label.CLAIM, pid=qid)
    assert isinstance(stale, Rejection)  # the first prompt is not the one awaited, and nothing is awaited now
