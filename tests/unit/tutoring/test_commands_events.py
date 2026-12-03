"""Commands and events (data-model §4): what they refuse when they are made, and that no word of the lesson shows in a `repr`."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

import pytest

from socratic_ai_tutor.shared.childdata import RedactedText, Transcript
from socratic_ai_tutor.tutoring.domain import (
    Classification,
    CommitMove,
    EndReason,
    EndSession,
    Grade,
    MoveCommitted,
    MoveMeta,
    MoveType,
    ObjectiveId,
    OutcomeKind,
    PauseReason,
    PauseSession,
    QuestionResolved,
    RecordResponse,
    ResponseMeta,
    ResponseRecorded,
    ResumeSession,
    SessionClosed,
    SessionPaused,
    SessionResumed,
    SessionStarted,
    StartSession,
    Status,
    StepKind,
)
from socratic_ai_tutor.tutoring.domain.commands import COMMANDS, Command
from socratic_ai_tutor.tutoring.domain.events import EVENT_TYPES, Event
from tests.property.tutoring.factories import CONSENT_EPOCH, LEARNER, NEUTRAL, PLAN_REF, SESSION, at, brave_plan, oid, verdict

NOW = at(5)
V = verdict(NEUTRAL)
PLAN = brave_plan()


def refuses(message: str, make, *args, **kwargs) -> None:
    with pytest.raises(ValueError, match=f"^{message}$"):
        make(*args, **kwargs)


# --- the common fields --------------------------------------------------------------------------------------------------------


@pytest.mark.parametrize("cmd_id,epoch,now,message", [
    ("", 1, NOW, "a command id is a short identifier"), ("a b", 1, NOW, "a command id is a short identifier"),
    (7, 1, NOW, "a command id is a short identifier"),
    ("c", 0, NOW, "an epoch is a whole number from 1"), ("c", True, NOW, "an epoch is a whole number from 1"),
    ("c", 1.0, NOW, "an epoch is a whole number from 1"),
    ("c", 1, datetime(2027, 1, 1), "a command's time is a UTC time"),
    ("c", 1, datetime(2027, 1, 1, tzinfo=timezone(timedelta(hours=9))), "a command's time is a UTC time"),
    ("c", 1, "now", "a command's time is a UTC time")])
def test_every_command_has_an_id_an_epoch_and_a_utc_time(cmd_id, epoch, now, message) -> None:
    refuses(message, PauseSession, cmd_id, epoch, now, PauseReason.NO_RESPONSE)


def test_the_commands() -> None:
    assert [c.__name__ for c in COMMANDS] == ["StartSession", "RecordResponse", "CommitMove", "PauseSession", "ResumeSession",
                                              "EndSession"]
    assert Command("c", 1, NOW).epoch == 1


def test_start_session() -> None:
    c = StartSession("c0", 1, NOW, SESSION, LEARNER, PLAN_REF, PLAN, CONSENT_EPOCH)
    assert (c.session_id, c.learner_id, c.plan_ref, c.plan, c.consent_epoch_at_start) == (SESSION, LEARNER, PLAN_REF, PLAN, 3)
    assert StartSession("c0", 1, NOW, SESSION, LEARNER, PLAN_REF, PLAN, 0).consent_epoch_at_start == 0
    assert "Fallback" not in repr(c) and "SessionPlan" not in repr(c)


@pytest.mark.parametrize("fields,message", [
    (("", LEARNER, PLAN_REF, PLAN, 1), "a session id is a short identifier"),
    ((SESSION, "", PLAN_REF, PLAN, 1), "a learner id is a short identifier"),
    ((SESSION, LEARNER, "plan", PLAN, 1), "a session starts on a plan and its reference"),
    ((SESSION, LEARNER, PLAN_REF, "plan", 1), "a session starts on a plan and its reference"),
    ((SESSION, LEARNER, PLAN_REF, PLAN, -1), "a consent epoch is a whole number from 0"),
    ((SESSION, LEARNER, PLAN_REF, PLAN, True), "a consent epoch is a whole number from 0"),
    ((SESSION, LEARNER, PLAN_REF, PLAN, None), "a consent epoch is a whole number from 0")])
def test_start_session_refuses_what_it_cannot_start(fields, message) -> None:
    refuses(message, StartSession, "c0", 1, NOW, *fields)


def test_record_response() -> None:
    text = RedactedText("a synthetic answer")
    c = RecordResponse("c1", 1, NOW, "c0", text, Classification.CORRECT, Grade.DOUBTFUL)
    assert (c.pid, c.text, c.classification, c.grade, c.meta) == ("c0", text, Classification.CORRECT, Grade.DOUBTFUL, ResponseMeta())
    assert RecordResponse("c1", 1, NOW, "c0", None, Classification.SILENCE).grade is None
    assert "synthetic" not in repr(c)


def test_a_malformed_grade_is_for_decide_not_for_the_constructor() -> None:
    assert RecordResponse("c1", 1, NOW, "c0", None, Classification.CORRECT, None).grade is None
    assert RecordResponse("c1", 1, NOW, "c0", None, Classification.PARTIAL, Grade.CONFIDENT).grade is Grade.CONFIDENT


@pytest.mark.parametrize("fields,message", [
    (("", None, Classification.SILENCE), "a prompt id is a short identifier"),
    (("c0", "text", Classification.SILENCE), "the child's words are redacted text"),
    (("c0", Transcript("raw"), Classification.SILENCE), "the child's words are redacted text"),
    (("c0", None, "Silence"), "a response has a classification and, if correct, a grade"),
    (("c0", None, Classification.CORRECT, "Confident"), "a response has a classification and, if correct, a grade"),
    (("c0", None, Classification.SILENCE, None, "meta"), "response meta is ResponseMeta")])
def test_record_response_refuses_what_it_cannot_read(fields, message) -> None:
    refuses(message, RecordResponse, "c1", 1, NOW, *fields)


def test_commit_move() -> None:
    c = CommitMove("c2", 1, NOW, MoveType.HINT, NEUTRAL, V, ["p-old", "p-older"], MoveMeta("model-x", 2, 700))
    assert (c.move, c.text, c.verdict, c.meta.realizer) == (MoveType.HINT, NEUTRAL, V, "model-x")
    assert c.revoked_policies == frozenset({"p-old", "p-older"}) and CommitMove("c", 1, NOW, MoveType.ASK, "t", None).verdict is None
    assert NEUTRAL not in repr(c)


@pytest.mark.parametrize("fields,message", [
    (("Hint", NEUTRAL, V), "a move has a type and a text"), ((MoveType.HINT, "", V), "a move has a type and a text"),
    ((MoveType.HINT, "  ", V), "a move has a type and a text"), ((MoveType.HINT, None, V), "a move has a type and a text"),
    ((MoveType.HINT, NEUTRAL, "verdict"), "a verdict is a VerdictRef"),
    ((MoveType.HINT, NEUTRAL, V, [1]), "revoked policies are policy versions"),
    ((MoveType.HINT, NEUTRAL, V, [], "meta"), "revoked policies are policy versions")])
def test_commit_move_refuses_what_it_cannot_say(fields, message) -> None:
    refuses(message, CommitMove, "c2", 1, NOW, *fields)


def test_pause_resume_and_end() -> None:
    assert PauseSession("c", 1, NOW, PauseReason.GUARDIAN_PAUSED).reason is PauseReason.GUARDIAN_PAUSED
    r = ResumeSession("c", 2, NOW, "conn-1", 0)
    assert (r.connection_id, r.gap_s) == ("conn-1", 0) and EndSession("c", 1, NOW, EndReason.SAFETY).reason is EndReason.SAFETY
    refuses("a pause has a reason", PauseSession, "c", 1, NOW, "Disconnected")
    refuses("an end has a reason", EndSession, "c", 1, NOW, "Abandoned")
    refuses("a connection id is a short identifier", ResumeSession, "c", 2, NOW, "", 0)
    refuses("a gap is a whole number from 0", ResumeSession, "c", 2, NOW, "conn", -1)
    refuses("a gap is a whole number from 0", ResumeSession, "c", 2, NOW, "conn", 1.5)
    refuses("a gap is a whole number from 0", ResumeSession, "c", 2, NOW, "conn", True)


# --- the metadata -------------------------------------------------------------------------------------------------------------


def test_response_meta() -> None:
    m = ResponseMeta(0.9, 1, "wide", "haiku", True, "verdict-1", "distress")
    assert (m.asr_confidence, m.matcher_score, m.matcher_band, m.classifier_model, m.stop_floor) == (0.9, 1, "wide", "haiku", True)
    assert (m.input_verdict_ref, m.category) == ("verdict-1", "distress") and ResponseMeta().stop_floor is None


@pytest.mark.parametrize("fields,message", [
    ({"asr_confidence": float("nan")}, "a score is a finite number"), ({"matcher_score": float("inf")}, "a score is a finite number"),
    ({"asr_confidence": True}, "a score is a finite number"), ({"matcher_score": "0.5"}, "a score is a finite number"),
    ({"matcher_band": ""}, "matcher_band is a non-empty text"), ({"classifier_model": 3}, "classifier_model is a non-empty text"),
    ({"category": ""}, "category is a non-empty text"), ({"stop_floor": 1}, "stop_floor is true or false"),
    ({"input_verdict_ref": "a b"}, "an input verdict reference is a short identifier")])
def test_response_meta_refuses_what_it_cannot_carry(fields, message) -> None:
    refuses(message, ResponseMeta, **fields)


def test_move_meta() -> None:
    assert MoveMeta() == MoveMeta("fallback", 1, 0) and MoveMeta("model", 3, 12).attempts == 3
    refuses("a realizer is a model id or fallback", MoveMeta, "")
    refuses("a realizer is a model id or fallback", MoveMeta, None)
    refuses("attempts is a whole number from 1", MoveMeta, "m", 0)
    refuses("latency is a whole number from 0", MoveMeta, "m", 1, -1)
    refuses("latency is a whole number from 0", MoveMeta, "m", 1, 0.5)


# --- the events ---------------------------------------------------------------------------------------------------------------


def test_the_events_and_their_wire_names() -> None:
    assert [e.type_ref for e in EVENT_TYPES] == ["SessionStarted@v1", "ResponseRecorded@v1", "MoveCommitted@v1", "QuestionResolved@v1",
                                                 "SessionPaused@v1", "SessionResumed@v1", "SessionClosed@v1"]
    assert Event.type_ref == ""


@pytest.mark.parametrize("cmd_id,when,message", [("", NOW, "a command id is a short identifier"), ("c", datetime(2027, 1, 1),
                                                                                                  "an event's time is a UTC time")])
def test_an_event_has_the_id_and_the_time_of_its_command(cmd_id, when, message) -> None:
    refuses(message, SessionPaused, cmd_id, when, PauseReason.DISCONNECTED)


def test_session_started() -> None:
    e = SessionStarted("c0", NOW, SESSION, LEARNER, PLAN_REF, PLAN, 4)
    assert (e.consent_epoch_at_start, e.epoch) == (4, 1) and "SessionPlan" not in repr(e)
    for fields, message in [(("", LEARNER, PLAN_REF, PLAN, 4), "a session id is a short identifier"),
                            ((SESSION, "", PLAN_REF, PLAN, 4), "a learner id is a short identifier"),
                            ((SESSION, LEARNER, None, PLAN, 4), "a session starts on a plan and its reference"),
                            ((SESSION, LEARNER, PLAN_REF, None, 4), "a session starts on a plan and its reference"),
                            ((SESSION, LEARNER, PLAN_REF, PLAN, -1), "a consent epoch is a whole number from 0"),
                            ((SESSION, LEARNER, PLAN_REF, PLAN, 4, 0), "an epoch is a whole number from 1")]:
        refuses(message, SessionStarted, "c0", NOW, *fields)


def test_response_recorded() -> None:
    text = RedactedText("a synthetic answer")
    e = ResponseRecorded("c1", NOW, "c0", "q1", text, Classification.CORRECT, Grade.CONFIDENT)
    assert (e.pid, e.qid, e.text, e.grade) == ("c0", "q1", text, Grade.CONFIDENT) and "synthetic" not in repr(e)
    assert ResponseRecorded("c1", NOW, "c0", None, None, Classification.SILENCE).qid is None
    for fields, message in [(("", None, None, Classification.SILENCE), "a prompt id is a short identifier"),
                            (("c0", "", None, Classification.SILENCE), "a question id is a short identifier"),
                            (("c0", None, "text", Classification.SILENCE), "the child's words are redacted text"),
                            (("c0", None, None, "Silence"), "a response has a classification and, if correct, a grade"),
                            (("c0", None, None, Classification.CORRECT, "Confident"), "a response has a classification and, if correct, a grade"),
                            (("c0", None, None, Classification.SILENCE, None, "meta"), "response meta is ResponseMeta")]:
        refuses(message, ResponseRecorded, "c1", NOW, *fields)


def test_move_committed() -> None:
    e = MoveCommitted("c2", NOW, MoveType.HINT, NEUTRAL, V, [MoveType.HINT], "next_hint", "c2", "c1", 1, None, 0)
    assert e.envelope == (MoveType.HINT,) and (e.hint_after, e.redirects_after, e.frus_after) == (1, None, 0)
    assert NEUTRAL not in repr(e) and (e.pid, e.qid, e.meta) == ("c2", "c1", MoveMeta())
    base = ("c2", NOW)
    for fields, message in [(("Hint", NEUTRAL, V, (), "r"), "a move has a type and a text"),
                            ((MoveType.HINT, " ", V, (), "r"), "a move has a type and a text"),
                            ((MoveType.HINT, NEUTRAL, "v", (), "r"), "a move has a verdict and meta"),
                            ((MoveType.HINT, NEUTRAL, V, ("Hint",), "r"), "a move records its envelope and the policy's reason"),
                            ((MoveType.HINT, NEUTRAL, V, (), ""), "a move records its envelope and the policy's reason"),
                            ((MoveType.HINT, NEUTRAL, V, (), "r", ""), "a prompt id is a short identifier"),
                            ((MoveType.HINT, NEUTRAL, V, (), "r", None, ""), "a prompt id is a short identifier"),
                            ((MoveType.HINT, NEUTRAL, V, (), "r", None, None, -1), "a counter is a whole number from 0"),
                            ((MoveType.HINT, NEUTRAL, V, (), "r", None, None, None, -1), "a counter is a whole number from 0"),
                            ((MoveType.HINT, NEUTRAL, V, (), "r", None, None, None, None, -1), "a counter is a whole number from 0"),
                            ((MoveType.HINT, NEUTRAL, V, (), "r", None, None, None, None, None, "meta"), "a move has a verdict and meta")]:
        refuses(message, MoveCommitted, *base, *fields)


def test_question_resolved() -> None:
    e = QuestionResolved("c3", NOW, "q1", oid("w-brave"), StepKind.CHECK, 3, OutcomeKind.CORRECT, 0, 1, Grade.DOUBTFUL)
    assert (e.o, e.kind, e.step, e.outcome, e.hint, e.frus, e.grade) == (oid("w-brave"), StepKind.CHECK, 3, OutcomeKind.CORRECT, 0, 1,
                                                                        Grade.DOUBTFUL)
    base = ("c3", NOW)
    for fields, message in [(("", oid("w"), StepKind.CHECK, 1, OutcomeKind.CORRECT, 0, 0), "a question id is a short identifier"),
                            (("q", "w", StepKind.CHECK, 1, OutcomeKind.CORRECT, 0, 0), "a question is about an objective, in an Elicit or a Check"),
                            (("q", oid("w"), StepKind.NARRATE, 1, OutcomeKind.CORRECT, 0, 0), "a question is about an objective, in an Elicit or a Check"),
                            (("q", oid("w"), StepKind.CHECK, -1, OutcomeKind.CORRECT, 0, 0), "a step is a whole number from 0"),
                            (("q", oid("w"), StepKind.CHECK, 1, "Correct", 0, 0), "a question has an outcome and, if correct, a grade"),
                            (("q", oid("w"), StepKind.CHECK, 1, OutcomeKind.CORRECT, 0, 0, "Confident"), "a question has an outcome and, if correct, a grade"),
                            (("q", oid("w"), StepKind.CHECK, 1, OutcomeKind.CORRECT, -1, 0), "a hint level is a whole number from 0"),
                            (("q", oid("w"), StepKind.CHECK, 1, OutcomeKind.CORRECT, 0, -1), "a frustration count is a whole number from 0")]:
        refuses(message, QuestionResolved, *base, *fields)


def test_pause_resume_and_close_events() -> None:
    assert SessionPaused("c", NOW, PauseReason.NO_RESPONSE).reason is PauseReason.NO_RESPONSE
    refuses("a pause has a reason", SessionPaused, "c", NOW, "NoResponse")
    r = SessionResumed("c", NOW, 2, 31, True, "conn-1")
    assert (r.epoch, r.gap_s, r.discard, r.connection_id) == (2, 31, True, "conn-1")
    refuses("an epoch is a whole number from 1", SessionResumed, "c", NOW, 0, 1, False, "conn")
    refuses("a gap is a whole number from 0", SessionResumed, "c", NOW, 2, -1, False, "conn")
    refuses("a resume says whether it discarded, and for which connection", SessionResumed, "c", NOW, 2, 1, 1, "conn")
    refuses("a resume says whether it discarded, and for which connection", SessionResumed, "c", NOW, 2, 1, False, "")
    done = SessionClosed("c", NOW, Status.COMPLETED, None, 600)
    ended = SessionClosed("c", NOW, Status.ENDED, EndReason.TIME_BUDGET, 0)
    assert (done.reason, done.active_s, ended.reason) == (None, 600, EndReason.TIME_BUDGET)
    for status, reason in [(Status.ACTIVE, None), (Status.PAUSED, EndReason.SAFETY), (Status.COMPLETED, EndReason.SAFETY),
                           (Status.ENDED, None)]:
        refuses("a lesson completes without a reason or ends with one", SessionClosed, "c", NOW, status, reason, 0)
    refuses("a lesson ends for a reason of the lesson", SessionClosed, "c", NOW, Status.ENDED, "Safety", 0)
    refuses("active seconds is a whole number from 0", SessionClosed, "c", NOW, Status.ENDED, EndReason.SAFETY, -1)


def test_objective_ids_in_events_are_objective_ids() -> None:
    assert isinstance(oid("w-brave"), ObjectiveId)
