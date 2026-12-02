"""The JSON codecs of the PostgreSQL adapter: every gate event and every outbox payload round-trips, and decoding is total."""

from __future__ import annotations

import json

import pytest
from hypothesis import given
from hypothesis import strategies as st

from arkacademy.family.adapters import codec
from arkacademy.family.adapters.codec import CodecError, decode_event, decode_payload, encode_event, encode_payload
from arkacademy.family.contracts import (
    TOPIC_CONSENT,
    TOPIC_DELETION,
    TOPIC_SAFETY_ACK,
    ChildDeleted,
    ConsentChanged,
    SafetyAcknowledgement,
)
from arkacademy.family.domain.child_gate import (
    ConsentGranted,
    ConsentRevoked,
    ConsentUpdated,
    DeletionRequested,
    GatePurged,
)
from tests.property.family.strategies import HASHES, REFS, noise_events, scope_sets_with_core

consent_events = st.one_of(
    st.builds(ConsentGranted, scope_sets_with_core, st.sampled_from(REFS), st.frozensets(st.sampled_from(HASHES))),
    st.builds(ConsentUpdated, scope_sets_with_core, st.frozensets(st.sampled_from(HASHES))),
    st.sampled_from([ConsentRevoked(), DeletionRequested(), GatePurged()]),
)


@given(st.one_of(consent_events, noise_events))
def test_every_gate_event_round_trips_through_json(event) -> None:
    event_type, version, data = encode_event(event)
    wire = json.loads(json.dumps(data))  # what a `jsonb` column returns
    assert (event_type, version) == (type(event).__name__, 1)
    assert decode_event(event_type, version, wire) == event


def test_the_stored_form_of_an_event_is_stable() -> None:
    from datetime import date

    from arkacademy.family.domain.child_gate import DailyLimitSet, LeaseAcquired

    assert encode_event(ConsentGranted(frozenset({"core", "audio"}), "form-1", frozenset({"b", "a"}))) == (
        "ConsentGranted", 1, {"scopes": ["audio", "core"], "vpc_ref": "form-1", "disclosure": ["a", "b"]})
    assert encode_event(LeaseAcquired("s", date(2027, 1, 18), 720, 1200, 3)) == (
        "LeaseAcquired", 1, {"session_id": "s", "day": "2027-01-18", "reserved_s": 720, "limit_s": 1200, "consent_epoch": 3,
                             "kind": "lesson"})
    assert encode_event(DailyLimitSet(900, date(2027, 1, 19), None)) == (
        "DailyLimitSet", 1, {"limit_s": 900, "day": "2027-01-19", "captured_s": None})
    assert encode_event(ConsentRevoked()) == ("ConsentRevoked", 1, {})


def test_something_that_is_not_a_gate_event_is_not_encoded() -> None:
    with pytest.raises(CodecError, match="^not a gate event$"):
        encode_event(object())  # type: ignore[arg-type]


@pytest.mark.parametrize(
    ("type_name", "version", "data"),
    [
        ("Nope", 1, {}),
        ("ConsentRevoked", 2, {}),
        ("ConsentRevoked", 1, []),
        ("ConsentRevoked", 1, None),
        ("ConsentGranted", 1, {"scopes": ["core"]}),
        ("ConsentGranted", 1, {"scopes": 5, "vpc_ref": "x", "disclosure": []}),
        ("LeaseAcquired", 1, {"session_id": "s", "day": "not a date", "reserved_s": 1, "limit_s": 1, "consent_epoch": 1}),
        ("SafetyBlockSet", 1, {"cause": 1}),
        ("SafetyBlockSet", 1, {"cause": "c", "extra": 2}),
        ("LeaseReleased", 1, {"session_id": "s", "day": "2027-01-18", "charged_s": True}),
        ("DailyLimitSet", 1, {"limit_s": 600, "day": "2027-01-18", "captured_s": "1200"}),
        ("ConsentUpdated", 1, {"scopes": ["core", 3], "disclosure": []}),
        ("LeaseAcquired", 1, {"session_id": "s", "day": "2027-01-18", "reserved_s": 1, "limit_s": 1, "consent_epoch": 1, "kind": "meeting"}),
        ("LeaseAcquired", 1, {"session_id": "s", "day": "2027-01-18", "reserved_s": 1, "limit_s": 1, "consent_epoch": 1, "kind": 1}),
        ("LeaseReleased", 1, {"session_id": "s", "day": "2027-01-18", "charged_s": 1, "kind": "meeting"}),
        ("ConsentRevoked", 1, {"kind": "lesson"}),  # the optional `kind` belongs to the lease events alone
        ("ClassLimitSet", 1, {"limit_s": 900, "day": "2027-01-18"}),
        ("ClassLimitSet", 1, {"limit_s": 900, "day": "2027-01-18", "captured_s": "x"}),
    ],
)
def test_decoding_is_total_and_never_quotes_its_input(type_name, version, data) -> None:
    with pytest.raises(CodecError) as caught:
        decode_event(type_name, version, data)
    assert str(caught.value) in ("a stored event is not one this codec wrote", "a stored event does not decode")


@pytest.mark.parametrize(
    ("topic", "payload"),
    [(TOPIC_CONSENT, ConsentChanged("child-synthetic-1", 2, "revoked")),
     (TOPIC_DELETION, ChildDeleted("child-synthetic-1", 3)),
     (TOPIC_SAFETY_ACK, SafetyAcknowledgement("child-synthetic-1", "guardian-synthetic-1", "event-synthetic-1"))],
)
def test_an_outbox_payload_round_trips_with_the_type_of_its_topic(topic: str, payload: object) -> None:
    data = encode_payload(topic, payload)
    assert decode_payload(topic, json.loads(json.dumps(data))) == payload


def test_a_payload_of_another_topics_type_or_an_unknown_topic_is_refused() -> None:
    with pytest.raises(CodecError, match="^an outbox row carries the payload of its topic$"):
        encode_payload(TOPIC_CONSENT, ChildDeleted("c", 1))
    with pytest.raises(CodecError):
        encode_payload("family.unknown", ConsentChanged("c", 1, "granted"))
    with pytest.raises(CodecError, match="^an outbox row is not one this codec wrote$"):
        decode_payload("family.unknown", {})
    with pytest.raises(CodecError, match="^an outbox row is not one this codec wrote$"):
        decode_payload(TOPIC_CONSENT, [])  # type: ignore[arg-type]
    with pytest.raises(CodecError, match="^an outbox row does not decode$"):
        decode_payload(TOPIC_CONSENT, {"child_id": "c"})


def test_the_codec_knows_every_gate_event() -> None:
    from arkacademy.family.domain import child_gate

    names = {name for name, value in vars(child_gate).items() if isinstance(value, type) and name in
             {n for n in dir(child_gate) if n[0].isupper()} and value.__module__ == child_gate.__name__}
    events = {t.__name__ for t in codec._ENCODERS}
    assert events <= names and events == set(codec._DECODERS)
    assert {"ConsentGranted", "ConsentUpdated", "ConsentRevoked", "DeletionRequested", "GatePurged", "LeaseAcquired",
            "LeaseReleased", "SafetyBlockSet", "SafetyAcknowledged", "DailyLimitSet", "ClassLimitSet"} == events


def test_the_class_events_round_trip_and_an_event_written_before_the_class_extension_is_a_lessons() -> None:
    from datetime import date

    from arkacademy.family.domain.child_gate import ClassLimitSet, LeaseAcquired, LeaseKind, LeaseReleased

    acquired = LeaseAcquired("class-1", date(2027, 1, 18), 2700, 3600, 2, LeaseKind.CLASS)
    assert encode_event(acquired) == ("LeaseAcquired", 1, {"session_id": "class-1", "day": "2027-01-18", "reserved_s": 2700,
                                                          "limit_s": 3600, "consent_epoch": 2, "kind": "class"})
    assert encode_event(LeaseReleased("class-1", date(2027, 1, 18), 600, LeaseKind.CLASS))[2] == {
        "session_id": "class-1", "day": "2027-01-18", "charged_s": 600, "kind": "class"}
    assert encode_event(ClassLimitSet(1800, date(2027, 1, 19), None)) == (
        "ClassLimitSet", 1, {"limit_s": 1800, "day": "2027-01-19", "captured_s": None})
    old = decode_event("LeaseAcquired", 1, {"session_id": "s", "day": "2027-01-18", "reserved_s": 720, "limit_s": 1200,
                                            "consent_epoch": 3})
    assert old == LeaseAcquired("s", date(2027, 1, 18), 720, 1200, 3, LeaseKind.LESSON)
    assert decode_event("LeaseReleased", 1, {"session_id": "s", "day": "2027-01-18", "charged_s": 5}) == LeaseReleased(
        "s", date(2027, 1, 18), 5, LeaseKind.LESSON)
