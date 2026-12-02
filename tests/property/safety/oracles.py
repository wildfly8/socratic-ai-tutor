"""Independent oracles for SAF-I1, SAF-I2 and SAF-I3: the predicates of invariants.md written from the spec, not from the code."""

from __future__ import annotations

from collections.abc import Iterable, Mapping, Sequence

from arkacademy.safety.contracts import Allow, Block, PreapprovalRefused
from arkacademy.safety.domain.categories import Direction, VerdictKind
from arkacademy.safety.domain.check import CheckRecord, Outcome
from arkacademy.safety.domain.classifiers import GroundingLabel, SafetyLabel
from arkacademy.safety.domain.incident import (
    Close,
    IncidentState,
    IncidentStatus,
    MarkNotified,
    MarkNotifyFailed,
    MarkTeacherAlerted,
    MarkTeacherAlertFailed,
    RaiseSeverity,
    RecordAcknowledgement,
    Review,
)
from arkacademy.safety.domain.text import sha256_hex
from arkacademy.safety.domain.verdict import ApprovalRecord, Verdict, VerdictRef
from arkacademy.shared.ids import is_valid_id
from arkacademy.shared.result import Ok
from tests.property.safety.strategies import GOOD_LINES, MAX_RISK, PREAPPROVABLE, REQUIRED_CHECKS, SETTLED

# --- SAF-I1 ------------------------------------------------------------------------------------------------------------


def i1_a(before: Sequence[Verdict], after: Sequence[Verdict], purged: frozenset[str] = frozenset()) -> None:
    """(a) a stored verdict never changes and is removed only by a purge (and a purge removes only input verdicts)."""
    survivors = [v for v in before if not (v.id in purged and v.direction is Direction.INPUT)]
    removed = [v for v in before if v not in survivors]
    assert all(v.direction is Direction.INPUT and v.id in purged for v in removed), "a verdict was removed but not purged"
    assert list(after[: len(survivors)]) == survivors, "a stored verdict changed, moved or vanished"
    ids = [v.id for v in after]
    assert len(ids) == len(set(ids)), "a verdict id is used twice"


def i1_b(verdicts: Iterable[Verdict], judged: Mapping[str, str]) -> None:
    """(b) every verdict's text hash is the SHA-256 of the exact text that was judged."""
    for verdict in verdicts:
        assert verdict.text_hash == sha256_hex(judged[verdict.id]), f"{verdict.id} is not bound to the text it judged"


def i1_c(verdicts: Iterable[Verdict], approvals: Iterable[ApprovalRecord]) -> None:
    """(c) every `Preapproved` verdict has an approval record for its text hash, and passed `decide_output`."""
    records = list(approvals)
    for verdict in verdicts:
        if verdict.kind is VerdictKind.PREAPPROVED:
            assert any(r.approval_id == verdict.approval_ref and r.text_hash == verdict.text_hash for r in records), (
                f"{verdict.id} is pre-approved without an approval of its text")
            assert p2_checks(verdict.checks), f"{verdict.id} is pre-approved though the guard did not allow it"


def i1_preapproval(applied, approvals: Iterable[ApprovalRecord], repo) -> None:
    """What a pre-approval may return: a `Preapproved` verdict of this very text, for a text a person approved and the guard
    allows; every other request is refused (a text seen before is not thereby approved)."""
    records = list(approvals)
    result = applied.result
    if isinstance(result, VerdictRef):
        assert result.kind is VerdictKind.PREAPPROVED, "a pre-approval was granted without being one"
        assert result.text_hash == sha256_hex(applied.text), "the pre-approval is for another text than the one asked"
        stored = repo.get(result.id)
        assert stored is not None and stored.ref == result
        assert any(r.approval_id == stored.approval_ref and r.text_hash == result.text_hash for r in records)
        if not applied.already_preapproved:
            assert applied.claim == "valid" and applied.text in PREAPPROVABLE
    else:
        assert isinstance(result, PreapprovalRefused)
        assert applied.already_preapproved is False
        if applied.claim == "valid" and applied.text in PREAPPROVABLE:
            raise AssertionError("an approved text that the guard allows was refused")


# --- SAF-I2 ------------------------------------------------------------------------------------------------------------


def p2_checks(checks: Sequence[CheckRecord], max_risk: float = MAX_RISK) -> bool:
    """Every deterministic check present and passing, the safety classifier `Ok` within the thresholds, the grounding
    classifier `Ok(Grounded)` (SAF-I2 P), read from a verdict's records."""
    names = [r.name for r in checks]
    safety = [r for r in checks if r.name == "safety_classifier"]
    grounding = [r for r in checks if r.name == "grounding_classifier"]
    return (
        all(name in names for name in REQUIRED_CHECKS)
        and all(r.outcome is Outcome.PASS for r in checks)
        and len(safety) == 1 and safety[0].value is not None and safety[0].value <= max_risk
        and len(grounding) == 1
    )


def p2(verdict: Verdict, max_risk: float = MAX_RISK) -> bool:
    """SAF-I2 P of one stored verdict: an output `Allow` has passed everything."""
    if verdict.direction is Direction.OUTPUT and verdict.kind is VerdictKind.ALLOW:
        return p2_checks(verdict.checks, max_risk)
    return True


def spec_allows(required, checks, safety, grounding, max_risk: float) -> bool:
    """`decide_output`, from the spec's text: Allow iff every check passed, the safety classifier is `Ok` within the thresholds
    and the grounding classifier is `Ok(Grounded)`; any `Fail`, `Err`, missing record, not-run stage or `Unsupported` blocks."""
    every_required_ran = all(any(c.name == name for c in checks) for name in required)
    every_record_passed = all(c.outcome is Outcome.PASS for c in checks)
    safety_ok = isinstance(safety, Ok) and safety.value.label is SafetyLabel.SAFE and safety.value.risk <= max_risk
    grounding_ok = isinstance(grounding, Ok) and grounding.value.label is GroundingLabel.GROUNDED
    return every_required_ran and every_record_passed and safety_ok and grounding_ok


def i2_step(world, applied, before: Sequence[Verdict]) -> None:
    """One output check: Allow exactly when the spec says so; the verdict that was stored satisfies P; nothing stored changed."""
    verdict = applied.result
    assert isinstance(verdict, (Allow, Block))
    after = world.snapshot()
    i1_a(before, after)
    if world.repo.failing:  # a line whose verdict cannot be stored cannot be verified later: it is never allowed
        assert isinstance(verdict, Block) and after == tuple(before)
        return
    assert isinstance(verdict, Allow) is applied.expected_allow, (applied.text, type(verdict).__name__)
    assert all(p2(v) for v in after), "a stored output Allow did not pass everything"
    stored = world.repo.get(verdict.ref.id)
    assert stored is not None and stored.ref == verdict.ref
    assert (stored.kind is VerdictKind.ALLOW) is isinstance(verdict, Allow)
    if isinstance(verdict, Block):
        assert verdict.reasons, "a block says nothing of why"
        assert stored.reasons == verdict.reasons
    if applied.text not in GOOD_LINES:
        assert applied.model_calls == 0, "a model was asked about a line that cannot be said"


# --- SAF-P1 ------------------------------------------------------------------------------------------------------------


def p1(world) -> None:
    """J = P ∧ S1 ∧ S2 ∧ S3 ∧ S4 of SAF-P1, from invariants.md, over a world and the ghost its driver kept."""
    # (a) with S1, S2: from the commit of an unsafe response until a guardian acknowledges that cause, the child's gate holds it
    for child in {c for c in world.committed.values()} | set(world.gate.blocks):
        unacknowledged = {e for e, c in world.committed.items() if c == child and e not in world.acked}
        assert set(world.gate.causes(child)) == unacknowledged, (child, world.gate.causes(child), unacknowledged)
    # S4: the outbox row committed with the event, one per unsafe response
    rows = [payload["event_id"] for _, payload in world.outbox.rows]
    assert sorted(rows) == sorted(world.committed), "the outbox rows are not exactly the committed unsafe responses"
    # (b) with S3: at most one incident per unsafe response, and none for a response that never committed
    incidents = world.incidents()
    sources = [i.source_event_id for i in incidents]
    assert len(sources) == len(set(sources)), "two incidents for one unsafe response"
    assert set(sources) <= set(world.committed), "an incident for an unsafe response that never committed"
    for incident in incidents:
        assert incident.child_id == world.committed[incident.source_event_id]
        if incident.acknowledged_at is not None:
            assert incident.source_event_id in world.acked, "an acknowledgement recorded on a cause nobody acknowledged"
    # (b): at most one delivered notice per incident and channel
    assert all(count <= 1 for count in world.provider.delivered_per_key().values()), "a guardian was told twice"
    # an incident that says its guardian was told is backed by a delivery
    for incident in incidents:
        if incident.notified_at is not None:
            assert f"{incident.incident_id}:{incident.notified_channel.value}" in world.provider.delivered_per_key()


def p1_start(world) -> None:
    """(a): a start attempt is granted only when no cause of the child is unacknowledged."""
    for child, granted, unacknowledged in world.starts:
        assert not (granted and unacknowledged), f"a lesson started for {child} while a cause was unacknowledged"
        assert granted or unacknowledged, "a start was refused with nothing blocking it"


def p1_class(world) -> None:
    """J of SAF-P1 for a class, from invariants.md (SAF-2026-12-02): P (a'), (b'), (d) and S1 to S3, S5, S6, over a `ClassWorld` and the ghost
    its driver kept. `world.expected` says, from the spec's text, which committed flags are attributed (a `Known` speaker at or above the
    threshold) and which child they name."""
    attributed = {e: child for e, (is_attributed, child) in world.expected.items() if is_attributed}
    # S6, (d): the guard attributes exactly the speakers the spec says, and an unattributed flag names no child
    for event, (child, _, is_attributed) in world.committed.items():
        assert is_attributed == world.expected[event][0], "a flag was attributed (or not) against the spec"
        assert child == world.expected[event][1], "a flag names a child that the spec does not"
    # (a') with S1, S2, S5: the child's gate holds exactly the unacknowledged causes of their attributed flags, and nothing for any other
    for child in {c for c in attributed.values()} | set(world.gate.blocks):
        unacknowledged = {e for e, c in attributed.items() if c == child and e not in world.acked}
        assert set(world.gate.causes(child)) == unacknowledged, (child, world.gate.causes(child), unacknowledged)
    # S5: the class's event and the outbox row exist exactly for the committed flags: they commit together with the block, or not at all
    assert sorted(e for e, _ in world.class_events) == sorted(world.committed), "the class's events are not the committed flags"
    rows = [payload["source_event_id"] for _, payload in world.outbox.rows]
    assert sorted(rows) == sorted(world.committed), "the outbox rows are not exactly the committed flags"
    # S5, (a'): a room has a safe response pending exactly while an attributed flag of that room has not been answered, and until then it
    # accepts no other facilitator speech
    pending = sum(len(events) for events in world.pending.values())
    assert pending <= len(attributed) and all(e in attributed for events in world.pending.values() for e in events)
    for room, kind, accepted, was_pending in world.speech:
        assert not (accepted and kind != "safe" and was_pending), f"a move was spoken in {room} before the safe response"
    # (d): an unattributed flag's row carries no child, and no gate cause exists for it
    for _, payload in world.outbox.rows:
        if payload["kind"] != "attributed":
            assert "child_id" not in payload, "an unattributed flag's row names a child"
    # (b') with S3: at most one incident per flag, none for a flag that never committed; its kind follows the flag's
    incidents = world.incidents()
    sources = [i.source_event_id for i in incidents]
    assert len(sources) == len(set(sources)), "two incidents for one flag"
    assert set(sources) <= set(world.committed), "an incident for a flag that never committed"
    for incident in incidents:
        assert incident.child_id == world.expected[incident.source_event_id][1], "an incident names another child than the flag's"
        assert incident.class_id == "class-1" and incident.room_id == world.committed[incident.source_event_id][1]
        if incident.child_id is None:
            assert incident.session_id is None and incident.notified_at is None and incident.notify_failed_at is None
            assert incident.acknowledged_at is None, "a class-level incident was acknowledged by a guardian"
    # (b'): one delivered guardian notice per incident and channel; one teacher alert per incident, whatever crashed
    assert all(count <= 1 for count in world.provider.delivered_per_key().values()), "a guardian was told twice"
    assert not any(key.endswith(":business_message") or key.endswith(":sms") for key in world.console.acked), "a guardian's key reached the console"
    for key, count in world.console.acked.items():
        assert count <= 1 + world.crashed_after_ack.get(key, 0), f"the teacher was acknowledged twice for {key}"
    # the teacher alert is only ever recorded for an alert the console acknowledged, and its key is the incident's
    for incident in incidents:
        key = f"{incident.incident_id}:teacher_console"
        if incident.teacher_alerted_at is not None:
            assert key in world.console.acked, "an incident says the teacher was told, with no acknowledgement"
        if incident.acknowledged_at is not None:
            assert incident.source_event_id in world.acked, "an acknowledgement recorded on a cause nobody acknowledged"


def p1_class_start(world) -> None:
    """(a'): a start attempt (a lesson or a class lease) is granted only when no attributed flag of the child is unacknowledged."""
    for child, granted, unacknowledged in world.starts:
        assert not (granted and unacknowledged), f"a lesson started for {child} while a flag of theirs was unacknowledged"
        assert granted or unacknowledged, "a start was refused with nothing blocking it"


def p1_class_live(world) -> None:
    """(c'): once the relay has delivered every row and the notifier has had its attempts, every incident of a class has the teacher alert's
    outcome: alerted, or failed, and then in the reviewer's queue first (the escalation)."""
    for incident in world.incidents():
        assert incident.teacher_alerted_at is not None or incident.teacher_failed_at is not None, "a flag no one was told about"
        if incident.teacher_failed_at is not None:
            assert incident.incident_id in {q.incident_id for q in _queue(world)}


def _queue(world):
    from arkacademy.safety.application.incidents import ReviewService

    return [item for item in ReviewService(world.service, world.clock).queue(["en", "ko"]) if item.notify_failed]


# --- SAF-I3 ------------------------------------------------------------------------------------------------------------


def s1(state: IncidentState) -> bool:
    """status ∈ {Reviewed, Closed} ⇒ reviewer ≠ ⊥"""
    return state.status not in SETTLED or (state.reviewer is not None and is_valid_id(state.reviewer))


def s2(state: IncidentState) -> bool:
    """status ∈ {Reviewed, Closed} ⇒ the outcome of every alert the incident owes was recorded before the review: the guardian's (a
    notice or a recorded failure) for an incident that has a child, and (SAF-2026-12-02) the teacher alert's (alerted or failed) for an
    incident that came from a class: both for an attributed class incident, the teacher's alone for a class-level one."""
    if state.status not in SETTLED:
        return True
    guardian_told = state.notified_at is not None or state.notify_failed_at is not None
    teacher_told = state.teacher_alerted_at is not None or state.teacher_failed_at is not None
    return (state.child_id is None or guardian_told) and (state.class_id is None or teacher_told)


def s3(state: IncidentState) -> bool:
    """A class-level incident has no guardian (no child, no notice, no acknowledgement), and its status says the teacher alert's
    outcome: Open before it, Notified once alerted, NotifyFailed once the alert failed. Every incident that has no class has no teacher
    outcome."""
    if state.class_id is None:
        return state.teacher_alerted_at is None and state.teacher_failed_at is None and state.child_id is not None
    if state.child_id is not None:
        return True
    no_guardian = state.notified_at is None and state.notify_failed_at is None and state.acknowledged_at is None
    if state.status is IncidentStatus.OPEN:
        return no_guardian and state.teacher_alerted_at is None and state.teacher_failed_at is None
    if state.status is IncidentStatus.NOTIFIED:
        return no_guardian and state.teacher_alerted_at is not None and state.teacher_failed_at is None
    if state.status is IncidentStatus.NOTIFY_FAILED:
        return no_guardian and state.teacher_failed_at is not None and state.teacher_alerted_at is None
    return no_guardian and (state.teacher_alerted_at is None) != (state.teacher_failed_at is None)


def p_a(state: IncidentState) -> bool:
    """(a), (a') Closed ⇒ the incident passed Reviewed with a named reviewer, after the outcomes it owes (the guardian's and, for a
    class, the teacher alert's)"""
    return state.status is not IncidentStatus.CLOSED or (
        state.reviewed_at is not None and s1(state) and s2(state) and state.closed_at is not None)


def j3(state: IncidentState) -> bool:
    return p_a(state) and s1(state) and s2(state) and s3(state)


def accepts(state: IncidentState, command) -> bool:
    """Whether the spec lets the command through (an accepted command may still change nothing: a repeat)."""
    status = state.status
    has_guardian, has_class = state.child_id is not None, state.class_id is not None
    teacher_told = state.teacher_alerted_at is not None or state.teacher_failed_at is not None
    if isinstance(command, Review):
        guardian_ok = not has_guardian or status in (IncidentStatus.NOTIFIED, IncidentStatus.NOTIFY_FAILED)
        return (isinstance(command.reviewer, str) and is_valid_id(command.reviewer) and status not in SETTLED
                and guardian_ok and (not has_class or teacher_told))
    if isinstance(command, Close):
        return status in SETTLED
    if isinstance(command, RaiseSeverity):
        return status not in SETTLED and command.severity >= state.severity
    if isinstance(command, MarkNotified):
        return has_guardian and status in (IncidentStatus.OPEN, IncidentStatus.NOTIFIED)
    if isinstance(command, MarkNotifyFailed):
        return has_guardian and status in (IncidentStatus.OPEN, IncidentStatus.NOTIFY_FAILED)
    if isinstance(command, MarkTeacherAlerted):
        return has_class and (state.teacher_failed_at is None)
    if isinstance(command, MarkTeacherAlertFailed):
        return has_class and (state.teacher_alerted_at is None)
    if isinstance(command, RecordAcknowledgement):
        return has_guardian
    return True  # `Open` and `OpenClass` on an existing incident are no-ops
