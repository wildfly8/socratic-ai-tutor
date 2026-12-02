"""The class events as they are stored and published (specs/011-facilitation contracts/class-events.md; FAC-D19, constitution V).

`encode_event` turns a domain event into the payload of its row (`Type@v1`, the command id and time of the envelope, a JSON-safe
`payload`); `decode_event` is its inverse and is total: every input gives an event or an `Undecodable` whose `reason` is a fixed code
that never quotes the input. Decoding is also the upcaster (O5): `UPCASTERS` maps `(type, version)` to the function that lifts a
payload to the next version; every one of them is the identity on the fields the invariants mention. Today every event is `@v1` and
the table is empty. `topics_of` says which outbox topics an event feeds. The `Attribution` wire form is the shape `006-voice`
publishes in its room protocol (`{known: {participant, source, confidence}} | {unattributed: {reason}}`); a contract test pins that
the two agree (FAC-I6). No payload carries the text of an unattributed utterance, audio, a frame or a guardian's contact.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime
from typing import Any

from arkacademy.facilitation.domain import (
    EVENT_TYPES,
    Attribution,
    Event,
    Facets,
    GroupParams,
    GroupPlan,
    Known,
    Line,
    Move,
    MoveKind,
    MovePlan,
    Phase,
    PhaseKind,
    PhaseMode,
    PlanRef,
    TeacherAction,
    TeacherActionKind,
    TurnPattern,
    Unattributed,
    VerdictRef,
)
from arkacademy.facilitation.domain.events import (
    BreakoutClosed,
    BreakoutOpened,
    ChildAdmitted,
    ChildCredited,
    ChildReleased,
    ClassEnded,
    ClassOpened,
    ClassResumed,
    ClassStarted,
    ClosingEntered,
    DriftCleared,
    DriftEased,
    DriftSignalled,
    EligibilityChanged,
    FloorFreed,
    FloorYielded,
    HandedBack,
    LadderStepped,
    LumiSpeechEnded,
    MoveCommitted,
    ParticipantRemoved,
    PhaseAdvanced,
    PhaseEntered,
    SafetyHoldRaised,
    SpeechObserved,
    TeacherAcknowledged,
    TeacherCommandApplied,
    TurnEnded,
    TurnOpened,
)
from arkacademy.facilitation.domain.values import (
    AdvanceCause,
    AttributionSource,
    BreakoutCloseReason,
    DriftKind,
    EndReason,
    Facet,
    HandBackCause,
    NicknameRef,
    OwnUtterance,
    PlanItem,
    Ref,
    ReleaseCause,
    RemoveReason,
    SpeakerKind,
    SpeechOutcome,
    TurnOutcome,
    UnattributedReason,
    YieldCause,
)
from arkacademy.shared.childdata import Nickname, RedactedText
from arkacademy.shared.lexicon import LeakSpec

TOPIC_PARTICIPATION = "facilitation.participation"
TOPIC_PRACTICE = "facilitation.practice"
TOPIC_ALERT = "facilitation.alert"
TOPIC_ESCALATION = "facilitation.escalation"
TOPIC_SESSION = "facilitation.session"

UNKNOWN_TYPE = "unknown_type"
MALFORMED = "malformed"

CURRENT_VERSION = 1
UPCASTERS: dict[tuple[str, int], Callable[[dict[str, Any]], dict[str, Any]]] = {}  # (type, n) -> the payload of `Type@v(n+1)`


@dataclass(frozen=True)
class Encoded:
    """An event as a row holds it: the schema (`Type@v1`), the command that produced it, its time and its payload."""

    type_ref: str
    cmd_id: str
    at: datetime
    payload: dict[str, Any]


@dataclass(frozen=True)
class Undecodable:
    """A row that is not an event of this version; `reason` is one of the codes above and never quotes the row."""

    reason: str


# --- the values -------------------------------------------------------------------------------------------------------------------


def encode_attribution(a: Attribution) -> dict[str, Any]:
    if isinstance(a, Known):
        return {"known": {"participant": a.participant, "source": a.source.value, "confidence": a.confidence}}
    return {"unattributed": {"reason": a.reason.value}}


def decode_attribution(raw: Any) -> Attribution:
    if "known" in raw and "unattributed" not in raw:
        k = raw["known"]
        return Known(k["participant"], AttributionSource(k["source"]), k["confidence"])
    if "unattributed" in raw and "known" not in raw:
        return Unattributed(UnattributedReason(raw["unattributed"]["reason"]))
    raise ValueError("an attribution is known or unattributed")


def _facets(f: Facets) -> dict[str, Any]:
    return {"consent": f.consent, "gate": f.gate, "present": f.present, "opted_out": f.opted_out}


def _verdict(v: VerdictRef) -> dict[str, Any]:
    return {"id": v.id, "text_hash": v.text_hash, "policy_version": v.policy_version, "kind": v.kind}


def _read_verdict(raw: Any) -> VerdictRef:
    return VerdictRef(raw["id"], raw["text_hash"], raw["policy_version"], raw["kind"])


def _ref(r: Ref) -> dict[str, Any]:
    if isinstance(r, PlanItem):
        return {"plan_item": r.item_id}
    if isinstance(r, NicknameRef):
        return {"nickname": r.participant}
    return {"own_utterance": {"participant": r.participant, "utterance": r.utterance}}


def _read_ref(raw: Any) -> Ref:
    if "plan_item" in raw:
        return PlanItem(raw["plan_item"])
    if "nickname" in raw:
        return NicknameRef(raw["nickname"])
    return OwnUtterance(raw["own_utterance"]["participant"], raw["own_utterance"]["utterance"])


def _move(m: Move) -> dict[str, Any]:
    return {"id": m.id, "kind": m.kind.value, "move_ref": m.move_ref, "addressee": m.addressee, "refs": [_ref(r) for r in m.refs],
            "text": m.text, "verdict": _verdict(m.verdict), "ctx_digest": m.ctx_digest}


def _read_move(raw: Any) -> Move:
    return Move(raw["id"], MoveKind(raw["kind"]), raw["move_ref"], raw["addressee"], tuple(_read_ref(r) for r in raw["refs"]), raw["text"],
                _read_verdict(raw["verdict"]), raw["ctx_digest"])


def _action(a: TeacherAction) -> dict[str, Any]:
    return {"kind": a.kind.value, "room": a.room, "child": a.child, "cue": a.cue}


def _text(value: RedactedText | None) -> str | None:
    return None if value is None else value.reveal()


# --- the plan ---------------------------------------------------------------------------------------------------------------------


def _leak(spec: LeakSpec) -> dict[str, Any]:
    return {"lexeme": spec.lexeme, "variants": list(spec.variants), "allow_patterns": list(spec.allow_patterns),
            "transliterations": list(spec.transliterations)}


def _move_plan(m: MovePlan) -> dict[str, Any]:
    return {"move_id": m.move_id, "kind": m.kind.value,
            "lines": [{"language": ln.language, "text": ln.text, "verdict": _verdict(ln.verdict)} for ln in m.lines]}


def _read_move_plan(raw: Any) -> MovePlan:
    return MovePlan(raw["move_id"], MoveKind(raw["kind"]),
                    tuple(Line(ln["language"], ln["text"], _read_verdict(ln["verdict"])) for ln in raw["lines"]))


def encode_plan(plan: GroupPlan) -> dict[str, Any]:
    p = plan.params
    return {
        "phases": [{"phase_id": x.phase_id, "kind": x.kind.value, "budget_s": x.budget_s, "mode": x.mode.value,
                    "turn_pattern": x.turn_pattern.value, "script": list(x.script), "moves": [_move_plan(m) for m in x.moves],
                    "items": list(x.items), "conceals": [_leak(c) for c in x.conceals], "barge_in": x.barge_in, "language": x.language}
                   for x in plan.phases],
        "ladder": [_move_plan(m) for m in plan.ladder], "common": [_move_plan(m) for m in plan.common],
        "scripts": [_move_plan(m) for m in plan.scripts], "params": {f: getattr(p, f) for f in _PARAMS},
        "realizable": sorted(k.value for k in plan.realizable),
    }


_PARAMS = tuple(GroupParams.__dataclass_fields__)


def decode_plan(raw: Any) -> GroupPlan:
    phases = tuple(
        Phase(x["phase_id"], PhaseKind(x["kind"]), x["budget_s"], PhaseMode(x["mode"]), TurnPattern(x["turn_pattern"]),
              tuple(x["script"]), tuple(_read_move_plan(m) for m in x["moves"]), tuple(x["items"]),
              tuple(LeakSpec(c["lexeme"], tuple(c["variants"]), tuple(c["allow_patterns"]), tuple(c["transliterations"]))
                    for c in x["conceals"]), x["barge_in"], x["language"])
        for x in raw["phases"])
    return GroupPlan(phases, tuple(_read_move_plan(m) for m in raw["ladder"]), tuple(_read_move_plan(m) for m in raw["common"]),
                     tuple(_read_move_plan(m) for m in raw["scripts"]), GroupParams(**raw["params"]),
                     frozenset(MoveKind(k) for k in raw["realizable"]))


def _ref_plan(ref: PlanRef) -> dict[str, Any]:
    return {"plan_id": ref.plan_id, "version": ref.version, "content_hash": ref.content_hash}


# --- the events -------------------------------------------------------------------------------------------------------------------


def _payload(e: Event) -> dict[str, Any]:
    if isinstance(e, ClassOpened):
        return {"class_id": e.class_id, "plan_ref": _ref_plan(e.plan_ref), "plan": encode_plan(e.plan), "teachers": list(e.teachers),
                "epoch": e.epoch, "held_out": list(e.held_out)}
    if isinstance(e, ChildAdmitted):
        return {"participant": e.participant, "nickname": e.nickname.reveal(), "room": e.room, "facets": _facets(e.facets),
                "epoch_at_join": e.epoch_at_join}
    if isinstance(e, EligibilityChanged):
        return {"participant": e.participant, "facet": e.facet.value, "value": e.value, "cause": e.cause}
    if isinstance(e, ParticipantRemoved):
        return {"participant": e.participant, "reason": e.reason.value}
    if isinstance(e, ClassStarted):
        return {"started_at": e.started_at.isoformat()}
    if isinstance(e, PhaseEntered):
        return {"cursor": e.cursor}
    if isinstance(e, PhaseAdvanced):
        return {"from_cursor": e.from_cursor, "to_cursor": e.to_cursor, "cause": e.cause.value}
    if isinstance(e, ClosingEntered):
        return {}
    if isinstance(e, BreakoutOpened):
        return {"room": e.room, "members": list(e.members)}
    if isinstance(e, BreakoutClosed):
        return {"room": e.room, "reason": e.reason.value}
    if isinstance(e, TeacherAcknowledged):
        return {"teacher": e.teacher}
    if isinstance(e, SpeechObserved):
        return {"room": e.room, "utterance": e.utterance, "attribution": encode_attribution(e.attribution), "kind": e.kind.value,
                "duration_ms": e.duration_ms, "text": _text(e.text), "tau": e.tau, "off_topic": e.off_topic}
    if isinstance(e, MoveCommitted):
        return {"room": e.room, "move": _move(e.move), "basis": e.basis, "directed": e.directed}
    if isinstance(e, LumiSpeechEnded):
        return {"room": e.room, "move_id": e.move_id, "outcome": e.outcome.value}
    if isinstance(e, FloorYielded):
        return {"room": e.room, "move_id": e.move_id, "cause": e.cause.value}
    if isinstance(e, FloorFreed):
        return {"room": e.room}
    if isinstance(e, TurnOpened):
        return {"room": e.room, "participant": e.participant, "deadline": e.deadline.isoformat()}
    if isinstance(e, TurnEnded):
        return {"room": e.room, "participant": e.participant, "outcome": e.outcome.value}
    if isinstance(e, ChildCredited):
        return {"room": e.room, "participant": e.participant, "utterance": e.utterance, "attribution": encode_attribution(e.attribution),
                "tau": e.tau}
    if isinstance(e, ChildReleased):
        return {"room": e.room, "participant": e.participant, "cause": e.cause.value}
    if isinstance(e, TeacherCommandApplied):
        return {"teacher": e.teacher, "action": _action(e.action)}
    if isinstance(e, DriftSignalled):
        return {"room": e.room, "kind": e.kind.value}
    if isinstance(e, DriftEased):
        return {"room": e.room, "easing": e.easing}
    if isinstance(e, DriftCleared):
        return {"room": e.room}
    if isinstance(e, LadderStepped):
        return {"room": e.room, "rung": e.rung}
    if isinstance(e, HandedBack):
        return {"room": e.room, "rung": e.rung, "cause": e.cause.value}
    if isinstance(e, SafetyHoldRaised):
        return {"room": e.room, "cause": e.cause, "utterance": e.utterance, "attribution": encode_attribution(e.attribution),
                "script": e.script}
    if isinstance(e, ClassResumed):
        return {"epoch": e.epoch, "connection_id": e.connection_id, "interrupted": list(e.interrupted)}
    if isinstance(e, ClassEnded):
        return {"reason": e.reason.value}
    raise TypeError("that is not an event of the class")


def encode_event(event: Event) -> Encoded:
    payload = _payload(event)  # refuses what is not an event before anything else is read from it
    return Encoded(event.type_ref, event.cmd_id, event.at, payload)


def _when(raw: Any) -> datetime:
    return datetime.fromisoformat(raw)


def _decode(t: str, cid: Any, at: Any, p: dict[str, Any]) -> Event:
    if t == "ClassOpened":
        r = p["plan_ref"]
        return ClassOpened(cid, at, p["class_id"], PlanRef(r["plan_id"], r["version"], r["content_hash"]), decode_plan(p["plan"]),
                           tuple(p["teachers"]), p["epoch"], tuple(p.get("held_out", ())))
    if t == "ChildAdmitted":
        f = p["facets"]
        return ChildAdmitted(cid, at, p["participant"], Nickname(p["nickname"]), p["room"],
                             Facets(f["consent"], f["gate"], f["present"], f["opted_out"]), p["epoch_at_join"])
    if t == "EligibilityChanged":
        return EligibilityChanged(cid, at, p["participant"], Facet(p["facet"]), p["value"], p["cause"])
    if t == "ParticipantRemoved":
        return ParticipantRemoved(cid, at, p["participant"], RemoveReason(p["reason"]))
    if t == "ClassStarted":
        return ClassStarted(cid, at, _when(p["started_at"]))
    if t == "PhaseEntered":
        return PhaseEntered(cid, at, p["cursor"])
    if t == "PhaseAdvanced":
        return PhaseAdvanced(cid, at, p["from_cursor"], p["to_cursor"], AdvanceCause(p["cause"]))
    if t == "ClosingEntered":
        return ClosingEntered(cid, at)
    if t == "BreakoutOpened":
        return BreakoutOpened(cid, at, p["room"], tuple(p["members"]))
    if t == "BreakoutClosed":
        return BreakoutClosed(cid, at, p["room"], BreakoutCloseReason(p["reason"]))
    if t == "TeacherAcknowledged":
        return TeacherAcknowledged(cid, at, p["teacher"])
    if t == "SpeechObserved":
        text = None if p["text"] is None else RedactedText(p["text"])
        return SpeechObserved(cid, at, p["room"], p["utterance"], decode_attribution(p["attribution"]), SpeakerKind(p["kind"]),
                              p["duration_ms"], text, p["tau"], p["off_topic"])
    if t == "MoveCommitted":
        return MoveCommitted(cid, at, p["room"], _read_move(p["move"]), p["basis"], p["directed"])
    if t == "LumiSpeechEnded":
        return LumiSpeechEnded(cid, at, p["room"], p["move_id"], SpeechOutcome(p["outcome"]))
    if t == "FloorYielded":
        return FloorYielded(cid, at, p["room"], p["move_id"], YieldCause(p["cause"]))
    if t == "FloorFreed":
        return FloorFreed(cid, at, p["room"])
    if t == "TurnOpened":
        return TurnOpened(cid, at, p["room"], p["participant"], _when(p["deadline"]))
    if t == "TurnEnded":
        return TurnEnded(cid, at, p["room"], p["participant"], TurnOutcome(p["outcome"]))
    if t == "ChildCredited":
        a = decode_attribution(p["attribution"])
        if not isinstance(a, Known):
            raise ValueError("a credit rests on a known attribution")
        return ChildCredited(cid, at, p["room"], p["participant"], p["utterance"], a, p["tau"])
    if t == "ChildReleased":
        return ChildReleased(cid, at, p["room"], p["participant"], ReleaseCause(p["cause"]))
    if t == "TeacherCommandApplied":
        a = p["action"]
        return TeacherCommandApplied(cid, at, p["teacher"], TeacherAction(TeacherActionKind(a["kind"]), a["room"], a["child"], a["cue"]))
    if t == "DriftSignalled":
        return DriftSignalled(cid, at, p["room"], DriftKind(p["kind"]))
    if t == "DriftEased":
        return DriftEased(cid, at, p["room"], p["easing"])
    if t == "DriftCleared":
        return DriftCleared(cid, at, p["room"])
    if t == "LadderStepped":
        return LadderStepped(cid, at, p["room"], p["rung"])
    if t == "HandedBack":
        return HandedBack(cid, at, p["room"], p["rung"], HandBackCause(p["cause"]))
    if t == "SafetyHoldRaised":
        return SafetyHoldRaised(cid, at, p["room"], p["cause"], p["utterance"], decode_attribution(p["attribution"]), p["script"])
    if t == "ClassResumed":
        return ClassResumed(cid, at, p["epoch"], p["connection_id"], tuple(p["interrupted"]))
    return ClassEnded(cid, at, EndReason(p["reason"]))


_NAMES = {cls.type_ref.partition("@v")[0]: cls for cls in EVENT_TYPES}


def upcast(name: str, version: int, payload: dict[str, Any]) -> dict[str, Any]:
    """The payload of `name@v1` the row `name@v<version>` stands for: each upcaster lifts one version and is the identity on the
    fields the invariants mention (O5)."""
    while version < CURRENT_VERSION:
        payload = UPCASTERS[(name, version)](payload)
        version += 1
    return payload


def decode_event(type_ref: object, cmd_id: object, at: object, payload: object) -> Event | Undecodable:
    """The event a row stands for, or why it is none. Total: it never raises and never quotes the row."""
    if not isinstance(type_ref, str):
        return Undecodable(UNKNOWN_TYPE)
    name, sep, number = type_ref.partition("@v")
    if not sep or name not in _NAMES or not number.isdigit() or not 1 <= int(number) <= CURRENT_VERSION:
        return Undecodable(UNKNOWN_TYPE)
    if not isinstance(payload, dict):
        return Undecodable(MALFORMED)
    try:
        return _decode(name, cmd_id, at, upcast(name, int(number), payload))
    except (KeyError, TypeError, ValueError, AttributeError):
        return Undecodable(MALFORMED)


def session_row(row: Encoded) -> Encoded:
    """The row as the `facilitation.session` topic carries it (`007`, `008`): the whole stream, decodable by `decode_event`, and no word of
    any child: a nickname becomes the child's pseudonymous id, an utterance's redacted text is dropped and so is the text of a move
    (it may address a child by nickname or repeat a child's own words, `{own}`). Everything else is the row's own."""
    payload = dict(row.payload)
    if row.type_ref.startswith("ChildAdmitted@"):
        payload["nickname"] = payload["participant"]
    elif row.type_ref.startswith("SpeechObserved@"):
        payload["text"] = None
    elif row.type_ref.startswith("MoveCommitted@"):
        payload["move"] = {**payload["move"], "text": ""}
    return Encoded(row.type_ref, row.cmd_id, row.at, payload)


def session_payload(class_id: str, index: int, row: Encoded) -> dict[str, Any]:
    """The outbox payload of the session topic: the stable event id (the consumer deduplicates on it) and the redacted row, in the shape
    `008`'s `ClassEventRow` reads (`type_ref`, `cmd_id`, `at`, `payload`)."""
    red = session_row(row)
    return {"class_id": class_id, "event_id": f"{class_id}:{index}", "type_ref": red.type_ref, "cmd_id": red.cmd_id,
            "at": red.at.isoformat(), "payload": red.payload}


def topics_of(event: Event) -> tuple[str, ...]:
    """The outbox topics an event feeds (contracts/class-events.md): every event feeds the session topic; admissions, removals and the
    end feed the participation minutes; only a credit feeds group practice; a hand-back, a safety hold and a lost breakout feed the
    teacher's alerts; a safety hold escalates to `005`."""
    topics = [TOPIC_SESSION]
    if isinstance(event, ChildAdmitted | ParticipantRemoved | ClassEnded):
        topics.append(TOPIC_PARTICIPATION)
    if isinstance(event, ChildCredited):
        topics.append(TOPIC_PRACTICE)
    lost = isinstance(event, BreakoutClosed) and event.reason is BreakoutCloseReason.ACK_LOST
    if isinstance(event, HandedBack | SafetyHoldRaised) or lost:
        topics.append(TOPIC_ALERT)
    if isinstance(event, SafetyHoldRaised):
        topics.append(TOPIC_ESCALATION)
    return tuple(topics)
