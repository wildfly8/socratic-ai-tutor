"""Evidence records and lesson facts: what the progress context keeps of a lesson (invariants.md, "The model")."""

from __future__ import annotations

from dataclasses import FrozenInstanceError, fields
from datetime import date, datetime, timedelta, timezone

import pytest

from socratic_ai_tutor.progress.domain.evidence import Evidence, Kind, LessonFact, Outcome

UTC = timezone.utc
AT = datetime(2027, 1, 18, 3, 30, tzinfo=UTC)


def make(**changes) -> Evidence:
    values = dict(event_id="evt-1", session_id="sess-1", item_id="item-brave", item_version=1, kind=Kind.INTRODUCTION,
                  outcome=Outcome.ANSWERED, occurred_at=AT, local_day=date(2027, 1, 18))
    values.update(changes)
    return Evidence(**values)


def lesson(**changes) -> LessonFact:
    values = dict(event_id="evt-9", session_id="sess-1", closed_at=AT, local_day=date(2027, 1, 18), completed=True,
                  active_seconds=540)
    values.update(changes)
    return LessonFact(**values)


def test_an_evidence_record_keeps_exactly_the_fields_of_the_model() -> None:
    # LRN-I4 S4.4: no hint count, frustration count, grade or classification is part of the record
    assert [f.name for f in fields(Evidence)] == [
        "event_id", "session_id", "item_id", "item_version", "kind", "outcome", "occurred_at", "local_day"]


def test_the_canonical_key_is_the_time_then_the_event_id() -> None:
    assert make().key == (AT, "evt-1")
    assert make(event_id="evt-2").key > make(event_id="evt-1").key
    assert make(occurred_at=AT + timedelta(seconds=1), event_id="evt-0").key > make().key


def test_a_record_is_immutable_and_compares_by_value() -> None:
    record = make()
    with pytest.raises(FrozenInstanceError):
        record.outcome = Outcome.REVEALED  # type: ignore[misc]
    assert record == make() and record != make(outcome=Outcome.REVEALED) and hash(record) == hash(make())


@pytest.mark.parametrize("field,label", [("event_id", "an event id"), ("session_id", "a session id"), ("item_id", "an item id")])
@pytest.mark.parametrize("bad", ["", "has space", "x" * 101, None, 7])
def test_an_id_is_a_short_identifier(field: str, label: str, bad: object) -> None:
    with pytest.raises(ValueError, match=f"^{label} is a short identifier$"):
        make(**{field: bad})


@pytest.mark.parametrize("bad", [0, -1, True, 1.5, "1", None])
def test_an_item_version_is_a_positive_integer(bad: object) -> None:
    with pytest.raises(ValueError, match="^an item version is a positive integer$"):
        make(item_version=bad)
    assert make(item_version=1).item_version == 1 and make(item_version=7).item_version == 7


@pytest.mark.parametrize("bad", ["introduction", None, 1, Outcome.ANSWERED])
def test_the_kind_is_an_introduction_or_a_recall(bad: object) -> None:
    with pytest.raises(ValueError, match="^kind is an introduction or a recall$"):
        make(kind=bad)


@pytest.mark.parametrize("kind,good", [
    (Kind.INTRODUCTION, [Outcome.ANSWERED, Outcome.REVEALED]),
    (Kind.RECALL, [Outcome.INDEPENDENT, Outcome.UNVERIFIED, Outcome.SUPPORTED, Outcome.FAILED]),
])
def test_an_outcome_must_fit_its_kind(kind: Kind, good: list[Outcome]) -> None:
    for outcome in Outcome:
        if outcome in good:
            assert make(kind=kind, outcome=outcome).outcome is outcome
        else:
            with pytest.raises(ValueError, match="^the outcome does not fit the kind$"):
                make(kind=kind, outcome=outcome)


@pytest.mark.parametrize("bad", ["answered", None, 3, [Outcome.ANSWERED]])
def test_an_outcome_is_one_of_the_enumeration(bad: object) -> None:
    with pytest.raises(ValueError, match="^the outcome does not fit the kind$"):
        make(outcome=bad)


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


# --- lesson facts -----------------------------------------------------------------------------------------------------


def test_a_lesson_fact_keeps_exactly_the_fields_of_the_model() -> None:
    assert [f.name for f in fields(LessonFact)] == [
        "event_id", "session_id", "closed_at", "local_day", "completed", "active_seconds"]


@pytest.mark.parametrize("field,label", [("event_id", "an event id"), ("session_id", "a session id")])
@pytest.mark.parametrize("bad", ["", "has space", None])
def test_a_lesson_fact_id_is_a_short_identifier(field: str, label: str, bad: object) -> None:
    with pytest.raises(ValueError, match=f"^{label} is a short identifier$"):
        lesson(**{field: bad})


def test_a_lesson_fact_time_and_day_are_checked_like_evidence() -> None:
    with pytest.raises(ValueError, match="^closed_at is a UTC time$"):
        lesson(closed_at=datetime(2027, 1, 18, 3, 30))
    with pytest.raises(ValueError, match="^local_day is the local calendar day of the time$"):
        lesson(local_day=date(2027, 1, 25))


@pytest.mark.parametrize("bad", [1, 0, "yes", None])
def test_completed_is_true_or_false(bad: object) -> None:
    with pytest.raises(ValueError, match="^completed is true or false$"):
        lesson(completed=bad)
    assert lesson(completed=False).completed is False


@pytest.mark.parametrize("seconds,ok", [(0, True), (1, True), (86_400, True), (-1, False), (86_401, False),
                                        (True, False), (1.5, False), ("60", False), (None, False)])
def test_active_seconds_lie_between_zero_and_a_day(seconds: object, ok: bool) -> None:
    if ok:
        assert lesson(active_seconds=seconds).active_seconds == seconds
    else:
        with pytest.raises(ValueError, match="^active_seconds is between 0 and 86400$"):
            lesson(active_seconds=seconds)
