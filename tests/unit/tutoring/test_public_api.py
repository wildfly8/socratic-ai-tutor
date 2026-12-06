"""The interface the application layer builds on (specs/001-tutoring plan.md, "As built", TUT-2026-12-03): the names that
`socratic_ai_tutor.tutoring.domain` and `socratic_ai_tutor.tutoring.contracts` publish, the parameters of their functions, the fields of
their commands, events, values and state in order, and the members of their enumerations. The application layer builds commands with
positional fields, so a field added in the middle or renamed is a change for it: this test says so, and the plan's table is amended in the
same change."""

from __future__ import annotations

import dataclasses
import inspect

import socratic_ai_tutor.tutoring.contracts as contracts
import socratic_ai_tutor.tutoring.domain as domain
from socratic_ai_tutor.tutoring.domain import (
    Choice,
    Claim,
    ClaimRef,
    CommitMove,
    Element,
    EndSession,
    Fallback,
    Findings,
    HeldOut,
    InquiryRef,
    LessonSession,
    Misconception,
    MoveCommitted,
    MoveMeta,
    Next,
    PauseSession,
    Phase,
    PlanParams,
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
    Source,
    StartSession,
    Step,
    VerdictRef,
)

DOMAIN_NAMES = {
    "Audience", "Band", "COMMANDS", "Choice", "Claim", "ClaimRef", "Command", "CommitMove", "EVENT_TYPES", "Element", "EndReason", "EndSession",
    "Event", "Evidence", "Fallback", "Findings", "Grade", "HeldOut", "InquiryRef", "Label", "LessonSession", "Misconception", "MoveCommitted",
    "MoveMeta", "MoveType", "Next", "NextKind", "OutcomeKind", "PauseReason", "PauseSession", "Phase", "PhaseKind", "PlanParams", "Problem",
    "Prompt", "Question", "QuestionResolved", "Reading", "RecordResponse", "Response", "ResponseMeta", "ResponseRecorded", "ResumeContext",
    "ResumeSession", "SessionClosed", "SessionPaused", "SessionPlan", "SessionResumed", "SessionStarted", "Source", "StartSession", "Status",
    "Step", "StepKind", "VerdictRef", "allowed", "decide", "evolve", "fallback_for", "forbidden", "next_step", "policy", "problems",
    "read_response", "rehydrate", "resume",
}
CONTRACT_NAMES = {
    "MALFORMED", "MISSING_ACTIVE_TIME", "TOPIC_EVIDENCE", "TOPIC_LIFECYCLE", "TOPIC_SAFETY", "UNKNOWN_TYPE", "Encoded", "Undecodable",
    "decode_event", "decode_plan", "encode_event", "encode_plan", "safety_row", "topic_of",
}
PARAMETERS = {
    "decide": ["state", "command"], "evolve": ["state", "event"], "rehydrate": ["events", "state"], "allowed": ["s"], "policy": ["s"],
    "fallback_for": ["s", "move"], "forbidden": ["s", "move"], "resume": ["s"], "next_step": ["s"], "problems": ["plan"],
    "read_response": ["plan", "q", "text", "label", "band"],
}
CONTRACT_PARAMETERS = {
    "encode_event": ["event"], "decode_event": ["type_ref", "cmd_id", "at", "payload"], "topic_of": ["event"], "encode_plan": ["plan"],
    "decode_plan": ["raw"], "safety_row": ["event", "session_id", "learner_id", "audience", "event_id"],
}
COMMAND_FIELDS = {
    StartSession: ["session_id", "learner_id", "plan", "consent_epoch_at_start"],
    RecordResponse: ["pid", "text", "label", "band", "meta"],
    CommitMove: ["move", "text", "verdict", "revoked_policies", "meta"],
    PauseSession: ["reason"],
    ResumeSession: ["connection_id", "gap_s"],
    EndSession: ["reason"],
}
EVENT_FIELDS = {
    SessionStarted: ["session_id", "learner_id", "plan", "consent_epoch_at_start", "epoch"],
    ResponseRecorded: ["pid", "qid", "text", "label", "band", "found", "misconception", "reading", "grade", "meta"],
    MoveCommitted: ["move", "text", "verdict", "envelope", "policy_reason", "pid", "qid", "ladder_after", "redirects_after", "follow_after",
                    "frus_after", "misconception", "meta"],
    QuestionResolved: ["qid", "claim", "concepts", "step", "review", "outcome", "evidence", "grade", "ladder", "follow", "frus"],
    SessionPaused: ["reason"],
    SessionResumed: ["epoch", "gap_s", "discard", "connection_id"],
    SessionClosed: ["status", "reason", "active_s"],
}
VALUE_FIELDS = {
    SessionPlan: ["steps", "claims", "held_out", "params", "fallbacks", "audience", "jurisdiction", "sources"],
    Step: ["kind", "inquiry", "question", "claim", "review"],
    Claim: ["ref", "concepts", "rubric", "terms", "misconceptions"],
    Misconception: ["id", "trigger"],
    HeldOut: ["ref", "terms"],
    Element: ["id", "accepts"],
    ClaimRef: ["inquiry_id", "version", "claim_id"],
    InquiryRef: ["inquiry_id", "version"],
    Source: ["inquiry_id", "version", "content_hash"],
    PlanParams: ["redirects", "follow_ups", "frustration_threshold", "budget_s", "wrap_up_reserve_s", "discard_gap_s"],
    Fallback: ["step", "move", "variant", "text", "verdict"],
    VerdictRef: ["id", "text_hash", "policy_version", "kind"],
    ResponseMeta: ["asr_confidence", "classifier_model", "stop_floor", "input_verdict_ref", "category", "modality", "pasted"],
    MoveMeta: ["realizer", "attempts", "latency_ms"],
    Choice: ["move", "reason"],
    Next: ["kind", "move", "step", "prompt"],
    ResumeContext: ["claim", "last_prompt", "last_response", "released", "articulated", "outcomes", "next"],
    Prompt: ["pid", "move", "text", "qid"],
    Question: ["qid", "step", "claim", "ladder", "redirects", "follow", "frus"],
    Response: ["pid", "qid", "text", "label", "found", "misconception", "band", "reading", "grade", "stale"],
    Findings: ["found", "misconception", "reading", "grade"],
    Phase: ["kind", "label"],
    Problem: ["wf", "where"],
}
STATE_FIELDS = [
    "session_id", "learner_id", "plan", "consent_epoch_at_start", "status", "end_reason", "epoch", "applied", "seq", "version", "last_now",
    "active", "cursor", "phase", "q", "released", "articulated", "resolutions", "last_prompt", "last_response", "stop_requested", "safety_hold",
    "reengage",
]
ENUMS = {
    "Audience": {"ADULT": "adult", "MINOR": "minor"},
    "Band": {"HIGH": "High", "LOW": "Low"},
    "EndReason": {"LEARNER_STOPPED": "LearnerStopped", "TIME_BUDGET": "TimeBudget", "SAFETY": "Safety", "GUARDIAN_STOPPED": "GuardianStopped",
                  "CONSENT_REVOKED": "ConsentRevoked", "ABANDONED": "Abandoned", "PROTOCOL_WINDOW": "ProtocolWindow"},
    "Evidence": {"INDEPENDENT": "Independent", "UNVERIFIED": "Unverified", "SUPPORTED": "Supported", "EXPLAINED": "Explained"},
    "Grade": {"CONFIDENT": "Confident", "DOUBTFUL": "Doubtful"},
    "Label": {"CLAIM": "Claim", "QUESTION": "Question", "UNCERTAIN": "Uncertain", "OFF_TOPIC": "OffTopic", "STOP": "Stop",
              "FRUSTRATED": "Frustrated", "DISCLOSURE": "Disclosure", "SILENCE": "Silence"},
    "MoveType": {"FRAME": "Frame", "ASK": "Ask", "PROBE": "Probe", "CHALLENGE": "Challenge", "SCAFFOLD": "Scaffold", "EXPLAIN": "Explain",
                 "ACKNOWLEDGE": "Acknowledge", "SUMMARISE": "Summarise", "REDIRECT": "Redirect", "RE_ENGAGE": "ReEngage", "WRAP_UP": "WrapUp",
                 "SAFE_RESPONSE": "SafeResponse"},
    "NextKind": {"SAFE_RESPONSE": "SafeResponse", "WRAP_UP": "WrapUp", "REASK": "ReAsk", "REACT": "React", "PRESENT": "Present"},
    "OutcomeKind": {"ARTICULATED": "Articulated", "EXPLAINED": "Explained", "UNFINISHED": "Unfinished"},
    "PauseReason": {"DISCONNECTED": "Disconnected", "NO_RESPONSE": "NoResponse", "GUARDIAN_PAUSED": "GuardianPaused"},
    "PhaseKind": {"READY": "Ready", "AWAIT_OPEN": "AwaitOpen", "AWAIT_ANSWER": "AwaitAnswer", "RESPONDED": "Responded"},
    "Reading": {"COVERS": "Covers", "PARTIAL": "Partial", "MISSES": "Misses"},
    "Status": {"ACTIVE": "Active", "PAUSED": "Paused", "COMPLETED": "Completed", "ENDED": "Ended"},
    "StepKind": {"FRAME": "Frame", "GUIDE": "Guide", "SUMMARISE": "Summarise"},
}
CONTRACT_CONSTANTS = {
    "MALFORMED": "malformed", "MISSING_ACTIVE_TIME": "missing_active_time", "UNKNOWN_TYPE": "unknown_type",
    "TOPIC_EVIDENCE": "tutoring.evidence", "TOPIC_LIFECYCLE": "tutoring.lifecycle", "TOPIC_SAFETY": "tutoring.safety",
}


def fields(cls: type) -> list[str]:
    return [f.name for f in dataclasses.fields(cls)]


def test_the_domain_publishes_exactly_these_names() -> None:
    assert set(domain.__all__) == DOMAIN_NAMES and len(domain.__all__) == len(DOMAIN_NAMES) == 66
    assert all(hasattr(domain, name) for name in domain.__all__)


def test_the_contracts_publish_exactly_these_names() -> None:
    assert set(contracts.__all__) == CONTRACT_NAMES and len(contracts.__all__) == len(CONTRACT_NAMES) == 14
    assert all(hasattr(contracts, name) for name in contracts.__all__)


def test_the_functions_keep_the_parameters_the_application_layer_calls_them_with() -> None:
    assert {name: list(inspect.signature(getattr(domain, name)).parameters) for name in PARAMETERS} == PARAMETERS
    assert {name: list(inspect.signature(getattr(contracts, name)).parameters) for name in CONTRACT_PARAMETERS} == CONTRACT_PARAMETERS


def test_every_command_starts_with_its_id_its_epoch_and_its_time() -> None:
    assert set(COMMAND_FIELDS) == set(domain.COMMANDS)
    for command, own in COMMAND_FIELDS.items():
        assert fields(command) == ["cmd_id", "epoch", "now", *own], command.__name__
        assert issubclass(command, domain.Command), command.__name__


def test_every_event_starts_with_the_id_and_the_time_of_its_command() -> None:
    assert set(EVENT_FIELDS) == set(domain.EVENT_TYPES)
    for event, own in EVENT_FIELDS.items():
        assert fields(event) == ["cmd_id", "at", *own], event.__name__
        assert event.type_ref == f"{event.__name__}@v2", event.__name__
        assert issubclass(event, domain.Event), event.__name__


def test_the_state_has_the_fields_the_application_layer_reads() -> None:
    assert fields(LessonSession) == STATE_FIELDS


def test_the_plan_and_the_values_the_application_layer_builds_have_their_fields_in_order() -> None:
    for value, own in VALUE_FIELDS.items():
        assert fields(value) == own, value.__name__


def test_the_enumerations_have_the_members_and_the_wire_values_the_codec_and_the_golden_predicates_use() -> None:
    for name, members in ENUMS.items():
        enum = getattr(domain, name)
        assert {m.name: m.value for m in enum} == members, name


def test_the_contracts_constants_are_the_codes_and_the_topics_the_application_layer_matches_on() -> None:
    assert {name: getattr(contracts, name) for name in CONTRACT_CONSTANTS} == CONTRACT_CONSTANTS


def test_the_published_values_are_immutable() -> None:
    """The domain's values are frozen dataclasses: an adapter that holds one cannot change what the session decided."""
    for cls in (*domain.COMMANDS, *domain.EVENT_TYPES, *VALUE_FIELDS, LessonSession, contracts.Encoded, contracts.Undecodable):
        assert cls.__dataclass_params__.frozen, cls.__name__  # type: ignore[attr-defined]


def test_the_names_of_the_withdrawn_design_are_not_published() -> None:
    """TUT-2026-12-03: the classifier's verdicts, the objectives and the hint levels belong to the withdrawn design."""
    withdrawn = {"Classification", "ObjectiveId", "Word", "PlanRef", "L1Lines"}
    assert not withdrawn & set(domain.__all__)
    assert not any(hasattr(domain, name) for name in withdrawn)
