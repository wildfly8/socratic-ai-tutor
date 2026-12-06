"""Intake: the anti-corruption layer from `001-tutoring`'s published language (version 2) to the progress context's records
(specs/001-tutoring/contracts/session-events.md; data-model §4; LRN-D6, LRN-D14, LRN-I4 S4.4). A decoder is total and never quotes
its input."""

from __future__ import annotations

import asyncio
import time
from dataclasses import FrozenInstanceError
from datetime import UTC, date, datetime, timedelta, timezone

import pytest
from hypothesis import given
from hypothesis import strategies as st

from socratic_ai_tutor.progress.application.intake import (
    DEFAULT_ZONE,
    EVIDENCE_TOPIC,
    LIFECYCLE_TOPIC,
    QUESTION_RESOLVED,
    SESSION_CLOSED,
    ConfiguredZone,
    Delivery,
    Dropped,
    Ignored,
    decode_evidence,
    decode_session,
    is_ignored,
)
from socratic_ai_tutor.progress.domain.evidence import Evidence, Outcome, SessionFact

PST = timezone(timedelta(hours=-8))
AEDT = timezone(timedelta(hours=11))
AT = datetime(2027, 1, 18, 5, 30, tzinfo=UTC)
CLAIM = {"inquiry_id": "inq-logic", "version": 3, "claim_id": "claim-2"}


def resolved(*, evidence: object = "Independent", concepts: object = ("c-modus-ponens",), claim: object = CLAIM, **extra: object) -> dict:
    payload: dict = {"qid": "q-1", "claim": claim, "concepts": list(concepts) if isinstance(concepts, tuple) else concepts, "step": 4,
                     "review": False, "outcome": "Articulated", "evidence": evidence, "grade": "Confident", "ladder": 1, "follow": 2,
                     "frus": 2}
    payload.update(extra)
    return {key: value for key, value in payload.items() if value is not ABSENT}


ABSENT = object()
DEFAULT = object()


def evidence_delivery(payload: object = DEFAULT, **changes: object) -> Delivery:
    values: dict = dict(topic=EVIDENCE_TOPIC, event_id="evt-1", learner_id="learner-synthetic-1", session_id="sess-1",
                        schema=QUESTION_RESOLVED, at=AT, payload=resolved() if payload is DEFAULT else payload)
    values.update(changes)
    return Delivery(**values)


def closed(*, status: object = "Completed", active_s: object = 540, **extra: object) -> Delivery:
    payload: dict = {"status": status}
    if active_s is not ABSENT:
        payload["active_s"] = active_s
    payload.update(extra)
    return Delivery(topic=LIFECYCLE_TOPIC, event_id="evt-9", learner_id="learner-synthetic-1", session_id="sess-1",
                    schema=SESSION_CLOSED, at=AT, payload=payload)


def records(decoded: object) -> tuple[Evidence, ...]:
    assert isinstance(decoded, tuple) and all(isinstance(e, Evidence) for e in decoded), decoded
    return decoded


def test_the_topics_and_the_schemas_are_those_of_the_published_language() -> None:
    assert EVIDENCE_TOPIC == "tutoring.evidence" and LIFECYCLE_TOPIC == "tutoring.lifecycle"
    assert QUESTION_RESOLVED == "QuestionResolved@v2" and SESSION_CLOSED == "SessionClosed@v2"


@pytest.mark.parametrize("published,outcome", [
    ("Independent", Outcome.INDEPENDENT), ("Unverified", Outcome.UNVERIFIED), ("Supported", Outcome.SUPPORTED),
    ("Explained", Outcome.EXPLAINED)])
def test_the_evidence_of_a_resolved_question_is_the_outcome_as_it_is_published(published: str, outcome: Outcome) -> None:
    (record,) = records(decode_evidence(evidence_delivery(resolved(evidence=published)), UTC))
    assert record.outcome is outcome


def test_the_outcome_and_the_grade_are_never_read_to_decide_the_evidence() -> None:
    # progress conforms to 001's evidence and does not re-derive it (LRN-D14): the other fields can say anything
    for extra in ({"outcome": "Explained"}, {"grade": "Doubtful"}, {"ladder": 4}, {"outcome": "Articulated", "grade": None}):
        (record,) = records(decode_evidence(evidence_delivery(resolved(evidence="Independent", **extra)), UTC))
        assert record.outcome is Outcome.INDEPENDENT, extra


def test_the_record_carries_the_envelope_and_the_claim() -> None:
    (record,) = records(decode_evidence(evidence_delivery(), UTC))
    assert record == Evidence("evt-1", "c-modus-ponens", "sess-1", "inq-logic", 3, "claim-2", Outcome.INDEPENDENT, AT, date(2027, 1, 18))


def test_one_record_is_made_for_each_distinct_concept_of_the_claim_in_order() -> None:
    decoded = records(decode_evidence(evidence_delivery(resolved(concepts=("c-b", "c-a", "c-b", "c-c", "c-a"))), UTC))
    assert [e.concept_id for e in decoded] == ["c-b", "c-a", "c-c"]
    assert {(e.event_id, e.session_id, e.inquiry_id, e.inquiry_version, e.claim_id, e.outcome, e.occurred_at, e.local_day)
            for e in decoded} == {("evt-1", "sess-1", "inq-logic", 3, "claim-2", Outcome.INDEPENDENT, AT, date(2027, 1, 18))}


@pytest.mark.parametrize("zone,day", [(UTC, date(2027, 1, 18)), (PST, date(2027, 1, 17)), (AEDT, date(2027, 1, 18)),
                                      (timezone(timedelta(hours=-12)), date(2027, 1, 17)), (timezone(timedelta(hours=14)), date(2027, 1, 18))])
def test_the_local_day_is_the_day_in_the_learners_zone(zone: timezone, day: date) -> None:
    (record,) = records(decode_evidence(evidence_delivery(at=AT), zone))
    assert record.local_day == day  # 05:30 UTC


def test_the_local_day_changes_at_the_local_midnight() -> None:
    before = datetime(2027, 1, 18, 7, 59, 59, tzinfo=UTC)  # 23:59:59 on the 17th at UTC-8
    (a,) = records(decode_evidence(evidence_delivery(at=before), PST))
    (b,) = records(decode_evidence(evidence_delivery(at=before + timedelta(seconds=1)), PST))
    assert (a.local_day, b.local_day) == (date(2027, 1, 17), date(2027, 1, 18))


def test_the_time_is_taken_as_a_utc_time_whatever_zone_the_envelope_uses() -> None:
    other = datetime(2027, 1, 17, 21, 30, tzinfo=PST)  # the same instant as AT
    (record,) = records(decode_evidence(evidence_delivery(at=other), UTC))
    assert record.occurred_at == AT and record.occurred_at.utcoffset() == timedelta(0)


def test_nothing_about_the_grade_the_labels_the_scaffold_or_the_words_survives_intake() -> None:
    quiet = records(decode_evidence(evidence_delivery(resolved()), UTC))
    upset = records(decode_evidence(evidence_delivery(resolved(
        ladder=4, follow=9, frus=99, grade="Doubtful", label="Frustrated", mood="sad", text="private words", labels=["Claim", "Uncertain"])), UTC))
    assert quiet == upset
    assert "99" not in repr(upset) and "sad" not in repr(upset) and "private" not in repr(upset) and "Frustrated" not in repr(upset)


def test_the_payload_never_shows_in_a_repr() -> None:
    assert "c-modus-ponens" not in repr(evidence_delivery()) and "Independent" not in repr(evidence_delivery())


@pytest.mark.parametrize("schema", ["QuestionResolved@v1", "QuestionResolved@v3", "QuestionResolved", "SessionClosed@v2", "", "questionresolved@v2",
                                    "ResponseRecorded@v2"])
def test_an_unknown_schema_is_dropped_with_its_reason(schema: str) -> None:
    assert decode_evidence(evidence_delivery(schema=schema), UTC) == Dropped("unknown_schema")


def test_an_unfinished_question_is_no_evidence() -> None:
    assert decode_evidence(evidence_delivery(resolved(outcome="Unfinished", evidence=ABSENT)), UTC) == Dropped("no_evidence")
    assert decode_evidence(evidence_delivery(resolved(outcome="Unfinished", evidence=ABSENT, concepts=(), claim=ABSENT)), UTC) == Dropped("no_evidence")


def test_a_resolved_question_with_no_concepts_is_dropped_with_that_reason() -> None:
    assert decode_evidence(evidence_delivery(resolved(concepts=())), UTC) == Dropped("no_concepts")


def bad_payloads() -> list[tuple[str, object]]:
    return [
        ("not a mapping", "Independent"), ("a list", [1, 2]), ("none", None), ("empty", {}),
        ("no evidence", resolved(evidence=ABSENT)), ("evidence is none", resolved(evidence=None)),
        ("unknown evidence", resolved(evidence="Mastered")), ("evidence in lower case", resolved(evidence="independent")),
        ("evidence is a number", resolved(evidence=1)), ("evidence is a list", resolved(evidence=["Independent"])),
        ("no claim", resolved(claim=ABSENT)), ("claim is none", resolved(claim=None)), ("claim is a string", resolved(claim="claim-2")),
        ("claim without an inquiry", resolved(claim={"version": 1, "claim_id": "c"})),
        ("claim without a version", resolved(claim={"inquiry_id": "i", "claim_id": "c"})),
        ("claim without a claim id", resolved(claim={"inquiry_id": "i", "version": 1})),
        ("inquiry id with a space", resolved(claim={**CLAIM, "inquiry_id": "inq logic"})),
        ("inquiry id is a number", resolved(claim={**CLAIM, "inquiry_id": 5})),
        ("claim id with a space", resolved(claim={**CLAIM, "claim_id": "claim 2"})),
        ("version zero", resolved(claim={**CLAIM, "version": 0})), ("version is a bool", resolved(claim={**CLAIM, "version": True})),
        ("version is a string", resolved(claim={**CLAIM, "version": "1"})),
        ("concepts missing", resolved(concepts=ABSENT)), ("concepts is none", resolved(concepts=None)),
        ("concepts is a string", resolved(concepts="c-modus-ponens")), ("concepts is a mapping", resolved(concepts={"c-a": 1})),
        ("a concept id with a space", resolved(concepts=("c-a", "c b"))), ("a concept id is a number", resolved(concepts=("c-a", 5))),
        ("a concept id is empty", resolved(concepts=("",))), ("a concept id is none", resolved(concepts=(None,))),
        ("a concept id is too long", resolved(concepts=("x" * 101,))),
    ]


@pytest.mark.parametrize("name,payload", bad_payloads(), ids=[name for name, _ in bad_payloads()])
def test_a_malformed_payload_is_dropped_as_malformed_and_never_raises(name: str, payload: object) -> None:
    assert decode_evidence(evidence_delivery(payload), UTC) == Dropped("malformed")


def test_a_malformed_row_is_malformed_even_when_it_has_no_concepts() -> None:
    assert decode_evidence(evidence_delivery(resolved(concepts=(), claim=ABSENT)), UTC) == Dropped("malformed")
    assert decode_evidence(evidence_delivery(resolved(concepts=(), evidence="Mastered")), UTC) == Dropped("malformed")


@pytest.mark.parametrize("claim,changes", [
    ({**CLAIM, "inquiry_id": "inq logic"}, {}), ({**CLAIM, "claim_id": "claim 2"}, {}),
    ({**CLAIM, "inquiry_id": "inq logic", "claim_id": "claim 2"}, {}), (CLAIM, {"event_id": "has space"}), (CLAIM, {"session_id": ""}),
], ids=["inquiry id", "claim id", "both ids of the claim", "event id", "session id"])
def test_one_bad_id_makes_a_row_without_concepts_malformed_and_not_empty(claim: object, changes: dict) -> None:
    # the check of the ids comes before the check for concepts: any one bad id of the claim or of the envelope is enough
    assert decode_evidence(evidence_delivery(resolved(concepts=(), claim=claim), **changes), UTC) == Dropped("malformed")


def test_an_envelope_that_the_domain_refuses_is_dropped_as_malformed() -> None:
    for changes in ({"event_id": "has space"}, {"session_id": ""}, {"at": datetime(2027, 1, 18, 5, 30)}, {"at": "2027-01-18"}):
        assert decode_evidence(evidence_delivery(**changes), UTC) == Dropped("malformed"), changes


def test_a_time_at_the_edge_of_the_calendar_is_dropped_as_malformed_and_never_raises() -> None:
    # a row's time can be any datetime: converting it to UTC or to the learner's zone must not escape as an OverflowError
    edges = [(datetime.min.replace(tzinfo=UTC), PST),  # the day before the first day of the calendar
             (datetime.max.replace(tzinfo=UTC), AEDT),  # the day after the last
             (datetime(9999, 12, 31, 23, 59, tzinfo=PST), UTC)]  # not even a UTC time
    for edge, zone in edges:
        assert decode_evidence(evidence_delivery(at=edge), zone) == Dropped("malformed"), edge
        assert decode_session(Delivery(**{**closed().__dict__, "at": edge}), zone) == Dropped("malformed"), edge


json_like = st.recursive(
    st.none() | st.booleans() | st.integers(-5, 5) | st.floats(allow_nan=False) | st.text(max_size=8),
    lambda children: st.lists(children, max_size=3) | st.dictionaries(st.text(max_size=8), children, max_size=4),
    max_leaves=12)
fields = st.sampled_from(["claim", "concepts", "outcome", "evidence", "grade", "frus", "inquiry_id", "version", "claim_id", "review"])


@given(st.dictionaries(fields, json_like, max_size=8), st.sampled_from([QUESTION_RESOLVED, "x"]))
def test_the_evidence_decoder_is_total(payload: dict, schema: str) -> None:
    result = decode_evidence(evidence_delivery(payload, schema=schema), UTC)
    if isinstance(result, Dropped):
        assert result.reason in {"malformed", "unknown_schema", "no_evidence", "no_concepts"}
    else:
        assert len(result) >= 1 and all(isinstance(e, Evidence) for e in result)


@given(json_like)
def test_the_evidence_decoder_is_total_for_any_payload(payload: object) -> None:
    result = decode_evidence(evidence_delivery(payload), UTC)
    assert isinstance(result, (tuple, Dropped))


@given(st.lists(st.sampled_from(["c-a", "c-b", "c-c", "c-d"]), min_size=1, max_size=8))
def test_the_records_are_the_distinct_concepts_in_the_order_of_first_appearance(concepts: list[str]) -> None:
    decoded = records(decode_evidence(evidence_delivery(resolved(concepts=tuple(concepts))), UTC))
    assert [e.concept_id for e in decoded] == list(dict.fromkeys(concepts))


# --- lifecycle -------------------------------------------------------------------------------------------------------------


def test_a_completed_session_becomes_a_session_fact() -> None:
    assert decode_session(closed(), UTC) == SessionFact("evt-9", "sess-1", AT, date(2027, 1, 18), True, 540)


@pytest.mark.parametrize("reason", ["LearnerStopped", "TimeBudget", "Safety", "GuardianStopped", "ConsentRevoked", "Abandoned", "ProtocolWindow"])
def test_a_session_that_ended_for_any_reason_is_an_ended_session_fact(reason: str) -> None:
    assert decode_session(closed(status="Ended", reason=reason, active_s=125), UTC) == SessionFact(
        "evt-9", "sess-1", AT, date(2027, 1, 18), False, 125)


def test_the_local_day_of_a_session_is_the_day_in_the_learners_zone() -> None:
    late = Delivery(**{**closed().__dict__, "at": datetime(2027, 1, 18, 16, 0, tzinfo=UTC)})
    fact = decode_session(late, AEDT)
    assert isinstance(fact, SessionFact) and fact.local_day == date(2027, 1, 19)
    fact = decode_session(late, UTC)
    assert isinstance(fact, SessionFact) and fact.local_day == date(2027, 1, 18)


@pytest.mark.parametrize("schema", ["SessionStarted@v2", "SessionPaused@v2", "SessionResumed@v2"])
def test_a_session_that_started_paused_or_resumed_is_ignored(schema: str) -> None:
    assert decode_session(Delivery(**{**closed().__dict__, "schema": schema}), UTC) == Ignored()


@pytest.mark.parametrize("schema", ["SessionStarted@v2", "SessionPaused@v2", "SessionResumed@v2"])
def test_the_consumer_can_tell_an_ignored_delivery_before_it_reads_the_learners_zone(schema: str) -> None:
    lifecycle = Delivery(**{**closed().__dict__, "schema": schema})
    assert is_ignored(lifecycle) is True
    assert is_ignored(Delivery(**{**lifecycle.__dict__, "topic": EVIDENCE_TOPIC})) is False  # only the lifecycle topic carries them
    assert is_ignored(closed()) is False and is_ignored(evidence_delivery()) is False
    assert is_ignored(Delivery(**{**closed().__dict__, "schema": "SessionStarted@v1"})) is False  # a withdrawn version is a drop


@pytest.mark.parametrize("schema", ["SessionStarted@v1", "SessionPaused@v1", "SessionResumed@v1", "SessionClosed@v1", "SessionClosed", "Other@v2", ""])
def test_any_other_schema_on_the_lifecycle_topic_is_dropped_with_its_reason(schema: str) -> None:
    assert decode_session(Delivery(**{**closed().__dict__, "schema": schema}), UTC) == Dropped("unknown_schema")


def test_a_closed_session_without_active_time_is_dropped_with_that_reason_never_read_as_zero() -> None:
    assert decode_session(closed(active_s=ABSENT), UTC) == Dropped("missing_active_time")
    assert decode_session(closed(active_s=None), UTC) == Dropped("missing_active_time")
    assert isinstance(decode_session(closed(active_s=0), UTC), SessionFact)


@pytest.mark.parametrize("active_s", [-1, 86_401, True, 1.5, "540", []])
def test_a_bad_active_time_is_malformed(active_s: object) -> None:
    assert decode_session(closed(active_s=active_s), UTC) == Dropped("malformed")


@pytest.mark.parametrize("status", ["Active", "completed", "", None, 3, ["Completed"]])
def test_a_bad_status_is_malformed(status: object) -> None:
    assert decode_session(closed(status=status), UTC) == Dropped("malformed")


@pytest.mark.parametrize("payload", ["Completed", None, [], 5])
def test_a_lifecycle_payload_that_is_not_a_mapping_is_malformed(payload: object) -> None:
    assert decode_session(Delivery(**{**closed().__dict__, "payload": payload}), UTC) == Dropped("malformed")


def test_a_lifecycle_envelope_that_the_domain_refuses_is_malformed() -> None:
    assert decode_session(Delivery(**{**closed().__dict__, "event_id": "has space"}), UTC) == Dropped("malformed")
    assert decode_session(Delivery(**{**closed().__dict__, "at": datetime(2027, 1, 18, 5, 30)}), UTC) == Dropped("malformed")
    assert decode_session(Delivery(**{**closed().__dict__, "at": "2027-01-18"}), UTC) == Dropped("malformed")


def test_the_time_is_utc_whatever_zone_the_machine_runs_in(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("TZ", "Pacific/Auckland")
    time.tzset()
    try:
        (record,) = records(decode_evidence(evidence_delivery(), UTC))
        assert record.occurred_at == AT and record.occurred_at.utcoffset() == timedelta(0) and record.local_day == date(2027, 1, 18)
        fact = decode_session(closed(), UTC)
        assert isinstance(fact, SessionFact) and fact.closed_at.utcoffset() == timedelta(0)
    finally:
        monkeypatch.undo()
        time.tzset()


@given(json_like)
def test_the_session_decoder_is_total(payload: object) -> None:
    result = decode_session(Delivery(**{**closed().__dict__, "payload": payload}), UTC)
    assert isinstance(result, (SessionFact, Dropped, Ignored))


def test_a_delivery_is_immutable_and_hides_its_payload() -> None:
    delivery = closed()
    with pytest.raises(FrozenInstanceError):
        delivery.event_id = "other"  # type: ignore[misc]
    assert "540" not in repr(delivery)


# --- the learner's zone ----------------------------------------------------------------------------------------------------


def test_the_learners_zone_is_utc_unless_configured() -> None:
    assert DEFAULT_ZONE == "UTC"
    assert asyncio.run(ConfiguredZone().zone_of("learner-synthetic-1")) == UTC
    late = datetime(2027, 1, 18, 7, 0, tzinfo=UTC)
    assert records(decode_evidence(evidence_delivery(at=late), asyncio.run(ConfiguredZone().zone_of("x"))))[0].local_day == date(2027, 1, 18)
    pacific = asyncio.run(ConfiguredZone("America/Los_Angeles").zone_of("x"))
    assert records(decode_evidence(evidence_delivery(at=late), pacific))[0].local_day == date(2027, 1, 17)


def test_a_zone_can_be_given_as_a_name_or_as_a_tzinfo_and_is_the_same_for_every_learner() -> None:
    by_name, by_object = ConfiguredZone("Pacific/Auckland"), ConfiguredZone(AEDT)
    assert asyncio.run(by_name.zone_of("a")) is asyncio.run(by_name.zone_of("b")) and asyncio.run(by_object.zone_of("a")) is AEDT


def test_an_unknown_zone_name_is_refused_when_it_is_configured() -> None:
    with pytest.raises(ValueError, match="^the configured time zone is not a name of the time zone database$"):
        ConfiguredZone("Not/AZone")
