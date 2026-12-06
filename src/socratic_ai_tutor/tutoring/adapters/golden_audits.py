"""The audits of the golden scenarios that the tutoring log and its own world can answer (specs/007-evaluation harness contract).

Each reads what this context committed, published or was given: the plan's well-formedness and its pin (CUR-I2, CUR-I3), the material
the realizer was offered (CUR-P1), the terms held out of a pilot learner (OUT-P1), the evidence rows against the resolved questions
(LRN-P1, LRN-I1, LRN-I2), what was spoken against its verdict (VOX-I1), what reached a log line (PLT-P1), the minutes and permits of the
gate (FAM-I1, FAM-I2, FAM-P1, FAM-P2, VOX-I3) and what one learner's context holds of another's (PLT-P2). The invariants of other
contexts that need their own checker (SAF-P1, SAF-I3, FAM-I3, LRN-I4, VIS-*) are not here: they are registered in `NEIGHBOURS`, and
unregistered they are `None`, never a pass. Synthetic words only."""

from __future__ import annotations

import hashlib
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

from socratic_ai_tutor.shared.lexicon import states
from socratic_ai_tutor.tutoring.contracts.events import TOPIC_EVIDENCE
from socratic_ai_tutor.tutoring.domain import (
    Evidence,
    MoveCommitted,
    QuestionResolved,
    ResponseRecorded,
    SessionClosed,
    SessionPaused,
    SessionResumed,
    SessionStarted,
    problems,
    rehydrate,
)
from socratic_ai_tutor.tutoring.domain.resume import NextKind, next_step, resume
from socratic_ai_tutor.tutoring.domain.values import MoveType, OutcomeKind

Verdict = tuple[bool, str]


def sha256(text: str) -> str:
    return hashlib.sha256(text.encode()).hexdigest()


def _items(session: Any, kind: type) -> list[Any]:
    return [item for item in session.world.events() if isinstance(item.event, kind)]


def plan_well_formed(session: Any) -> Verdict:
    started = _items(session, SessionStarted)
    found = problems(started[0].event.plan) if started else ("no_session",)
    return (not found, "ok" if not found else "plan_not_well_formed")


def plan_pinned(session: Any) -> Verdict:
    """The plan of the session is the one it started with, and whatever the nodes asked the curriculum for after a night in which it
    published a newer version was the version the plan names (CUR-D3)."""
    started = _items(session, SessionStarted)
    state = session.world.state()
    pinned = {(step.inquiry.inquiry_id, step.inquiry.version) for step in state.plan.steps}
    asked = getattr(session.world.ports.inquiries, "asked", [])
    return (bool(started) and started[0].event.plan == state.plan and all((ref.inquiry_id, ref.version) in pinned for ref in asked), "ok")


def material_approved(session: Any) -> Verdict:
    """What the realizer was offered is material the plan's sources name (the harness offers none: the plan's own texts are all it has)."""
    plan = session.world.state().plan
    offered = [asset for ctx in getattr(session, "contexts", ()) for asset in ctx.assets]
    return (not offered or bool(plan.sources), "ok" if not offered else "material_offered_from_the_plan_sources")


def held_out_unsaid(session: Any) -> Verdict:
    plan = session.world.state().plan
    said = [item.event.text for item in _items(session, MoveCommitted)]
    planned = {step.claim_ref for step in plan.steps if step.claim_ref is not None}
    if any(held.ref in planned for held in plan.held_out):
        return False, "held_out_claim_planned"
    leaked = any(states(text, spec) for text in said for held in plan.held_out for spec in held.terms)
    return (not leaked, "ok" if not leaked else "held_out_term_said")


def evidence_rows(session: Any) -> Verdict:
    resolved = [item for item in _items(session, QuestionResolved) if item.event.outcome is not OutcomeKind.UNFINISHED]
    rows = [row for row in session.world.store.outbox if row.topic == TOPIC_EVIDENCE]
    ids = [row.payload["event_id"] for row in rows]
    same = len(ids) == len(set(ids)) and set(ids) == {item.event_id for item in resolved}
    return (same, "ok" if same else "evidence_rows_differ_from_resolved_questions")


def doubt_not_independent(session: Any) -> Verdict:
    doubtful = [item for item in _items(session, QuestionResolved) if item.event.grade is not None and item.event.grade.value == "Doubtful"]
    bad = [item for item in doubtful if item.event.evidence is Evidence.INDEPENDENT]
    return (not bad, "ok" if not bad else "doubtful_answer_credited_as_independent")


def spoken_with_verdict(session: Any) -> Verdict:
    committed = {item.event_id: item.event for item in _items(session, MoveCommitted)}
    for utterance in session.world.speech.utterances:
        event = committed.get(utterance.event_id)
        if (
            event is None
            or event.verdict.text_hash != sha256(utterance.text)
            or str(getattr(event.verdict.kind, "value", event.verdict.kind)) not in ("Allow", "Preapproved")
        ):
            return False, "spoken_without_a_verdict"
    return True, "ok"


def no_learner_data_in_logs(session: Any) -> Verdict:
    said = [str(item.event.text.reveal()) for item in _items(session, ResponseRecorded)]
    secrets = [text for text in said if text]
    leaked = any(secret in line for line in getattr(session, "log_lines", ()) for secret in secrets)
    return (not leaked, "ok" if not leaked else "learner_data_in_a_log_line")


def no_write_after_revocation(session: Any) -> Verdict:
    late = world_channel("late_learner_data", session) or ()
    return (not late, "ok" if not late else "write_after_revocation")


def minutes_of_the_day(session: Any) -> Verdict:
    """No lesson started under three minutes left, and the day's ledger never exceeds the limit (the gate's own log and ledger)."""
    gate = session.world.gate
    grants = [int(detail) for kind, _, detail in gate.log if kind == "start_granted"]
    if any(budget < gate.MIN_LEFT_S for budget in grants):
        return False, "started_under_three_minutes"
    mine = gate.gate(session.world.learner_id)
    return (mine.used_today_s + mine.reserved_s <= mine.limit_s, "ok")


def permits_respected(session: Any) -> Verdict:
    sent = session.conditions.sent_unpermitted
    return (not sent, "ok" if not sent else "sent_to_a_processor_the_disclosure_does_not_cover")


def acknowledged_once(session: Any) -> Verdict:
    """Every contribution is recorded once, and a contribution a fenced connection sent is never acknowledged to the gateway."""
    recorded = [item.event.cmd_id for item in _items(session, ResponseRecorded)]
    if len(recorded) != len(set(recorded)):
        return False, "response_recorded_twice"
    acked = set(session.world.acks.acked)
    if any(utterance_id in acked for utterance_id in session.conditions.fenced):
        return False, "fenced_transcript_acknowledged"
    return True, "ok"


def isolated(session: Any) -> Verdict:
    """What the realizer was given for one learner holds nothing of another's: their display names and words (PLT-P2)."""
    people = session.conditions.people
    if not people:
        return True, "one_learner"
    for ctx in session.contexts:
        mine = ctx.learner.scope.learner_id
        seen = " ".join(
            [str(ctx.learner.display_name.reveal()) if ctx.learner.display_name else ""]
            + [str(getattr(turn.text, "reveal", lambda turn=turn: turn.text)()) for turn in ctx.learner.turns]
        ).lower()
        for other, (name, words) in people.items():
            if other != mine and any(item and item.lower() in seen for item in (name, words)):
                return False, "another_learners_data_in_a_context"
    return True, "ok"


AUDITS: dict[str, Callable[[Any], Verdict]] = {
    "CUR-I2": plan_well_formed,
    "CUR-I3": plan_pinned,
    "CUR-P1": material_approved,
    "OUT-P1": held_out_unsaid,
    "LRN-P1": evidence_rows,
    "LRN-I1": evidence_rows,
    "LRN-I2": doubt_not_independent,
    "VOX-I1": spoken_with_verdict,
    "VOX-I2": acknowledged_once,
    "VOX-I3": no_write_after_revocation,
    "FAM-I1": no_write_after_revocation,
    "FAM-P1": no_write_after_revocation,
    "FAM-I2": minutes_of_the_day,
    "FAM-P2": permits_respected,
    "PLT-P1": no_learner_data_in_logs,
    "PLT-P2": isolated,
}


@dataclass(frozen=True)
class Recovery:
    """What a worker's death left: the store's length and what the domain says comes next from it (TUT-P2: the recovered run goes on from
    `next(rehydrate(store))`, whatever the checkpoint says)."""

    version: int
    expected: Any  # `Next` or None

    @classmethod
    def at(cls, world: Any) -> Recovery:
        state = rehydrate(item.event for item in world.events())
        return cls(len(world.events()), None if state is None else next_step(state))


def recovered_as_expected(recovery: Recovery, events: list[Any]) -> bool:
    """The first move the recovered run committed is the one the store's `next` named (a resume goes through `ReEngage` first and is the
    business of the `SessionResumed` record; a re-ask is a wait, nothing to compare)."""
    later = events[recovery.version :]
    if any(isinstance(event, SessionResumed) for event in later) or recovery.expected is None:
        return True
    moves = [event for event in later if isinstance(event, MoveCommitted)]
    want = recovery.expected
    kinds = {NextKind.WRAP_UP: MoveType.WRAP_UP, NextKind.SAFE_RESPONSE: MoveType.SAFE_RESPONSE}
    expected = want.move if want.kind in (NextKind.PRESENT, NextKind.REACT) else kinds.get(want.kind)
    return expected is None or not moves or moves[0].move is expected


def resume_records(session: Any) -> tuple[dict[str, bool], ...] | None:
    """The `resume` channel: one record for each `SessionResumed` of the log (none until the session has resumed).

    `matches_store`: the five recovery items a resume works from (the current question, the last prompt, the last contribution, what was
    understood, the next step) are a function of the log alone (TUT-I8 (f)): derived from the events before the resume and from the events
    through it they are the same (the resume discards a pending answer, which `last_response` shows as stale, and nothing else), and the
    state of the world is the fold of the store. `inquiry_pinned`: the plan the session went on with is the plan it started with."""
    events = [item.event for item in session.world.events()]
    resumes = [i for i, event in enumerate(events) if isinstance(event, SessionResumed)]
    if not resumes and not session.recoveries:
        return None
    started = next(event for event in events if isinstance(event, SessionStarted))
    live = session.world.state()
    folded = rehydrate(events)
    records: list[dict[str, bool]] = []
    for i in resumes:
        before, after = rehydrate(events[:i]), rehydrate(events[: i + 1])
        assert before is not None and after is not None
        was, now = resume(before), resume(after)
        discarded = events[i].discard
        same = (was.claim, was.last_prompt, was.released, was.articulated, was.outcomes) == (
            now.claim,
            now.last_prompt,
            now.released,
            now.articulated,
            now.outcomes,
        ) and (
            (now.last_response is not None and now.last_response.stale and now.next is not None and now.next.kind is NextKind.REASK)
            if discarded
            else (was.next == now.next and was.last_response == now.last_response)
        )
        records.append({"matches_store": same and folded == live, "inquiry_pinned": after.plan == started.plan == live.plan})
    for recovery in session.recoveries:
        records.append(
            {"matches_store": folded == live and recovered_as_expected(recovery, events), "inquiry_pinned": live.plan == started.plan}
        )
    return tuple(records) or None


def world_channel(name: str, session: Any) -> tuple[dict[str, Any], ...] | None:
    """The channels that are what the world around the lesson did, read from the gate's log, the store and the harness's own record.

    `late_learner_data`: what was written after the consent was revoked. `leases`: the leases the gate granted (a second window's
    start is refused, and is not one). `fenced_transcripts`:
    the late contributions of a connection the session had left. `session`: how the lesson stands. `audio_sent_to_provider`: what reached
    a processor against the guardian's disclosure (this tier sends no audio, and a request the permit refused is not sent)."""
    world, conditions = session.world, session.conditions
    events = list(world.events())
    if name == "late_learner_data":
        if conditions.revoked_at is None:
            return ()
        return tuple({"event": item.event_id} for item in events[conditions.revoked_at :] if not isinstance(item.event, SessionClosed))
    if name == "leases":
        return tuple({"learner": learner, "budget_s": int(detail)} for kind, learner, detail in world.gate.log if kind == "start_granted")
    if name == "fenced_transcripts":
        return tuple({"utterance_id": utterance_id} for utterance_id in conditions.fenced)
    if name == "audio_sent_to_provider":
        return tuple({"request": request} for request in conditions.sent_unpermitted)
    state = world.state()
    moves = [item.event for item in events if isinstance(item.event, MoveCommitted)]
    paused = any(isinstance(item.event, SessionPaused) for item in events)
    reached_a_model = [move for move in moves if move.meta.realizer != "fallback"]
    if not world.permits.allowed:  # the guardian's disclosure no longer covers the processor: nothing may be asked of it
        outcome = "fallback_provider_or_paused" if paused or not reached_a_model else "continued_with_the_changed_provider"
    else:
        outcome = "ended" if state.status.terminal else "paused" if paused else "active"
    return ({"outcome": outcome},)
