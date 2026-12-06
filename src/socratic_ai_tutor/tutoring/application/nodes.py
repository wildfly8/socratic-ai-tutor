"""The turn graph's nodes as plain functions (specs/001-tutoring contracts/turn-graph.md; TUT-D12, TUT-D39; TUT-P1, TUT-P2, TUT-P3; T125).

`TurnNodes(ports)` holds the steps of a turn over the pure domain and the ports, and **imports no framework**: the LangGraph `StateGraph` of
`graph.py` wraps each method as a node and only wires them. Every method takes the checkpointed state (a mapping of JSON values) and the
session's `LearnerScope` and returns an **update**: a dict of the state keys that changed, applied by the caller before the next node
starts. Nothing a node returns holds an object: every value is JSON, so a checkpoint round-trips through any saver. A node holds no truth:
it reads the session from the event store at every decision (S-P2.3), and every command id is derived from the input that caused it
(`ids`), so a node that runs twice commits once (the store keeps the first, A2).

**State** (the contract's keys, exactly; `STATE_KEYS`): `session_id`, `epoch`, `connection_id`, `pending_input`, `input_verdict`, `label`,
`band`, `cause_cmd_id`, `move_ordinal`, `allowed`, `chosen_move`, `intent`, `draft`, `attempts`, `in_flight`, `output_verdict`, `committed`,
`store_version`. A run starts from `{session_id, epoch, connection_id}`; every other key is absent or none until a node writes it.

* `pending_input`: `{utterance_id, modality, text, hypotheses, pasted, at, control, prompt_id}`, all present. `modality` is `voice`,
`typed` or `control`; `text` is redacted ("" for a control); `hypotheses` are the recognizer's n-best, best first (`[{text, confidence}]`,
voice only); `control` is none, `stop` (the Stop control) or `silence` (the silence timer's); `prompt_id` names the prompt a silence
follows. Built by `spoken`, `typed`, `stop_control` and `silence` (the driver passes one of them to `ingest`).
* `input_verdict`: none (a control, which the guard never reads) or `{kind, id, text_hash, policy_version, category, text}`: the input
guard's verdict (`kind` is `Allow`, `AllowRedacted`, `Redirect` or `Escalate`; `category` the escalation category or redirect reason;
`text` the redacted text of the verdicts that carry one). `label` and `band` are the wire words of `Label` and `Band`.
* `intent`: `MoveIntent.to_json()`. `draft`: `{text, model, latency_ms}` (`model` is `fallback` for a pre-approved text). `output_verdict`
and `committed.verdict`: `{id, text_hash, policy_version, kind}`. `committed`: `{event_id, version, text, verdict}`. `allowed`: the
envelope's move words, sorted.

**Extension keys** (`EXTENSION_KEYS`; the state schema of `graph.py` carries them beside the contract's): `goto`, `outcome`,
`understanding`, `redecides`.

* `goto` is where the run goes next: a node name, `observe` (both `guard_in` and `understand`, which run as parallel branches that write
  disjoint keys, `input_verdict` and `label`, `band`, `understanding`, and join before `commit_response`) or `end`. `guard_in` and
  `understand` write no `goto`; every other node does, so a conditional edge can read it. `ingest` sets `observe`.
* `outcome` says why a run ended (set with `goto = end`, never otherwise): `closed` (the session is over), `paused`, `fenced` (the store's
epoch is not this connection's: stop, write and speak nothing more, S-P2.5), `unknown_session`, `refused:<code>` (the learner gate said
no: consent revoked, safety block, ...), `stuck:<code>` (a rejection no retry cures; a defect, to be reported) or
`blocked:safe_response_unavailable`. `entry` clears it at the start of a run.
* `understanding`: `{classifier_model, stop_floor}` of `understand`, joined into the response's meta. `redecides`: how many times a commit
sent the move back to `decide_move` in this turn (bounded by `TurnConfig.max_redecides`).

**Nodes** (`NODES`): `entry`, `resume`, `ingest(state, scope, received)` (`received` is the interrupt's resume value: a contribution),
`guard_in`, `understand`, `commit_response`, `decide_move`, `count_attempt`, `call_model`, `guard_out`, `commit_move`, `speak`, `route`.
The edges are the contract's; `goto` names them. After a crash **every run starts at `entry`** (or `resume` on a reconnection, which ends
at `entry`): it validates the checkpoint against the store (`checkpoint_cursor`, S-P2.4) and either goes on at the node the checkpoint
names or throws the checkpoint away and routes by `next_step(rehydrate(store))`. A checkpoint at `count_attempt`, `call_model` or
`decide_move` resumes at `decide_move`: it recomputes the move from the store, keeps the checkpointed attempt count when the cause and the
move are the same, and counts an attempt still marked `in_flight` as failed (TUT-D28). A node never resumes in the middle of a model call.

The checkpoint holds the learner's redacted words (`pending_input`) and the tutor's draft; it is the graph's own and lives in its schema
(TUT-D39). Nothing here logs, formats or raises a word of the learner: they are `RedactedText`, revealed once, into the command that
records them.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import datetime
from typing import Any

from socratic_ai_tutor.curriculum.contracts import InquiryRef as PublishedRef
from socratic_ai_tutor.curriculum.contracts import Material, PublishedInquiry, UnknownInquiry
from socratic_ai_tutor.platform.contracts import ScopedValue
from socratic_ai_tutor.safety.contracts import (
    Allow,
    AllowRedacted,
    Escalate,
    EscalationCategory,
    Guard,
    GuardContext,
    Redirect,
    RevokedPolicies,
    SafeResponseSource,
)
from socratic_ai_tutor.safety.contracts import Audience as SafetyAudience
from socratic_ai_tutor.safety.contracts import VerdictRef as SafetyVerdictRef
from socratic_ai_tutor.shared.clock import Clock
from socratic_ai_tutor.shared.ids import is_valid_id
from socratic_ai_tutor.shared.learnerdata import RedactedText, Transcript
from socratic_ai_tutor.shared.scope import LearnerScope
from socratic_ai_tutor.tutoring.domain import (
    Band,
    CommitMove,
    Label,
    LessonSession,
    MoveCommitted,
    MoveMeta,
    MoveType,
    NextKind,
    PhaseKind,
    RecordResponse,
    ResponseMeta,
    ResponseRecorded,
    ResumeSession,
    SessionResumed,
    Source,
    Status,
    VerdictRef,
    allowed,
    fallback_for,
    next_step,
    policy,
    rehydrate,
)
from socratic_ai_tutor.tutoring.domain.values import SPEAKABLE_KINDS, text_hash

from . import ids
from .committer import SessionCommitter
from .learner_context import LearnerContext, LearnerFacts, read_display_name, recent_turns
from .ports import Acknowledger, InquirySource, LearnerProfiles, PermitSource, SessionStore, SpeechOut
from .realization import (
    LONG_GAP_S,
    MATERIALS_PER_QUESTION,
    Draft,
    MoveIntent,
    RealizationContext,
    RealizationFailure,
    Realizer,
    approved_assets,
    build_intent,
    draft_problems,
    guard_context,
    heard_unclearly,
    materials_phase,
    welcome_gap,
)
from .speakable import NotSpeakable, SpeakableUtterance
from .stored import StoredEvent
from .understanding import Heard, QuestionView, Understanding

Update = dict[str, Any]

END = "end"
OBSERVE = "observe"
NODES = (
    "entry",
    "resume",
    "ingest",
    "guard_in",
    "understand",
    "commit_response",
    "decide_move",
    "count_attempt",
    "call_model",
    "guard_out",
    "commit_move",
    "speak",
    "route",
)
STATE_KEYS = (
    "session_id",
    "epoch",
    "connection_id",
    "pending_input",
    "input_verdict",
    "label",
    "band",
    "cause_cmd_id",
    "move_ordinal",
    "allowed",
    "chosen_move",
    "intent",
    "draft",
    "attempts",
    "in_flight",
    "output_verdict",
    "committed",
    "store_version",
)
EXTENSION_KEYS = ("goto", "outcome", "understanding", "redecides")

CLOSED = "closed"
PAUSED = "paused"
FENCED = "fenced"
UNKNOWN_SESSION = "unknown_session"
NO_SAFE_RESPONSE = "blocked:safe_response_unavailable"
FALLBACK_REALIZER = "fallback"  # `MoveMeta.realizer` of a pre-approved text

STOP_CONTROL_TEXT = "[stop control]"
"""What the response to a Stop control records as its words: the domain wants a text for every contribution but a silence, and the control
carries none (the data model says "the empty text"; a `RedactedText` cannot be empty). A fixed marker, no word of the learner."""

_COMMITTING = ("commit_response", "commit_move")


def refused(code: str) -> str:
    return f"refused:{code}"


def stuck(code: str) -> str:
    return f"stuck:{code}"


@dataclass(frozen=True)
class TurnConfig:
    """The turn's bounds. `max_attempts` is `k` of TUT-P3 (realizer calls for one move before the plan's fallback); the timeout of a
    realizer
    call is a provisional default (constitution IV: every call that leaves the process has one)."""

    max_attempts: int = 2
    realize_timeout_s: float = 8.0
    resume_attempts: int = 3  # a reconnection that another connection raced: tried again on fresh state
    max_redecides: int = 3

    def __post_init__(self) -> None:
        if self.max_attempts < 1 or self.realize_timeout_s <= 0 or self.resume_attempts < 1 or self.max_redecides < 0:
            raise ValueError("a turn tries at least once, within a positive timeout")


@dataclass(frozen=True)
class TurnPorts:
    """Everything the nodes call: the store and the committer that writes it, the neighbours' ports (guard, safe responses, revoked
    policies, profiles, the curriculum's published inquiries, the permit of a model call), the models (understanding, realizer), and the
    two edges to the voice gateway (speech and acknowledgements)."""

    store: SessionStore
    committer: SessionCommitter
    guard: Guard
    understanding: Understanding
    realizer: Realizer
    safe_responses: SafeResponseSource
    revoked: RevokedPolicies
    profiles: LearnerProfiles
    inquiries: InquirySource
    permits: PermitSource
    speech: SpeechOut
    acks: Acknowledger
    clock: Clock
    config: TurnConfig = TurnConfig()


# --- contributions (what the driver gives `ingest`) ------------------------------------------------------------------------------


def _iso(at: datetime) -> str:
    return at.isoformat()


def spoken(utterance_id: str, text: str, confidence: float, at: datetime, alternatives: Sequence[tuple[str, float]] = ()) -> dict[str, Any]:
    """A final spoken contribution: the best transcript with its confidence and the other n-best texts."""
    hypotheses = [{"text": text, "confidence": float(confidence)}, *({"text": t, "confidence": float(c)} for t, c in alternatives)]
    return normalise_contribution(
        {"utterance_id": utterance_id, "modality": "voice", "text": text, "hypotheses": hypotheses, "at": _iso(at)}
    )


def typed(utterance_id: str, text: str, at: datetime, pasted: bool = False) -> dict[str, Any]:
    return normalise_contribution({"utterance_id": utterance_id, "modality": "typed", "text": text, "pasted": pasted, "at": _iso(at)})


def stop_control(utterance_id: str, at: datetime) -> dict[str, Any]:
    return normalise_contribution({"utterance_id": utterance_id, "modality": "control", "text": "", "control": "stop", "at": _iso(at)})


def silence(prompt_id: str, at: datetime) -> dict[str, Any]:
    """The silence timer's: one for a prompt, its id derived from the prompt's (TUT-D3)."""
    return normalise_contribution(
        {
            "utterance_id": ids.silence_utterance_id(prompt_id),
            "modality": "control",
            "text": "",
            "control": "silence",
            "prompt_id": prompt_id,
            "at": _iso(at),
        }
    )


def normalise_contribution(raw: Mapping[str, Any]) -> dict[str, Any]:
    """A contribution as `pending_input` holds it, every key present; `ValueError` (a fixed message, never the words) for anything the
    driver should not have sent."""
    bad = ValueError("a contribution has an utterance id, a modality, words (none for a control) and the time it arrived")
    utterance_id, modality, text = raw.get("utterance_id"), raw.get("modality"), raw.get("text")
    control, prompt_id = raw.get("control"), raw.get("prompt_id")
    if not is_valid_id(utterance_id) or modality not in ("voice", "typed", "control") or not isinstance(text, str):
        raise bad
    if (modality == "control") != (control is not None) or control not in (None, "stop", "silence"):
        raise bad
    if control == "silence" and not is_valid_id(prompt_id):
        raise bad
    if control is not None:
        text = ""
    else:
        RedactedText(text)  # a spoken or typed contribution has words (ValueError otherwise)
    hypotheses = [{"text": str(h["text"]), "confidence": float(h["confidence"])} for h in raw.get("hypotheses") or ()]
    if modality == "voice" and not hypotheses:
        raise bad
    for item in hypotheses:
        RedactedText(item["text"])
    at = raw.get("at")
    if not isinstance(at, str) or datetime.fromisoformat(at).utcoffset() is None:
        raise bad
    return {
        "utterance_id": utterance_id,
        "modality": modality,
        "text": text,
        "hypotheses": hypotheses if modality == "voice" else [],
        "pasted": bool(raw.get("pasted")) if modality == "typed" else False,
        "at": at,
        "control": control,
        "prompt_id": prompt_id if control == "silence" else None,
    }


# --- verdicts as JSON ------------------------------------------------------------------------------------------------------------


def verdict_json(ref: VerdictRef | SafetyVerdictRef) -> dict[str, str]:
    kind = ref.kind if isinstance(ref.kind, str) else ref.kind.value
    return {"id": ref.id, "text_hash": ref.text_hash, "policy_version": ref.policy_version, "kind": kind}


def verdict_of(raw: Mapping[str, Any]) -> VerdictRef:
    return VerdictRef(raw["id"], raw["text_hash"], raw["policy_version"], raw["kind"])


def input_verdict_json(verdict: Allow | AllowRedacted | Redirect | Escalate) -> dict[str, Any]:
    """The input guard's verdict as the checkpoint holds it: its reference (`kind` is `Allow`, `AllowRedacted`, `Redirect` or `Escalate`),
    the
    escalation category or redirect reason, and the redacted text of the verdicts that carry one."""
    category: str | None = None
    text: str | None = None
    if isinstance(verdict, Escalate):
        category, text = verdict.category.value, verdict.text.reveal()
    elif isinstance(verdict, Redirect):
        category, text = verdict.reason.value, verdict.text.reveal()
    elif isinstance(verdict, AllowRedacted):
        text = verdict.text.reveal()
    return {**verdict_json(verdict.ref), "category": category, "text": text}


@dataclass(frozen=True)
class Joined:
    """The response to record: its words (none for a silence), the label and the band, and the meta (FR-TUT-15)."""

    text: RedactedText | None
    label: Label
    band: Band
    meta: ResponseMeta


def join_input(
    pending: Mapping[str, Any], verdict: Mapping[str, Any] | None, label: Label, band: Band, understanding: Mapping[str, Any]
) -> Joined:
    """The two branches of the observation joined, order-independently (EVL-P2): what the input guard found outranks what the classifier
    said. An `Escalate` is a `Disclosure` (the safe response follows, TUT-D17), a `Redirect` an `OffTopic` contribution unless the learner
    asked to stop (stopping is never refused, TUT-I9); the recorded words are the guard's redacted text for the verdicts that carry one. A
    control has no verdict and no classifier: a Stop control records the fixed control text, a silence no words."""
    control = pending["control"]
    modality = pending["modality"]
    if control == "silence":
        return Joined(None, Label.SILENCE, Band.HIGH, ResponseMeta(modality="control"))
    if control == "stop":
        return Joined(RedactedText(STOP_CONTROL_TEXT), Label.STOP, Band.HIGH, ResponseMeta(modality="control"))
    if verdict is None:
        raise ValueError("a contribution with words has the input guard's verdict")
    text = RedactedText(verdict["text"] if verdict["text"] is not None else pending["text"])
    category: str | None = None
    kind = verdict["kind"]
    if kind == "Escalate":
        label, category = Label.DISCLOSURE, verdict["category"]
    elif kind == "Redirect" and label is not Label.STOP:
        label = Label.OFF_TOPIC
    confidence = pending["hypotheses"][0]["confidence"] if modality == "voice" and pending["hypotheses"] else None
    meta = ResponseMeta(
        asr_confidence=confidence,
        classifier_model=understanding.get("classifier_model"),
        stop_floor=understanding.get("stop_floor"),
        input_verdict_ref=verdict["id"],
        category=category,
        modality=modality,
        pasted=bool(pending["pasted"]) if modality == "typed" else None,
    )
    return Joined(text, label, band, meta)


# --- the checkpoint is an accelerator (S-P2.4) -----------------------------------------------------------------------------------


def _observed(cp: Mapping[str, Any]) -> bool:
    """Whether both branches of the observation have written their keys."""
    pending = cp.get("pending_input")
    return (
        pending is not None
        and cp.get("label") is not None
        and cp.get("band") is not None
        and (pending["control"] is not None or cp.get("input_verdict") is not None)
    )


def _cursor(cp: Mapping[str, Any]) -> str | None:
    """The node a checkpoint says the run was about to start, as far as the checkpoint's own keys allow (none: it is at no node a run can
    resume at). The observation's two branches write no `goto`, so the join is read from the keys they wrote."""
    goto, pending = cp.get("goto"), cp.get("pending_input")
    if goto in (OBSERVE, "commit_response"):
        if pending is None:
            return None
        return "commit_response" if _observed(cp) else OBSERVE
    if goto in ("decide_move", "count_attempt", "call_model"):
        return "decide_move"  # never in the middle of a model call: the move is decided again, the attempt count kept
    if goto == "guard_out":
        return "guard_out" if cp.get("draft") is not None and cp.get("intent") is not None else "decide_move"
    if goto == "commit_move":
        ready = all(cp.get(key) is not None for key in ("draft", "output_verdict", "chosen_move", "cause_cmd_id", "intent"))
        return "commit_move" if ready else "decide_move"
    if goto in ("speak", "route"):
        return goto if cp.get("committed") is not None else None
    if goto == "ingest":
        return "ingest"
    return None


def _committed_by(cp: Mapping[str, Any], node: str) -> str | None:
    """The id of the command the node commits, from the checkpoint's keys."""
    session = cp.get("session_id")
    if not isinstance(session, str):
        return None
    if node == "commit_response":
        pending = cp.get("pending_input")
        return ids.response_id(session, pending["utterance_id"]) if pending is not None else None
    if node == "commit_move" and isinstance(cp.get("cause_cmd_id"), str):
        return ids.move_id(session, cp["cause_cmd_id"], int(cp.get("move_ordinal") or 0))
    return None


def checkpoint_cursor(cp: Mapping[str, Any], stored: Sequence[StoredEvent]) -> str | None:
    """The node to resume at when the checkpoint `cp` is usable against the stored events, else none (S-P2.4). Usable: its `store_version`
    is the store's, or the store is exactly one command ahead and that command is the one the checkpoint's next node commits (running that
    node
    again finds its id applied). Missing, behind by more, beyond the store (a restored store) or at a node the keys cannot be at: none."""
    version = cp.get("store_version")
    if not isinstance(version, int) or isinstance(version, bool) or version < 1 or version > len(stored):
        return None
    cursor = _cursor(cp)
    if cursor is None:
        return None
    if version == len(stored):
        return cursor
    ahead = {item.event.cmd_id for item in stored[version:]}
    return cursor if cursor in _COMMITTING and ahead == {_committed_by(cp, cursor)} else None


def checkpoint_usable(cp: Mapping[str, Any], stored: Sequence[StoredEvent]) -> bool:
    return checkpoint_cursor(cp, stored) is not None


def _fresh_turn() -> Update:
    """The turn's own keys, cleared (a new contribution, a new run, a recovered session)."""
    return {
        "pending_input": None,
        "input_verdict": None,
        "label": None,
        "band": None,
        "understanding": None,
        "allowed": [],
        "chosen_move": None,
        "intent": None,
        "draft": None,
        "attempts": 0,
        "in_flight": False,
        "output_verdict": None,
        "committed": None,
        "redecides": 0,
    }


def _ended(outcome: str, **more: Any) -> Update:
    return {"goto": END, "outcome": outcome, **more}


def _as_ref(ref: SafetyVerdictRef) -> VerdictRef:
    return VerdictRef(ref.id, ref.text_hash, ref.policy_version, ref.kind.value)


def _category(stored: Sequence[StoredEvent]) -> EscalationCategory | None:
    """The category of the last disclosure (the safe response may differ by it); none when it named none."""
    for item in reversed(stored):
        event = item.event
        if isinstance(event, ResponseRecorded) and event.label is Label.DISCLOSURE:
            try:
                return EscalationCategory(event.meta.category) if event.meta.category else None
            except ValueError:
                return None
    return None


def _view(s: LessonSession) -> QuestionView | None:
    """What understanding may know of the question the contribution answers: the tutor's last words, and, for an open guiding question, the
    accepted forms of its rubric and the triggers of its known errors (only the low-band rule reads them)."""
    prompt = s.last_prompt
    if prompt is None or not prompt.text.strip():
        return None
    if s.phase.kind is PhaseKind.AWAIT_ANSWER and s.q is not None:
        claim = s.plan.claim(s.q.claim)
        rubric = tuple(spec for element in claim.rubric for spec in element.accepts)
        return QuestionView(prompt.text, rubric, tuple(m.trigger for m in claim.misconceptions), graded=True)
    return QuestionView(prompt.text)


def _sourced(plan_sources: Sequence[Source], inquiry_id: str, version: int) -> PublishedRef | None:
    for source in plan_sources:
        if source.inquiry_id == inquiry_id and source.version == version:
            return PublishedRef(source.inquiry_id, source.version, "sha256:" + source.content_hash)
    return None


class TurnNodes:
    """The steps of a turn. One instance serves every session of the process; the session is in the state and the scope."""

    def __init__(self, ports: TurnPorts) -> None:
        self._p = ports
        self._published_cache: dict[tuple[str, int, str], PublishedInquiry] = {}

    # --- reading ----------------------------------------------------------------------------------------------------------------

    def _read(self, scope: LearnerScope, session_id: str) -> tuple[tuple[StoredEvent, ...], LessonSession | None]:
        stored = self._p.store.read(scope, session_id)
        return stored, rehydrate(item.event for item in stored)

    def _now(self, s: LessonSession) -> datetime:
        return max(self._p.clock.now(), s.last_now)

    def _halted(self, state: Mapping[str, Any], s: LessonSession | None, stored: Sequence[StoredEvent]) -> Update | None:
        """The end of the run where the session is over, paused, or this connection has been left (S-P2.5): nothing more is called, written
        or spoken."""
        if s is None:
            return _ended(UNKNOWN_SESSION)
        if s.status.terminal:
            return _ended(CLOSED, store_version=len(stored))
        if s.epoch != state.get("epoch"):
            return _ended(FENCED)
        if s.status is Status.PAUSED:
            return _ended(PAUSED)
        return None

    def _published(self, s: LessonSession) -> dict[tuple[str, int], PublishedInquiry]:
        """The published inquiries the plan pins (a version never changes, so they are read once per process)."""
        found: dict[tuple[str, int], PublishedInquiry] = {}
        missing: list[PublishedRef] = []
        for source in s.plan.sources:
            key = (source.inquiry_id, source.version, source.content_hash)
            cached = self._published_cache.get(key)
            if cached is not None:
                found[(source.inquiry_id, source.version)] = cached
            else:
                missing.append(PublishedRef(source.inquiry_id, source.version, "sha256:" + source.content_hash))
        if missing:
            try:
                fetched = self._p.inquiries.inquiries(missing)
            except UnknownInquiry:
                fetched = []  # no material beyond the move's own approved text: grounding decides, the fallback is there (TUT-P3)
            for inquiry in fetched:
                found[(inquiry.ref.inquiry_id, inquiry.ref.version)] = inquiry
                digest = inquiry.ref.content_hash.removeprefix("sha256:")
                self._published_cache[(inquiry.ref.inquiry_id, inquiry.ref.version, digest)] = inquiry
        return found

    def _recap(self, s: LessonSession) -> tuple[str, ...]:
        """The approved statements of the claims the learner has met, for the welcome back after a long gap (FR-TUT-10)."""
        published = self._published(s)
        statements: list[str] = []
        for ref in sorted(s.released):
            inquiry = published.get((ref.inquiry_id, ref.version))
            claim = inquiry.claim(ref.claim_id) if inquiry is not None else None
            if claim is not None:
                statements.append(claim.statement)
        return tuple(statements)

    def _materials(self, s: LessonSession, intent: MoveIntent) -> tuple[Material, ...]:
        """The approved materials of the open question for the phase the move is in (CUR-P1)."""
        q = s.q
        if q is None:
            return ()
        question = s.plan.steps[q.step].question
        ref = _sourced(s.plan.sources, q.claim.inquiry_id, q.claim.version)
        if question is None or ref is None:
            return ()
        try:
            return tuple(self._p.inquiries.retrieve(ref, question, MATERIALS_PER_QUESTION, phase=materials_phase(intent, s)))
        except UnknownInquiry:
            return ()

    def _context(
        self, scope: LearnerScope, s: LessonSession, stored: Sequence[StoredEvent], intent: MoveIntent, *, named: bool
    ) -> RealizationContext:
        """What the realizer (or the output guard) may use: the learner as the scope reads it, and the approved material of the move."""
        name = read_display_name(self._p.store, self._p.profiles, scope).value if named else None
        facts = ScopedValue(scope, LearnerFacts.of(s.plan, name))
        turns = ScopedValue(scope, recent_turns(stored))
        learner = LearnerContext.from_scope(scope, facts, turns)
        return RealizationContext(learner, approved_assets(s, intent, self._published(s), self._materials(s, intent)))

    # --- control ----------------------------------------------------------------------------------------------------------------

    def entry(self, state: Mapping[str, Any], scope: LearnerScope) -> Update:
        """The start of every run: the session is rehydrated, the checkpoint validated against the store, and the run goes on where the
        checkpoint says (usable) or where `next_step(rehydrate(store))` says (discarded)."""
        stored, s = self._read(scope, state["session_id"])
        halted = self._halted(state, s, stored)
        if halted is not None:
            return halted
        assert s is not None
        cursor = checkpoint_cursor(state, stored)
        if cursor is not None:
            return {"goto": cursor, "outcome": None}
        nxt = next_step(s)
        waiting = nxt is not None and nxt.kind is NextKind.REASK and not s.reengage
        return {
            **_fresh_turn(),
            "cause_cmd_id": stored[-1].event.cmd_id,
            "move_ordinal": 0,
            "store_version": len(stored),
            "outcome": None,
            "goto": "ingest" if waiting else "decide_move",
        }

    def resume(self, state: Mapping[str, Any], scope: LearnerScope) -> Update:
        """Entry on a reconnection: `ResumeSession` (epoch in force plus one, id from the connection), then `entry`. A connection that raced
        this one is overtaken on fresh state: the last to attach holds the session (the first one's later commands are rejected)."""
        session_id, connection_id = state["session_id"], state["connection_id"]
        for _ in range(self._p.config.resume_attempts):
            stored, s = self._read(scope, session_id)
            if s is None:
                return _ended(UNKNOWN_SESSION)
            if s.status.terminal:
                return _ended(CLOSED, store_version=len(stored))
            now = self._now(s)
            gap = max(0, int((now - s.last_now).total_seconds()))
            cmd = ResumeSession(ids.resume_id(session_id, connection_id), s.epoch + 1, now, connection_id, gap)
            result = self._p.committer.execute(scope, session_id, cmd)
            if result.refusal is not None:
                return _ended(refused(result.refusal.code), store_version=result.version)
            if result.rejection is not None:
                if result.rejection.code == "stale_epoch":
                    continue  # another connection resumed meanwhile: look again
                return _ended(CLOSED if result.rejection.code == "terminal" else stuck(result.rejection.code), store_version=result.version)
            resumed = next(item.event for item in result.events if isinstance(item.event, SessionResumed))
            if result.state is None or result.state.epoch != resumed.epoch:  # found applied, and a later connection holds the session now
                return _ended(FENCED, store_version=result.version)
            return {
                **_fresh_turn(),
                "epoch": resumed.epoch,
                "connection_id": connection_id,
                "cause_cmd_id": cmd.cmd_id,
                "move_ordinal": 0,
                "store_version": result.version,
                "outcome": None,
                "goto": "entry",
            }
        return _ended(stuck("resume_raced"))

    def ingest(self, state: Mapping[str, Any], scope: LearnerScope, received: Mapping[str, Any]) -> Update:
        """The session waits and the driver has resumed the thread with a contribution (a final transcript, a typed message, the Stop
        control or the silence timer's `Silence`): it becomes the pending input, and the turn starts from a clean slate."""
        return {**_fresh_turn(), "pending_input": normalise_contribution(received), "goto": OBSERVE}

    # --- observe ----------------------------------------------------------------------------------------------------------------

    def guard_in(self, state: Mapping[str, Any], scope: LearnerScope) -> Update:
        """The input guard's verdict on the words. Writes only `input_verdict`. A control has no words and no verdict."""
        pending = state["pending_input"]
        if pending["control"] is not None:
            return {"input_verdict": None}
        stored, s = self._read(scope, state["session_id"])
        assert s is not None
        prompt = s.last_prompt
        with self._p.permits.for_learner(scope.learner_id).transaction() as permit:
            context = GuardContext(
                audience=SafetyAudience(s.plan.audience.value),
                move_type=prompt.move.value if prompt is not None else None,
                recent_turns=recent_turns(stored),
                permit=permit,
            )
            verdict = self._p.guard.check_input(Transcript(pending["text"]), context)
        return {"input_verdict": input_verdict_json(verdict)}

    def understand(self, state: Mapping[str, Any], scope: LearnerScope) -> Update:
        """The label and the band: a Stop control is `Stop`, a silence `Silence`; otherwise the stop floor, then the classifier (TUT-D20).
        Writes only `label`, `band` and `understanding`."""
        pending = state["pending_input"]
        control = pending["control"]
        if control == "silence":
            return {"label": Label.SILENCE.value, "band": Band.HIGH.value, "understanding": {"classifier_model": None, "stop_floor": None}}
        hypotheses = pending["hypotheses"]
        heard = (
            Heard(None, "control", control=control)
            if control is not None
            else Heard(
                RedactedText(pending["text"]),
                pending["modality"],
                hypotheses[0]["confidence"] if hypotheses else None,
                tuple(RedactedText(h["text"]) for h in hypotheses[1:]),
                bool(pending["pasted"]),
            )
        )
        view = None
        if control is None:
            _, s = self._read(scope, state["session_id"])
            assert s is not None
            view = _view(s)
        with self._p.permits.for_learner(scope.learner_id).transaction() as permit:
            understood = self._p.understanding.understand(heard, view, permit)
        return {
            "label": understood.label.value,
            "band": understood.band.value,
            "understanding": {"classifier_model": understood.classifier_model, "stop_floor": understood.stop_floor},
        }

    # --- decide -----------------------------------------------------------------------------------------------------------------

    def commit_response(self, state: Mapping[str, Any], scope: LearnerScope) -> Update:
        """`RecordResponse`, id from the utterance: the join of the observation, recorded once. The aggregate reads the words against the
        rubric; the gateway is told once the response is stored (or found stored), so that it stops redelivering (VOX-I2)."""
        pending = state.get("pending_input")
        if pending is None:
            return {"goto": "entry"}
        if not _observed(state):
            return {"goto": OBSERVE}
        session_id = state["session_id"]
        joined = join_input(
            pending, state.get("input_verdict"), Label(state["label"]), Band(state["band"]), state.get("understanding") or {}
        )
        _, s = self._read(scope, session_id)
        if s is None:
            return _ended(UNKNOWN_SESSION)
        prompt = pending["prompt_id"] if pending["control"] == "silence" else (s.last_prompt.pid if s.last_prompt is not None else None)
        if prompt is None:  # nothing was asked yet: there is nothing it could answer
            self._ack(pending)
            return {**_fresh_turn(), "goto": "entry"}
        cmd = RecordResponse(
            ids.response_id(session_id, pending["utterance_id"]),
            state["epoch"],
            self._now(s),
            prompt,
            joined.text,
            joined.label,
            joined.band,
            joined.meta,
        )
        result = self._p.committer.execute(scope, session_id, cmd)
        if result.rejection is not None and result.rejection.code == "stale_epoch":
            return _ended(FENCED)  # not acknowledged: the connection that holds the session gets it again
        self._ack(pending)
        if result.refusal is not None:
            return _ended(refused(result.refusal.code), store_version=result.version)
        if result.rejection is not None:
            if result.rejection.code == "terminal":
                return _ended(CLOSED, store_version=result.version)
            # taken and refused: dropped, and look where the session is
            return {**_fresh_turn(), "store_version": result.version, "goto": "entry"}
        return {**_fresh_turn(), "cause_cmd_id": cmd.cmd_id, "move_ordinal": 0, "store_version": result.version, "goto": "decide_move"}

    def _ack(self, pending: Mapping[str, Any]) -> None:
        if pending["control"] != "silence":  # the timer's silence did not come from the gateway
            self._p.acks.ack(pending["utterance_id"])

    def decide_move(self, state: Mapping[str, Any], scope: LearnerScope) -> Update:
        """The envelope and the policy on the state as the store holds it now (S-P2.3), with the cause the last command of the log
        (S-P2.6)."""
        stored, s = self._read(scope, state["session_id"])
        halted = self._halted(state, s, stored)
        if halted is not None:
            return halted
        assert s is not None
        choice = policy(s)
        if choice is None:  # the session waits for the learner (rule 4)
            return {**_fresh_turn(), "goto": "ingest"}
        move = choice.move
        cause = stored[-1].event.cmd_id
        # the same decision again, after a crash or a re-decide: the attempt count stays
        again = state.get("cause_cmd_id") == cause and state.get("chosen_move") == move.value
        attempts = int(state.get("attempts") or 0) if again else 0  # an attempt still `in_flight` was counted and now counts as failed
        gap = welcome_gap(stored) if move is MoveType.RE_ENGAGE and s.reengage else None
        intent = build_intent(
            s,
            move,
            choice.reason,
            gap_s=gap,
            recap=self._recap(s) if gap is not None and gap > LONG_GAP_S else (),
            unclear=heard_unclearly(stored),
        )
        update: Update = {
            "allowed": sorted(m.value for m in allowed(s)),
            "chosen_move": move.value,
            "intent": intent.to_json(),
            "cause_cmd_id": cause,
            "move_ordinal": 0,
            "attempts": attempts,
            "in_flight": False,
            "draft": None,
            "output_verdict": None,
            "committed": None,
        }
        if move is MoveType.SAFE_RESPONSE:
            line = self._p.safe_responses.safe_response(SafetyAudience(s.plan.audience.value), s.plan.jurisdiction, _category(stored))
            if line is None:  # a text a person approved is required (SAF-D34); none is there: nothing unapproved is said
                return {**update, **_ended(NO_SAFE_RESPONSE)}
            return {
                **update,
                "draft": {"text": line.text, "model": FALLBACK_REALIZER, "latency_ms": 0},
                "output_verdict": verdict_json(line.ref),
                "goto": "commit_move",
            }
        if attempts >= self._p.config.max_attempts:
            return {**update, **self._fallback(s, move)}
        return {**update, "goto": "count_attempt"}

    # --- realize ----------------------------------------------------------------------------------------------------------------

    def count_attempt(self, state: Mapping[str, Any], scope: LearnerScope) -> Update:
        """The first half of an attempt: the store's epoch is re-read (a fenced session ends the run here, no model is called for a move
        this connection cannot commit), then `attempts + 1` is written with `in_flight` set, before the model is called (S-P3.3,
        TUT-D28)."""
        stored, s = self._read(scope, state["session_id"])
        halted = self._halted(state, s, stored)
        if halted is not None:
            return halted
        assert s is not None
        attempts = int(state.get("attempts") or 0)
        if attempts >= self._p.config.max_attempts:  # the attempts are spent: the plan's text, never a third call
            return self._fallback(s, MoveType(state["chosen_move"]))
        return {"attempts": attempts + 1, "in_flight": True, "draft": None, "output_verdict": None, "goto": "call_model"}

    def call_model(self, state: Mapping[str, Any], scope: LearnerScope) -> Update:
        """The realizer's words for the move, within the timeout and under the learner's permit. A failure that asking again cannot cure
        (a refusal, a refusal to permit) goes to the plan's fallback at once; any other failure, and a draft the deterministic checks
        refuse, is a failed attempt (TUT-P3, TUT-D9)."""
        stored, s = self._read(scope, state["session_id"])
        halted = self._halted(state, s, stored)
        if halted is not None:
            return halted
        assert s is not None
        intent = MoveIntent.from_json(state["intent"])
        context = self._context(scope, s, stored, intent, named=True)
        with self._p.permits.for_learner(scope.learner_id).transaction() as permit:
            made = self._p.realizer.realize(intent, context, timeout_s=self._p.config.realize_timeout_s, permit=permit)
        if isinstance(made, RealizationFailure):
            return self._failed(state, s, intent) if made.retryable else self._fallback(s, intent.move)
        if draft_problems(made.text, intent.hidden, prompt=intent.prompt):
            return self._failed(state, s, intent)
        return {"draft": _draft_json(made), "in_flight": False, "goto": "guard_out"}

    def _failed(self, state: Mapping[str, Any], s: LessonSession, intent: MoveIntent) -> Update:
        """An attempt that gave nothing to say: ask again while attempts are left, else the plan's text."""
        if int(state.get("attempts") or 0) < self._p.config.max_attempts:
            return {"draft": None, "output_verdict": None, "in_flight": False, "goto": "count_attempt"}
        return self._fallback(s, intent.move)

    def _fallback(self, s: LessonSession, move: MoveType) -> Update:
        """The plan's pre-approved text for the move where the session is, with its verdict (TUT-P3, S-P3.2)."""
        fallback = fallback_for(s, move)
        if fallback is None:  # WF5 says a plan has one for every move it can produce
            return _ended(stuck("no_fallback"))
        return {
            "draft": {"text": fallback.text, "model": FALLBACK_REALIZER, "latency_ms": 0},
            "output_verdict": verdict_json(fallback.verdict),
            "in_flight": False,
            "goto": "commit_move",
        }

    # --- guard ------------------------------------------------------------------------------------------------------------------

    def guard_out(self, state: Mapping[str, Any], scope: LearnerScope) -> Update:
        """The output guard on the draft. Only an `Allow` that is for this very text and may be spoken passes; a `Block` is a failed attempt
        (back to `count_attempt` while attempts are left, else the plan's fallback)."""
        stored, s = self._read(scope, state["session_id"])
        halted = self._halted(state, s, stored)
        if halted is not None:
            return halted
        assert s is not None
        draft, intent = state["draft"], MoveIntent.from_json(state["intent"])
        context = self._context(scope, s, stored, intent, named=False)
        with self._p.permits.for_learner(scope.learner_id).transaction() as permit:
            verdict = self._p.guard.check_output(draft["text"], guard_context(intent, context, permit))
        if isinstance(verdict, Allow) and verdict.ref.text_hash == text_hash(draft["text"]) and verdict.ref.kind.value in SPEAKABLE_KINDS:
            return {"output_verdict": verdict_json(verdict.ref), "goto": "commit_move"}
        return self._failed(state, s, intent)

    # --- commit and speak -------------------------------------------------------------------------------------------------------

    def commit_move(self, state: Mapping[str, Any], scope: LearnerScope) -> Update:
        """`CommitMove`, id from the cause and the ordinal: the first commit of the id wins, and a repeat adopts the stored move, whatever
        the text of this run's draft (TUT-D3). Nothing here pre-checks the session: the committer decides on the state in the
        transaction."""
        session_id = state["session_id"]
        _, s = self._read(scope, session_id)
        if s is None:
            return _ended(UNKNOWN_SESSION)
        draft, move = state["draft"], MoveType(state["chosen_move"])
        cmd = CommitMove(
            ids.move_id(session_id, state["cause_cmd_id"], int(state.get("move_ordinal") or 0)),
            state["epoch"],
            self._now(s),
            move,
            draft["text"],
            verdict_of(state["output_verdict"]),
            self._p.revoked.revoked(),
            MoveMeta(draft["model"], max(int(state.get("attempts") or 0), 1), int(draft.get("latency_ms") or 0)),
        )
        result = self._p.committer.execute(scope, session_id, cmd)
        if result.refusal is not None:
            return _ended(refused(result.refusal.code), store_version=result.version)
        if result.rejection is not None:
            return self._rejected(state, s, move, result.rejection.code, result.version)
        stored_move = next(item for item in result.events if isinstance(item.event, MoveCommitted))
        assert isinstance(stored_move.event, MoveCommitted)
        committed = {
            "event_id": stored_move.event_id,
            "version": stored_move.version,
            "text": stored_move.event.text,
            "verdict": verdict_json(stored_move.event.verdict),
        }
        return {"committed": committed, "store_version": result.version, "redecides": 0, "goto": "speak"}

    def _rejected(self, state: Mapping[str, Any], s: LessonSession, move: MoveType, code: str, version: int) -> Update:
        """What the aggregate refused: the session moved (end of this run, or decide again on the new state), or the text did not pass (a
        draft counts as a failed attempt; a pre-approved text that fails is a defect of the plan)."""
        if code == "stale_epoch":
            return _ended(FENCED, store_version=version)
        if code == "terminal":
            return _ended(CLOSED, store_version=version)
        if code == "not_active":
            return _ended(PAUSED, store_version=version)
        redecides = int(state.get("redecides") or 0)
        if code == "move_not_allowed" and redecides < self._p.config.max_redecides:
            return {
                "redecides": redecides + 1,
                "draft": None,
                "output_verdict": None,
                "in_flight": False,
                "store_version": version,
                "goto": "decide_move",
            }
        draft = state["draft"]
        if draft["model"] != FALLBACK_REALIZER and code != "move_not_allowed":
            return self._failed(state, s, MoveIntent.from_json(state["intent"]))
        return _ended(stuck(code), store_version=version)

    def speak(self, state: Mapping[str, Any], scope: LearnerScope) -> Update:
        """The committed move, read back from the store, said to the learner (TUT-P1: speech takes only what the store holds, with a verdict
        that was not revoked since). A connection the session has left says nothing more (S-P2.5). Saying it again after a crash is
        harmless."""
        committed = state["committed"]
        stored, s = self._read(scope, state["session_id"])
        if s is None:
            return _ended(UNKNOWN_SESSION)
        if s.epoch != state.get("epoch"):
            return _ended(FENCED)
        item = next((it for it in stored if it.event_id == committed["event_id"]), None)
        if item is None:  # a store that lost what the checkpoint remembers: start again from what it holds
            return {"goto": "entry"}
        try:
            utterance = SpeakableUtterance.from_committed(item, self._p.revoked.revoked())
        except NotSpeakable:
            return {"goto": "route"}  # committed, and not to be said any more (a policy revoked since): the session goes on
        self._p.speech.speak(utterance)
        return {"goto": "route"}

    def route(self, state: Mapping[str, Any], scope: LearnerScope) -> Update:
        """Where the turn goes after the move: a question awaits the learner's answer (`ingest`); a closing move ends the run; anything else
        goes on to the next move, with this move as its cause."""
        stored, s = self._read(scope, state["session_id"])
        if s is None:
            return _ended(UNKNOWN_SESSION)
        if s.epoch != state.get("epoch"):
            return _ended(FENCED)
        if s.status.terminal:
            return _ended(CLOSED, store_version=len(stored))
        if s.status is Status.PAUSED:
            return _ended(PAUSED)
        if s.phase.awaiting:
            return {"goto": "ingest"}
        return {"goto": "decide_move", "cause_cmd_id": stored[-1].event.cmd_id, "move_ordinal": 0}


def _draft_json(draft: Draft) -> dict[str, Any]:
    return {"text": draft.text, "model": draft.model, "latency_ms": draft.latency_ms}


__all__ = [
    "CLOSED",
    "END",
    "EXTENSION_KEYS",
    "FALLBACK_REALIZER",
    "FENCED",
    "NODES",
    "NO_SAFE_RESPONSE",
    "OBSERVE",
    "PAUSED",
    "STATE_KEYS",
    "STOP_CONTROL_TEXT",
    "UNKNOWN_SESSION",
    "Joined",
    "TurnConfig",
    "TurnNodes",
    "TurnPorts",
    "Update",
    "checkpoint_cursor",
    "checkpoint_usable",
    "input_verdict_json",
    "join_input",
    "normalise_contribution",
    "refused",
    "silence",
    "spoken",
    "stop_control",
    "stuck",
    "typed",
    "verdict_json",
    "verdict_of",
]
