"""The JSON codecs of the PostgreSQL adapter: every gate event and every outbox payload round-trips, and decoding is total."""

from __future__ import annotations

import json

import pytest
from hypothesis import given
from hypothesis import strategies as st

from socratic_ai_tutor.family.adapters import codec
from socratic_ai_tutor.family.adapters.codec import CodecError, decode_event, decode_payload, encode_event, encode_payload
from socratic_ai_tutor.family.contracts import (
    TOPIC_CONSENT,
    TOPIC_DELETION,
    TOPIC_SAFETY_ACK,
    ConsentChanged,
    LearnerDeleted,
    SafetyAcknowledgement,
)
from socratic_ai_tutor.family.domain.band import PartyKind
from socratic_ai_tutor.family.domain.learner_gate import (
    ConsentGranted,
    ConsentRevoked,
    ConsentUpdated,
    DeletionRequested,
    GatePurged,
)
from tests.property.family.strategies import HASHES, REFS, noise_events, party_kinds, scope_sets_with_core

consent_events = st.one_of(
    st.builds(ConsentGranted, scope_sets_with_core, st.sampled_from(REFS), st.frozensets(st.sampled_from(HASHES)), party_kinds),
    st.builds(ConsentUpdated, scope_sets_with_core, st.frozensets(st.sampled_from(HASHES)), party_kinds),
    st.sampled_from([ConsentRevoked(), DeletionRequested(), GatePurged(1200), GatePurged(3600)]),
)


@given(st.one_of(consent_events, noise_events))
def test_every_gate_event_round_trips_through_json(event) -> None:
    event_type, version, data = encode_event(event)
    wire = json.loads(json.dumps(data))  # what a `jsonb` column returns
    assert (event_type, version) == (type(event).__name__, 1)
    assert decode_event(event_type, version, wire) == event


def test_the_stored_form_of_an_event_is_stable() -> None:
    from datetime import date

    from socratic_ai_tutor.family.domain.learner_gate import DailyLimitSet, LeaseAcquired, SafetyAcknowledged

    assert encode_event(ConsentGranted(frozenset({"core", "audio"}), "form-1", frozenset({"b", "a"}), PartyKind.GUARDIAN)) == (
        "ConsentGranted", 1, {"scopes": ["audio", "core"], "vpc_ref": "form-1", "disclosure": ["a", "b"], "party": "guardian"})
    assert encode_event(ConsentUpdated(frozenset({"core"}), frozenset(), PartyKind.SELF)) == (
        "ConsentUpdated", 1, {"scopes": ["core"], "disclosure": [], "party": "self"})
    assert encode_event(LeaseAcquired("s", date(2027, 1, 18), 720, 1200, 3)) == (
        "LeaseAcquired", 1, {"session_id": "s", "day": "2027-01-18", "reserved_s": 720, "limit_s": 1200, "consent_epoch": 3})
    assert encode_event(DailyLimitSet(PartyKind.SELF, 900, date(2027, 1, 19), None)) == (
        "DailyLimitSet", 1, {"party": "self", "limit_s": 900, "day": "2027-01-19", "captured_s": None})
    assert encode_event(SafetyAcknowledged(PartyKind.GUARDIAN, "guardian-synthetic-1", "event-1")) == (
        "SafetyAcknowledged", 1, {"party": "guardian", "party_id": "guardian-synthetic-1", "cause": "event-1"})
    assert encode_event(GatePurged(3600)) == ("GatePurged", 1, {"limit_setting_s": 3600})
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
        ("ConsentGranted", 1, {"scopes": 5, "vpc_ref": "x", "disclosure": [], "party": "guardian"}),
        ("ConsentGranted", 1, {"scopes": ["core"], "vpc_ref": "x", "disclosure": []}),  # a log that names no party is refused: no upcaster
        ("ConsentGranted", 1, {"scopes": ["core"], "vpc_ref": "x", "disclosure": [], "party": "support"}),  # a third kind of party does not exist
        ("ConsentUpdated", 1, {"scopes": ["core"], "disclosure": []}),
        ("SafetyAcknowledged", 1, {"party_id": "g", "cause": "c"}),
        ("SafetyAcknowledged", 1, {"party": "self", "party_id": 7, "cause": "c"}),
        ("GatePurged", 1, {}),
        ("GatePurged", 1, {"limit_setting_s": "1200"}),
        ("DailyLimitSet", 1, {"limit_s": 900, "day": "2027-01-19", "captured_s": None}),
        ("LeaseAcquired", 1, {"session_id": "s", "day": "not a date", "reserved_s": 1, "limit_s": 1, "consent_epoch": 1}),
        ("SafetyBlockSet", 1, {"cause": 1}),
        ("SafetyBlockSet", 1, {"cause": "c", "extra": 2}),
        ("LeaseReleased", 1, {"session_id": "s", "day": "2027-01-18", "charged_s": True}),
        ("DailyLimitSet", 1, {"party": "self", "limit_s": 600, "day": "2027-01-18", "captured_s": "1200"}),
        ("ConsentUpdated", 1, {"scopes": ["core", 3], "disclosure": [], "party": "self"}),
    ],
)
def test_decoding_is_total_and_never_quotes_its_input(type_name, version, data) -> None:
    with pytest.raises(CodecError) as caught:
        decode_event(type_name, version, data)
    assert str(caught.value) in ("a stored event is not one this codec wrote", "a stored event does not decode")


@pytest.mark.parametrize(
    ("topic", "payload"),
    [(TOPIC_CONSENT, ConsentChanged("learner-synthetic-1", 2, "revoked")),
     (TOPIC_DELETION, LearnerDeleted("learner-synthetic-1", 3)),
     (TOPIC_SAFETY_ACK, SafetyAcknowledgement("learner-synthetic-1", "guardian-synthetic-1", "event-synthetic-1")),
     (TOPIC_SAFETY_ACK, SafetyAcknowledgement("learner-synthetic-1", "learner-synthetic-1", "event-synthetic-1", "self"))],
)
def test_an_outbox_payload_round_trips_with_the_type_of_its_topic(topic: str, payload: object) -> None:
    data = encode_payload(topic, payload)
    assert decode_payload(topic, json.loads(json.dumps(data))) == payload


def test_a_payload_of_another_topics_type_or_an_unknown_topic_is_refused() -> None:
    with pytest.raises(CodecError, match="^an outbox row carries the payload of its topic$"):
        encode_payload(TOPIC_CONSENT, LearnerDeleted("c", 1))
    with pytest.raises(CodecError):
        encode_payload("family.unknown", ConsentChanged("c", 1, "granted"))
    with pytest.raises(CodecError, match="^an outbox row is not one this codec wrote$"):
        decode_payload("family.unknown", {})
    with pytest.raises(CodecError, match="^an outbox row is not one this codec wrote$"):
        decode_payload(TOPIC_CONSENT, [])  # type: ignore[arg-type]
    with pytest.raises(CodecError, match="^an outbox row does not decode$"):
        decode_payload(TOPIC_CONSENT, {"learner_id": "c"})


def test_the_codec_knows_every_gate_event() -> None:
    from socratic_ai_tutor.family.domain import learner_gate

    names = {name for name, value in vars(learner_gate).items() if isinstance(value, type) and name in
             {n for n in dir(learner_gate) if n[0].isupper()} and value.__module__ == learner_gate.__name__}
    events = {t.__name__ for t in codec._ENCODERS}
    assert events <= names and events == set(codec._DECODERS)
    assert {"ConsentGranted", "ConsentUpdated", "ConsentRevoked", "DeletionRequested", "GatePurged", "LeaseAcquired",
            "LeaseReleased", "SafetyBlockSet", "SafetyAcknowledged", "DailyLimitSet"} == events
