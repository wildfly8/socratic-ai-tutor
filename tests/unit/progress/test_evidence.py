"""Evidence records and session facts: what the progress context keeps of a session (invariants.md, "The model"; data-model §2)."""

from __future__ import annotations

from dataclasses import FrozenInstanceError, fields
from datetime import UTC, date, datetime, timedelta, timezone

import pytest

from socratic_ai_tutor.progress.domain.evidence import Evidence, Outcome, SessionFact

AT = datetime(2027, 1, 18, 3, 30, tzinfo=UTC)


def make(**changes: object) -> Evidence:
    values: dict[str, object] = dict(
        event_id="evt-1", concept_id="c-modus-ponens", session_id="sess-1", inquiry_id="inq-logic", inquiry_version=1,
        claim_id="claim-1", outcome=Outcome.INDEPENDENT, occurred_at=AT, local_day=date(2027, 1, 18))
    values.update(changes)
    return Evidence(**values)  # type: ignore[arg-type]


def session_fact(**changes: object) -> SessionFact:
    values: dict[str, object] = dict(event_id="evt-9", session_id="sess-1", closed_at=AT, local_day=date(2027, 1, 18),
                                     completed=True, active_seconds=540)
    values.update(changes)
    return SessionFact(**values)  # type: ignore[arg-type]


def test_the_outcomes_are_the_four_that_001_publishes_and_nothing_else() -> None:
    assert [o.name for o in Outcome] == ["INDEPENDENT", "UNVERIFIED", "SUPPORTED", "EXPLAINED"]
    assert [o.value for o in Outcome] == ["independent", "unverified", "supported", "explained"]


def test_an_evidence_record_keeps_exactly_the_fields_of_the_model() -> None:
    # LRN-I4 S4.4: no scaffold level, follow-up or frustration count, grade, label or words is part of the record
    assert [f.name for f in fields(Evidence)] == [
        "event_id", "concept_id", "session_id", "inquiry_id", "inquiry_version", "claim_id", "outcome", "occurred_at", "local_day"]


def test_the_canonical_key_is_the_time_then_the_event_id_then_the_concept() -> None:
    assert make().key == (AT, "evt-1", "c-modus-ponens")
    assert make(event_id="evt-2").key > make(event_id="evt-1").key
    assert make(concept_id="c-b").key > make(concept_id="c-a").key
    assert make(occurred_at=AT + timedelta(seconds=1), event_id="evt-0").key > make().key
    assert make(event_id="evt-2", concept_id="c-a").key > make(event_id="evt-1", concept_id="c-z").key  # the event first


def test_the_identity_of_a_record_is_its_event_and_concept() -> None:
    assert make().identity == ("evt-1", "c-modus-ponens")
    assert make(concept_id="c-other").identity != make().identity


def test_a_record_is_immutable_and_compares_by_value() -> None:
    record = make()
    with pytest.raises(FrozenInstanceError):
        record.outcome = Outcome.EXPLAINED  # type: ignore[misc]
    assert record == make() and record != make(outcome=Outcome.EXPLAINED) and hash(record) == hash(make())


@pytest.mark.parametrize("field,label", [("event_id", "an event id"), ("concept_id", "a concept id"), ("session_id", "a session id"),
                                          ("inquiry_id", "an inquiry id"), ("claim_id", "a claim id")])
@pytest.mark.parametrize("bad", ["", "has space", "x" * 101, None, 7])
def test_an_id_is_a_short_identifier(field: str, label: str, bad: object) -> None:
    with pytest.raises(ValueError, match=f"^{label} is a short identifier$"):
        make(**{field: bad})


@pytest.mark.parametrize("bad", [0, -1, True, 1.5, "1", None])
def test_an_inquiry_version_is_a_positive_integer(bad: object) -> None:
    with pytest.raises(ValueError, match="^an inquiry version is a positive integer$"):
        make(inquiry_version=bad)
    assert make(inquiry_version=1).inquiry_version == 1 and make(inquiry_version=7).inquiry_version == 7


@pytest.mark.parametrize("bad", ["independent", None, 1, "Independent", ["independent"]])
def test_an_outcome_is_one_of_the_enumeration(bad: object) -> None:
    with pytest.raises(ValueError, match="^outcome is one of the four outcomes$"):
        make(outcome=bad)
    for outcome in Outcome:
        assert make(outcome=outcome).outcome is outcome


@pytest.mark.parametrize("bad", [datetime(2027, 1, 18, 3, 30), datetime(2027, 1, 18, 12, 30, tzinfo=timezone(timedelta(hours=9))),
                                 "2027-01-18T03:30:00+00:00", None])
def test_the_time_is_a_utc_time(bad: object) -> None:
    with pytest.raises(ValueError, match="^occurred_at is a UTC time$"):
        make(occurred_at=bad)


def test_a_utc_time_with_another_tzinfo_object_is_accepted() -> None:
    same_instant = datetime(2027, 1, 18, 3, 30, tzinfo=timezone(timedelta(0), "Z"))
    assert make(occurred_at=same_instant).occurred_at == AT


@pytest.mark.parametrize("day,ok", [
    (date(2027, 1, 17), True), (date(2027, 1, 18), True), (date(2027, 1, 19), True),
    (date(2027, 1, 16), False), (date(2027, 1, 20), False),
])
def test_the_local_day_is_within_a_day_of_the_utc_date(day: date, ok: bool) -> None:
    if ok:
        assert make(local_day=day).local_day == day
    else:
        with pytest.raises(ValueError, match="^local_day is the local calendar day of the time$"):
            make(local_day=day)


@pytest.mark.parametrize("bad", ["2027-01-18", None, datetime(2027, 1, 18, 3, 30, tzinfo=UTC), 20270118])
def test_the_local_day_is_a_date(bad: object) -> None:
    with pytest.raises(ValueError, match="^local_day is the local calendar day of the time$"):
        make(local_day=bad)


# --- session facts -----------------------------------------------------------------------------------------------------


def test_a_session_fact_keeps_exactly_the_fields_of_the_model() -> None:
    assert [f.name for f in fields(SessionFact)] == ["event_id", "session_id", "closed_at", "local_day", "completed", "active_seconds"]


@pytest.mark.parametrize("field,label", [("event_id", "an event id"), ("session_id", "a session id")])
@pytest.mark.parametrize("bad", ["", "has space", None])
def test_a_session_fact_id_is_a_short_identifier(field: str, label: str, bad: object) -> None:
    with pytest.raises(ValueError, match=f"^{label} is a short identifier$"):
        session_fact(**{field: bad})


def test_a_session_fact_time_and_day_are_checked_like_evidence() -> None:
    with pytest.raises(ValueError, match="^closed_at is a UTC time$"):
        session_fact(closed_at=datetime(2027, 1, 18, 3, 30))
    with pytest.raises(ValueError, match="^local_day is the local calendar day of the time$"):
        session_fact(local_day=date(2027, 1, 25))


@pytest.mark.parametrize("bad", [1, 0, "yes", None])
def test_completed_is_true_or_false(bad: object) -> None:
    with pytest.raises(ValueError, match="^completed is true or false$"):
        session_fact(completed=bad)
    assert session_fact(completed=False).completed is False


@pytest.mark.parametrize("seconds,ok", [(0, True), (1, True), (86_400, True), (-1, False), (86_401, False),
                                        (True, False), (1.5, False), ("60", False), (None, False)])
def test_active_seconds_lie_between_zero_and_a_day(seconds: object, ok: bool) -> None:
    if ok:
        assert session_fact(active_seconds=seconds).active_seconds == seconds
    else:
        with pytest.raises(ValueError, match="^active_seconds is between 0 and 86400$"):
            session_fact(active_seconds=seconds)
