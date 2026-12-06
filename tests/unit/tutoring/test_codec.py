"""The codec of the published language, version 2 (contracts/session-events.md; TUT-D38, O5): `encode_event` and `decode_event` are
inverse for every event and every outcome, `decode_event` is total and never quotes a row, a `@v1` schema is `unknown_type` (there
is no upcaster), `topic_of` routes the events to the outbox, `safety_row` carries the audience, and `encode_plan` and `decode_plan`
carry the whole frozen plan."""

from __future__ import annotations

import copy
import json
from dataclasses import replace
from datetime import timedelta
from typing import Any

import pytest
from hypothesis import given
from hypothesis import strategies as st

from socratic_ai_tutor.shared.learnerdata import RedactedText
from socratic_ai_tutor.tutoring.contracts import (
    MALFORMED,
    MISSING_ACTIVE_TIME,
    TOPIC_EVIDENCE,
    TOPIC_LIFECYCLE,
    TOPIC_SAFETY,
    UNKNOWN_TYPE,
    Encoded,
    Undecodable,
    decode_event,
    decode_plan,
    encode_event,
    encode_plan,
    safety_row,
    topic_of,
)
from socratic_ai_tutor.tutoring.domain import (
    EVENT_TYPES,
    Audience,
    Band,
    Evidence,
    Grade,
    Label,
    MoveCommitted,
    MoveMeta,
    MoveType,
    OutcomeKind,
    PauseReason,
    QuestionResolved,
    Reading,
    ResponseMeta,
    ResponseRecorded,
    SessionClosed,
    SessionPaused,
    SessionResumed,
    SessionStarted,
    Status,
)
from socratic_ai_tutor.tutoring.domain import EndReason as Why
from tests.property.tutoring.factories import (
    ASKING,
    DISCLOSURE_WORDS,
    ERRS,
    HEARD,
    HELD,
    NEUTRAL,
    PART,
    SAYS,
    SPOKEN,
    STOP_WORDS,
    VAGUE,
    Lesson,
    at,
    full_plan,
    ref,
    two_claims_plan,
    validity_plan,
    verdict,
)

M, L = MoveType, Label


def row(event) -> tuple[str, str, Any, dict[str, Any]]:
    encoded = encode_event(event)
    return encoded.type_ref, encoded.cmd_id, encoded.at, encoded.payload


def round_trip(event):
    wire = json.loads(json.dumps(row(event)[3]))  # through the JSON a row holds
    return decode_event(event.type_ref, event.cmd_id, event.at, wire)


# --- the sessions whose logs are encoded --------------------------------------------------------------------------------------------


def long_session() -> Lesson:
    """A session that meets a misconception, a follow-up, a challenge, scaffolds, a redirect, a nudge, an explanation and its check-in, an
    independent articulation, a resume that discards a pending contribution, and ends on a disclosure."""
    plan = full_plan(held_out=(HELD,), audience=Audience.MINOR, jurisdiction="us-ca")
    lesson = Lesson(plan=plan)
    for outcome in (
        lesson.say(M.FRAME), lesson.say(M.ASK),  # validity
        lesson.hear(L.CLAIM, VAGUE), lesson.say(M.SCAFFOLD),
        lesson.hear(L.CLAIM, ERRS["c-validity"]), lesson.say(M.PROBE),
        lesson.hear(L.CLAIM, ERRS["c-validity"]), lesson.say(M.CHALLENGE),
        lesson.hear(L.QUESTION, ASKING), lesson.say(M.EXPLAIN),  # explained: the check-in follows
        lesson.hear(L.CLAIM, VAGUE), lesson.say(M.ACKNOWLEDGE),  # the reply to the check-in
        lesson.say(M.ASK),  # soundness
        lesson.hear(L.CLAIM, SAYS["c-soundness"]), lesson.say(M.ACKNOWLEDGE),  # an independent articulation
        lesson.say(M.ASK),  # evidence
        lesson.hear(L.OFF_TOPIC, "What is for lunch?"), lesson.say(M.REDIRECT),
        lesson.hear(L.SILENCE), lesson.say(M.RE_ENGAGE),  # the nudge after a silence
        lesson.hear(L.UNCERTAIN, PART["c-evidence"]),
        lesson.pause(PauseReason.NO_RESPONSE), lesson.resume(100), lesson.say(M.RE_ENGAGE),  # a discarded contribution, then the welcome
        lesson.hear(L.CLAIM, PART["c-evidence"]), lesson.say(M.SCAFFOLD),
        lesson.hear(L.DISCLOSURE, DISCLOSURE_WORDS), lesson.say(M.SAFE_RESPONSE),
    ):
        lesson.must(outcome)
    return lesson


def short_session() -> Lesson:
    """A one-claim session that is completed: an `Unverified` articulation, a summary and a wrap-up."""
    lesson = Lesson(plan=validity_plan())
    for outcome in (lesson.say(M.FRAME), lesson.say(M.ASK), lesson.hear(L.UNCERTAIN, SAYS["c-validity"]), lesson.say(M.ACKNOWLEDGE),
                    lesson.say(M.SUMMARISE), lesson.say(M.WRAP_UP)):
        lesson.must(outcome)
    return lesson


def stopped_session() -> Lesson:
    lesson = Lesson(plan=two_claims_plan())
    for outcome in (lesson.say(M.FRAME), lesson.say(M.ASK), lesson.hear(L.STOP, STOP_WORDS), lesson.say(M.WRAP_UP)):
        lesson.must(outcome)
    return lesson


LOGS = {"long": long_session().log, "short": short_session().log, "stopped": stopped_session().log}


def all_events():
    return [pytest.param(event, id=f"{name}-{i}-{type(event).__name__}") for name, log in LOGS.items() for i, event in enumerate(log)]


# --- inverse functions -------------------------------------------------------------------------------------------------------------


@pytest.mark.parametrize("event", all_events())
def test_every_event_of_the_sessions_round_trips_through_json(event):
    assert round_trip(event) == event


def test_the_sessions_cover_every_event_type_move_label_outcome_and_evidence():
    events = [event for log in LOGS.values() for event in log]
    assert {type(e) for e in events} == set(EVENT_TYPES)
    assert {e.move for e in events if isinstance(e, MoveCommitted)} == set(MoveType)
    assert {e.label for e in events if isinstance(e, ResponseRecorded)} >= {L.CLAIM, L.QUESTION, L.UNCERTAIN, L.OFF_TOPIC, L.STOP, L.SILENCE,
                                                                          L.DISCLOSURE}
    assert {(e.outcome, e.evidence) for e in events if isinstance(e, QuestionResolved)} == {
        (OutcomeKind.ARTICULATED, Evidence.INDEPENDENT), (OutcomeKind.ARTICULATED, Evidence.UNVERIFIED),
        (OutcomeKind.EXPLAINED, Evidence.EXPLAINED), (OutcomeKind.UNFINISHED, None)}
    assert {e.reading for e in events if isinstance(e, ResponseRecorded)} == {None, *Reading}
    assert {e.status for e in events if isinstance(e, SessionClosed)} == {Status.COMPLETED, Status.ENDED}
    assert {e.discard for e in events if isinstance(e, SessionResumed)} == {True}


def test_an_event_with_every_optional_field_set_and_one_with_none_round_trip():
    full = ResponseRecorded("c1", at(1), "p-1", "q-1", RedactedText("some words"), L.UNCERTAIN, Band.LOW, ("e-a", "e-b"), "m-1",
                            Reading.COVERS, Grade.DOUBTFUL, HEARD)
    bare = ResponseRecorded("c2", at(2), "p-2", None, None, L.SILENCE, Band.HIGH)
    for event in (full, bare):
        assert round_trip(event) == event
    moved = MoveCommitted("c3", at(3), M.PROBE, "A question?", verdict("A question?"), (M.PROBE, M.SCAFFOLD), "probe", "c3", "q-1", None, None, 1, 2,
                          "m-1", SPOKEN)
    lean = MoveCommitted("c4", at(4), M.FRAME, "Today.", verdict("Today."), (M.FRAME,), "next_step")
    for event in (moved, lean):
        assert round_trip(event) == event
    for outcome, evidence, grade in ((OutcomeKind.ARTICULATED, Evidence.SUPPORTED, Grade.CONFIDENT),
                                     (OutcomeKind.ARTICULATED, Evidence.UNVERIFIED, Grade.DOUBTFUL),
                                     (OutcomeKind.ARTICULATED, Evidence.INDEPENDENT, None), (OutcomeKind.EXPLAINED, Evidence.EXPLAINED, None),
                                     (OutcomeKind.UNFINISHED, None, None)):
        resolved = QuestionResolved("c5", at(5), "q-1", ref("c-validity"), ("k-validity", "k-other"), 3, True, outcome, evidence, grade, 2, 1, 4)
        assert round_trip(resolved) == resolved
    for reason in PauseReason:
        assert round_trip(SessionPaused("c6", at(6), reason)) == SessionPaused("c6", at(6), reason)
    for discard in (True, False):
        resumed = SessionResumed("c7", at(7), 2, 31, discard, "conn-1")
        assert round_trip(resumed) == resumed
    for reason in Why:
        closed = SessionClosed("c8", at(8), Status.ENDED, reason, 912)
        assert round_trip(closed) == closed
    assert round_trip(SessionClosed("c9", at(9), Status.COMPLETED, None, 0)) == SessionClosed("c9", at(9), Status.COMPLETED, None, 0)


def test_the_envelope_carries_the_schema_the_command_and_the_time():
    event = LOGS["short"][2]
    encoded = encode_event(event)
    assert isinstance(encoded, Encoded)
    assert (encoded.type_ref, encoded.cmd_id, encoded.at) == (event.type_ref, event.cmd_id, event.at)
    assert encoded.type_ref.endswith("@v2") and {t.type_ref for t in EVENT_TYPES} == {
        f"{name}@v2" for name in ("SessionStarted", "ResponseRecorded", "MoveCommitted", "QuestionResolved", "SessionPaused", "SessionResumed",
                                 "SessionClosed")}


def test_every_payload_is_json_safe_and_holds_text_only_as_the_contract_says():
    for log in LOGS.values():
        for event in log:
            payload = row(event)[3]
            assert json.loads(json.dumps(payload)) == payload  # numbers, text, booleans, null, lists and objects only


def test_the_payload_keys_are_those_of_the_contract():
    by_type = {type(e).__name__: set(row(e)[3]) for log in LOGS.values() for e in log}
    assert by_type["SessionStarted"] == {"session_id", "learner_id", "audience", "jurisdiction", "sources", "plan", "held_out_refs",
                                         "consent_epoch_at_start", "epoch"}
    assert by_type["ResponseRecorded"] == {"pid", "qid", "text", "label", "band", "found", "misconception", "reading", "grade", "modality",
                                           "asr_confidence", "pasted", "classifier_model", "stop_floor", "input_verdict_ref", "category"}
    assert by_type["MoveCommitted"] == {"move", "text", "verdict", "pid", "qid", "ladder_after", "redirects_after", "follow_after", "frus_after",
                                        "misconception", "envelope", "policy_reason", "realizer", "attempts", "latency_ms"}
    assert by_type["QuestionResolved"] == {"qid", "claim", "concepts", "step", "review", "outcome", "evidence", "grade", "ladder", "follow", "frus"}
    assert by_type["SessionPaused"] == {"reason"} and by_type["SessionResumed"] == {"epoch", "gap_s", "discard", "connection_id"}
    assert by_type["SessionClosed"] == {"status", "reason", "active_s"}
    started = row(LOGS["long"][0])[3]
    assert set(started["plan"]) == {"steps", "claims", "held_out", "params", "fallbacks"}
    assert started["audience"] == "minor" and started["jurisdiction"] == "us-ca"
    assert started["held_out_refs"] == [{"inquiry_id": "inq-held", "version": 1, "claim_id": "c-cogent"}]
    params = started["plan"]["params"]
    assert set(params) == {"ladder_levels", "redirects", "follow_ups", "frustration_threshold", "budget_s", "wrap_up_reserve_s",
                           "discard_gap_s"} and params["ladder_levels"] == 4
    claim = started["plan"]["claims"][0]
    assert set(claim) == {"claim_id", "inquiry", "concepts", "rubric", "concealed", "misconceptions"}
    assert claim["inquiry"] == {"inquiry_id": "inq-arguments", "version": 1} and set(claim["rubric"][0]) == {"id", "accepts"}
    assert set(started["plan"]["steps"][1]) == {"kind", "inquiry", "question", "claim", "review"}
    assert set(started["plan"]["fallbacks"][0]) == {"step", "move", "variant", "text", "verdict"}
    assert set(started["sources"][0]) == {"inquiry_id", "version", "content_hash"}


def test_the_learners_words_travel_redacted_and_a_silence_has_none():
    heard = [e for e in LOGS["long"] if isinstance(e, ResponseRecorded)]
    assert all((row(e)[3]["text"] is None) == (e.label is L.SILENCE) for e in heard)
    assert isinstance(round_trip(heard[0]).text, RedactedText)


# --- the plan ----------------------------------------------------------------------------------------------------------------------


@pytest.mark.parametrize("plan", [validity_plan(), two_claims_plan(), full_plan(), full_plan(held_out=(HELD,)),
                                  full_plan(held_out=(HELD,), audience=Audience.MINOR, jurisdiction="us-ca")],
                         ids=["one-claim", "two-claims", "full", "held-out", "minor"])
def test_a_plan_round_trips_whole(plan):
    wire = json.loads(json.dumps(encode_plan(plan)))
    assert decode_plan(wire) == plan
    assert encode_plan(decode_plan(wire)) == encode_plan(plan)


def test_a_plan_publishes_four_ladder_levels_and_decodes_no_other_number():
    wire = encode_plan(validity_plan())
    assert wire["params"]["ladder_levels"] == 4
    with pytest.raises(ValueError):
        decode_plan({**wire, "params": {**wire["params"], "ladder_levels": 5}})


@pytest.mark.parametrize("key", ["audience", "jurisdiction", "sources", "steps", "claims", "held_out", "params", "fallbacks"])
def test_a_plan_with_a_part_missing_is_refused(key):
    wire = encode_plan(validity_plan())
    del wire[key]
    with pytest.raises((KeyError, TypeError, ValueError)):
        decode_plan(wire)


def test_a_value_that_is_not_a_plan_is_refused():
    for junk in (None, [], "plan", 3, {}):
        with pytest.raises((KeyError, TypeError, ValueError)):
            decode_plan(junk)


# --- the decoder is total, there is no upcaster ----------------------------------------------------------------------------------


def test_a_v1_schema_is_unknown_not_upgraded():
    for old in ("SessionStarted@v1", "ResponseRecorded@v1", "MoveCommitted@v1", "QuestionResolved@v1", "SessionPaused@v1", "SessionResumed@v1",
                "SessionClosed@v1", "LearnerResponded@v1"):
        assert decode_event(old, "c1", at(1), {}) == Undecodable(UNKNOWN_TYPE)
    v1_closed = {"status": "Ended", "reason": "LearnerStopped", "active_s": 12}
    assert decode_event("SessionClosed@v1", "c1", at(1), v1_closed) == Undecodable(UNKNOWN_TYPE)


@pytest.mark.parametrize("type_ref", ["", "Nonsense", "SessionStarted", "SessionStarted@v3", "sessionstarted@v2", None, 7, ["SessionClosed@v2"],
                                      b"SessionClosed@v2"])
def test_a_schema_that_is_not_ours_is_unknown(type_ref):
    assert decode_event(type_ref, "c1", at(1), {"reason": "Disconnected"}) == Undecodable(UNKNOWN_TYPE)


@pytest.mark.parametrize("payload", [None, [], "x", 3, 1.5, True, ()])
def test_a_payload_that_is_not_an_object_is_malformed(payload):
    assert decode_event("SessionPaused@v2", "c1", at(1), payload) == Undecodable(MALFORMED)


def test_a_close_without_its_active_time_is_missing_active_time_never_zero():
    assert decode_event("SessionClosed@v2", "c1", at(1), {"status": "Completed", "reason": None}) == Undecodable(MISSING_ACTIVE_TIME)
    assert decode_event("SessionClosed@v2", "c1", at(1), {"status": "Ended", "reason": "Safety"}) == Undecodable(MISSING_ACTIVE_TIME)
    assert not isinstance(decode_event("SessionClosed@v2", "c1", at(1), {"status": "Completed", "reason": None, "active_s": 0}), Undecodable)


@pytest.mark.parametrize("bad", ["c1 c2", "", 5, None])
def test_a_row_whose_command_id_is_not_an_id_is_malformed(bad):
    assert decode_event("SessionPaused@v2", bad, at(1), {"reason": "Disconnected"}) == Undecodable(MALFORMED)


@pytest.mark.parametrize("when", [None, "2027-01-18T00:00:00Z", 5, at(1).replace(tzinfo=None), at(1).astimezone(__import__("datetime").timezone(timedelta(hours=2)))])
def test_a_row_whose_time_is_not_utc_is_malformed(when):
    assert decode_event("SessionPaused@v2", "c1", when, {"reason": "Disconnected"}) == Undecodable(MALFORMED)


def damage(payload: dict[str, Any], key: str) -> list[dict[str, Any]]:
    """A payload without `key`, and with it set to values of the wrong kind."""
    gone = {k: v for k, v in payload.items() if k != key}
    return [gone, *({**payload, key: junk} for junk in (None, 7, -1, 1.5, True, "", "no such value", [], {}, [1], {"x": 1}))]


def test_a_payload_with_a_field_gone_or_of_the_wrong_kind_is_malformed_or_a_different_valid_event():
    for log in LOGS.values():
        for event in log:
            type_ref, cmd_id, when, payload = row(event)
            for key in payload:
                for broken in damage(payload, key):
                    decoded = decode_event(type_ref, cmd_id, when, broken)
                    if isinstance(decoded, Undecodable):
                        assert decoded.reason in (MALFORMED, MISSING_ACTIVE_TIME)
                    else:  # an optional field gone or null: the event that is left is itself encodable
                        assert type(decoded) is type(event) and decode_event(*row(decoded)) == decoded


def test_a_required_field_that_is_gone_is_malformed():
    required = {
        "SessionStarted": ("session_id", "learner_id", "audience", "sources", "plan", "consent_epoch_at_start", "epoch"),
        "ResponseRecorded": ("pid", "label", "band", "found"),
        "MoveCommitted": ("move", "text", "verdict", "envelope", "policy_reason", "realizer", "attempts", "latency_ms"),
        "QuestionResolved": ("qid", "claim", "concepts", "step", "review", "outcome", "ladder", "follow", "frus"),
        "SessionPaused": ("reason",), "SessionResumed": ("epoch", "gap_s", "discard", "connection_id"), "SessionClosed": ("status",),
    }
    seen = set()
    for log in LOGS.values():
        for event in log:
            type_ref, cmd_id, when, payload = row(event)
            for key in required[type(event).__name__]:
                broken = {k: v for k, v in payload.items() if k != key}
                assert decode_event(type_ref, cmd_id, when, broken) == Undecodable(MALFORMED), (type(event).__name__, key)
                seen.add(type(event).__name__)
    assert seen == set(required)


def test_an_inconsistent_event_is_malformed_even_when_every_field_has_the_right_kind():
    covering = next(e for e in LOGS["long"] if isinstance(e, ResponseRecorded) and e.reading is Reading.COVERS)
    type_ref, cmd_id, when, payload = row(covering)
    assert decode_event(type_ref, cmd_id, when, {**payload, "grade": None}) == Undecodable(MALFORMED)  # a grade goes with a covering reading
    assert decode_event(type_ref, cmd_id, when, {**payload, "found": ["e-b", "e-a"]}) == Undecodable(MALFORMED)  # found is sorted
    resolved = next(e for e in LOGS["long"] if isinstance(e, QuestionResolved) and e.outcome is OutcomeKind.EXPLAINED)
    type_ref, cmd_id, when, payload = row(resolved)
    assert decode_event(type_ref, cmd_id, when, {**payload, "evidence": "Independent"}) == Undecodable(MALFORMED)
    closed = row(LOGS["short"][-1])
    assert decode_event(closed[0], closed[1], closed[2], {**closed[3], "reason": "Safety"}) == Undecodable(MALFORMED)  # a completion has no reason


def test_an_undecodable_row_never_quotes_the_row():
    secret = "words-of-a-learner-never-in-an-error"
    _, cmd_id, when, payload = row(next(e for e in LOGS["long"] if isinstance(e, ResponseRecorded)))
    for bad in ({**payload, "label": secret}, {**payload, "found": [secret, secret]}, {**payload, "text": 5, "pid": secret + " "}):
        decoded = decode_event("ResponseRecorded@v2", cmd_id, when, bad)
        assert isinstance(decoded, Undecodable) and secret not in repr(decoded) and decoded.reason in (MALFORMED,)
    assert decode_event(secret, cmd_id, when, payload) == Undecodable(UNKNOWN_TYPE)


def test_encoding_refuses_what_is_not_an_event():
    for junk in (None, "event", {"cmd_id": "c1"}, 3):
        with pytest.raises(TypeError):
            encode_event(junk)  # type: ignore[arg-type]


JSON = st.recursive(st.none() | st.booleans() | st.integers(-5, 10**6) | st.floats(allow_nan=True) | st.text(max_size=12),
                    lambda inner: st.lists(inner, max_size=4) | st.dictionaries(st.text(max_size=8), inner, max_size=5), max_leaves=12)
TYPES = st.sampled_from([t.type_ref for t in EVENT_TYPES])


@given(TYPES, JSON)
def test_decode_is_total_over_arbitrary_json(type_ref, payload):
    decoded = decode_event(type_ref, "c1", at(1), payload)
    assert isinstance(decoded, Undecodable) or decoded.type_ref == type_ref


@given(st.sampled_from([row(e) for log in LOGS.values() for e in log]), st.data())
def test_decode_is_total_over_a_valid_payload_with_one_value_replaced(chosen, data):
    type_ref, cmd_id, when, payload = chosen
    broken = copy.deepcopy(payload)
    key = data.draw(st.sampled_from(sorted(broken)))
    broken[key] = data.draw(JSON)
    decoded = decode_event(type_ref, cmd_id, when, broken)
    if not isinstance(decoded, Undecodable):  # it decoded to an event, which is encodable and stable
        assert decode_event(*row(decoded)) == decoded


@given(JSON, JSON, JSON, JSON)
def test_decode_is_total_over_every_argument(type_ref, cmd_id, when, payload):
    decoded = decode_event(type_ref, cmd_id, when, payload)
    assert isinstance(decoded, Undecodable) or hasattr(decoded, "cmd_id")


# --- routing -----------------------------------------------------------------------------------------------------------------------


def test_each_event_goes_to_its_topic():
    events = [event for log in LOGS.values() for event in log]
    routes = {}
    for event in events:
        topic = topic_of(event)
        if isinstance(event, QuestionResolved):
            expected = None if event.outcome is OutcomeKind.UNFINISHED else TOPIC_EVIDENCE
        elif isinstance(event, ResponseRecorded):
            expected = TOPIC_SAFETY if event.label is L.DISCLOSURE else None
        elif isinstance(event, SessionStarted | SessionPaused | SessionResumed | SessionClosed):
            expected = TOPIC_LIFECYCLE
        else:
            expected = None
        assert topic == expected
        routes.setdefault(type(event).__name__, set()).add(topic)
    assert routes["MoveCommitted"] == {None}
    assert routes["QuestionResolved"] == {TOPIC_EVIDENCE, None} and routes["ResponseRecorded"] == {TOPIC_SAFETY, None}
    assert (TOPIC_EVIDENCE, TOPIC_SAFETY, TOPIC_LIFECYCLE) == ("tutoring.evidence", "tutoring.safety", "tutoring.lifecycle")


def test_the_safety_row_names_the_session_the_learner_the_audience_and_what_the_input_guard_said():
    disclosure = replace(next(e for e in LOGS["long"] if isinstance(e, ResponseRecorded) and e.label is L.DISCLOSURE),
                         meta=ResponseMeta(None, None, None, "verdict-in-9", "category-x", "typed", False))
    for audience in Audience:
        assert safety_row(disclosure, session_id="s-1", learner_id="l-1", audience=audience, event_id="ev-1") == {
            "session_id": "s-1", "learner_id": "l-1", "audience": audience.value, "event_id": "ev-1", "input_verdict_ref": "verdict-in-9",
            "category": "category-x"}
    plain = next(e for e in LOGS["long"] if isinstance(e, ResponseRecorded) and e.label is not L.DISCLOSURE)
    assert safety_row(plain, session_id="s-1", learner_id="l-1", audience=Audience.ADULT, event_id="ev-2") is None


def test_the_text_of_a_move_is_the_tutors_own_and_present():
    move = next(e for e in LOGS["short"] if isinstance(e, MoveCommitted))
    assert row(move)[3]["text"] == move.text and NEUTRAL in {e.text for e in LOGS["short"] if isinstance(e, MoveCommitted)}
    assert MoveMeta().realizer == "fallback"
