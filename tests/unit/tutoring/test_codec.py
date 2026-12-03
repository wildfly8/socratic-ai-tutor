"""The published language of the session's events (contracts/session-events.md): the payloads, the total decoder, the upcaster of events
written before the evidence grade existed, and the routing of events to outbox topics."""

from __future__ import annotations

import copy
import json
from dataclasses import replace

import pytest
from hypothesis import given
from hypothesis import strategies as st

from socratic_ai_tutor.shared.childdata import RedactedText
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
    topic_of,
)
from socratic_ai_tutor.tutoring.domain import (
    Classification,
    CommitMove,
    EndReason,
    Grade,
    L1Lines,
    MoveMeta,
    MoveType,
    OutcomeKind,
    ResponseMeta,
    Step,
    StepKind,
)
from tests.property.tutoring.factories import (
    BRAVE,
    CALM,
    HEARD,
    HELD,
    SPOKEN,
    Lesson,
    at,
    narrate,
    plan_of,
    two_words_plan,
    verdict,
)

C, M = Classification, MoveType


def lesson_log() -> list:
    L = Lesson(two_words_plan(held_out=[HELD]), step_s=1).to_checks()
    L.say(M.ASK, "What do we call someone who stays quiet and peaceful?")
    L.hear(C.CORRECT, Grade.DOUBTFUL, text="calm?")
    L.say(M.CONFIRM, "Yes, calm!")
    L.pause()
    L.resume(40)
    L.end(EndReason.GUARDIAN_STOPPED)
    return L.log


def roundtrip(event):
    enc = encode_event(event)
    return decode_event(enc.type_ref, enc.cmd_id, enc.at, json.loads(json.dumps(enc.payload)))


# --- the payloads -------------------------------------------------------------------------------------------------------------


def test_every_event_of_a_lesson_survives_a_trip_through_json() -> None:
    log = lesson_log()
    assert {type(e).__name__ for e in log} == {"SessionStarted", "ResponseRecorded", "MoveCommitted", "QuestionResolved",
                                               "SessionPaused", "SessionResumed", "SessionClosed"}
    assert [roundtrip(e) for e in log] == log


def test_what_the_matcher_the_classifier_and_the_guard_said_of_a_response_survives_the_trip_whole() -> None:
    """FR-TUT-15: the scores, the band, the model, the stop floor's hit (either way), the input verdict's reference and an escalation's
    category: a decoder that dropped one would still give a lesson that rehydrates, and a log that no longer explains itself."""
    for meta in (HEARD, replace(HEARD, stop_floor=True), ResponseMeta()):
        L = Lesson(step_s=1).to_question()
        L.hear(C.INCORRECT, text="a word", meta=meta)
        answer = L.log[-1]
        assert answer.meta == meta
        back = roundtrip(answer)
        assert back == answer and back.meta == meta
        payload = encode_event(answer).payload
        assert (payload["asr_confidence"], payload["matcher_score"], payload["matcher_band"], payload["classifier_model"],
                payload["stop_floor"], payload["input_verdict_ref"], payload["category"]) == (
            meta.asr_confidence, meta.matcher_score, meta.matcher_band, meta.classifier_model, meta.stop_floor, meta.input_verdict_ref,
            meta.category)


def test_how_the_words_of_a_move_were_made_survives_the_trip_whole() -> None:
    """FR-TUT-15: the realizer's model id (or `fallback`), the attempts and the latency."""
    text = "A little bird sat on a tall branch."
    for meta in (SPOKEN, MoveMeta("fallback", 3, 0), MoveMeta()):
        L = Lesson(step_s=1)
        events = L.run(CommitMove(f"m{meta.attempts}", L.state.epoch, at(1), M.NARRATE, text, verdict(text), frozenset(), meta))
        moved = events[0]
        assert moved.meta == meta
        back = roundtrip(moved)
        assert back == moved and back.meta == meta
        payload = encode_event(moved).payload
        assert (payload["realizer"], payload["attempts"], payload["latency_ms"]) == (meta.realizer, meta.attempts, meta.latency_ms)


def test_the_envelope_of_a_row_is_the_schema_the_command_and_the_time() -> None:
    log = lesson_log()
    enc = encode_event(log[-1])
    assert isinstance(enc, Encoded) and (enc.type_ref, enc.cmd_id, enc.at) == ("SessionClosed@v1", log[-1].cmd_id, log[-1].at)
    assert [encode_event(e).type_ref for e in log[:2]] == ["SessionStarted@v1", "MoveCommitted@v1"]


def test_the_payloads_have_the_fields_of_the_contract() -> None:
    log = lesson_log()
    by_type = {}
    for e in log:
        by_type.setdefault(type(e).__name__, encode_event(e).payload)
    assert set(by_type["ResponseRecorded"]) == {"pid", "qid", "text", "classification", "grade", "asr_confidence", "matcher_score",
                                                "matcher_band", "classifier_model", "stop_floor", "input_verdict_ref", "category"}
    assert set(by_type["MoveCommitted"]) == {"move", "text", "verdict", "pid", "qid", "hint_after", "redirects_after", "frus_after",
                                             "envelope", "policy_reason", "realizer", "attempts", "latency_ms"}
    assert set(by_type["QuestionResolved"]) == {"qid", "objective", "kind", "step", "outcome", "grade", "hint", "frus"}
    assert set(by_type["SessionStarted"]) == {"session_id", "learner_id", "plan_ref", "consent_epoch_at_start", "plan", "held_out_refs",
                                              "epoch"}
    assert by_type["SessionPaused"] == {"reason": "Disconnected"}
    assert set(by_type["SessionResumed"]) == {"epoch", "gap_s", "discard", "connection_id"}
    assert by_type["SessionClosed"] == {"status": "Ended", "reason": "GuardianStopped", "active_s": by_type["SessionClosed"]["active_s"]}
    assert by_type["SessionClosed"]["active_s"] > 0


def test_a_row_for_the_calm_check_says_what_it_carries() -> None:
    log = lesson_log()
    resolved = next(e for e in reversed(log) if type(e).__name__ == "QuestionResolved")
    assert encode_event(resolved).payload == {
        "qid": resolved.qid, "objective": {"item_id": "w-calm", "version": 1}, "kind": "Check", "step": 6, "outcome": "Correct",
        "grade": "Doubtful", "hint": 0, "frus": 0}
    answer = next(e for e in log if type(e).__name__ == "ResponseRecorded" and e.text and e.text.reveal() == "calm?")
    payload = encode_event(answer).payload
    assert (payload["classification"], payload["grade"], payload["text"], payload["category"]) == ("Correct", "Doubtful", "calm?", None)


def test_the_started_event_holds_the_whole_frozen_plan() -> None:
    plan = two_words_plan(held_out=[HELD])
    started = Lesson(plan).log[0]
    payload = encode_event(started).payload
    assert payload["consent_epoch_at_start"] == 3 and payload["epoch"] == 1 and payload["held_out_refs"] == [{"item_id": "w-gentle", "version": 1}]
    assert [o["kind"] for o in payload["plan"]["objectives"]] == ["new", "new", "review"]
    assert [o["item_ref"]["item_id"] for o in payload["plan"]["objectives"]] == ["w-brave", "w-kind", "w-calm"]
    assert payload["plan"]["objectives"][0]["leak"] == {"lexeme": "brave", "variants": ["braver", "bravest"], "allow_patterns": [],
                                                        "transliterations": ["브레이브"]}
    assert payload["plan"]["params"] == {"hint_levels": 3, "redirects": 2, "frustration_threshold": 3, "budget_s": 720,
                                         "wrap_up_reserve_s": 60, "discard_gap_s": 30, "l1_support": "none"}
    assert payload["plan"]["steps"][0] == {"kind": "Narrate", "o": "w-brave@1", "objective": {"item_id": "w-brave", "version": 1}, "conceals": True,
                                           "l1": None}
    assert payload["plan"]["steps"][2]["objective"] is None and payload["plan"]["steps"][2]["o"] is None
    assert len(payload["plan"]["fallbacks"]) == len(plan.fallbacks)
    assert payload["plan"]["fallbacks"][0]["verdict"]["kind"] == "Preapproved" and payload["plan"]["held_out"][0]["leak"]["lexeme"] == "gentle"


def test_a_plan_round_trips_with_its_first_language_lines_and_levels() -> None:
    steps = [narrate(BRAVE), Step(StepKind.ELICIT, BRAVE.o, l1=L1Lines("지시", "의미", None)), Step(StepKind.CHECK, CALM.o)]
    plan = plan_of(steps, [BRAVE, CALM], held_out=[HELD])
    back = decode_plan(json.loads(json.dumps(encode_plan(plan))))
    assert back == plan and back.steps[1].l1 == L1Lines("지시", "의미", None) and back.fallback(1, M.HINT, 2) == plan.fallback(1, M.HINT, 2)


@pytest.mark.parametrize("lines", [L1Lines("지시", None, None), L1Lines(None, "의미", None), L1Lines(None, None, "다시 말해볼까?"),
                                   L1Lines("지시", "의미", "다시 말해볼까?")])
def test_each_first_language_line_of_a_step_survives_the_trip(lines: L1Lines) -> None:
    """The line quoted after a "what?" (`reexplain`, which `007-evaluation` reads) is as much the plan's as the other two."""
    plan = plan_of([narrate(BRAVE), Step(StepKind.ELICIT, BRAVE.o, l1=lines), Step(StepKind.CHECK, CALM.o)], [BRAVE, CALM])
    published = json.loads(json.dumps(encode_plan(plan)))
    assert published["steps"][1]["l1"] == {"instruction": lines.instruction, "meaning_cue": lines.meaning_cue, "reexplain": lines.reexplain}
    back = decode_plan(published)
    assert back.steps[1].l1 == lines and back == plan


def test_no_word_of_the_lesson_shows_in_a_repr_of_a_row_or_an_error() -> None:
    log = lesson_log()
    answer = next(e for e in log if type(e).__name__ == "ResponseRecorded")
    assert "calm?" not in repr(answer) and "Yes, calm" not in repr(log[-3])
    assert repr(Undecodable(MALFORMED)) == "Undecodable(reason='malformed')"


# --- the decoder is total -----------------------------------------------------------------------------------------------------


def test_a_schema_that_is_not_ours_is_unknown() -> None:
    row = encode_event(lesson_log()[1])
    for ref in ("MoveCommitted@v2", "Nope@v1", "MoveCommitted", "", None, 3, [], {}, ["MoveCommitted@v1"], {"MoveCommitted@v1": 1}, b"MoveCommitted@v1"):
        assert decode_event(ref, row.cmd_id, row.at, row.payload) == Undecodable(UNKNOWN_TYPE)


@pytest.mark.parametrize("payload", [None, "text", 3, [], ["a"]])
def test_a_payload_that_is_not_an_object_is_malformed(payload: object) -> None:
    assert decode_event("SessionPaused@v1", "c1", at(1), payload) == Undecodable(MALFORMED)


def test_a_missing_or_mistyped_field_is_malformed_and_quotes_nothing() -> None:
    log = lesson_log()
    for event in log:
        row = encode_event(event)
        for field in list(row.payload):
            if field in ("grade", "category", "qid", "pid", "hint_after", "redirects_after", "frus_after", "asr_confidence", "matcher_score",
                         "matcher_band", "classifier_model", "stop_floor", "input_verdict_ref", "held_out_refs"):
                continue  # optional on the wire
            broken = {k: v for k, v in row.payload.items() if k != field}
            got = decode_event(row.type_ref, row.cmd_id, row.at, broken)
            assert isinstance(got, Undecodable) and got.reason in (MALFORMED, MISSING_ACTIVE_TIME), (row.type_ref, field)
        mistyped = {k: ({"x": 1} if not isinstance(v, dict) else 7) for k, v in row.payload.items()}
        assert decode_event(row.type_ref, row.cmd_id, row.at, mistyped) == Undecodable(MALFORMED), row.type_ref


def test_an_event_with_a_bad_time_or_command_id_is_malformed() -> None:
    row = encode_event(lesson_log()[2])
    assert decode_event(row.type_ref, "", row.at, row.payload) == Undecodable(MALFORMED)
    assert decode_event(row.type_ref, row.cmd_id, "yesterday", row.payload) == Undecodable(MALFORMED)
    assert decode_event(row.type_ref, row.cmd_id, row.at.replace(tzinfo=None), row.payload) == Undecodable(MALFORMED)


def test_a_close_without_active_time_is_unknown_never_zero() -> None:
    row = encode_event(lesson_log()[-1])
    without = {k: v for k, v in row.payload.items() if k != "active_s"}
    assert decode_event(row.type_ref, row.cmd_id, row.at, without) == Undecodable(MISSING_ACTIVE_TIME)
    assert decode_event(row.type_ref, row.cmd_id, row.at, {**without, "active_s": 0}).active_s == 0


JSON = st.recursive(st.none() | st.booleans() | st.integers() | st.text(max_size=8),
                    lambda c: st.lists(c, max_size=3) | st.dictionaries(st.text(max_size=8), c, max_size=4), max_leaves=12)
TYPES = st.sampled_from(["SessionStarted@v1", "ResponseRecorded@v1", "MoveCommitted@v1", "QuestionResolved@v1", "SessionPaused@v1",
                         "SessionResumed@v1", "SessionClosed@v1"])


@given(JSON, TYPES | JSON)
def test_the_decoder_never_raises(payload: object, type_ref: object) -> None:
    """Whatever the schema and the payload are: a list or an object as the schema raised a `TypeError` before TUT-2026-11-29."""
    got = decode_event(type_ref, "c1", at(1), payload)
    assert isinstance(got, Undecodable) or got.cmd_id == "c1"


def test_the_encoder_refuses_what_is_not_an_event() -> None:
    with pytest.raises(TypeError, match="^that is not an event of the lesson$"):
        encode_event("an event")  # type: ignore[arg-type]


# --- the upcaster -------------------------------------------------------------------------------------------------------------


def pre_grade(row: Encoded) -> Encoded:
    """The row as it was written before the grade existed: no `grade` on a response or a resolution."""
    payload = copy.deepcopy(row.payload)
    payload.pop("grade", None)
    return Encoded(row.type_ref, row.cmd_id, row.at, payload)


def test_a_correct_answer_stored_without_a_grade_is_read_as_doubtful() -> None:
    log = lesson_log()
    answer = next(e for e in log if type(e).__name__ == "ResponseRecorded" and e.classification is C.CORRECT and e.grade is Grade.DOUBTFUL)
    old = pre_grade(encode_event(answer))
    got = decode_event(old.type_ref, old.cmd_id, old.at, old.payload)
    assert got.grade is Grade.DOUBTFUL and got.classification is C.CORRECT
    confident = next(e for e in lesson_log() if type(e).__name__ == "ResponseRecorded" and e.grade is Grade.CONFIDENT)
    old = pre_grade(encode_event(confident))
    assert decode_event(old.type_ref, old.cmd_id, old.at, old.payload).grade is Grade.DOUBTFUL  # the conservative reading


def test_a_resolution_stored_without_a_grade_is_read_as_doubtful_when_it_was_correct() -> None:
    log = lesson_log()
    resolved = [e for e in log if type(e).__name__ == "QuestionResolved"]
    assert {e.outcome for e in resolved} == {OutcomeKind.CORRECT}
    for e in resolved:
        old = pre_grade(encode_event(e))
        assert decode_event(old.type_ref, old.cmd_id, old.at, old.payload).grade is Grade.DOUBTFUL


def test_a_response_and_a_resolution_that_are_not_correct_have_no_grade_to_read() -> None:
    L = Lesson(step_s=1).to_question()
    L.hear(C.FRUSTRATED)
    L.say(M.REVEAL, "It is brave. Can you say it?")
    for e in L.log:
        if type(e).__name__ in ("ResponseRecorded", "QuestionResolved"):
            old = pre_grade(encode_event(e))
            assert decode_event(old.type_ref, old.cmd_id, old.at, old.payload).grade is None


def test_a_stream_of_old_rows_rehydrates_to_a_state_that_counts_no_unverified_recall() -> None:
    from socratic_ai_tutor.tutoring.domain import rehydrate
    from tests.property.tutoring import oracles as o
    rows = [pre_grade(encode_event(e)) for e in lesson_log()]
    log = [decode_event(r.type_ref, r.cmd_id, r.at, r.payload) for r in rows]
    state = rehydrate(log)
    assert state.learned == frozenset() and o.j7(state, log) and o.j5(state, log)  # nothing is claimed that the row cannot show


# --- the outbox topics --------------------------------------------------------------------------------------------------------


def test_events_go_to_their_topics() -> None:
    log = lesson_log()
    topics = {}
    for e in log:
        topics.setdefault(type(e).__name__, set()).add(topic_of(e))
    assert topics == {"SessionStarted": {TOPIC_LIFECYCLE}, "SessionPaused": {TOPIC_LIFECYCLE}, "SessionResumed": {TOPIC_LIFECYCLE},
                      "SessionClosed": {TOPIC_LIFECYCLE}, "QuestionResolved": {TOPIC_EVIDENCE}, "MoveCommitted": {None},
                      "ResponseRecorded": {None}}
    assert (TOPIC_EVIDENCE, TOPIC_SAFETY, TOPIC_LIFECYCLE) == ("tutoring.evidence", "tutoring.safety", "tutoring.lifecycle")


def test_an_unsafe_response_goes_to_safety_and_an_unfinished_question_to_no_one() -> None:
    L = Lesson(step_s=1).to_question()
    L.hear(C.UNSAFE, meta=ResponseMeta(input_verdict_ref="verdict-in-1", category="distress"))
    L.say(M.SAFE_RESPONSE, "It is good to tell a grown-up you trust.")
    kinds = [(type(e).__name__, topic_of(e)) for e in L.log]
    assert ("ResponseRecorded", TOPIC_SAFETY) in kinds and ("QuestionResolved", None) in kinds
    unsafe = next(e for e in L.log if type(e).__name__ == "ResponseRecorded" and e.classification is C.UNSAFE)
    assert encode_event(unsafe).payload["input_verdict_ref"] == "verdict-in-1" and encode_event(unsafe).payload["category"] == "distress"
    assert roundtrip(unsafe) == unsafe


def test_the_text_a_row_holds_is_the_redacted_text() -> None:
    answer = Lesson(step_s=1).to_question().hear(C.PARTIAL, text="[NAME] is brave")[0]
    assert isinstance(answer.text, RedactedText) and encode_event(answer).payload["text"] == "[NAME] is brave"
