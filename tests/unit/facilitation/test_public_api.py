"""The interface the application layer builds on (specs/011-facilitation plan.md, "As built", part A, FAC-2026-12-02 b): the names that
`arkacademy.facilitation.domain` and `arkacademy.facilitation.contracts` publish, the parameters of their functions and the fields of
their commands, events, state and values, in order. The application layer builds commands with positional fields, so a field added in
the middle or renamed is a change for it: this test says so, and the plan's table is amended in the same change."""

from __future__ import annotations

import dataclasses
import inspect

import arkacademy.facilitation.contracts as contracts
import arkacademy.facilitation.domain as domain

DOMAIN_NAMES = {
    "AcknowledgeTeacher", "AdmitChild", "AdvanceCause", "ApplyTeacherCommand", "Attribution", "AttributionSource",
    "BreakoutCloseReason", "BreakoutClosed", "BreakoutOpened", "COMMANDS", "ChangeEligibility", "ChildAdmitted", "ChildCredited",
    "ChildReleased", "Choice", "ClassEnded", "ClassOpened", "ClassResumed", "ClassSession", "ClassStarted", "ClassStatus",
    "CloseBreakout", "ClosingEntered", "Command", "CommitMove", "ContextView", "CreditChild", "DriftCleared", "DriftEased",
    "DriftKind", "DriftSignalled", "EVENT_TYPES", "EligibilityChanged", "EndClass", "EndLumiSpeech", "EndReason", "Event", "FREE",
    "Facet", "Facets", "Floor", "FloorFreed", "FloorKind", "FloorYielded", "GroupParams", "GroupPlan", "HandBackCause",
    "HandedBack", "Heard", "Hold", "Known", "Ladder", "LadderStepped", "Ledger", "Line", "LumiSpeechEnded", "MAIN_ROOM", "Move",
    "MoveCommitted", "MoveKind", "MovePlan", "NicknameRef", "ObserveSpeech", "OpenBreakout", "OpenClass", "OwnUtterance",
    "Participant", "ParticipantRemoved", "Phase", "PhaseAdvanced", "PhaseEntered", "PhaseKind", "PhaseMode", "PlanItem",
    "PlanRef", "Problem", "RaiseSafetyHold", "Recovery", "ReleaseCause", "RemoveParticipant", "RemoveReason", "ResumeClass",
    "Room", "RoomMode", "RoomRecovery", "SafetyHoldRaised", "SpeakerKind", "SpeechObserved", "SpeechOutcome", "StartClass",
    "TEACHER_FLOOR", "Teacher", "TeacherAcknowledged", "TeacherAction", "TeacherActionKind", "TeacherCommandApplied", "Tick",
    "TurnEnded", "TurnOpened", "TurnOutcome", "TurnPattern", "Unattributed", "UnattributedReason", "VerdictRef", "YieldCause",
    "YieldFloor", "active_signals", "ahead", "child", "clear_floor", "context_digest", "deadline_for", "decide", "drift_events",
    "eligible", "envelope", "evolve", "invitable", "invitables", "lumi", "next_invitee", "policy", "preapproved_move", "problems",
    "refs_problem", "rehydrate", "resume", "room_context", "room_of", "text_hash",
}

CONTRACT_NAMES = {
    "Attribution", "AttributionSource", "CURRENT_VERSION", "Encoded", "Known", "MALFORMED", "TOPIC_ALERT", "TOPIC_ESCALATION",
    "TOPIC_PARTICIPATION", "TOPIC_PRACTICE", "TOPIC_SESSION", "UNKNOWN_TYPE", "Unattributed", "UnattributedReason", "Undecodable",
    "decode_attribution", "decode_event", "decode_plan", "encode_attribution", "encode_event", "encode_plan", "session_payload", "session_row",
    "topics_of", "upcast",
}

PARAMETERS = {
    "decide": ["state", "command"],
    "evolve": ["state", "event"],
    "rehydrate": ["events", "state"],
    "envelope": ["s", "room"],
    "policy": ["s", "room"],
    "preapproved_move": ["s", "room", "choice", "move_id"],
    "refs_problem": ["s", "room", "kind", "addressee", "refs", "choice"],
    "room_context": ["s", "room", "kind", "refs"],
    "context_digest": ["view"],
    "resume": ["s"],
    "problems": ["plan"],
    "eligible": ["s", "p"],
    "invitable": ["s", "room", "p"],
    "invitables": ["s", "room"],
    "ahead": ["s", "room", "p"],
    "next_invitee": ["s", "room"],
    "room_of": ["s", "p"],
    "active_signals": ["s", "room", "now"],
    "drift_events": ["s", "room", "cmd_id", "now"],
    "clear_floor": ["s", "room", "cid", "now", "cause"],
    "deadline_for": ["p", "mode", "floor", "since"],
}

CONTRACT_PARAMETERS = {
    "encode_event": ["event"],
    "decode_event": ["type_ref", "cmd_id", "at", "payload"],
    "topics_of": ["event"],
    "encode_plan": ["plan"],
    "decode_plan": ["raw"],
    "encode_attribution": ["a"],
    "decode_attribution": ["raw"],
    "upcast": ["name", "version", "payload"],
    "session_row": ["row"],
    "session_payload": ["class_id", "index", "row"],
}

COMMAND_FIELDS = {
    "OpenClass": ["class_id", "plan_ref", "plan", "teachers", "held_out"],
    "AdmitChild": ["participant", "room", "nickname", "facets", "epoch_at_join"],
    "ChangeEligibility": ["participant", "facet", "value", "cause"],
    "RemoveParticipant": ["participant", "reason"],
    "StartClass": [],
    "OpenBreakout": ["room", "members"],
    "CloseBreakout": ["room", "reason"],
    "AcknowledgeTeacher": ["teacher"],
    "ObserveSpeech": ["room", "utterance", "attribution", "kind", "duration_ms", "text", "off_topic", "declined"],
    "CommitMove": ["room", "move", "basis", "revoked_policies"],
    "EndLumiSpeech": ["room", "move_id", "outcome"],
    "YieldFloor": ["room", "cause"],
    "CreditChild": ["room", "participant", "utterance"],
    "ApplyTeacherCommand": ["teacher", "action"],
    "RaiseSafetyHold": ["room", "cause", "utterance", "attribution"],
    "Tick": ["room"],
    "EndClass": ["reason"],
    "ResumeClass": ["connection_id"],
}

EVENT_FIELDS = {
    "ClassOpened": ["class_id", "plan_ref", "plan", "teachers", "epoch", "held_out"],
    "ChildAdmitted": ["participant", "nickname", "room", "facets", "epoch_at_join"],
    "EligibilityChanged": ["participant", "facet", "value", "cause"],
    "ParticipantRemoved": ["participant", "reason"],
    "ClassStarted": ["started_at"],
    "PhaseEntered": ["cursor"],
    "PhaseAdvanced": ["from_cursor", "to_cursor", "cause"],
    "ClosingEntered": [],
    "BreakoutOpened": ["room", "members"],
    "BreakoutClosed": ["room", "reason"],
    "TeacherAcknowledged": ["teacher"],
    "SpeechObserved": ["room", "utterance", "attribution", "kind", "duration_ms", "text", "tau", "off_topic"],
    "MoveCommitted": ["room", "move", "basis", "directed"],
    "LumiSpeechEnded": ["room", "move_id", "outcome"],
    "FloorYielded": ["room", "move_id", "cause"],
    "FloorFreed": ["room"],
    "TurnOpened": ["room", "participant", "deadline"],
    "TurnEnded": ["room", "participant", "outcome"],
    "ChildCredited": ["room", "participant", "utterance", "attribution", "tau"],
    "ChildReleased": ["room", "participant", "cause"],
    "TeacherCommandApplied": ["teacher", "action"],
    "DriftSignalled": ["room", "kind"],
    "DriftEased": ["room", "easing"],
    "DriftCleared": ["room"],
    "LadderStepped": ["room", "rung"],
    "HandedBack": ["room", "rung", "cause"],
    "SafetyHoldRaised": ["room", "cause", "utterance", "attribution", "script"],
    "ClassResumed": ["epoch", "connection_id", "interrupted"],
    "ClassEnded": ["reason"],
}

STATE_FIELDS = [
    "class_id", "plan_ref", "plan", "status", "end_reason", "epoch", "applied", "seq", "version", "last_now", "started_at",
    "tseq", "cursor", "phase_start", "teachers", "participants", "rooms", "heard", "credited",
]

VALUE_FIELDS = {
    "Room": ["kind", "members", "mode", "floor", "since", "deadline", "speaking", "ledger", "round", "last_invitee", "ladder", "drift", "last_action", "speaking_kind", "speaking_to", "intro_due", "cue_due", "echo_due", "directed", "script_pos", "recent", "silent_since", "credits", "labels", "cleared_at", "hold", "safe_pending"],
    "Participant": ["nickname", "facets", "epoch_at_join"],
    "Teacher": ["last_ack_at"],
    "Ledger": ["turns", "invites", "declines", "wait", "released"],
    "Ladder": ["rung", "since", "said", "eased_since"],
    "Hold": ["cause", "utterance"],
    "Heard": ["room", "attribution", "kind", "duration_ms", "at", "text", "off_topic", "tau"],
    "Move": ["id", "kind", "move_ref", "addressee", "refs", "text", "verdict", "ctx_digest"],
    "VerdictRef": ["id", "text_hash", "policy_version", "kind"],
    "Facets": ["consent", "gate", "present", "opted_out"],
    "Floor": ["kind", "ref"],
    "Known": ["participant", "source", "confidence"],
    "Unattributed": ["reason"],
    "GroupParams": ["budget_s", "wrap_up_reserve_s", "cap", "max_declines", "turn_window_s", "longest_silence_s", "max_speech_s", "rung_window_s", "clear_window_s", "ack_timeout_s", "teacher_hold_s", "tau", "deadman_s", "realize_attempts", "dominance_min_children", "dominance_window", "dominance_pct", "silence_s", "off_topic_window", "off_topic_pct", "overrun_pct"],
    "GroupPlan": ["phases", "ladder", "common", "scripts", "params", "realizable"],
    "Phase": ["phase_id", "kind", "budget_s", "mode", "turn_pattern", "script", "moves", "items", "conceals", "barge_in", "language"],
    "MovePlan": ["move_id", "kind", "lines"],
    "Line": ["language", "text", "verdict"],
    "PlanRef": ["plan_id", "version", "content_hash"],
    "Problem": ["wf", "where"],
    "Choice": ["kind", "move_ref", "addressee", "refs"],
    "TeacherAction": ["kind", "room", "child", "cue"],
    "ContextView": ["room", "kind", "phase_id", "phase_kind", "position", "items", "nicknames", "utterances", "recent"],
    "Recovery": ["epoch", "roster", "rooms", "cursor", "phase_start", "started_at", "last_now", "tseq"],
    "RoomRecovery": ["floor", "mode", "ledgers", "rung", "signals", "held", "safe_pending", "deadline"],
}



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
    assert {c.__name__ for c in domain.COMMANDS} == set(COMMAND_FIELDS)
    for command in domain.COMMANDS:
        assert fields(command) == ["cmd_id", "epoch", "now", *COMMAND_FIELDS[command.__name__]], command.__name__


def test_every_event_starts_with_the_id_and_the_time_of_its_command_and_is_version_one() -> None:
    assert {e.__name__ for e in domain.EVENT_TYPES} == set(EVENT_FIELDS)
    for event in domain.EVENT_TYPES:
        assert fields(event) == ["cmd_id", "at", *EVENT_FIELDS[event.__name__]], event.__name__
        assert event.type_ref == f"{event.__name__}@v1"


def test_the_state_has_the_fields_the_application_layer_reads() -> None:
    assert fields(domain.ClassSession) == STATE_FIELDS


def test_the_plan_and_the_values_the_application_layer_builds_have_their_fields_in_order() -> None:
    for name, own in VALUE_FIELDS.items():
        assert fields(getattr(domain, name)) == own, name
