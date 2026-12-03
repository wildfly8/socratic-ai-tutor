"""The session's events as they are stored and published (specs/001-tutoring contracts/session-events.md; TUT-D2, constitution V).

`encode_event` turns a domain event into the payload of its row (`Type@v1`, the command id and time of the envelope, a JSON-safe
`payload`); `decode_event` is its inverse and is total: every input gives an event or an `Undecodable` whose `reason` is a fixed code
that never quotes the input. Decoding is also the upcaster (TUT-I7, O5): a `ResponseRecorded@v1` or `QuestionResolved@v1` written
before the evidence grade existed carries no `grade`, and a `Correct` without one is read as `Doubtful`, the conservative reading,
which keeps J (a doubtful answer is never counted as a confident one). `topic_of` says which outbox topic an event goes to.

The stored `SessionStarted@v1` holds the whole frozen plan (steps, parameters, the words with their leak specs, the held-out words,
the fallbacks) and the consent epoch the lesson started under, so that a rehydrated session depends on nothing but its log
(TUT-I8 (f)); the published subset is `plan_ref`, `plan.steps`, `plan.params`, `plan.objectives[{item_ref, kind}]` and
`held_out_refs`. Texts in the payloads are the tutor's own and the child's redacted words, never audio or an unredacted transcript.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from typing import Any

from socratic_ai_tutor.shared.childdata import RedactedText
from socratic_ai_tutor.shared.lexicon import LeakSpec
from socratic_ai_tutor.tutoring.domain import (
    Classification,
    EndReason,
    Event,
    Fallback,
    Grade,
    L1Lines,
    MoveCommitted,
    MoveType,
    ObjectiveId,
    OutcomeKind,
    PauseReason,
    PlanParams,
    PlanRef,
    QuestionResolved,
    ResponseRecorded,
    SessionClosed,
    SessionPaused,
    SessionPlan,
    SessionResumed,
    SessionStarted,
    Status,
    Step,
    StepKind,
    VerdictRef,
    Word,
)
from socratic_ai_tutor.tutoring.domain.events import MoveMeta, ResponseMeta

TOPIC_EVIDENCE = "tutoring.evidence"
TOPIC_SAFETY = "tutoring.safety"
TOPIC_LIFECYCLE = "tutoring.lifecycle"

UNKNOWN_TYPE = "unknown_type"
MALFORMED = "malformed"
MISSING_ACTIVE_TIME = "missing_active_time"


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


# --- the plan -------------------------------------------------------------------------------------------------------------------


def _objective(o: ObjectiveId) -> dict[str, Any]:
    return {"item_id": o.item_id, "version": o.version}


def _leak(spec: LeakSpec) -> dict[str, Any]:
    return {"lexeme": spec.lexeme, "variants": list(spec.variants), "allow_patterns": list(spec.allow_patterns),
            "transliterations": list(spec.transliterations)}


def _verdict(v: VerdictRef) -> dict[str, Any]:
    return {"id": v.id, "text_hash": v.text_hash, "policy_version": v.policy_version, "kind": v.kind}


def _step(step: Step) -> dict[str, Any]:
    """A step as published: its objective twice, as the data model names it (`o`, `item@version`: what `007-evaluation`'s assertions
    read) and as a reference (`objective`, what `008-outcomes` reads); the decoder reads `objective`."""
    l1 = step.l1 and {"instruction": step.l1.instruction, "meaning_cue": step.l1.meaning_cue, "reexplain": step.l1.reexplain}
    ref = step.o and _objective(step.o)
    return {"kind": step.kind.value, "o": step.o and str(step.o), "objective": ref, "conceals": step.conceals, "l1": l1}


def encode_plan(plan: SessionPlan) -> dict[str, Any]:
    p = plan.params
    review = plan.review_objectives
    return {
        "steps": [_step(step) for step in plan.steps],
        "params": {"hint_levels": p.hint_levels, "redirects": p.redirects, "frustration_threshold": p.frustration_threshold,
                   "budget_s": p.budget_s, "wrap_up_reserve_s": p.wrap_up_reserve_s, "discard_gap_s": p.discard_gap_s,
                   "l1_support": p.l1_support},
        "objectives": [{"item_ref": _objective(w.o), "kind": "review" if w.o in review else "new", "leak": _leak(w.leak)}
                       for w in plan.words],
        "held_out": [{"item_ref": _objective(w.o), "leak": _leak(w.leak)} for w in plan.held_out],
        "fallbacks": [{"step": f.step, "move": f.move.value, "level": f.level, "text": f.text, "verdict": _verdict(f.verdict)}
                      for f in plan.fallbacks],
    }


def _read_objective(raw: Any) -> ObjectiveId:
    return ObjectiveId(raw["item_id"], raw["version"])


def _read_leak(raw: Any) -> LeakSpec:
    return LeakSpec(raw["lexeme"], tuple(raw["variants"]), tuple(raw["allow_patterns"]), tuple(raw["transliterations"]))


def _read_verdict(raw: Any) -> VerdictRef:
    return VerdictRef(raw["id"], raw["text_hash"], raw["policy_version"], raw["kind"])


def _read_step(raw: Any) -> Step:
    l1 = raw["l1"]
    lines = None if l1 is None else L1Lines(l1["instruction"], l1["meaning_cue"], l1["reexplain"])
    objective = None if raw["objective"] is None else _read_objective(raw["objective"])
    return Step(StepKind(raw["kind"]), objective, raw["conceals"], lines)


def decode_plan(raw: Any) -> SessionPlan:
    return SessionPlan(
        tuple(_read_step(s) for s in raw["steps"]),
        tuple(Word(_read_objective(w["item_ref"]), _read_leak(w["leak"])) for w in raw["objectives"]),
        tuple(Word(_read_objective(w["item_ref"]), _read_leak(w["leak"])) for w in raw["held_out"]),
        PlanParams(**raw["params"]),
        tuple(Fallback(f["step"], MoveType(f["move"]), f["level"], f["text"], _read_verdict(f["verdict"])) for f in raw["fallbacks"]),
    )


# --- the events -----------------------------------------------------------------------------------------------------------------


def _text(value: RedactedText | None) -> str | None:
    return None if value is None else value.reveal()


def _payload(event: Event) -> dict[str, Any]:
    if isinstance(event, SessionStarted):
        ref = event.plan_ref
        return {"session_id": event.session_id, "learner_id": event.learner_id,
                "plan_ref": {"plan_id": ref.plan_id, "version": ref.version, "content_hash": ref.content_hash},
                "consent_epoch_at_start": event.consent_epoch_at_start, "plan": encode_plan(event.plan),
                "held_out_refs": [_objective(w.o) for w in event.plan.held_out], "epoch": event.epoch}
    if isinstance(event, ResponseRecorded):
        m = event.meta
        return {"pid": event.pid, "qid": event.qid, "text": _text(event.text), "classification": event.classification.value,
                "grade": event.grade and event.grade.value, "asr_confidence": m.asr_confidence, "matcher_score": m.matcher_score,
                "matcher_band": m.matcher_band, "classifier_model": m.classifier_model, "stop_floor": m.stop_floor,
                "input_verdict_ref": m.input_verdict_ref, "category": m.category}
    if isinstance(event, MoveCommitted):
        return {"move": event.move.value, "text": event.text, "verdict": _verdict(event.verdict), "pid": event.pid, "qid": event.qid,
                "hint_after": event.hint_after, "redirects_after": event.redirects_after, "frus_after": event.frus_after,
                "envelope": [m.value for m in event.envelope], "policy_reason": event.policy_reason,
                "realizer": event.meta.realizer, "attempts": event.meta.attempts, "latency_ms": event.meta.latency_ms}
    if isinstance(event, QuestionResolved):
        return {"qid": event.qid, "objective": _objective(event.o), "kind": event.kind.value, "step": event.step,
                "outcome": event.outcome.value, "grade": event.grade and event.grade.value, "hint": event.hint, "frus": event.frus}
    if isinstance(event, SessionPaused):
        return {"reason": event.reason.value}
    if isinstance(event, SessionResumed):
        return {"epoch": event.epoch, "gap_s": event.gap_s, "discard": event.discard, "connection_id": event.connection_id}
    if isinstance(event, SessionClosed):
        return {"status": event.status.value, "reason": event.reason and event.reason.value, "active_s": event.active_s}
    raise TypeError("that is not an event of the lesson")


def encode_event(event: Event) -> Encoded:
    payload = _payload(event)  # refuses what is not an event before anything else is read from it
    return Encoded(event.type_ref, event.cmd_id, event.at, payload)


def _grade(raw: dict[str, Any], correct: bool) -> Grade | None:
    """The grade of an answer that was `Correct`; one stored before grades existed is read as `Doubtful` (the upcaster of TUT-I7, O5)."""
    value = raw.get("grade")
    if value is None:
        return Grade.DOUBTFUL if correct else None
    return Grade(value)


def _decode(type_ref: object, cmd_id: Any, at: Any, p: dict[str, Any]) -> Event:
    """The event of a row whose type is known; `cmd_id` and `at` are the wire's, checked by the event itself."""
    if type_ref == SessionStarted.type_ref:
        ref = p["plan_ref"]
        return SessionStarted(cmd_id, at, p["session_id"], p["learner_id"], PlanRef(ref["plan_id"], ref["version"], ref["content_hash"]),
                              decode_plan(p["plan"]), p["consent_epoch_at_start"], p["epoch"])
    if type_ref == ResponseRecorded.type_ref:
        heard = ResponseMeta(p.get("asr_confidence"), p.get("matcher_score"), p.get("matcher_band"), p.get("classifier_model"),
                             p.get("stop_floor"), p.get("input_verdict_ref"), p.get("category"))
        text = None if p["text"] is None else RedactedText(p["text"])
        return ResponseRecorded(cmd_id, at, p["pid"], p.get("qid"), text, Classification(p["classification"]),
                                _grade(p, p["classification"] == Classification.CORRECT.value), heard)
    if type_ref == MoveCommitted.type_ref:
        spoken = MoveMeta(p["realizer"], p["attempts"], p["latency_ms"])
        return MoveCommitted(cmd_id, at, MoveType(p["move"]), p["text"], _read_verdict(p["verdict"]),
                             tuple(MoveType(m) for m in p["envelope"]), p["policy_reason"], p.get("pid"), p.get("qid"),
                             p.get("hint_after"), p.get("redirects_after"), p.get("frus_after"), spoken)
    if type_ref == QuestionResolved.type_ref:
        return QuestionResolved(cmd_id, at, p["qid"], _read_objective(p["objective"]), StepKind(p["kind"]), p["step"],
                                OutcomeKind(p["outcome"]), p["hint"], p["frus"], _grade(p, p["outcome"] == OutcomeKind.CORRECT.value))
    if type_ref == SessionPaused.type_ref:
        return SessionPaused(cmd_id, at, PauseReason(p["reason"]))
    if type_ref == SessionResumed.type_ref:
        return SessionResumed(cmd_id, at, p["epoch"], p["gap_s"], p["discard"], p["connection_id"])
    status, reason = Status(p["status"]), p.get("reason")
    return SessionClosed(cmd_id, at, status, None if reason is None else EndReason(reason), p["active_s"])


_TYPES = {SessionStarted.type_ref, ResponseRecorded.type_ref, MoveCommitted.type_ref, QuestionResolved.type_ref,
          SessionPaused.type_ref, SessionResumed.type_ref, SessionClosed.type_ref}


def decode_event(type_ref: object, cmd_id: object, at: object, payload: object) -> Event | Undecodable:
    """The event a row stands for, or why it is none. Total: it never raises and never quotes the row."""
    if not isinstance(type_ref, str) or type_ref not in _TYPES:
        return Undecodable(UNKNOWN_TYPE)
    if not isinstance(payload, dict):
        return Undecodable(MALFORMED)
    if type_ref == SessionClosed.type_ref and "active_s" not in payload:
        return Undecodable(MISSING_ACTIVE_TIME)  # unknown, never zero (contracts/session-events.md)
    try:
        return _decode(type_ref, cmd_id, at, payload)
    except (KeyError, TypeError, ValueError, AttributeError):
        return Undecodable(MALFORMED)


def topic_of(event: Event) -> str | None:
    """The outbox topic of an event, if it goes to one: the evidence (not an unfinished question), an unsafe response, the
    lifecycle."""
    if isinstance(event, QuestionResolved):
        return None if event.outcome is OutcomeKind.UNFINISHED else TOPIC_EVIDENCE
    if isinstance(event, ResponseRecorded):
        return TOPIC_SAFETY if event.classification is Classification.UNSAFE else None
    if isinstance(event, SessionStarted | SessionPaused | SessionResumed | SessionClosed):
        return TOPIC_LIFECYCLE
    return None
