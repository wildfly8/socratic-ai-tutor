"""The interface the application layer builds on (specs/001-tutoring plan.md, "As built", TUT-2026-11-29): the names that
`socratic_ai_tutor.tutoring.domain` and `socratic_ai_tutor.tutoring.contracts` publish, the parameters of their functions and the fields of their
commands, events and state, in order. The application layer builds commands with positional fields, so a field added in the middle or
renamed is a change for it: this test says so, and the plan's table is amended in the same change."""

from __future__ import annotations

import dataclasses
import inspect

import socratic_ai_tutor.tutoring.contracts as contracts
import socratic_ai_tutor.tutoring.domain as domain
from socratic_ai_tutor.tutoring.domain import (
    Choice,
    CommitMove,
    EndSession,
    Fallback,
    L1Lines,
    LessonSession,
    MoveCommitted,
    MoveMeta,
    Next,
    PauseSession,
    PlanParams,
    PlanRef,
    Problem,
    Prompt,
    Question,
    QuestionResolved,
    RecordResponse,
    Response,
    ResponseMeta,
    ResponseRecorded,
    ResumeContext,
    ResumeSession,
    SessionClosed,
    SessionPaused,
    SessionPlan,
    SessionResumed,
    SessionStarted,
    StartSession,
    Step,
    VerdictRef,
    Word,
)

DOMAIN_NAMES = {
    "COMMANDS", "EVENT_TYPES", "Choice", "Classification", "Command", "CommitMove", "EndReason", "EndSession", "Event", "Fallback", "Grade",
    "L1Lines", "LessonSession", "MoveCommitted", "MoveMeta", "MoveType", "Next", "NextKind", "ObjectiveId", "OutcomeKind", "PauseReason",
    "PauseSession", "Phase", "PhaseKind", "PlanParams", "PlanRef", "Problem", "Prompt", "Question", "QuestionResolved", "RecordResponse",
    "Response", "ResponseMeta", "ResponseRecorded", "ResumeContext", "ResumeSession", "SessionClosed", "SessionPaused", "SessionPlan",
    "SessionResumed", "SessionStarted", "StartSession", "Status", "Step", "StepKind", "VerdictRef", "Word", "allowed", "decide", "evolve",
    "fallback_for", "forbidden", "next_step", "policy", "problems", "rehydrate", "resume",
}
CONTRACT_NAMES = {
    "MALFORMED", "MISSING_ACTIVE_TIME", "TOPIC_EVIDENCE", "TOPIC_LIFECYCLE", "TOPIC_SAFETY", "UNKNOWN_TYPE", "Encoded", "Undecodable",
    "decode_event", "decode_plan", "encode_event", "encode_plan", "topic_of",
}
PARAMETERS = {
    "decide": ["state", "command"], "evolve": ["state", "event"], "rehydrate": ["events", "state"], "allowed": ["s"], "policy": ["s"],
    "fallback_for": ["s", "move"], "forbidden": ["s", "move"], "resume": ["s"], "next_step": ["s"], "problems": ["plan"],
}
CONTRACT_PARAMETERS = {
    "encode_event": ["event"], "decode_event": ["type_ref", "cmd_id", "at", "payload"], "topic_of": ["event"], "encode_plan": ["plan"],
    "decode_plan": ["raw"],
}
COMMAND_FIELDS = {
    StartSession: ["session_id", "learner_id", "plan_ref", "plan", "consent_epoch_at_start"],
    RecordResponse: ["pid", "text", "classification", "grade", "meta"],
    CommitMove: ["move", "text", "verdict", "revoked_policies", "meta"],
    PauseSession: ["reason"],
    ResumeSession: ["connection_id", "gap_s"],
    EndSession: ["reason"],
}
EVENT_FIELDS = {
    SessionStarted: ["session_id", "learner_id", "plan_ref", "plan", "consent_epoch_at_start", "epoch"],
    ResponseRecorded: ["pid", "qid", "text", "classification", "grade", "meta"],
    MoveCommitted: ["move", "text", "verdict", "envelope", "policy_reason", "pid", "qid", "hint_after", "redirects_after", "frus_after", "meta"],
    QuestionResolved: ["qid", "o", "kind", "step", "outcome", "hint", "frus", "grade"],
    SessionPaused: ["reason"],
    SessionResumed: ["epoch", "gap_s", "discard", "connection_id"],
    SessionClosed: ["status", "reason", "active_s"],
}
VALUE_FIELDS = {
    SessionPlan: ["steps", "words", "held_out", "params", "fallbacks"],
    Step: ["kind", "o", "conceals", "l1"],
    Word: ["o", "leak"],
    PlanParams: ["hint_levels", "redirects", "frustration_threshold", "budget_s", "wrap_up_reserve_s", "discard_gap_s", "l1_support"],
    PlanRef: ["plan_id", "version", "content_hash"],
    Fallback: ["step", "move", "level", "text", "verdict"],
    L1Lines: ["instruction", "meaning_cue", "reexplain"],
    VerdictRef: ["id", "text_hash", "policy_version", "kind"],
    ResponseMeta: ["asr_confidence", "matcher_score", "matcher_band", "classifier_model", "stop_floor", "input_verdict_ref", "category"],
    MoveMeta: ["realizer", "attempts", "latency_ms"],
    Choice: ["move", "reason"],
    Next: ["kind", "move", "step", "prompt"],
    ResumeContext: ["objective", "last_prompt", "last_response", "introduced", "learned", "outcomes", "next"],
    Prompt: ["pid", "move", "text", "qid"],
    Question: ["qid", "step", "o", "kind", "hint", "redirects", "frus"],
    Response: ["pid", "qid", "classification", "grade", "text", "stale"],
    Problem: ["wf", "where"],
}
STATE_FIELDS = [
    "session_id", "learner_id", "plan_ref", "plan", "consent_epoch_at_start", "status", "end_reason", "epoch", "applied", "seq", "version",
    "last_now", "active", "cursor", "phase", "q", "introduced", "learned", "resolutions", "last_prompt", "last_response", "stop_requested",
    "safety_hold", "reengage",
]


def fields(cls: type) -> list[str]:
    return [f.name for f in dataclasses.fields(cls)]


def test_the_domain_publishes_exactly_these_names() -> None:
    assert set(domain.__all__) == DOMAIN_NAMES and len(domain.__all__) == len(DOMAIN_NAMES)
    assert all(hasattr(domain, name) for name in domain.__all__)


def test_the_contracts_publish_exactly_these_names() -> None:
    assert set(contracts.__all__) == CONTRACT_NAMES and len(contracts.__all__) == len(CONTRACT_NAMES)
    assert all(hasattr(contracts, name) for name in contracts.__all__)


def test_the_functions_keep_the_parameters_the_application_layer_calls_them_with() -> None:
    assert {name: list(inspect.signature(getattr(domain, name)).parameters) for name in PARAMETERS} == PARAMETERS
    assert {name: list(inspect.signature(getattr(contracts, name)).parameters) for name in CONTRACT_PARAMETERS} == CONTRACT_PARAMETERS


def test_every_command_starts_with_its_id_its_epoch_and_its_time() -> None:
    assert set(COMMAND_FIELDS) == set(domain.COMMANDS)
    for command, own in COMMAND_FIELDS.items():
        assert fields(command) == ["cmd_id", "epoch", "now", *own], command.__name__


def test_every_event_starts_with_the_id_and_the_time_of_its_command() -> None:
    assert set(EVENT_FIELDS) == set(domain.EVENT_TYPES)
    for event, own in EVENT_FIELDS.items():
        assert fields(event) == ["cmd_id", "at", *own], event.__name__
        assert event.type_ref.endswith("@v1"), event.__name__


def test_the_state_has_the_fields_the_application_layer_reads() -> None:
    assert fields(LessonSession) == STATE_FIELDS


def test_the_plan_and_the_values_the_application_layer_builds_have_their_fields_in_order() -> None:
    for value, own in VALUE_FIELDS.items():
        assert fields(value) == own, value.__name__
