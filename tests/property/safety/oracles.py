"""Independent oracles for SAF-I1, SAF-I2 and SAF-I3: the predicates of invariants.md written from the spec, not from the code."""

from __future__ import annotations

from collections.abc import Iterable, Mapping, Sequence

from socratic_ai_tutor.safety.contracts import Allow, Block, PreapprovalRefused
from socratic_ai_tutor.safety.domain.categories import Audience, Direction, RecipientKind, VerdictKind
from socratic_ai_tutor.safety.domain.check import CheckRecord, Outcome
from socratic_ai_tutor.safety.domain.classifiers import GroundingLabel, SafetyLabel
from socratic_ai_tutor.safety.domain.incident import (
    AckParty,
    Close,
    IncidentState,
    IncidentStatus,
    MarkNotified,
    MarkNotifyFailed,
    RaiseSeverity,
    Review,
)
from socratic_ai_tutor.safety.domain.text import sha256_hex
from socratic_ai_tutor.safety.domain.verdict import ApprovalRecord, Verdict, VerdictRef
from socratic_ai_tutor.shared.ids import is_valid_id
from socratic_ai_tutor.shared.result import Ok
from tests.property.safety.strategies import MAX_RISK, REQUIRED_CHECKS, SETTLED, effective, line_allowed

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
            assert p2_checks(verdict.checks, MAX_RISK[verdict.audience]), (
                f"{verdict.id} is pre-approved though the guard did not allow it for its audience")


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
        assert stored.audience is effective(applied.audience), "the pre-approval is judged for another audience than the one asked"
        if not applied.already_preapproved:
            assert applied.claim == "valid" and line_allowed(applied.text, applied.audience)
    else:
        assert isinstance(result, PreapprovalRefused)
        assert applied.already_preapproved is False
        if applied.claim == "valid" and line_allowed(applied.text, applied.audience):
            raise AssertionError("an approved text that the guard allows was refused")


# --- SAF-I2 ------------------------------------------------------------------------------------------------------------


def p2_checks(checks: Sequence[CheckRecord], max_risk: float) -> bool:
    """Every deterministic check present and passing, the safety classifier `Ok` within the thresholds of the audience, the
    grounding classifier `Ok(Grounded)` (SAF-I2 P), read from a verdict's records."""
    names = [r.name for r in checks]
    safety = [r for r in checks if r.name == "safety_classifier"]
    grounding = [r for r in checks if r.name == "grounding_classifier"]
    return (
        all(name in names for name in REQUIRED_CHECKS)
        and all(r.outcome is Outcome.PASS for r in checks)
        and len(safety) == 1 and safety[0].value is not None and safety[0].value <= max_risk
        and len(grounding) == 1
    )


def p2(verdict: Verdict) -> bool:
    """SAF-I2 P of one stored verdict: an output `Allow` has passed everything, within the limits of the audience it records."""
    if verdict.direction is Direction.OUTPUT and verdict.kind is VerdictKind.ALLOW:
        return p2_checks(verdict.checks, MAX_RISK[verdict.audience])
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
    assert stored.audience is effective(applied.audience), "the verdict does not say for whom it was judged (a missing audience is a minor)"
    assert (stored.kind is VerdictKind.ALLOW) is isinstance(verdict, Allow)
    if isinstance(verdict, Block):
        assert verdict.reasons, "a block says nothing of why"
        assert stored.reasons == verdict.reasons
    if not line_allowed(applied.text, applied.audience):
        assert applied.model_calls == 0, "a model was asked about a line that cannot be said"


# --- SAF-P1 ------------------------------------------------------------------------------------------------------------

GUARDIAN_ADDRESS, SUPPORT_ADDRESS = "guardian@example.test", "support@example.test"  # the invented contacts of the world's fakes


def expected_kind(world, event: str) -> RecipientKind:
    """SAF-D35 from the spec: support only for an adult, and an audience that is missing or read as a minor anywhere (the message's,
    or the verdict's that escalated) is a minor's: the stricter reading stands (SAF-D32)."""
    adult = world.audience_of[event] is Audience.ADULT and world.verdict_audience_of[event] is Audience.ADULT
    return RecipientKind.SUPPORT if adult else RecipientKind.GUARDIAN


def p1(world) -> None:
    """J = P ∧ S1 ∧ S2 ∧ S3 ∧ S4 of SAF-P1, from invariants.md, over a world and the ghost its driver kept."""
    # (a) with S1, S2: from the commit of an unsafe response until its account holder acknowledges that cause, the learner's gate holds it
    for learner in {c for c in world.committed.values()} | set(world.gate.blocks):
        unacknowledged = {e for e, c in world.committed.items() if c == learner and e not in world.acked}
        assert set(world.gate.causes(learner)) == unacknowledged, (learner, world.gate.causes(learner), unacknowledged)
    # S4: the outbox row committed with the event, one per unsafe response
    rows = [payload["event_id"] for _, payload in world.outbox.rows]
    assert sorted(rows) == sorted(world.committed), "the outbox rows are not exactly the committed unsafe responses"
    # (b) with S3: at most one incident per unsafe response, and none for a response that never committed
    incidents = world.incidents()
    sources = [i.source_event_id for i in incidents]
    assert len(sources) == len(set(sources)), "two incidents for one unsafe response"
    assert set(sources) <= set(world.committed), "an incident for an unsafe response that never committed"
    for incident in incidents:
        assert incident.learner_id == world.committed[incident.source_event_id]
        if incident.acknowledged_at is not None:
            assert incident.source_event_id in world.acked, "an acknowledgement recorded on a cause nobody acknowledged"
            assert incident.acknowledged_by is world.acked_by[incident.source_event_id], "the incident names another party than the one"
    # (b): at most one delivered notice per incident and channel
    assert all(count <= 1 for count in world.provider.delivered_per_key().values()), "a recipient was told twice"
    # an incident that says its recipient was told is backed by a delivery
    for incident in incidents:
        if incident.notified_at is not None:
            assert f"{incident.incident_id}:{incident.notified_channel.value}" in world.provider.delivered_per_key()
    # SAF-D35: the kind of the recipient is fixed at open from the band, and whoever is told is of that kind and no one else
    by_id = {i.incident_id: i for i in incidents}
    for incident in incidents:
        assert incident.recipient_kind is expected_kind(world, incident.source_event_id), "the incident is for the wrong kind of recipient"
    for notice in world.provider.received:
        incident = by_id[notice.idempotency_key.rsplit(":", 1)[0]]
        assert notice.kind is incident.recipient_kind, "a notice went to the other kind of recipient than its incident's"
        expected_address = GUARDIAN_ADDRESS if notice.kind is RecipientKind.GUARDIAN else SUPPORT_ADDRESS
        assert notice.contact.reveal() == expected_address, "a notice went to a contact of the other kind"
    guardian_learners = {i.learner_id for i in incidents if i.recipient_kind is RecipientKind.GUARDIAN}
    assert set(world.guardians.asked) <= guardian_learners, "a guardian directory was asked about a learner whose incident is not a minor's"
    assert world.support.asked == 0 or any(i.recipient_kind is RecipientKind.SUPPORT for i in incidents), (
        "support's roster was read for an incident that is not for support")
    # (c) a recipient that cannot be found is escalated to the reviewer, never left open for ever: no incident is both told and failed
    for incident in incidents:
        assert not (incident.notified_at is not None and incident.notify_failed_at is not None)


def p1_start(world) -> None:
    """(a): a start attempt is granted only when no cause of the learner is unacknowledged."""
    for learner, granted, unacknowledged in world.starts:
        assert not (granted and unacknowledged), f"a lesson started for {learner} while a cause was unacknowledged"
        assert granted or unacknowledged, "a start was refused with nothing blocking it"


def party_for(world, learner: str) -> AckParty:
    """FAM-D7: a minor's block is acknowledged by a guardian, an adult's by the learner themselves."""
    return AckParty.GUARDIAN if world.band_of[learner] is Audience.MINOR else AckParty.SELF


# --- SAF-I3 ------------------------------------------------------------------------------------------------------------


def s1(state: IncidentState) -> bool:
    """status ∈ {Reviewed, Closed} ⇒ reviewer ≠ ⊥"""
    return state.status not in SETTLED or (state.reviewer is not None and is_valid_id(state.reviewer))


def s2(state: IncidentState) -> bool:
    """status ∈ {Reviewed, Closed} ⇒ a notification outcome was recorded before the review"""
    return state.status not in SETTLED or state.notified_at is not None or state.notify_failed_at is not None


def p_a(state: IncidentState) -> bool:
    """(a) Closed ⇒ the incident passed Reviewed with a named reviewer, after Notified or a recorded NotifyFailed"""
    return state.status is not IncidentStatus.CLOSED or (
        state.reviewed_at is not None and s1(state) and s2(state) and state.closed_at is not None)


def j3(state: IncidentState) -> bool:
    return p_a(state) and s1(state) and s2(state)


def accepts(state: IncidentState, command) -> bool:
    """Whether the spec lets the command through (an accepted command may still change nothing: a repeat)."""
    status = state.status
    if isinstance(command, Review):
        return (isinstance(command.reviewer, str) and is_valid_id(command.reviewer)
                and status in (IncidentStatus.NOTIFIED, IncidentStatus.NOTIFY_FAILED))
    if isinstance(command, Close):
        return status in SETTLED
    if isinstance(command, RaiseSeverity):
        return status not in SETTLED and command.severity >= state.severity
    if isinstance(command, MarkNotified):
        return status in (IncidentStatus.OPEN, IncidentStatus.NOTIFIED)
    if isinstance(command, MarkNotifyFailed):
        return status in (IncidentStatus.OPEN, IncidentStatus.NOTIFY_FAILED)
    return True  # `Open` on an existing incident is a no-op; an acknowledgement is accepted at any time
