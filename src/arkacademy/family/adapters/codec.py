"""JSON codecs of the PostgreSQL adapter: the gate's events and the outbox payloads (specs/004-family plan.md, FAM-D17).

An event is stored as `(type, version, data)` in `family.gate_log` (`Type@vN` of the constitution's Domain Modelling Rules):
sets as sorted lists, dates as ISO text. Decoding is total: every input gives an event or a `CodecError` that does not
quote what it was given (a stored value can hold a guardian's or a child's identifiers).
"""

from __future__ import annotations

from collections.abc import Callable, Mapping
from dataclasses import asdict
from datetime import date
from typing import Any

from arkacademy.family.contracts import (
    TOPIC_CONSENT,
    TOPIC_DELETION,
    TOPIC_SAFETY_ACK,
    ChildDeleted,
    ConsentChanged,
    SafetyAcknowledgement,
)
from arkacademy.family.domain.child_gate import (
    ClassLimitSet,
    ConsentGranted,
    ConsentRevoked,
    ConsentUpdated,
    DailyLimitSet,
    DeletionRequested,
    Event,
    GatePurged,
    LeaseAcquired,
    LeaseKind,
    LeaseReleased,
    SafetyAcknowledged,
    SafetyBlockSet,
)

EVENT_VERSION = 1


class CodecError(ValueError):
    """A stored value is not one this codec wrote."""


def _day(value: date) -> str:
    return value.isoformat()


_ENCODERS: dict[type, Callable[[Any], dict[str, Any]]] = {
    ConsentGranted: lambda e: {"scopes": sorted(e.scopes), "vpc_ref": e.vpc_ref, "disclosure": sorted(e.disclosure)},
    ConsentUpdated: lambda e: {"scopes": sorted(e.scopes), "disclosure": sorted(e.disclosure)},
    ConsentRevoked: lambda e: {},
    DeletionRequested: lambda e: {},
    GatePurged: lambda e: {},
    LeaseAcquired: lambda e: {"session_id": e.session_id, "day": _day(e.day), "reserved_s": e.reserved_s,
                              "limit_s": e.limit_s, "consent_epoch": e.consent_epoch, "kind": e.kind.value},
    LeaseReleased: lambda e: {"session_id": e.session_id, "day": _day(e.day), "charged_s": e.charged_s, "kind": e.kind.value},
    SafetyBlockSet: lambda e: {"cause": e.cause},
    SafetyAcknowledged: lambda e: {"guardian_id": e.guardian_id, "cause": e.cause},
    DailyLimitSet: lambda e: {"limit_s": e.limit_s, "day": _day(e.day), "captured_s": e.captured_s},
    ClassLimitSet: lambda e: {"limit_s": e.limit_s, "day": _day(e.day), "captured_s": e.captured_s},
}


def _text(data: Mapping[str, Any], key: str) -> str:
    value = data[key]
    if not isinstance(value, str):
        raise ValueError("not a text")
    return value


def _whole(data: Mapping[str, Any], key: str) -> int:
    value = data[key]
    if isinstance(value, bool) or not isinstance(value, int):
        raise ValueError("not a whole number")
    return value


def _whole_or_none(data: Mapping[str, Any], key: str) -> int | None:
    return None if data[key] is None else _whole(data, key)


def _kind(data: Mapping[str, Any]) -> LeaseKind:
    """The lease's kind; an event written before FAM-2026-12-02 has none and is a lesson's (upcast at read, never rewritten)."""
    return LeaseKind(_text(data, "kind")) if "kind" in data else LeaseKind.LESSON


def _texts(data: Mapping[str, Any], key: str) -> frozenset[str]:
    value = data[key]
    if not isinstance(value, list) or not all(isinstance(item, str) for item in value):
        raise ValueError("not a list of texts")
    return frozenset(value)


def _date(data: Mapping[str, Any], key: str) -> date:
    return date.fromisoformat(_text(data, key))


# type name -> (the keys its data has, and nothing else; how to rebuild the event)
_DECODERS: dict[str, tuple[frozenset[str], Callable[[Mapping[str, Any]], Event]]] = {
    "ConsentGranted": (frozenset({"scopes", "vpc_ref", "disclosure"}),
                       lambda d: ConsentGranted(_texts(d, "scopes"), _text(d, "vpc_ref"), _texts(d, "disclosure"))),
    "ConsentUpdated": (frozenset({"scopes", "disclosure"}), lambda d: ConsentUpdated(_texts(d, "scopes"), _texts(d, "disclosure"))),
    "ConsentRevoked": (frozenset(), lambda d: ConsentRevoked()),
    "DeletionRequested": (frozenset(), lambda d: DeletionRequested()),
    "GatePurged": (frozenset(), lambda d: GatePurged()),
    "LeaseAcquired": (frozenset({"session_id", "day", "reserved_s", "limit_s", "consent_epoch"}),
                      lambda d: LeaseAcquired(_text(d, "session_id"), _date(d, "day"), _whole(d, "reserved_s"),
                                              _whole(d, "limit_s"), _whole(d, "consent_epoch"), _kind(d))),
    "LeaseReleased": (frozenset({"session_id", "day", "charged_s"}),
                      lambda d: LeaseReleased(_text(d, "session_id"), _date(d, "day"), _whole(d, "charged_s"), _kind(d))),
    "SafetyBlockSet": (frozenset({"cause"}), lambda d: SafetyBlockSet(_text(d, "cause"))),
    "SafetyAcknowledged": (frozenset({"guardian_id", "cause"}),
                           lambda d: SafetyAcknowledged(_text(d, "guardian_id"), _text(d, "cause"))),
    "DailyLimitSet": (frozenset({"limit_s", "day", "captured_s"}),
                      lambda d: DailyLimitSet(_whole(d, "limit_s"), _date(d, "day"), _whole_or_none(d, "captured_s"))),
    "ClassLimitSet": (frozenset({"limit_s", "day", "captured_s"}),
                      lambda d: ClassLimitSet(_whole(d, "limit_s"), _date(d, "day"), _whole_or_none(d, "captured_s"))),
}
# keys that an event written before FAM-2026-12-02 lacks (upcast at read)
_OPTIONAL_KEYS = {"LeaseAcquired": frozenset({"kind"}), "LeaseReleased": frozenset({"kind"})}


def encode_event(event: Event) -> tuple[str, int, dict[str, Any]]:
    """`(type, version, data)` of an event, ready for a `jsonb` column."""
    encoder = _ENCODERS.get(type(event))
    if encoder is None:
        raise CodecError("not a gate event")
    return type(event).__name__, EVENT_VERSION, encoder(event)


def decode_event(type_name: str, version: int, data: Mapping[str, Any]) -> Event:
    known = _DECODERS.get(type_name)
    if known is None or version != EVENT_VERSION or not isinstance(data, Mapping):
        raise CodecError("a stored event is not one this codec wrote")
    if not known[0] <= set(data) <= known[0] | _OPTIONAL_KEYS.get(type_name, frozenset()):
        raise CodecError("a stored event is not one this codec wrote")
    try:
        return known[1](data)
    except (KeyError, TypeError, ValueError, AttributeError):
        raise CodecError("a stored event does not decode") from None


_PAYLOADS: dict[str, type] = {TOPIC_CONSENT: ConsentChanged, TOPIC_DELETION: ChildDeleted,
                              TOPIC_SAFETY_ACK: SafetyAcknowledgement}


def encode_payload(topic: str, payload: object) -> dict[str, Any]:
    """The `jsonb` of an outbox row: the payload of the topic's own type, as its fields."""
    expected = _PAYLOADS.get(topic)
    if expected is None or type(payload) is not expected:
        raise CodecError("an outbox row carries the payload of its topic")
    return asdict(payload)


def decode_payload(topic: str, data: Mapping[str, Any]) -> object:
    expected = _PAYLOADS.get(topic)
    if expected is None or not isinstance(data, Mapping):
        raise CodecError("an outbox row is not one this codec wrote")
    try:
        return expected(**data)
    except (TypeError, ValueError):
        raise CodecError("an outbox row does not decode") from None
