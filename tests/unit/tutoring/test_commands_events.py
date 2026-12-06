"""Commands and events (data-model §4): what they refuse when they are made, and that no word of the lesson shows in a `repr`
(specs/001-tutoring T112)."""

from __future__ import annotations

from dataclasses import replace
from datetime import datetime, timedelta, timezone

import pytest

from socratic_ai_tutor.shared.learnerdata import RedactedText, Transcript
from socratic_ai_tutor.tutoring.domain import (
    COMMANDS,
    EVENT_TYPES,
    Band,
    Command,
    CommitMove,
    EndReason,
    EndSession,
    Evidence,
    Grade,
    Label,
    LessonSession,
    MoveCommitted,
    MoveMeta,
    MoveType,
    OutcomeKind,
    PauseReason,
    PauseSession,
    Prompt,
    Question,
    QuestionResolved,
    Reading,
    RecordResponse,
    Response,
    ResponseMeta,
    ResponseRecorded,
    ResumeSession,
    SessionClosed,
    SessionPaused,
    SessionResumed,
    SessionStarted,
    StartSession,
    Status,
)
from tests.property.tutoring.factories import (
    CONSENT_EPOCH,
    HEARD,
    LEARNER,
    NEUTRAL,
    SESSION,
    SPOKEN,
    VALIDITY,
    at,
    started,
    validity_plan,
    verdict,
)

NOW = at(5)
V = verdict(NEUTRAL)
PLAN = validity_plan()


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


def test_the_commands_and_the_events() -> None:
    assert [c.__name__ for c in COMMANDS] == ["StartSession", "RecordResponse", "CommitMove", "PauseSession", "ResumeSession",
                                              "EndSession"]
    assert [e.__name__ for e in EVENT_TYPES] == ["SessionStarted", "ResponseRecorded", "MoveCommitted", "QuestionResolved", "SessionPaused",
                                                 "SessionResumed", "SessionClosed"]
    assert [e.type_ref for e in EVENT_TYPES] == [f"{e.__name__}@v2" for e in EVENT_TYPES]
    assert Command("c", 1, NOW).epoch == 1


# --- the commands -------------------------------------------------------------------------------------------------------------


def test_start_session() -> None:
    c = StartSession("c0", 1, NOW, SESSION, LEARNER, PLAN, CONSENT_EPOCH)
    assert (c.session_id, c.learner_id, c.plan, c.consent_epoch_at_start) == (SESSION, LEARNER, PLAN, 3)
    assert StartSession("c0", 1, NOW, SESSION, LEARNER, PLAN, 0).consent_epoch_at_start == 0
    assert "Fallback" not in repr(c) and "SessionPlan" not in repr(c)


@pytest.mark.parametrize("fields,message", [
    (("", LEARNER, PLAN, 1), "a session id is a short identifier"),
    ((SESSION, "", PLAN, 1), "a learner id is a short identifier"),
    ((SESSION, LEARNER, "plan", 1), "a session starts on a plan"),
    ((SESSION, LEARNER, None, 1), "a session starts on a plan"),
    ((SESSION, LEARNER, PLAN, -1), "a consent epoch is a whole number from 0"),
    ((SESSION, LEARNER, PLAN, True), "a consent epoch is a whole number from 0"),
    ((SESSION, LEARNER, PLAN, None), "a consent epoch is a whole number from 0")])
def test_start_session_refuses_what_it_cannot_start(fields, message) -> None:
    refuses(message, StartSession, "c0", 1, NOW, *fields)


def test_record_response() -> None:
    text = RedactedText("a synthetic answer")
    c = RecordResponse("c1", 1, NOW, "p0", text, Label.CLAIM, Band.LOW)
    assert (c.pid, c.text, c.label, c.band, c.meta) == ("p0", text, Label.CLAIM, Band.LOW, ResponseMeta())
    assert RecordResponse("c1", 1, NOW, "p0", None, Label.SILENCE, Band.HIGH, HEARD).meta is HEARD
    assert "synthetic" not in repr(c)


def test_a_response_does_not_say_how_it_reads_against_the_question() -> None:
    """What the words cover is found by `decide`, never given: a command has no reading, no grade and no elements."""
    fields = {f for f in RecordResponse.__dataclass_fields__}
    assert fields == {"cmd_id", "epoch", "now", "pid", "text", "label", "band", "meta"}


@pytest.mark.parametrize("fields,message", [
    (("", None, Label.SILENCE, Band.HIGH), "a prompt id is a short identifier"),
    (("p0", "text", Label.SILENCE, Band.HIGH), "the learner's words are redacted text"),
    (("p0", Transcript("raw"), Label.SILENCE, Band.HIGH), "the learner's words are redacted text"),
    (("p0", None, "Silence", Band.HIGH), "a response has a label and a band"),
    (("p0", None, Label.SILENCE, "High"), "a response has a label and a band"),
    (("p0", None, Label.SILENCE, Band.HIGH, "meta"), "response meta is ResponseMeta")])
def test_record_response_refuses_what_it_cannot_read(fields, message) -> None:
    refuses(message, RecordResponse, "c1", 1, NOW, *fields)


def test_commit_move() -> None:
    c = CommitMove("c2", 1, NOW, MoveType.SCAFFOLD, NEUTRAL, V, ["p-old", "p-older"], MoveMeta("model-x", 2, 700))
    assert (c.move, c.text, c.verdict, c.meta.realizer) == (MoveType.SCAFFOLD, NEUTRAL, V, "model-x")
    assert c.revoked_policies == frozenset({"p-old", "p-older"})
    assert CommitMove("c", 1, NOW, MoveType.ASK, "t", None).verdict is None
    assert NEUTRAL not in repr(c)


def test_a_move_has_no_level_no_counter_and_no_misconception_of_its_own() -> None:
    """They are derived from the state, so a caller cannot state a level the ladder has not reached."""
    assert set(CommitMove.__dataclass_fields__) == {"cmd_id", "epoch", "now", "move", "text", "verdict", "revoked_policies", "meta"}


@pytest.mark.parametrize("fields,message", [
    (("Ask", "text", V), "a move has a type and a text"),
    ((MoveType.ASK, 7, V), "a move has a type and a text"),
    ((MoveType.ASK, "", V), "a move has a type and a text"),
    ((MoveType.ASK, "  \n", V), "a move has a type and a text"),
    ((MoveType.ASK, "text", "verdict"), "a verdict is a VerdictRef"),
    ((MoveType.ASK, "text", V, ["p", 3]), "revoked policies are policy versions"),
    ((MoveType.ASK, "text", V, [], "meta"), "revoked policies are policy versions")])
def test_commit_move_refuses_what_is_no_move(fields, message) -> None:
    refuses(message, CommitMove, "c2", 1, NOW, *fields)


def test_pause_resume_and_end() -> None:
    assert PauseSession("c", 1, NOW, PauseReason.GUARDIAN_PAUSED).reason is PauseReason.GUARDIAN_PAUSED
    r = ResumeSession("c", 2, NOW, "conn-1", 35)
    assert (r.connection_id, r.gap_s, r.epoch) == ("conn-1", 35, 2)
    assert EndSession("c", 1, NOW, EndReason.ABANDONED).reason is EndReason.ABANDONED
    refuses("a pause has a reason", PauseSession, "c", 1, NOW, "Disconnected")
    refuses("an end has a reason", EndSession, "c", 1, NOW, "Abandoned")
    refuses("a connection id is a short identifier", ResumeSession, "c", 2, NOW, "", 0)
    refuses("a gap is a whole number from 0", ResumeSession, "c", 2, NOW, "conn-1", -1)
    refuses("a gap is a whole number from 0", ResumeSession, "c", 2, NOW, "conn-1", 1.5)


# --- the metadata of a response and of a move -----------------------------------------------------------------------------------


def test_response_meta() -> None:
    assert ResponseMeta() == ResponseMeta(None, None, None, None, None, None, None)
    meta = ResponseMeta(0.5, "classifier-1", False, "verdict-1", "category-1", "typed", True)
    assert (meta.asr_confidence, meta.modality, meta.pasted) == (0.5, "typed", True)
    assert ResponseMeta(1).asr_confidence == 1


@pytest.mark.parametrize("fields,message", [
    ({"asr_confidence": True}, "a score is a finite number"), ({"asr_confidence": float("nan")}, "a score is a finite number"),
    ({"asr_confidence": float("inf")}, "a score is a finite number"), ({"asr_confidence": "0.5"}, "a score is a finite number"),
    ({"classifier_model": ""}, "classifier_model is a non-empty text"), ({"category": 3}, "category is a non-empty text"),
    ({"stop_floor": 1}, "stop_floor is true or false"), ({"pasted": "yes"}, "pasted is true or false"),
    ({"modality": "telepathy"}, "a modality is voice, typed or control"),
    ({"input_verdict_ref": "has space"}, "an input verdict reference is a short identifier")])
def test_response_meta_refuses_what_is_not_a_measurement(fields, message) -> None:
    refuses(message, ResponseMeta, **fields)


def test_move_meta() -> None:
    assert MoveMeta() == MoveMeta("fallback", 1, 0)
    refuses("a realizer is a model id or fallback", MoveMeta, "")
    refuses("attempts is a whole number from 1", MoveMeta, "m", 0)
    refuses("latency is a whole number from 0", MoveMeta, "m", 1, -1)


# --- the events ---------------------------------------------------------------------------------------------------------------


@pytest.mark.parametrize("cmd_id,when,message", [
    ("", NOW, "a command id is a short identifier"), ("a b", NOW, "a command id is a short identifier"),
    ("c", datetime(2027, 1, 1), "an event's time is a UTC time"),
    ("c", datetime(2027, 1, 1, tzinfo=timezone(timedelta(hours=-8))), "an event's time is a UTC time")])
def test_every_event_has_a_command_id_and_a_utc_time(cmd_id, when, message) -> None:
    refuses(message, SessionPaused, cmd_id, when, PauseReason.NO_RESPONSE)


def test_session_started() -> None:
    e = SessionStarted("c0", NOW, SESSION, LEARNER, PLAN, CONSENT_EPOCH)
    assert (e.epoch, e.consent_epoch_at_start, e.plan) == (1, 3, PLAN)
    assert "SessionPlan" not in repr(e) and "Fallback" not in repr(e)
    refuses("a session starts on a plan", SessionStarted, "c0", NOW, SESSION, LEARNER, "plan", 1)
    refuses("a consent epoch is a whole number from 0", SessionStarted, "c0", NOW, SESSION, LEARNER, PLAN, -1)
    refuses("an epoch is a whole number from 1", SessionStarted, "c0", NOW, SESSION, LEARNER, PLAN, 1, 0)


def test_response_recorded() -> None:
    text = RedactedText("a synthetic answer")
    e = ResponseRecorded("c1", NOW, "p0", "q0", text, Label.CLAIM, Band.HIGH, ("e-a", "e-b"), "m-x", Reading.COVERS, Grade.CONFIDENT, HEARD)
    assert (e.found, e.misconception, e.reading, e.grade) == (("e-a", "e-b"), "m-x", Reading.COVERS, Grade.CONFIDENT)
    assert "answer" not in repr(e)
    silent = ResponseRecorded("c1", NOW, "p0", None, None, Label.SILENCE, Band.HIGH)
    assert (silent.text, silent.found, silent.reading, silent.grade, silent.qid) == (None, (), None, None, None)
    assert ResponseRecorded("c1", NOW, "p0", "q0", None, Label.SILENCE, Band.HIGH, found=["e-a"]).found == ("e-a",)


@pytest.mark.parametrize("fields,message", [
    ({"pid": ""}, "a prompt id is a short identifier"), ({"qid": "has space"}, "a question id is a short identifier"),
    ({"text": "words"}, "the learner's words are redacted text"),
    ({"label": "Claim"}, "a response has a label and a band"), ({"band": "High"}, "a response has a label and a band"),
    ({"found": ("e-b", "e-a")}, "the found elements are distinct and sorted"),
    ({"found": ("e-a", "e-a")}, "the found elements are distinct and sorted"),
    ({"found": ("a b",)}, "an element id is a short identifier"),
    ({"misconception": ""}, "a misconception id is a short identifier"),
    ({"reading": "Covers"}, "a response has a reading and a grade or neither"),
    ({"reading": Reading.COVERS}, "a grade goes with a covering reading and with no other"),
    ({"reading": Reading.PARTIAL, "grade": Grade.CONFIDENT}, "a grade goes with a covering reading and with no other"),
    ({"grade": Grade.DOUBTFUL}, "a grade goes with a covering reading and with no other"),
    ({"meta": "meta"}, "response meta is ResponseMeta")])
def test_response_recorded_refuses_what_decide_could_not_have_written(fields, message) -> None:
    base = {"pid": "p0", "qid": "q0", "text": RedactedText("w"), "label": Label.CLAIM, "band": Band.HIGH}
    refuses(message, ResponseRecorded, "c1", NOW, **{**base, **fields})


def test_move_committed() -> None:
    e = MoveCommitted("c2", NOW, MoveType.SCAFFOLD, NEUTRAL, V, (MoveType.SCAFFOLD, MoveType.EXPLAIN), "next_scaffold", "c2", "q0", 1, None,
                      None, 0, None, SPOKEN)
    assert (e.ladder_after, e.redirects_after, e.follow_after, e.frus_after, e.pid, e.qid) == (1, None, None, 0, "c2", "q0")
    assert NEUTRAL not in repr(e)
    assert MoveCommitted("c2", NOW, MoveType.FRAME, NEUTRAL, V, [MoveType.FRAME], "next_step").envelope == (MoveType.FRAME,)


@pytest.mark.parametrize("fields,message", [
    ({"move": "Frame"}, "a move has a type and a text"), ({"text": " "}, "a move has a type and a text"),
    ({"verdict": "v"}, "a move has a verdict and meta"), ({"meta": "m"}, "a move has a verdict and meta"),
    ({"envelope": ("Frame",)}, "a move records its envelope and the policy's reason"),
    ({"policy_reason": ""}, "a move records its envelope and the policy's reason"),
    ({"pid": "has space"}, "a prompt, question or misconception id is a short identifier"),
    ({"qid": ""}, "a prompt, question or misconception id is a short identifier"),
    ({"misconception": "a b"}, "a prompt, question or misconception id is a short identifier"),
    ({"ladder_after": -1}, "a counter is a whole number from 0"), ({"redirects_after": True}, "a counter is a whole number from 0"),
    ({"follow_after": 1.0}, "a counter is a whole number from 0"), ({"frus_after": -3}, "a counter is a whole number from 0")])
def test_move_committed_refuses_what_decide_could_not_have_written(fields, message) -> None:
    base = {"move": MoveType.SCAFFOLD, "text": NEUTRAL, "verdict": V, "envelope": (MoveType.SCAFFOLD,), "policy_reason": "next_scaffold"}
    refuses(message, MoveCommitted, "c2", NOW, **{**base, **fields})


def resolved(**fields) -> QuestionResolved:
    base = {"qid": "q0", "claim": VALIDITY.ref, "concepts": ("k-validity",), "step": 1, "review": False, "outcome": OutcomeKind.ARTICULATED,
            "evidence": Evidence.INDEPENDENT, "grade": Grade.CONFIDENT, "ladder": 0, "follow": 0, "frus": 0}
    return QuestionResolved("c3", NOW, **{**base, **fields})


def test_question_resolved() -> None:
    articulated = resolved()
    assert (articulated.outcome, articulated.evidence, articulated.grade) == (OutcomeKind.ARTICULATED, Evidence.INDEPENDENT, Grade.CONFIDENT)
    explained = resolved(outcome=OutcomeKind.EXPLAINED, evidence=Evidence.EXPLAINED, grade=None, ladder=4)
    unfinished = resolved(outcome=OutcomeKind.UNFINISHED, evidence=None, grade=None)
    assert (explained.ladder, unfinished.evidence) == (4, None)
    for evidence in (Evidence.INDEPENDENT, Evidence.UNVERIFIED, Evidence.SUPPORTED):
        assert resolved(evidence=evidence).evidence is evidence
    assert resolved(grade=None).grade is None  # a credit may have no grade: the record keeps what the response had
    assert resolved(concepts=["k-a", "k-b"]).concepts == ("k-a", "k-b")


@pytest.mark.parametrize("fields,message", [
    ({"qid": ""}, "a question id is a short identifier"), ({"claim": "c-validity"}, "a question is about a claim"),
    ({"concepts": ("a b",)}, "a concept id is a short identifier"), ({"step": -1}, "a step is a whole number from 0"),
    ({"review": 1}, "a question is a review or not, and has an outcome"), ({"outcome": "Articulated"}, "a question is a review or not, and has an outcome"),
    ({"evidence": Evidence.EXPLAINED}, "the evidence of a resolved question follows from its outcome"),
    ({"evidence": None}, "the evidence of a resolved question follows from its outcome"),
    ({"outcome": OutcomeKind.EXPLAINED}, "the evidence of a resolved question follows from its outcome"),
    ({"outcome": OutcomeKind.EXPLAINED, "evidence": Evidence.EXPLAINED}, "only an articulation has a grade"),
    ({"outcome": OutcomeKind.UNFINISHED, "evidence": None}, "only an articulation has a grade"),
    ({"grade": "Confident"}, "only an articulation has a grade"),
    ({"ladder": -1}, "a ladder level is a whole number from 0"), ({"follow": True}, "a follow-up count is a whole number from 0"),
    ({"frus": -2}, "a frustration count is a whole number from 0")])
def test_question_resolved_refuses_what_decide_could_not_have_written(fields, message) -> None:
    refuses(message, resolved, **fields)


def test_pause_resume_and_close_events() -> None:
    assert SessionPaused("c", NOW, PauseReason.DISCONNECTED).reason is PauseReason.DISCONNECTED
    e = SessionResumed("c", NOW, 2, 40, True, "conn-2")
    assert (e.epoch, e.gap_s, e.discard, e.connection_id) == (2, 40, True, "conn-2")
    refuses("a pause has a reason", SessionPaused, "c", NOW, "NoResponse")
    refuses("an epoch is a whole number from 1", SessionResumed, "c", NOW, 0, 0, False, "conn-2")
    refuses("a gap is a whole number from 0", SessionResumed, "c", NOW, 2, -1, False, "conn-2")
    refuses("a resume says whether it discarded, and for which connection", SessionResumed, "c", NOW, 2, 0, 1, "conn-2")
    refuses("a resume says whether it discarded, and for which connection", SessionResumed, "c", NOW, 2, 0, False, "")
    done = SessionClosed("c", NOW, Status.COMPLETED, None, 410)
    ended = SessionClosed("c", NOW, Status.ENDED, EndReason.TIME_BUDGET, 0)
    assert (done.reason, done.active_s, ended.reason) == (None, 410, EndReason.TIME_BUDGET)


@pytest.mark.parametrize("status,reason,active,message", [
    (Status.ACTIVE, None, 0, "a session completes without a reason or ends with one"),
    (Status.PAUSED, EndReason.ABANDONED, 0, "a session completes without a reason or ends with one"),
    (Status.COMPLETED, EndReason.TIME_BUDGET, 0, "a session completes without a reason or ends with one"),
    (Status.ENDED, None, 0, "a session completes without a reason or ends with one"),
    (Status.ENDED, "TimeBudget", 0, "a session ends for a reason of the session"),
    (Status.COMPLETED, None, -1, "active seconds is a whole number from 0")])
def test_session_closed_refuses_a_close_the_aggregate_could_not_decide(status, reason, active, message) -> None:
    refuses(message, SessionClosed, "c", NOW, status, reason, active)


# --- the state ----------------------------------------------------------------------------------------------------------------


def test_the_state_knows_the_number_of_steps_of_its_plan() -> None:
    s = started(PLAN)
    assert s.m == len(PLAN.steps) == 3
    assert isinstance(s, LessonSession) and s.version == 1 and s.consent_epoch_at_start == CONSENT_EPOCH


def test_no_word_of_the_session_shows_in_the_repr_of_the_state() -> None:
    q = Question("q0", 1, VALIDITY.ref)
    prompt = Prompt("p0", MoveType.ASK, "a tutor sentence", "q0")
    response = Response("p0", "q0", RedactedText("a learner sentence"), Label.CLAIM, (), None, Band.HIGH, Reading.MISSES, None)
    s = replace(started(PLAN), q=q, last_prompt=prompt, last_response=response)
    shown = repr(s) + repr(prompt) + repr(response)
    assert "sentence" not in shown and "SessionPlan" not in shown and "Fallback" not in shown
    assert "p0" in repr(prompt) and "Misses" in repr(response)


def test_the_state_is_a_value() -> None:
    s = started(PLAN)
    with pytest.raises(AttributeError):
        s.cursor = 3  # type: ignore[misc]
    assert replace(s, cursor=1) != s and replace(s) == s
