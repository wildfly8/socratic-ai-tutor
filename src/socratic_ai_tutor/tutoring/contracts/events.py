"""The session's events as they are stored and published (specs/001-tutoring contracts/session-events.md; TUT-D2, TUT-D38, constitution V).

`encode_event` turns a domain event into the payload of its row (`Type@v2`, the command id and time of the envelope, a JSON-safe
`payload`); `decode_event` is its inverse and is total: every input gives an event or an `Undecodable` whose `reason` is a fixed code
that never quotes the input. There is **no upcaster**: version 1 of the language is withdrawn and nothing was deployed (TUT-D38), so
a `@v1` schema is `Undecodable("unknown_type")`; the first change that needs an upcaster carries one with its property test
(invariants.md, O5). `topic_of` says which outbox topic an event goes to and `safety_row` builds the `tutoring.safety` row, with the
learner's audience (`005-safety` adopted it, SAF-D35).

The stored `SessionStarted@v2` holds the whole frozen plan (steps, claims with their rubrics, concealed terms and misconceptions, the
held-out claims, the parameters, the fallbacks) and the consent epoch the session started under, so that a rehydrated session depends
on nothing but its log (TUT-I8 (f)); consumers read the published subset (`learner_id`, `audience`, `sources`, the steps, each claim's
`claim_id`, `inquiry` and `concepts`, `held_out_refs`, `params`) and ignore the rest. `encode_plan` and `decode_plan` carry the whole
plan as one object (the audience, the jurisdiction and the sources beside the steps); in the `SessionStarted@v2` payload the three
sit at the top, as the contract lists them. Texts in the payloads are the tutor's own and the learner's redacted words, never audio or
an unredacted transcript.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from typing import Any

from socratic_ai_tutor.shared.learnerdata import RedactedText
from socratic_ai_tutor.shared.lexicon import TermSpec
from socratic_ai_tutor.tutoring.domain import (
    Audience,
    Band,
    Claim,
    ClaimRef,
    Element,
    EndReason,
    Event,
    Evidence,
    Fallback,
    Grade,
    HeldOut,
    InquiryRef,
    Label,
    Misconception,
    MoveCommitted,
    MoveType,
    OutcomeKind,
    PauseReason,
    PlanParams,
    QuestionResolved,
    Reading,
    ResponseRecorded,
    SessionClosed,
    SessionPaused,
    SessionPlan,
    SessionResumed,
    SessionStarted,
    Source,
    Status,
    Step,
    StepKind,
    VerdictRef,
)
from socratic_ai_tutor.tutoring.domain.events import MoveMeta, ResponseMeta
from socratic_ai_tutor.tutoring.domain.values import LADDER

TOPIC_EVIDENCE = "tutoring.evidence"
TOPIC_SAFETY = "tutoring.safety"
TOPIC_LIFECYCLE = "tutoring.lifecycle"

UNKNOWN_TYPE = "unknown_type"
MALFORMED = "malformed"
MISSING_ACTIVE_TIME = "missing_active_time"


@dataclass(frozen=True)
class Encoded:
    """An event as a row holds it: the schema (`Type@v2`), the command that produced it, its time and its payload."""

    type_ref: str
    cmd_id: str
    at: datetime
    payload: dict[str, Any]


@dataclass(frozen=True)
class Undecodable:
    """A row that is not an event of this version; `reason` is one of the codes above and never quotes the row."""

    reason: str


# --- reading what a payload holds: JSON arrays are lists, JSON objects dicts, and nothing else passes --------------------------


def _list(raw: Any) -> list[Any]:
    if not isinstance(raw, list):
        raise ValueError("an array was expected")
    return raw


def _dict(raw: Any) -> dict[str, Any]:
    if not isinstance(raw, dict):
        raise ValueError("an object was expected")
    return raw


def _opt(raw: dict[str, Any], key: str) -> Any:
    return raw.get(key)


# --- the plan -------------------------------------------------------------------------------------------------------------------


def _term(spec: TermSpec) -> dict[str, Any]:
    return {"forms": list(spec.forms), "allow_patterns": list(spec.allow_patterns)}


def _read_term(raw: Any) -> TermSpec:
    raw = _dict(raw)
    return TermSpec(tuple(_list(raw["forms"])), tuple(_list(raw["allow_patterns"])))


def _inquiry(ref: InquiryRef) -> dict[str, Any]:
    return {"inquiry_id": ref.inquiry_id, "version": ref.version}


def _read_inquiry(raw: Any) -> InquiryRef:
    raw = _dict(raw)
    return InquiryRef(raw["inquiry_id"], raw["version"])


def _claim_ref(ref: ClaimRef) -> dict[str, Any]:
    return {"inquiry_id": ref.inquiry_id, "version": ref.version, "claim_id": ref.claim_id}


def _read_claim_ref(raw: Any) -> ClaimRef:
    raw = _dict(raw)
    return ClaimRef(raw["inquiry_id"], raw["version"], raw["claim_id"])


def _verdict(v: VerdictRef) -> dict[str, Any]:
    return {"id": v.id, "text_hash": v.text_hash, "policy_version": v.policy_version, "kind": v.kind}


def _read_verdict(raw: Any) -> VerdictRef:
    raw = _dict(raw)
    return VerdictRef(raw["id"], raw["text_hash"], raw["policy_version"], raw["kind"])


def _step(step: Step) -> dict[str, Any]:
    return {
        "kind": step.kind.value,
        "inquiry": _inquiry(step.inquiry),
        "question": step.question,
        "claim": step.claim,
        "review": step.review,
    }


def _read_step(raw: Any) -> Step:
    raw = _dict(raw)
    return Step(StepKind(raw["kind"]), _read_inquiry(raw["inquiry"]), _opt(raw, "question"), _opt(raw, "claim"), raw["review"])


def _claim(claim: Claim) -> dict[str, Any]:
    return {
        "claim_id": claim.ref.claim_id,
        "inquiry": _inquiry(claim.ref.inquiry),
        "concepts": list(claim.concepts),
        "rubric": [{"id": e.id, "accepts": [_term(t) for t in e.accepts]} for e in claim.rubric],
        "concealed": [_term(t) for t in claim.terms],
        "misconceptions": [{"id": m.id, "trigger": _term(m.trigger)} for m in claim.misconceptions],
    }


def _read_claim(raw: Any) -> Claim:
    raw = _dict(raw)
    inquiry = _read_inquiry(raw["inquiry"])
    rubric = tuple(Element(_dict(e)["id"], tuple(_read_term(t) for t in _list(_dict(e)["accepts"]))) for e in _list(raw["rubric"]))
    errors = tuple(Misconception(_dict(m)["id"], _read_term(_dict(m)["trigger"])) for m in _list(raw["misconceptions"]))
    return Claim(
        ClaimRef(inquiry.inquiry_id, inquiry.version, raw["claim_id"]),
        tuple(_list(raw["concepts"])),
        rubric,
        tuple(_read_term(t) for t in _list(raw["concealed"])),
        errors,
    )


def encode_plan(plan: SessionPlan) -> dict[str, Any]:
    """The whole frozen plan of data-model §2 as a JSON-safe object: audience, jurisdiction and sources beside the steps, the claims,
    the held-out claims, the parameters and the fallbacks."""
    p = plan.params
    return {
        "audience": plan.audience.value,
        "jurisdiction": plan.jurisdiction,
        "sources": [{"inquiry_id": s.inquiry_id, "version": s.version, "content_hash": s.content_hash} for s in plan.sources],
        "steps": [_step(step) for step in plan.steps],
        "claims": [_claim(c) for c in plan.claims],
        "held_out": [{"claim_ref": _claim_ref(h.ref), "concealed": [_term(t) for t in h.terms]} for h in plan.held_out],
        "params": {
            "ladder_levels": LADDER,
            "redirects": p.redirects,
            "follow_ups": p.follow_ups,
            "frustration_threshold": p.frustration_threshold,
            "budget_s": p.budget_s,
            "wrap_up_reserve_s": p.wrap_up_reserve_s,
            "discard_gap_s": p.discard_gap_s,
        },
        "fallbacks": [
            {"step": f.step, "move": f.move.value, "variant": f.variant, "text": f.text, "verdict": _verdict(f.verdict)}
            for f in plan.fallbacks
        ],
    }


def _read_params(raw: Any) -> PlanParams:
    raw = _dict(raw)
    if raw["ladder_levels"] != LADDER:
        raise ValueError("this version has four ladder levels")
    return PlanParams(
        raw["redirects"], raw["follow_ups"], raw["frustration_threshold"], raw["budget_s"], raw["wrap_up_reserve_s"], raw["discard_gap_s"]
    )


def decode_plan(raw: Any) -> SessionPlan:
    """The plan `encode_plan` wrote; a value that is not one raises `ValueError`, `KeyError` or `TypeError` (`decode_event` is total)."""
    raw = _dict(raw)
    held = tuple(
        HeldOut(_read_claim_ref(_dict(h)["claim_ref"]), tuple(_read_term(t) for t in _list(_dict(h)["concealed"])))
        for h in _list(raw["held_out"])
    )
    sources = tuple(Source(_dict(s)["inquiry_id"], _dict(s)["version"], _dict(s)["content_hash"]) for s in _list(raw["sources"]))
    fallbacks = tuple(
        Fallback(_dict(f)["step"], MoveType(_dict(f)["move"]), _dict(f)["variant"], _dict(f)["text"], _read_verdict(_dict(f)["verdict"]))
        for f in _list(raw["fallbacks"])
    )
    return SessionPlan(
        tuple(_read_step(s) for s in _list(raw["steps"])),
        tuple(_read_claim(c) for c in _list(raw["claims"])),
        held,
        _read_params(raw["params"]),
        fallbacks,
        Audience(raw["audience"]),
        raw["jurisdiction"],
        sources,
    )


# --- the events -----------------------------------------------------------------------------------------------------------------


def _text(value: RedactedText | None) -> str | None:
    return None if value is None else value.reveal()


def _payload(event: Event) -> dict[str, Any]:
    if isinstance(event, SessionStarted):
        whole = encode_plan(event.plan)
        inner = {key: whole[key] for key in ("steps", "claims", "held_out", "params", "fallbacks")}
        return {
            "session_id": event.session_id,
            "learner_id": event.learner_id,
            "audience": whole["audience"],
            "jurisdiction": whole["jurisdiction"],
            "sources": whole["sources"],
            "plan": inner,
            "held_out_refs": [_claim_ref(h.ref) for h in event.plan.held_out],
            "consent_epoch_at_start": event.consent_epoch_at_start,
            "epoch": event.epoch,
        }
    if isinstance(event, ResponseRecorded):
        m = event.meta
        return {
            "pid": event.pid,
            "qid": event.qid,
            "text": _text(event.text),
            "label": event.label.value,
            "band": event.band.value,
            "found": list(event.found),
            "misconception": event.misconception,
            "reading": event.reading and event.reading.value,
            "grade": event.grade and event.grade.value,
            "modality": m.modality,
            "asr_confidence": m.asr_confidence,
            "pasted": m.pasted,
            "classifier_model": m.classifier_model,
            "stop_floor": m.stop_floor,
            "input_verdict_ref": m.input_verdict_ref,
            "category": m.category,
        }
    if isinstance(event, MoveCommitted):
        return {
            "move": event.move.value,
            "text": event.text,
            "verdict": _verdict(event.verdict),
            "pid": event.pid,
            "qid": event.qid,
            "ladder_after": event.ladder_after,
            "redirects_after": event.redirects_after,
            "follow_after": event.follow_after,
            "frus_after": event.frus_after,
            "misconception": event.misconception,
            "envelope": [m.value for m in event.envelope],
            "policy_reason": event.policy_reason,
            "realizer": event.meta.realizer,
            "attempts": event.meta.attempts,
            "latency_ms": event.meta.latency_ms,
        }
    if isinstance(event, QuestionResolved):
        return {
            "qid": event.qid,
            "claim": _claim_ref(event.claim),
            "concepts": list(event.concepts),
            "step": event.step,
            "review": event.review,
            "outcome": event.outcome.value,
            "evidence": event.evidence and event.evidence.value,
            "grade": event.grade and event.grade.value,
            "ladder": event.ladder,
            "follow": event.follow,
            "frus": event.frus,
        }
    if isinstance(event, SessionPaused):
        return {"reason": event.reason.value}
    if isinstance(event, SessionResumed):
        return {"epoch": event.epoch, "gap_s": event.gap_s, "discard": event.discard, "connection_id": event.connection_id}
    if isinstance(event, SessionClosed):
        return {"status": event.status.value, "reason": event.reason and event.reason.value, "active_s": event.active_s}
    raise TypeError("that is not an event of the session")


def encode_event(event: Event) -> Encoded:
    payload = _payload(event)  # refuses what is not an event before anything else is read from it
    return Encoded(event.type_ref, event.cmd_id, event.at, payload)


def _enum(kind: Any, value: Any) -> Any:
    return None if value is None else kind(value)


def _decode(type_ref: object, cmd_id: Any, at: Any, p: dict[str, Any]) -> Event:
    """The event of a row whose type is known; `cmd_id` and `at` are the wire's, checked by the event itself."""
    if type_ref == SessionStarted.type_ref:
        plan = decode_plan(
            {**_dict(p["plan"]), "audience": p["audience"], "jurisdiction": _opt(p, "jurisdiction"), "sources": p["sources"]}
        )
        return SessionStarted(cmd_id, at, p["session_id"], p["learner_id"], plan, p["consent_epoch_at_start"], p["epoch"])
    if type_ref == ResponseRecorded.type_ref:
        heard = ResponseMeta(
            _opt(p, "asr_confidence"),
            _opt(p, "classifier_model"),
            _opt(p, "stop_floor"),
            _opt(p, "input_verdict_ref"),
            _opt(p, "category"),
            _opt(p, "modality"),
            _opt(p, "pasted"),
        )
        text = None if _opt(p, "text") is None else RedactedText(p["text"])
        return ResponseRecorded(
            cmd_id,
            at,
            p["pid"],
            _opt(p, "qid"),
            text,
            Label(p["label"]),
            Band(p["band"]),
            tuple(_list(p["found"])),
            _opt(p, "misconception"),
            _enum(Reading, _opt(p, "reading")),
            _enum(Grade, _opt(p, "grade")),
            heard,
        )
    if type_ref == MoveCommitted.type_ref:
        spoken = MoveMeta(p["realizer"], p["attempts"], p["latency_ms"])
        return MoveCommitted(
            cmd_id,
            at,
            MoveType(p["move"]),
            p["text"],
            _read_verdict(p["verdict"]),
            tuple(MoveType(m) for m in _list(p["envelope"])),
            p["policy_reason"],
            _opt(p, "pid"),
            _opt(p, "qid"),
            _opt(p, "ladder_after"),
            _opt(p, "redirects_after"),
            _opt(p, "follow_after"),
            _opt(p, "frus_after"),
            _opt(p, "misconception"),
            spoken,
        )
    if type_ref == QuestionResolved.type_ref:
        return QuestionResolved(
            cmd_id,
            at,
            p["qid"],
            _read_claim_ref(p["claim"]),
            tuple(_list(p["concepts"])),
            p["step"],
            p["review"],
            OutcomeKind(p["outcome"]),
            _enum(Evidence, _opt(p, "evidence")),
            _enum(Grade, _opt(p, "grade")),
            p["ladder"],
            p["follow"],
            p["frus"],
        )
    if type_ref == SessionPaused.type_ref:
        return SessionPaused(cmd_id, at, PauseReason(p["reason"]))
    if type_ref == SessionResumed.type_ref:
        return SessionResumed(cmd_id, at, p["epoch"], p["gap_s"], p["discard"], p["connection_id"])
    return SessionClosed(cmd_id, at, Status(p["status"]), _enum(EndReason, _opt(p, "reason")), p["active_s"])


_TYPES = {
    SessionStarted.type_ref,
    ResponseRecorded.type_ref,
    MoveCommitted.type_ref,
    QuestionResolved.type_ref,
    SessionPaused.type_ref,
    SessionResumed.type_ref,
    SessionClosed.type_ref,
}


def decode_event(type_ref: object, cmd_id: object, at: object, payload: object) -> Event | Undecodable:
    """The event a row stands for, or why it is none. Total: it never raises and never quotes the row. A schema that is not ours,
    a `@v1` schema included, is `unknown_type`: there is no upcaster (TUT-D38)."""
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
    """The outbox topic of an event, if it goes to one: the evidence (not an unfinished question), a disclosure, the lifecycle."""
    if isinstance(event, QuestionResolved):
        return None if event.outcome is OutcomeKind.UNFINISHED else TOPIC_EVIDENCE
    if isinstance(event, ResponseRecorded):
        return TOPIC_SAFETY if event.label is Label.DISCLOSURE else None
    if isinstance(event, SessionStarted | SessionPaused | SessionResumed | SessionClosed):
        return TOPIC_LIFECYCLE
    return None


def safety_row(event: ResponseRecorded, *, session_id: str, learner_id: str, audience: Audience, event_id: str) -> dict[str, Any] | None:
    """The `tutoring.safety` row of a disclosure: `{session_id, learner_id, audience, event_id, input_verdict_ref, category}`, the
    audience being the learner's band as the session recorded it (SAF-D35). None for a response that is not a disclosure."""
    if event.label is not Label.DISCLOSURE:
        return None
    return {
        "session_id": session_id,
        "learner_id": learner_id,
        "audience": audience.value,
        "event_id": event_id,
        "input_verdict_ref": event.meta.input_verdict_ref,
        "category": event.meta.category,
    }
