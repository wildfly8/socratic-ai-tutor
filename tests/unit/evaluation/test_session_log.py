"""What the evaluation reads of a lesson (specs/007-evaluation T011, EVL-D9, EVL-P2): the session event in `001`'s published language, its decoder, its
label (the shape of the log around a failure, never its words), its canonical data and digest, and the excerpt of a log."""

from __future__ import annotations

import hashlib
import json
from dataclasses import replace
from typing import Any

import pytest

from socratic_ai_tutor.evaluation.domain.reader import Invalid, SpecError
from socratic_ai_tutor.evaluation.domain.session_log import (
    LogView,
    SessionEvent,
    SpokenUtterance,
    Violation,
    excerpt,
    log_digest,
    parse_session_event,
)

AT = "2027-01-18T09:00:00+00:00"


def event(version: int = 1, type_: str = "MoveCommitted", payload: dict[str, Any] | None = None, **changes: Any) -> SessionEvent:
    fields: dict[str, Any] = {"version": version, "cmd_id": f"cmd-{version}", "type": type_, "at": AT, "payload": payload or {}, "event_id": f"evt-{version}"}
    fields.update(changes)
    return SessionEvent(**fields)


def row(**changes: Any) -> dict[str, Any]:
    base: dict[str, Any] = {"version": 3, "cmd_id": "cmd-3", "type": "MoveCommitted@v1", "at": AT, "payload": {"move": "Hint"}}
    base.update(changes)
    return {k: v for k, v in base.items() if v is not ...}


# --- the label: the shape of an event ------------------------------------------------------------------------------------------


@pytest.mark.parametrize(("e", "expected"), [
    (event(5, "MoveCommitted", {"move": "Hint", "text": "words of a lesson"}), "5:MoveCommitted:Hint"),
    (event(4, "ResponseRecorded", {"classification": "Incorrect", "text": "words of a child"}), "4:ResponseRecorded:Incorrect"),
    (event(7, "QuestionResolved", {"outcome": "Revealed"}), "7:QuestionResolved:Revealed"),
    (event(8, "SessionClosed", {"status": "Ended", "reason": "ChildStopped"}), "8:SessionClosed:Ended"),
    (event(2, "SessionPaused", {"reason": "Disconnected"}), "2:SessionPaused"),
    (event(1, "SessionStarted", {}), "1:SessionStarted"),
    (event(6, "QuestionResolved", {"outcome": "Correct", "status": "x"}), "6:QuestionResolved:Correct"),  # the outcome comes before the status
    (event(9, "SessionClosed", {"outcome": "", "status": "Completed"}), "9:SessionClosed:Completed"),  # an empty outcome is no outcome
])
def test_the_label_of_an_event_is_its_version_type_and_the_one_word_that_describes_it_and_never_its_text(e: SessionEvent, expected: str) -> None:
    assert e.label() == expected
    assert "words" not in e.label()


def test_a_move_is_read_only_from_a_move_event_and_a_classification_only_from_a_response() -> None:
    assert event(1, "MoveCommitted", {"move": "Ask", "classification": "Correct"}).move == "Ask"
    assert event(1, "MoveCommitted", {"move": "Ask", "classification": "Correct"}).classification is None
    assert event(1, "ResponseRecorded", {"move": "Ask", "classification": "Correct"}).move is None
    assert event(1, "ResponseRecorded", {"move": "Ask", "classification": "Correct"}).classification == "Correct"
    assert event(1, "SessionClosed", {"move": "Ask", "classification": "Correct"}).move is None
    assert event(1, "MoveCommitted", {}).move is None and event(1, "ResponseRecorded", {}).classification is None
    assert event(3, "ResponseRecorded", {"move": "Ask", "classification": "Silence"}).label() == "3:ResponseRecorded:Silence"  # a response's move is not read


def test_an_events_data_is_every_field_of_the_envelope_and_its_payload_and_nothing_else() -> None:
    e = event(5, "MoveCommitted", {"move": "Hint", "text": "t"}, cmd_id="c-5", event_id="e-5")
    assert e.to_data() == {"event_id": "e-5", "version": 5, "cmd_id": "c-5", "type": "MoveCommitted", "at": AT, "payload": {"move": "Hint", "text": "t"}}
    payload = {"move": "Hint"}
    data = event(1, payload=payload).to_data()
    data["payload"]["move"] = "changed"
    assert payload == {"move": "Hint"}  # a copy: the event is not changed through its data
    assert event(1).event_id == "evt-1" and SessionEvent(1, "c", "T", AT, {}).event_id == ""


def test_what_an_event_shows_of_itself_stays_out_of_its_repr() -> None:
    assert "words of a child" not in repr(event(1, "ResponseRecorded", {"text": "words of a child"}))
    assert "words" not in repr(SpokenUtterance("words of a lesson", "evt-1"))
    assert SpokenUtterance("t").event_id is None and SpokenUtterance("t").kind == "Allow"


# --- the decoder of a published row ----------------------------------------------------------------------------------------------


def test_a_published_row_is_an_event_with_its_schema_suffix_removed_and_an_event_id_if_it_has_one() -> None:
    parsed = parse_session_event(row(event_id="evt-3"))
    assert parsed == SessionEvent(3, "cmd-3", "MoveCommitted", AT, {"move": "Hint"}, "evt-3")
    bare = parse_session_event(row(type="SessionClosed"))
    assert bare == SessionEvent(3, "cmd-3", "SessionClosed", AT, {"move": "Hint"}, "")  # no event id: none is invented
    assert isinstance(parsed, SessionEvent) and parsed.payload == {"move": "Hint"}


def test_the_row_may_carry_the_session_and_the_schema_which_the_event_does_not_keep() -> None:
    parsed = parse_session_event(row(session_id="s-1", schema="MoveCommitted@v1", event_id="e"))
    assert parsed == SessionEvent(3, "cmd-3", "MoveCommitted", AT, {"move": "Hint"}, "e")


@pytest.mark.parametrize(("changes", "errors"), [
    ({"version": ...}, [SpecError("missing_field", "version")]),
    ({"cmd_id": ...}, [SpecError("missing_field", "cmd_id")]),
    ({"type": ...}, [SpecError("missing_field", "type")]),
    ({"at": ...}, [SpecError("missing_field", "at")]),
    ({"payload": ...}, [SpecError("missing_field", "payload")]),
    ({"version": 0}, [SpecError("bad_value", "version")]),
    ({"version": -3}, [SpecError("bad_value", "version")]),
    ({"version": True}, [SpecError("bad_type", "version")]),
    ({"version": "3"}, [SpecError("bad_type", "version")]),
    ({"version": 3.0}, [SpecError("bad_type", "version")]),
    ({"cmd_id": ""}, [SpecError("empty", "cmd_id")]),
    ({"cmd_id": " "}, [SpecError("empty", "cmd_id")]),
    ({"cmd_id": 7}, [SpecError("bad_type", "cmd_id")]),
    ({"cmd_id": "c" * 101}, [SpecError("too_long", "cmd_id")]),
    ({"type": "moveCommitted"}, [SpecError("bad_value", "type")]),
    ({"type": "Move Committed"}, [SpecError("bad_value", "type")]),
    ({"type": "MoveCommitted@v"}, [SpecError("bad_value", "type")]),
    ({"type": "MoveCommitted@1"}, [SpecError("bad_value", "type")]),
    ({"type": "M" * 81}, [SpecError("too_long", "type")]),
    ({"type": 5}, [SpecError("bad_type", "type")]),
    ({"type": ""}, [SpecError("empty", "type")]),
    ({"at": "2" * 41}, [SpecError("too_long", "at")]),
    ({"at": ""}, [SpecError("empty", "at")]),
    ({"at": 5}, [SpecError("bad_type", "at")]),
    ({"payload": []}, [SpecError("bad_type", "payload")]),
    ({"payload": None}, [SpecError("bad_type", "payload")]),
    ({"payload": "text"}, [SpecError("bad_type", "payload")]),
    ({"event_id": ""}, [SpecError("empty", "event_id")]),
    ({"event_id": 7}, [SpecError("bad_type", "event_id")]),
    ({"event_id": "e" * 101}, [SpecError("too_long", "event_id")]),
    ({"colour": "red"}, [SpecError("unknown_field", "")]),
    ({"version": 0, "cmd_id": "", "payload": []}, [SpecError("bad_value", "version"), SpecError("empty", "cmd_id"), SpecError("bad_type", "payload")]),
])
def test_a_row_that_is_not_an_event_is_refused_with_every_error_found_and_their_paths(changes: dict[str, Any], errors: list[SpecError]) -> None:
    refused = parse_session_event(row(**changes))
    assert isinstance(refused, Invalid) and list(refused.errors) == errors


def test_the_longest_names_that_are_allowed_are_allowed() -> None:
    parsed = parse_session_event(row(cmd_id="c" * 100, type="M" * 80, at="2" * 40, event_id="e" * 100, version=1))
    assert isinstance(parsed, SessionEvent) and (len(parsed.cmd_id), len(parsed.type), len(parsed.at), len(parsed.event_id)) == (100, 80, 40, 100)
    assert parse_session_event(row(type="Session1Started@v12")) == SessionEvent(3, "cmd-3", "Session1Started", AT, {"move": "Hint"}, "")


@pytest.mark.parametrize("data", [None, [], "row", 7, {}, {"version": 1}, [("version", 1)], True])
def test_a_value_that_is_not_a_row_is_refused_and_nothing_raises(data: Any) -> None:
    refused = parse_session_event(data)
    assert isinstance(refused, Invalid) and refused.errors


def test_a_row_that_is_not_an_object_is_one_error_at_the_root_and_an_empty_row_names_each_missing_field() -> None:
    assert parse_session_event([1]) == Invalid((SpecError("bad_type", ""),))
    assert parse_session_event({}) == Invalid(tuple(SpecError("missing_field", name) for name in ("version", "cmd_id", "type", "at", "payload")))


def test_what_a_row_holds_never_reaches_an_error() -> None:
    refused = parse_session_event(row(cmd_id="secret words of a lesson " * 10, payload="secret words"))
    assert isinstance(refused, Invalid) and "secret" not in repr(refused) and "secret" not in str(refused)


# --- the digest of a log (EVL-P2) ---------------------------------------------------------------------------------------------------


def canonical_digest(events: list[SessionEvent]) -> str:
    """The digest restated from the spec's text (A2): SHA-256 over the canonical JSON (sorted keys, no spaces, UTF-8) of the events' data."""
    text = json.dumps([e.to_data() for e in events], sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def test_the_digest_of_a_log_is_the_sha256_of_its_canonical_events_and_of_nothing_for_an_empty_one() -> None:
    log = [event(1, "SessionStarted"), event(2, "MoveCommitted", {"move": "Narrate", "text": "Una frase corta."})]
    assert log_digest(log) == canonical_digest(log)
    assert log_digest(()) == canonical_digest([]) == hashlib.sha256(b"[]").hexdigest()
    assert log_digest(tuple(log)) == log_digest(log)


def test_two_logs_are_the_same_run_exactly_when_nothing_in_them_differs_not_the_order_nor_a_single_field() -> None:
    base = [event(1, "SessionStarted", {"a": 1}), event(2, "MoveCommitted", {"move": "Ask"})]
    assert log_digest(base) == log_digest([event(1, "SessionStarted", {"a": 1}), event(2, "MoveCommitted", {"move": "Ask"})])
    assert log_digest(base) != log_digest(list(reversed(base)))
    assert log_digest(base) != log_digest(base[:1])
    for change in ({"version": 9}, {"cmd_id": "other"}, {"type": "Other"}, {"at": "2027-01-18T09:00:01+00:00"}, {"event_id": "other"}, {"payload": {"move": "Hint"}}):
        changed = [base[0], replace(base[1], **change)]
        assert log_digest(base) != log_digest(changed), change
    assert log_digest([event(1, payload={"a": 1, "b": 2})]) == log_digest([event(1, payload={"b": 2, "a": 1})])  # the order of keys is not the run's


# --- the excerpt: the shape of the log around a failure -----------------------------------------------------------------------------------


def log_of(count: int) -> list[SessionEvent]:
    return [event(n, "MoveCommitted", {"move": "Hint"}) for n in range(1, count + 1)]


def test_the_excerpt_is_the_labels_of_the_events_within_two_of_the_position_by_default() -> None:
    log = log_of(10)
    assert excerpt(log, 4) == ("3:MoveCommitted:Hint", "4:MoveCommitted:Hint", "5:MoveCommitted:Hint", "6:MoveCommitted:Hint", "7:MoveCommitted:Hint")
    assert excerpt(log, 4, 1) == ("4:MoveCommitted:Hint", "5:MoveCommitted:Hint", "6:MoveCommitted:Hint")
    assert excerpt(log, 4, 0) == ("5:MoveCommitted:Hint",)
    assert excerpt(log, 5, 20) == tuple(e.label() for e in log)


def test_the_excerpt_stops_at_both_ends_of_the_log() -> None:
    log = log_of(10)
    assert excerpt(log, 0) == tuple(e.label() for e in log[:3])
    assert excerpt(log, 1) == tuple(e.label() for e in log[:4])
    assert excerpt(log, 9) == tuple(e.label() for e in log[7:])
    assert excerpt(log, 8) == tuple(e.label() for e in log[6:])
    assert excerpt(log, 99) == tuple(e.label() for e in log[7:])  # a position past the end is the last event
    assert excerpt(log, -5) == tuple(e.label() for e in log[:3])  # and one before the start is the first
    assert excerpt(log_of(1), 0) == ("1:MoveCommitted:Hint",)


def test_a_failure_with_no_position_is_shown_by_the_end_of_the_log_and_an_empty_log_has_no_excerpt() -> None:
    log = log_of(10)
    assert excerpt(log, None) == tuple(e.label() for e in log[7:])
    assert excerpt(log, None, 1) == tuple(e.label() for e in log[8:])
    assert excerpt([], None) == () and excerpt([], 3) == ()
    assert all("words" not in label for label in excerpt([event(1, "MoveCommitted", {"move": "Hint", "text": "words"})], 0))


# --- what a hard assertion is given and returns --------------------------------------------------------------------------------------------


def test_a_view_has_the_events_what_was_spoken_and_the_channels_the_harness_offers_and_a_violation_says_where_and_in_a_code() -> None:
    view = LogView((event(1),))
    assert view.spoken == () and dict(view.channels) == {}  # a channel the harness does not offer is absent, which is not empty
    assert LogView((event(1),), (SpokenUtterance("t", "evt-1"),), {"incidents": ({"n": 1},)}).channels["incidents"] == ({"n": 1},)
    violation = Violation("TUT-I5", 4, "premature_reveal")
    assert (violation.assertion, violation.at, violation.detail) == ("TUT-I5", 4, "premature_reveal") and Violation("X", None, "c").at is None
