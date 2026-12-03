"""Intake: the anti-corruption layer from `001-tutoring`'s published language to the progress context's records
(specs/001-tutoring/contracts/session-events.md; LRN-D6, LRN-I4 S4.4). A decoder is total and never quotes its input."""

from __future__ import annotations

import time
from datetime import date, datetime, timedelta, timezone
from zoneinfo import ZoneInfo

import pytest
from hypothesis import given
from hypothesis import strategies as st

from socratic_ai_tutor.progress.application.intake import (
    EVIDENCE_TOPIC,
    LIFECYCLE_TOPIC,
    Delivery,
    DEFAULT_ZONE,
    Dropped,
    Ignored,
    decode_evidence,
    decode_lesson,
    learner_zone,
)
from socratic_ai_tutor.progress.domain.evidence import Evidence, Kind, LessonFact, Outcome

UTC = timezone.utc
KST = timezone(timedelta(hours=9))
AT = datetime(2027, 1, 18, 5, 30, tzinfo=UTC)


def resolved(*, kind: str = "Check", outcome: str = "Correct", hint: int | None = 0, grade: str | None = "Confident", **extra) -> dict:
    payload: dict = {"qid": "q-1", "objective": {"item_id": "item-brave", "version": 3}, "kind": kind, "step": 4,
                     "outcome": outcome, "frus": 2}
    if hint is not None:
        payload["hint"] = hint
    if grade is not None:
        payload["grade"] = grade
    payload.update(extra)
    return payload


DEFAULT = object()


def evidence_delivery(payload: object = DEFAULT, **changes) -> Delivery:
    values = dict(topic=EVIDENCE_TOPIC, event_id="evt-1", learner_id="child-synthetic-1", session_id="sess-1",
                  schema="QuestionResolved@v1", at=AT, payload=resolved() if payload is DEFAULT else payload)
    values.update(changes)
    return Delivery(**values)


def closed(*, status: str = "Completed", active_s: object = 540, **extra) -> Delivery:
    payload: dict = {"status": status}
    if active_s is not None:
        payload["active_s"] = active_s
    payload.update(extra)
    return Delivery(topic=LIFECYCLE_TOPIC, event_id="evt-9", learner_id="child-synthetic-1", session_id="sess-1",
                    schema="SessionClosed@v1", at=AT, payload=payload)


def test_the_topics_are_those_of_the_published_language() -> None:
    assert EVIDENCE_TOPIC == "tutoring.evidence" and LIFECYCLE_TOPIC == "tutoring.lifecycle"


@pytest.mark.parametrize("kind,outcome,hint,grade,expected", [
    ("Elicit", "Correct", 0, None, (Kind.INTRODUCTION, Outcome.ANSWERED)),
    ("Elicit", "Correct", 2, "Confident", (Kind.INTRODUCTION, Outcome.ANSWERED)),
    ("Elicit", "Revealed", 3, None, (Kind.INTRODUCTION, Outcome.REVEALED)),
    ("Check", "Correct", 0, "Confident", (Kind.RECALL, Outcome.INDEPENDENT)),
    ("Check", "Correct", 0, "Doubtful", (Kind.RECALL, Outcome.UNVERIFIED)),
    ("Check", "Correct", 0, None, (Kind.RECALL, Outcome.UNVERIFIED)),  # a v1 event without a grade is read as Doubtful
    ("Check", "Correct", 1, "Confident", (Kind.RECALL, Outcome.SUPPORTED)),
    ("Check", "Correct", 1, "Doubtful", (Kind.RECALL, Outcome.SUPPORTED)),
    ("Check", "Correct", 3, None, (Kind.RECALL, Outcome.SUPPORTED)),
    ("Check", "Revealed", 3, None, (Kind.RECALL, Outcome.FAILED)),
])
def test_a_resolved_question_becomes_introduction_or_recall_evidence(kind, outcome, hint, grade, expected) -> None:
    decoded = decode_evidence(evidence_delivery(resolved(kind=kind, outcome=outcome, hint=hint, grade=grade)), KST)
    assert isinstance(decoded, Evidence) and (decoded.kind, decoded.outcome) == expected


def test_the_record_carries_the_envelope_and_the_objective() -> None:
    decoded = decode_evidence(evidence_delivery(), KST)
    assert decoded == Evidence("evt-1", "sess-1", "item-brave", 3, Kind.RECALL, Outcome.INDEPENDENT, AT, date(2027, 1, 18))


@pytest.mark.parametrize("zone,day", [(UTC, date(2027, 1, 18)), (KST, date(2027, 1, 18)), (timezone(timedelta(hours=-12)), date(2027, 1, 17)),
                                      (timezone(timedelta(hours=14)), date(2027, 1, 18))])
def test_the_local_day_is_the_day_in_the_learners_zone(zone, day: date) -> None:
    assert decode_evidence(evidence_delivery(at=AT), zone).local_day == day


def test_a_lesson_late_in_the_day_in_utc_is_the_next_day_in_seoul() -> None:
    late = datetime(2027, 1, 18, 15, 0, tzinfo=UTC)  # 00:00 on the 19th in Seoul
    assert decode_evidence(evidence_delivery(at=late), ZoneInfo("Asia/Seoul")).local_day == date(2027, 1, 19)
    assert decode_evidence(evidence_delivery(at=late - timedelta(seconds=1)), ZoneInfo("Asia/Seoul")).local_day == date(2027, 1, 18)


def test_the_time_is_taken_as_a_utc_time_whatever_zone_the_envelope_uses() -> None:
    seoul_time = datetime(2027, 1, 18, 14, 30, tzinfo=KST)  # the same instant as AT
    decoded = decode_evidence(evidence_delivery(at=seoul_time), KST)
    assert isinstance(decoded, Evidence) and decoded.occurred_at == AT and decoded.occurred_at.utcoffset() == timedelta(0)


def test_nothing_about_frustration_or_the_hint_level_survives_intake() -> None:
    quiet = decode_evidence(evidence_delivery(resolved(frus=0)), KST)
    upset = decode_evidence(evidence_delivery(resolved(frus=99, mood="sad", classification="Frustrated", text="private words")), KST)
    assert quiet == upset and isinstance(quiet, Evidence)
    assert "99" not in repr(upset) and "sad" not in repr(upset) and "private" not in repr(upset)


def test_the_payload_never_shows_in_a_repr() -> None:
    assert "item-brave" not in repr(evidence_delivery()) and "Correct" not in repr(evidence_delivery())


@pytest.mark.parametrize("schema", ["QuestionResolved@v2", "QuestionResolved", "SessionClosed@v1", "", "questionresolved@v1"])
def test_an_unknown_schema_is_dropped_with_its_reason(schema: str) -> None:
    assert decode_evidence(evidence_delivery(schema=schema), KST) == Dropped("unknown_schema")


def test_an_unfinished_question_is_no_evidence() -> None:
    assert decode_evidence(evidence_delivery(resolved(outcome="Unfinished")), KST) == Dropped("no_evidence")
    assert decode_evidence(evidence_delivery(resolved(kind="Elicit", outcome="Unfinished", hint=None, grade=None)), KST) == Dropped("no_evidence")


def bad_payloads() -> list[tuple[str, object]]:
    objective = {"item_id": "item-brave", "version": 3}
    return [
        ("not a mapping", "Correct"), ("a list", [1, 2]), ("none", None), ("empty", {}),
        ("no objective", resolved(objective=None)), ("objective is a string", resolved(objective="item-brave")),
        ("objective without an item", resolved(objective={"version": 1})),
        ("item id with a space", resolved(objective={"item_id": "item brave", "version": 1})),
        ("item id is a number", resolved(objective={"item_id": 5, "version": 1})),
        ("version zero", resolved(objective={**objective, "version": 0})),
        ("version is a bool", resolved(objective={**objective, "version": True})),
        ("version is a string", resolved(objective={**objective, "version": "1"})),
        ("version missing", resolved(objective={"item_id": "item-brave"})),
        ("unknown kind", resolved(kind="Narrate")), ("kind is a number", resolved(kind=1)), ("kind lower case", resolved(kind="check")),
        ("unknown outcome", resolved(outcome="Partial")), ("outcome missing", {k: v for k, v in resolved().items() if k != "outcome"}),
        ("a check without a hint level", resolved(hint=None)), ("negative hint", resolved(hint=-1)), ("bool hint", resolved(hint=True)),
        ("string hint", resolved(hint="0")), ("float hint", resolved(hint=0.0)),
        ("unknown grade", resolved(grade="Sure")), ("grade is a number", resolved(grade=1)),
    ]


@pytest.mark.parametrize("name,payload", bad_payloads(), ids=[name for name, _ in bad_payloads()])
def test_a_malformed_payload_is_dropped_as_malformed_and_never_raises(name: str, payload: object) -> None:
    assert decode_evidence(evidence_delivery(payload), KST) == Dropped("malformed")  # type: ignore[arg-type]


def test_a_revealed_check_needs_no_grade_and_no_hint_level_is_read_for_an_elicit_that_was_revealed() -> None:
    assert isinstance(decode_evidence(evidence_delivery(resolved(outcome="Revealed", hint=None, grade=None)), KST), Evidence)
    assert isinstance(decode_evidence(evidence_delivery(resolved(kind="Elicit", hint=None, grade=None)), KST), Evidence)


def test_an_envelope_that_the_domain_refuses_is_dropped_as_malformed() -> None:
    for changes in ({"event_id": "has space"}, {"session_id": ""}, {"at": datetime(2027, 1, 18, 5, 30)}, {"at": "2027-01-18"}):
        assert decode_evidence(evidence_delivery(**changes), KST) == Dropped("malformed"), changes


json_like = st.recursive(
    st.none() | st.booleans() | st.integers(-5, 5) | st.floats(allow_nan=False) | st.text(max_size=8),
    lambda children: st.lists(children, max_size=3) | st.dictionaries(st.text(max_size=8), children, max_size=4),
    max_leaves=12)
fields = st.sampled_from(["objective", "kind", "outcome", "hint", "grade", "frus", "item_id", "version"])


@given(st.dictionaries(fields, json_like, max_size=8), st.sampled_from(["QuestionResolved@v1", "x"]))
def test_the_evidence_decoder_is_total(payload: dict, schema: str) -> None:
    result = decode_evidence(evidence_delivery(payload, schema=schema), KST)
    assert isinstance(result, (Evidence, Dropped))
    if isinstance(result, Dropped):
        assert result.reason in {"malformed", "unknown_schema", "no_evidence"}


@given(json_like)
def test_the_evidence_decoder_is_total_for_any_payload(payload: object) -> None:
    result = decode_evidence(evidence_delivery(payload), KST)  # type: ignore[arg-type]
    assert isinstance(result, (Evidence, Dropped))


# --- lifecycle -------------------------------------------------------------------------------------------------------------


def test_a_completed_lesson_becomes_a_lesson_fact() -> None:
    assert decode_lesson(closed(), KST) == LessonFact("evt-9", "sess-1", AT, date(2027, 1, 18), True, 540)


def test_an_ended_lesson_is_a_lesson_fact_that_is_not_completed() -> None:
    assert decode_lesson(closed(status="Ended", reason="ChildStopped", active_s=125), KST) == LessonFact(
        "evt-9", "sess-1", AT, date(2027, 1, 18), False, 125)


def test_the_local_day_of_a_lesson_is_the_day_in_the_learners_zone() -> None:
    late = Delivery(**{**closed().__dict__, "at": datetime(2027, 1, 18, 16, 0, tzinfo=UTC)})
    assert decode_lesson(late, KST).local_day == date(2027, 1, 19) and decode_lesson(late, UTC).local_day == date(2027, 1, 18)


@pytest.mark.parametrize("schema", ["SessionStarted@v1", "SessionPaused@v1", "SessionResumed@v1", "SessionClosed@v2", "Other@v1", ""])
def test_the_other_lifecycle_events_are_ignored(schema: str) -> None:
    assert decode_lesson(Delivery(**{**closed().__dict__, "schema": schema}), KST) == Ignored()


def test_a_closed_lesson_without_active_time_is_dropped_with_that_reason() -> None:
    # 001's SessionClosed@v1 does not publish the active time yet: specs/002-learner-progress LRN-D8, LRN-Q3
    assert decode_lesson(closed(active_s=None), KST) == Dropped("missing_active_time")


@pytest.mark.parametrize("active_s", [-1, 86_401, True, 1.5, "540", []])
def test_a_bad_active_time_is_malformed(active_s: object) -> None:
    assert decode_lesson(closed(active_s=active_s), KST) == Dropped("malformed")


@pytest.mark.parametrize("status", ["Active", "completed", "", None, 3])
def test_a_bad_status_is_malformed(status: object) -> None:
    assert decode_lesson(closed(status=status), KST) == Dropped("malformed")


@pytest.mark.parametrize("payload", ["Completed", None, [], 5])
def test_a_lifecycle_payload_that_is_not_a_mapping_is_malformed(payload: object) -> None:
    assert decode_lesson(Delivery(**{**closed().__dict__, "payload": payload}), KST) == Dropped("malformed")


def test_a_lifecycle_envelope_that_the_domain_refuses_is_malformed() -> None:
    assert decode_lesson(Delivery(**{**closed().__dict__, "event_id": "has space"}), KST) == Dropped("malformed")
    assert decode_lesson(Delivery(**{**closed().__dict__, "at": datetime(2027, 1, 18, 5, 30)}), KST) == Dropped("malformed")
    assert decode_lesson(Delivery(**{**closed().__dict__, "at": "2027-01-18"}), KST) == Dropped("malformed")


def test_the_time_is_utc_whatever_zone_the_machine_runs_in(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("TZ", "Asia/Seoul")
    time.tzset()
    try:
        decoded = decode_evidence(evidence_delivery(), KST)
        assert isinstance(decoded, Evidence) and decoded.occurred_at == AT and decoded.occurred_at.utcoffset() == timedelta(0)
        lesson = decode_lesson(closed(), KST)
        assert isinstance(lesson, LessonFact) and lesson.closed_at.utcoffset() == timedelta(0)
    finally:
        monkeypatch.undo()
        time.tzset()


@given(json_like)
def test_the_lesson_decoder_is_total(payload: object) -> None:
    result = decode_lesson(Delivery(**{**closed().__dict__, "payload": payload}), KST)
    assert isinstance(result, (LessonFact, Dropped, Ignored))


def test_a_delivery_is_immutable_and_hides_its_payload() -> None:
    delivery = closed()
    with pytest.raises(Exception):
        delivery.event_id = "other"  # type: ignore[misc]
    assert "540" not in repr(delivery)


def test_the_learners_zone_is_seoul_unless_configured() -> None:
    assert DEFAULT_ZONE == "Asia/Seoul" and learner_zone().key == "Asia/Seoul" and learner_zone("UTC").key == "UTC"
    late = datetime(2027, 1, 18, 15, 0, tzinfo=UTC)
    assert decode_evidence(evidence_delivery(at=late), learner_zone()).local_day == date(2027, 1, 19)
    assert decode_evidence(evidence_delivery(at=late), learner_zone("UTC")).local_day == date(2027, 1, 18)
