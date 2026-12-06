"""The in-memory repositories keep what the PostgreSQL schema will (specs/005-safety tasks T002, T033; SAF-I1, SAF-I3, SAF-P1 S3)."""

from __future__ import annotations

import json
from datetime import UTC, datetime, timedelta

import pytest

from socratic_ai_tutor.safety.adapters.memory import InMemoryApprovals, InMemoryIncidents, InMemoryNotifications, InMemoryVerdicts
from socratic_ai_tutor.safety.application.ports import DuplicateVerdict
from socratic_ai_tutor.safety.domain.categories import Audience, Channel, Direction, RecipientKind, VerdictKind
from socratic_ai_tutor.safety.domain.categories import EscalationCategory as E
from socratic_ai_tutor.safety.domain.check import CheckRecord, Outcome
from socratic_ai_tutor.safety.domain.incident import (
    AckParty,
    IncidentLogError,
    MarkNotified,
    Open,
    RecordAcknowledgement,
    decide,
    fold,
)
from socratic_ai_tutor.safety.domain.notice import NoticeStatus, new_notice
from socratic_ai_tutor.safety.domain.text import sha256_hex
from socratic_ai_tutor.safety.domain.verdict import ApprovalRecord, Verdict

T0 = datetime(2027, 1, 18, 9, 30, tzinfo=UTC)


def verdict(verdict_id: str, text: str = "a", direction: Direction = Direction.OUTPUT, audience: Audience = Audience.MINOR) -> Verdict:
    return Verdict(verdict_id, direction, sha256_hex(text), "pol-1", VerdictKind.ALLOW,
                   (CheckRecord("x", Outcome.PASS),) if direction is Direction.OUTPUT else (), T0, audience=audience)


def opened(incident_id: str = "inc-1", source: str = "evt-1", kind: RecipientKind = RecipientKind.GUARDIAN):
    return decide(None, Open(incident_id, source, "learner-1", "sess-1", "v-1", E.ABUSE, kind, T0))[0]


# --- verdicts ----------------------------------------------------------------------------------------------------------


def test_verdicts_are_appended_found_and_never_replaced() -> None:
    repo = InMemoryVerdicts()
    repo.append(verdict("v-1"))
    repo.append(verdict("v-2"))  # the same text again: a second verdict, the first untouched
    assert [v.id for v in repo.find(Direction.OUTPUT, sha256_hex("a"), "pol-1")] == ["v-1", "v-2"]
    assert repo.get("v-1") is not None and repo.get("nope") is None
    with pytest.raises(DuplicateVerdict, match="^a verdict id is used once$"):
        repo.append(verdict("v-1", "b"))
    assert repo.get("v-1").text_hash == sha256_hex("a")  # the refused one changed nothing
    assert len(repo.store.verdicts) == 2


def test_only_input_verdicts_are_purged() -> None:
    repo = InMemoryVerdicts()
    repo.append(verdict("in-1", direction=Direction.INPUT))
    repo.append(verdict("out-1"))
    assert repo.purge_inputs(["in-1", "out-1", "nope"]) == 1
    assert repo.get("in-1") is None and repo.get("out-1") is not None
    assert repo.purge_inputs([]) == 0


# --- approvals ---------------------------------------------------------------------------------------------------------


def test_approvals_are_found_by_the_hash_and_are_append_only() -> None:
    record = ApprovalRecord("appr-1", sha256_hex("a"), "reviewer-1", "curriculum", T0)
    approvals = InMemoryApprovals([record])
    assert approvals.find(sha256_hex("a")) == (record,) and approvals.find(sha256_hex("b")) == ()
    other = ApprovalRecord("appr-2", sha256_hex("a"), "reviewer-2", "script", T0)
    approvals.add(other)
    assert approvals.find(sha256_hex("a")) == (record, other)
    with pytest.raises(ValueError, match="^an approval id is used once$"):
        approvals.add(ApprovalRecord("appr-1", sha256_hex("z"), "reviewer-1", "script", T0))
    with pytest.raises(ValueError, match="^an approval id is used once$"):
        InMemoryApprovals([record, record])


# --- incidents ---------------------------------------------------------------------------------------------------------


def test_one_incident_is_created_per_source_event() -> None:
    repo = InMemoryIncidents()
    assert repo.create(opened("inc-1", "evt-1")) is True
    assert repo.create(opened("inc-2", "evt-1")) is False  # the second delivery of the same escalation: SAF-P1 S3
    assert repo.list_ids() == ("inc-1",) and repo.find_by_source_event("evt-1") == "inc-1"
    assert repo.create(opened("inc-3", "evt-2")) is True
    assert repo.list_ids() == ("inc-1", "inc-3") and repo.find_by_source_event("evt-2") == "inc-3"
    assert repo.find_by_source_event("evt-9") is None


def test_the_log_is_stored_as_typed_json_and_loaded_back_as_events() -> None:
    repo = InMemoryIncidents()
    event = opened()
    repo.create(event)
    assert [type_ref for type_ref, _ in repo._logs["inc-1"]] == ["IncidentOpened@v1"]
    assert json.loads(repo._logs["inc-1"][0][1])["incident_id"] == "inc-1"
    assert repo.load("inc-1") == (event,) and repo.load("inc-9") == ()


def test_an_append_succeeds_only_at_the_version_the_caller_read() -> None:
    repo = InMemoryIncidents()
    repo.create(opened())
    state = fold(repo.load("inc-1"))
    events = decide(state, MarkNotified(Channel.EMAIL, T0))
    assert repo.append("inc-1", 1, events) is True
    ack = RecordAcknowledgement(T0, AckParty.GUARDIAN)
    assert repo.append("inc-1", 1, decide(state, ack)) is False  # a writer that read version 1 lost the race
    assert repo.append("inc-1", 2, decide(state, ack)) is True
    assert len(repo.load("inc-1")) == 3
    assert repo.append("inc-9", 0, events) is False  # no such incident


def test_a_stored_row_that_does_not_decode_is_a_corrupt_log() -> None:
    repo = InMemoryIncidents()
    repo.create(opened())
    repo._logs["inc-1"].append(("IncidentClosed@v1", json.dumps({"at": "yesterday"})))
    with pytest.raises(IncidentLogError):
        repo.load("inc-1")


def test_purging_removes_the_log_and_frees_the_source_event() -> None:
    repo = InMemoryIncidents()
    repo.create(opened("inc-1", "evt-1"))
    repo.create(opened("inc-2", "evt-2"))
    assert repo.purge(["inc-1", "inc-9"]) == 1
    assert repo.list_ids() == ("inc-2",) and repo.load("inc-1") == () and repo.find_by_source_event("evt-1") is None
    assert repo.find_by_source_event("evt-2") == "inc-2"
    assert repo.purge([]) == 0


# --- notifications -----------------------------------------------------------------------------------------------------


def test_a_notice_exists_once_per_incident_and_channel_and_changes_by_compare_and_set() -> None:
    repo = InMemoryNotifications()
    first = new_notice("inc-1", Channel.EMAIL, RecipientKind.GUARDIAN, T0)
    assert repo.ensure(first) == first and repo.get("inc-1", Channel.EMAIL) == first
    later = new_notice("inc-1", Channel.EMAIL, RecipientKind.GUARDIAN, T0 + timedelta(hours=1))
    assert repo.ensure(later) == first  # the one that exists, not the new one
    assert repo.get("inc-1", Channel.SMS) is None and repo.get("inc-2", Channel.EMAIL) is None
    other_channel = repo.ensure(new_notice("inc-1", Channel.SMS, RecipientKind.GUARDIAN, T0))
    assert other_channel.channel is Channel.SMS

    from dataclasses import replace

    sent = replace(first, status=NoticeStatus.SENT)
    assert repo.replace(first, sent) is True and repo.get("inc-1", Channel.EMAIL) == sent
    assert repo.replace(first, replace(first, attempts=3)) is False  # `first` is no longer what is stored
    assert repo.get("inc-1", Channel.EMAIL) == sent
    moved = replace(sent, channel=Channel.SMS)
    assert repo.replace(sent, moved) is False  # a replacement may not change the key
    assert repo.get("inc-1", Channel.EMAIL) == sent
    assert repo.replace(
        new_notice("inc-9", Channel.EMAIL, RecipientKind.GUARDIAN, T0),
        new_notice("inc-9", Channel.EMAIL, RecipientKind.GUARDIAN, T0)) is False  # nothing stored


def test_the_kind_of_a_notices_recipient_is_fixed_when_the_notice_is_created() -> None:
    """SAF-D35: the kind follows the learner's band at the incident's opening, and a notice never changes whom it is for."""
    repo = InMemoryNotifications()
    guardian = repo.ensure(new_notice("inc-1", Channel.EMAIL, RecipientKind.GUARDIAN, T0))
    assert guardian.recipient_kind is RecipientKind.GUARDIAN
    from dataclasses import replace

    assert repo.replace(guardian, replace(guardian, recipient_kind=RecipientKind.SUPPORT)) is False
    assert repo.get("inc-1", Channel.EMAIL).recipient_kind is RecipientKind.GUARDIAN
    support = repo.ensure(new_notice("inc-2", Channel.EMAIL, RecipientKind.SUPPORT, T0))
    assert support.recipient_kind is RecipientKind.SUPPORT
    assert repo.ensure(new_notice("inc-2", Channel.EMAIL, RecipientKind.GUARDIAN, T0)).recipient_kind is RecipientKind.SUPPORT


def test_the_log_stores_the_kind_of_the_recipient_and_who_acknowledged() -> None:
    repo = InMemoryIncidents()
    for incident, kind in (("inc-1", RecipientKind.GUARDIAN), ("inc-2", RecipientKind.SUPPORT)):
        repo.create(opened(incident, f"evt-{incident}", kind))
    assert [json.loads(repo._logs[i][0][1])["recipient_kind"] for i in ("inc-1", "inc-2")] == ["guardian", "support"]
    state = fold(repo.load("inc-1"))
    assert repo.append("inc-1", 1, decide(state, RecordAcknowledgement(T0, AckParty.SELF)))
    assert json.loads(repo._logs["inc-1"][1][1]) == {"at": T0.isoformat(), "party": "self"}
    assert fold(repo.load("inc-1")).acknowledged_by is AckParty.SELF


def test_the_approvals_can_be_read_whole_and_in_order() -> None:
    first = ApprovalRecord("appr-1", sha256_hex("a"), "reviewer-1", "curriculum", T0)
    second = ApprovalRecord("appr-2", sha256_hex("b"), "reviewer-1", "script", T0)
    approvals = InMemoryApprovals([first])
    approvals.add(second)
    assert approvals.records == (first, second) and isinstance(approvals.records, tuple)
