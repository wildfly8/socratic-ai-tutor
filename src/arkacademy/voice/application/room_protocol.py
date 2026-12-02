"""The wire codecs of contracts/room-protocol.md, the `RoomLink` between the facilitation runner and a room connection (006-voice T060).

JSON text frames with a `type`, bounded strings, total decoders: every input yields a command or a `ProtocolError` whose text is a fixed
phrase and never quotes the input. The messages the room connection sends are built here from its effects, so that the rules of the
contract live in one place: the attribution has the one shape that `011` pins on its side (FAC-I6), and no text is sent for an
unattributed utterance or for a floor event (FAC-I6 S5).
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from ..domain.attribution import Attribution, Known, Reason, Source, Unattributed
from ..domain.room import YIELD_CAUSES, FloorEvent, ObserveSpeech, RosterEntry
from ..domain.speech import SpeakMessage
from .protocol import (
    MAX_EPOCH,
    MAX_TEXT_CHARS,
    ProtocolError,
    _bounded,
    _bounded_text,
    _dump,
    _field,
    _identifier,
    _list,
    _object,
    _one_of,
    _parse,
)

MAX_ROSTER = 64


@dataclass(frozen=True)
class RoomOpen:  # runner -> gateway
    class_id: str
    room_id: str
    epoch: int
    tau: float
    roster: tuple[RosterEntry, ...]
    yield_to_children: bool


@dataclass(frozen=True)
class Subscriptions:  # runner -> gateway: the exact roster; a participant who is not eligible is unsubscribed
    roster: tuple[RosterEntry, ...]


@dataclass(frozen=True)
class RoomSpeak:  # runner -> gateway
    room_id: str
    message: SpeakMessage


@dataclass(frozen=True)
class RoomYield:  # runner -> gateway
    room_id: str
    cause: str


@dataclass(frozen=True)
class RoomInvite:  # runner -> gateway: who was invited to answer on a shared device, and until when
    room_id: str
    track_id: str
    participant: str
    from_ms: int
    until_ms: int


@dataclass(frozen=True)
class Heartbeat:  # runner -> gateway: the deadman
    room_connection_id: str
    epoch: int


RunnerCommand = RoomOpen | Subscriptions | RoomSpeak | RoomYield | RoomInvite | Heartbeat


def _epoch(value: object) -> int:
    if isinstance(value, bool) or not isinstance(value, int) or not 0 <= value <= MAX_EPOCH:
        raise ValueError
    return value


def _unit(value: object) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not 0.0 < value <= 1.0:
        raise ValueError
    return float(value)


def _millis(value: object) -> int:
    if isinstance(value, bool) or not isinstance(value, int) or not 0 <= value <= 2**53:
        raise ValueError
    return value


def _boolean(value: object) -> bool:
    if not isinstance(value, bool):
        raise ValueError
    return value


def _roster(value: object) -> tuple[RosterEntry, ...]:
    entries = _list(value)
    if len(entries) > MAX_ROSTER:
        raise ValueError
    roster = []
    for entry in entries:
        body = _object(entry)
        device = body.get("device")
        roster.append(RosterEntry(
            _identifier(body.get("participant")), _one_of("child", "teacher")(body.get("role")), _boolean(body.get("eligible")),
            None if device is None else _identifier(device),
        ))
    if len({e.participant for e in roster}) != len(roster):
        raise ValueError
    return tuple(roster)


def decode_runner(raw: str) -> RunnerCommand:
    kind, body = _parse(raw)
    if kind == "room_open":
        return RoomOpen(
            _field(body, "class_id", _identifier), _field(body, "room_id", _identifier), _field(body, "epoch", _epoch),
            _field(body, "tau", _unit), _field(body, "roster", _roster), _field(body, "yield_to_children", _boolean),
        )
    if kind == "subscriptions":
        return Subscriptions(_field(body, "roster", _roster))
    if kind == "speak":
        verdict = _field(body, "verdict", _object)
        return RoomSpeak(_field(body, "room_id", _identifier), SpeakMessage(
            session_id=_field(body, "room_id", _identifier),
            event_id=_field(body, "event_id", _identifier),
            text=_field(body, "text", _bounded_text(MAX_TEXT_CHARS)),
            text_hash=_field(verdict, "text_hash", _bounded(128)),
            policy_version=_field(verdict, "policy_version", _identifier),
            kind=_field(verdict, "kind", _bounded(32)),
        ))
    if kind == "yield":
        return RoomYield(_field(body, "room_id", _identifier), _field(body, "cause", _one_of(*sorted(YIELD_CAUSES))))
    if kind == "invite":
        invite = RoomInvite(
            _field(body, "room_id", _identifier), _field(body, "track_id", _identifier), _field(body, "participant", _identifier),
            _field(body, "from_ms", _millis), _field(body, "until_ms", _millis),
        )
        if invite.from_ms >= invite.until_ms:
            raise ProtocolError("invalid field: until_ms")
        return invite
    if kind == "heartbeat":
        return Heartbeat(_field(body, "room_connection_id", _identifier), _field(body, "epoch", _epoch))
    raise ProtocolError("unknown message type")


# --- the attribution on the wire: the one shape (VOX-D23; `011` pins the same on its side, FAC-I6) ---------------------------------


def attribution_to_wire(attribution: Attribution) -> dict[str, Any]:
    if isinstance(attribution, Known):
        return {"known": {"participant": attribution.participant, "source": attribution.source.value, "confidence": attribution.confidence}}
    return {"unattributed": {"reason": attribution.reason.value}}


def attribution_from_wire(value: object) -> Attribution:
    """Total: a value that is not an attribution is a `ProtocolError`, which never quotes it."""
    try:
        body = _object(value)
        if set(body) == {"known"}:
            known = _object(body["known"])
            if set(known) != {"participant", "source", "confidence"}:
                raise ValueError
            return Known(_identifier(known["participant"]), Source(known["source"]), float(_unit_or_zero(known["confidence"])))
        if set(body) == {"unattributed"}:
            inner = _object(body["unattributed"])
            if set(inner) != {"reason"}:
                raise ValueError
            return Unattributed(Reason(inner["reason"]))
    except (ValueError, TypeError, KeyError):
        pass
    raise ProtocolError("not an attribution")


def _unit_or_zero(value: object) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not 0.0 <= value <= 1.0:
        raise ValueError
    return float(value)


# --- what the room connection sends ------------------------------------------------------------------------------------------------


def speech_observed_message(room_id: str, effect: ObserveSpeech) -> dict[str, Any]:
    message: dict[str, Any] = {
        "type": "speech_observed", "room_id": room_id, "utterance_id": effect.utterance_id, "epoch": effect.epoch,
        "attribution": attribution_to_wire(effect.attribution), "tau": effect.tau, "kind": effect.kind,
        "duration_ms": effect.duration_ms, "at": effect.at,
    }
    if isinstance(effect.attribution, Known) and effect.text is not None:
        message["text"] = effect.text  # redacted at the edge, and only for a Known utterance (FAC-I6)
    return message


def floor_event_message(room_id: str, effect: FloorEvent) -> dict[str, Any]:
    message: dict[str, Any] = {"type": "floor_event", "room_id": room_id, "event": effect.event, "kind": effect.track_kind, "at": effect.at}
    if effect.owner is not None:
        message["track_owner"] = effect.owner
    return message  # activity only, never text


def encode_message(message: dict[str, Any]) -> str:
    return _dump(message)
