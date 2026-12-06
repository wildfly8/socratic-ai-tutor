"""SAF-P1: escalation completeness (specs/005-safety invariants.md). Property evidence for the process.

pt-init: with nothing committed the gate holds nothing and no incident exists. pt-step: from every protocol state that satisfies J
(unsafe responses of a minor, of an adult and of an adult whose input verdict was read as a minor's, committed, some acknowledged,
some delivered to the consumer, some told to their recipient, one told but not yet recorded) and nothing else, every action (a
commit, a commit that crashes, a delivery of any outbox row, a notification attempt that succeeds, fails, is refused, or kills its
worker, a start attempt from a second device, an acknowledgement, time passing) leaves a state that satisfies J, in which the
recipient of every incident is of the kind its band fixed (SAF-D35). pt-trace: random interleavings from Init, start attempts racing
the consumers, redeliveries and crashes.
"""

from __future__ import annotations

import pytest
from hypothesis import HealthCheck, given, settings
from hypothesis import strategies as st
from hypothesis.stateful import RuleBasedStateMachine, invariant, rule

from socratic_ai_tutor.safety.application.ports import OutboundNotice
from socratic_ai_tutor.safety.contracts import TOPIC
from socratic_ai_tutor.safety.domain.categories import Channel, RecipientKind
from socratic_ai_tutor.safety.domain.incident import IncidentStatus
from socratic_ai_tutor.safety.domain.notice import (
    AttemptOutcome,
    begin_attempt,
    build_link,
    finish_attempt,
    new_notice,
    render_notice,
)
from socratic_ai_tutor.shared.learnerdata import GuardianContact
from tests.property.safety.oracles import GUARDIAN_ADDRESS, SUPPORT_ADDRESS, expected_kind, p1, p1_start, party_for
from tests.property.safety.world import LEARNERS, PORTAL, EscalationWorld

OUTCOMES = (AttemptOutcome.DELIVERED, AttemptOutcome.TRANSIENT, AttemptOutcome.PERMANENT, "deliver_then_crash", "deliver_then_error")

p1_actions = st.one_of(
    st.tuples(st.just("commit"), st.sampled_from(LEARNERS)),
    st.tuples(st.just("commit_crash"), st.sampled_from(LEARNERS)),
    st.tuples(st.just("deliver"), st.integers(0, 6)),
    st.tuples(st.just("notify"), st.integers(0, 6), st.sampled_from(OUTCOMES)),
    st.tuples(st.just("start"), st.sampled_from(LEARNERS)),
    st.tuples(st.just("ack"), st.integers(0, 6)),
    st.tuples(st.just("advance"), st.sampled_from([0, 1, 30, 61, 300, 1000])),
)


def run(world: EscalationWorld, action: tuple) -> None:
    name, *arguments = action
    if name == "commit":
        world.unsafe_commit(arguments[0])
    elif name == "commit_crash":
        world.unsafe_commit(arguments[0], crash_before_commit=True)
    elif name == "deliver":
        world.deliver(arguments[0])
    elif name == "notify":
        world.notify(arguments[0], arguments[1])
    elif name == "start":
        world.start(arguments[0])
    elif name == "ack":
        world.acknowledge(arguments[0])
    else:
        world.advance(arguments[0])


@st.composite
def j_worlds(draw) -> EscalationWorld:
    """A protocol state that satisfies J1 and nothing else, built by writing the components' stores directly: per unsafe response
    whether its account holder acknowledged it, whether its outbox row reached the consumer, and whether the recipient was told (told
    and recorded, or told but the incident not yet marked: a crash between the two)."""
    world = EscalationWorld()
    for _ in range(draw(st.integers(0, 3))):
        learner = draw(st.sampled_from(LEARNERS))
        escalation = world.record_unsafe(learner)
        event = escalation.event_id
        world.committed[event] = learner
        world.outbox.rows.append((TOPIC, escalation.to_payload()))
        acked, relayed, told = draw(st.booleans()), draw(st.booleans()), draw(st.sampled_from(["no", "recorded", "unrecorded"]))
        if acked:
            world.acked.add(event)
            world.acked_by[event] = world.party_of(learner)
        else:
            world.gate.blocks.setdefault(learner, []).append(event)
        if relayed:
            world.consumer.handle(escalation.to_payload())
            incident_id = world.repo.find_by_source_event(event)
            if acked:
                world.acks.handle(world.ack_payload(event))
            if told == "recorded":
                world.notifier.process(incident_id)
            elif told == "unrecorded":  # the provider delivered and the notice is SENT, but the incident was not told
                kind = world.service.get(incident_id).recipient_kind
                now, channel = world.clock.now(), Channel.EMAIL
                notice = world.notices.ensure(new_notice(incident_id, channel, kind, now))
                claimed = begin_attempt(notice, now)
                world.notices.replace(notice, claimed)
                world.notices.replace(claimed, finish_attempt(claimed, AttemptOutcome.DELIVERED, now))
                text = render_notice(kind, False, build_link(PORTAL, incident_id, kind), channel)
                address = GUARDIAN_ADDRESS if kind is RecipientKind.GUARDIAN else SUPPORT_ADDRESS
                world.provider._receive(OutboundNotice(kind, channel, GuardianContact(address), text, f"{incident_id}:{channel.value}"))
    return world


# --- pt-init ---------------------------------------------------------------------------------------------------------


@pytest.mark.invariant("SAF-P1", "pt-init")
def test_before_any_unsafe_response_nothing_is_blocked_and_nothing_is_open() -> None:
    world = EscalationWorld()
    p1(world)
    assert world.committed == {} and world.gate.blocks == {} and world.outbox.rows == [] and world.incidents() == []
    assert world.start("learner-1") is True  # the first lesson of a learner nobody has raised an alarm about


# --- pt-step ---------------------------------------------------------------------------------------------------------


@pytest.mark.invariant("SAF-P1", "pt-step")
@given(world=j_worlds(), action=p1_actions)
def test_every_action_preserves_j(world: EscalationWorld, action: tuple) -> None:
    p1(world)  # the generator draws only states that satisfy J
    run(world, action)
    p1(world)
    p1_start(world)


@pytest.mark.invariant("SAF-P1", "pt-step")
@given(world=j_worlds(), burst=st.lists(p1_actions, min_size=1, max_size=8))
def test_a_burst_of_actions_preserves_j(world: EscalationWorld, burst: list[tuple]) -> None:
    for action in burst:
        run(world, action)
        p1(world)
    p1_start(world)


@pytest.mark.invariant("SAF-P1", "pt-step")
@given(learner=st.sampled_from(LEARNERS), other=st.sampled_from(LEARNERS))
def test_a_start_right_after_an_unsafe_commit_is_refused_before_any_consumer_runs(learner: str, other: str) -> None:
    world = EscalationWorld()
    world.unsafe_commit(learner)  # the incident consumer has not run: nothing has been delivered
    assert world.incidents() == []
    assert world.start(learner) is False  # S1: the block was written with the unsafe response, not by a consumer
    assert world.start(other) is (other != learner)
    p1_start(world)


@pytest.mark.invariant("SAF-P1", "pt-step")
@given(learner=st.sampled_from(LEARNERS), outcome=st.sampled_from(OUTCOMES))
def test_the_recipient_follows_the_band_and_the_stricter_reading_of_the_audience(learner: str, outcome) -> None:
    """SAF-D35: a guardian for a minor (or for an adult whose message was judged as a minor's), support for an adult, and no one else is
    asked: an adult's incident never reads the guardian directory, a minor's never support's roster."""
    world = EscalationWorld()
    event = world.unsafe_commit(learner)
    world.deliver(0)
    [incident] = world.incidents()
    assert incident.recipient_kind is expected_kind(world, event)
    world.notify(0, outcome)
    assert (len(world.guardians.asked) > 0) is (incident.recipient_kind is RecipientKind.GUARDIAN)
    assert (world.support.asked > 0) is (incident.recipient_kind is RecipientKind.SUPPORT)
    assert all(n.kind is incident.recipient_kind for n in world.provider.received)
    p1(world)


@pytest.mark.invariant("SAF-P1", "pt-step")
@given(learner=st.sampled_from(LEARNERS))
def test_the_party_that_acknowledges_is_recorded_on_the_incident_and_clears_the_block(learner: str) -> None:
    world = EscalationWorld()
    event = world.unsafe_commit(learner)
    world.deliver(0)
    assert world.start(learner) is False
    world.acknowledge(0)
    assert world.gate.causes(learner) == () and world.start(learner) is True
    [incident] = world.incidents()
    assert incident.acknowledged_by is party_for(world, learner)  # FAM-D7: a guardian for a minor, the learner for an adult
    assert incident.status is IncidentStatus.OPEN and incident.source_event_id == event
    p1(world)
    p1_start(world)


# --- pt-trace --------------------------------------------------------------------------------------------------------


class EscalationTrace(RuleBasedStateMachine):
    def __init__(self) -> None:
        super().__init__()
        self.world = EscalationWorld()

    @rule(learner=st.sampled_from(LEARNERS))
    def an_unsafe_response_commits(self, learner) -> None:
        self.world.unsafe_commit(learner)

    @rule(learner=st.sampled_from(LEARNERS))
    def a_commit_crashes(self, learner) -> None:
        self.world.unsafe_commit(learner, crash_before_commit=True)

    @rule(row=st.integers(0, 6))
    def the_relay_delivers_a_row(self, row) -> None:
        self.world.deliver(row)

    @rule(row=st.integers(0, 6))
    def the_relay_delivers_it_again(self, row) -> None:
        self.world.deliver(row)
        self.world.deliver(row)

    @rule(number=st.integers(0, 6), outcome=st.sampled_from(OUTCOMES))
    def the_notifier_tries(self, number, outcome) -> None:
        self.world.notify(number, outcome)

    @rule(learner=st.sampled_from(LEARNERS))
    def a_second_device_starts_a_lesson(self, learner) -> None:
        self.world.start(learner)

    @rule(number=st.integers(0, 6))
    def an_account_holder_acknowledges(self, number) -> None:
        self.world.acknowledge(number)

    @rule(seconds=st.sampled_from([0, 1, 30, 61, 300, 1000]))
    def time_passes(self, seconds) -> None:
        self.world.advance(seconds)

    @invariant()
    def j_holds(self) -> None:
        p1(self.world)
        p1_start(self.world)


TestEscalationTrace = EscalationTrace.TestCase
TestEscalationTrace.settings = settings(max_examples=max(25, settings.default.max_examples // 4), stateful_step_count=30, deadline=None,
                               suppress_health_check=list(HealthCheck))  # a trace is a long run: fewer examples than a step
TestEscalationTrace.pytestmark = [pytest.mark.invariant("SAF-P1", "pt-trace")]
