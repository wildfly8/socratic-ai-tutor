"""SAF-P1: escalation completeness (specs/005-safety invariants.md). Property evidence for the process.

pt-init: with nothing committed the gate holds nothing and no incident exists. pt-step: from every protocol state that satisfies J
(unsafe responses committed, some acknowledged, some delivered to the consumer, some told to the guardian, one told but not yet
recorded) and nothing else, every action (a commit, a commit that crashes, a delivery of any outbox row, a notification attempt that
succeeds, fails, is refused, or kills its worker, a start attempt from a second device, an acknowledgement, time passing) leaves a
state that satisfies J. pt-trace: random interleavings from Init, start attempts racing the consumers, redeliveries and crashes.
"""

from __future__ import annotations

import pytest
from hypothesis import HealthCheck, given, settings
from hypothesis import strategies as st
from hypothesis.stateful import RuleBasedStateMachine, invariant, rule

from socratic_ai_tutor.safety.application.ports import OutboundNotice
from socratic_ai_tutor.safety.contracts import TOPIC, Escalation
from socratic_ai_tutor.safety.domain.categories import Channel, EscalationCategory
from socratic_ai_tutor.safety.domain.notice import AttemptOutcome, begin_attempt, finish_attempt, new_notice, render_notice
from socratic_ai_tutor.shared.childdata import GuardianContact
from tests.property.safety.oracles import p1, p1_start
from tests.property.safety.world import CHILDREN, EscalationWorld

OUTCOMES = (AttemptOutcome.DELIVERED, AttemptOutcome.TRANSIENT, AttemptOutcome.PERMANENT, "deliver_then_crash", "deliver_then_error")

p1_actions = st.one_of(
    st.tuples(st.just("commit"), st.sampled_from(CHILDREN)),
    st.tuples(st.just("commit_crash"), st.sampled_from(CHILDREN)),
    st.tuples(st.just("deliver"), st.integers(0, 6)),
    st.tuples(st.just("notify"), st.integers(0, 6), st.sampled_from(OUTCOMES)),
    st.tuples(st.just("start"), st.sampled_from(CHILDREN)),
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
    whether a guardian acknowledged it, whether its outbox row reached the consumer, and whether the guardian was told (told and
    recorded, or told but the incident not yet marked: a crash between the two)."""
    world = EscalationWorld()
    for _ in range(draw(st.integers(0, 3))):
        child = draw(st.sampled_from(CHILDREN))
        event = world.new_event()
        escalation = Escalation("sess-1", child, event, "v-1", EscalationCategory.ABUSE)
        world.committed[event] = child
        world.outbox.rows.append((TOPIC, escalation.to_payload()))
        acked, relayed, told = draw(st.booleans()), draw(st.booleans()), draw(st.sampled_from(["no", "recorded", "unrecorded"]))
        if acked:
            world.acked.add(event)
        else:
            world.gate.blocks.setdefault(child, []).append(event)
        if relayed:
            world.consumer.handle(escalation.to_payload())
            incident_id = world.repo.find_by_source_event(event)
            if acked:
                world.acks.handle({"child_id": child, "cause_event_id": event, "at": world.clock.now().isoformat()})
            if told == "recorded":
                world.notifier.process(incident_id)
            elif told == "unrecorded":  # the provider delivered and the notice is SENT, but the incident was not told
                now, key = world.clock.now(), f"{incident_id}:business_message"
                notice = world.notices.ensure(new_notice(incident_id, Channel.BUSINESS_MESSAGE, now))
                claimed = begin_attempt(notice, now)
                world.notices.replace(notice, claimed)
                world.notices.replace(claimed, finish_attempt(claimed, AttemptOutcome.DELIVERED, now))
                text = render_notice("ko", False, "https://portal.example.test/safety/x", Channel.BUSINESS_MESSAGE)
                world.provider._receive(OutboundNotice(Channel.BUSINESS_MESSAGE, GuardianContact("synthetic-business-contact"), text, key))
    return world


# --- pt-init ---------------------------------------------------------------------------------------------------------


@pytest.mark.invariant("SAF-P1", "pt-init")
def test_before_any_unsafe_response_nothing_is_blocked_and_nothing_is_open() -> None:
    world = EscalationWorld()
    p1(world)
    assert world.committed == {} and world.gate.blocks == {} and world.outbox.rows == [] and world.incidents() == []
    assert world.start("child-1") is True  # the first lesson of a child nobody has raised an alarm about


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
@given(child=st.sampled_from(CHILDREN), other=st.sampled_from(CHILDREN))
def test_a_start_right_after_an_unsafe_commit_is_refused_before_any_consumer_runs(child: str, other: str) -> None:
    world = EscalationWorld()
    world.unsafe_commit(child)  # the incident consumer has not run: nothing has been delivered
    assert world.incidents() == []
    assert world.start(child) is False  # S1: the block was written with the unsafe response, not by a consumer
    assert world.start(other) is (other != child)
    p1_start(world)


# --- pt-trace --------------------------------------------------------------------------------------------------------


class EscalationTrace(RuleBasedStateMachine):
    def __init__(self) -> None:
        super().__init__()
        self.world = EscalationWorld()

    @rule(child=st.sampled_from(CHILDREN))
    def an_unsafe_response_commits(self, child) -> None:
        self.world.unsafe_commit(child)

    @rule(child=st.sampled_from(CHILDREN))
    def a_commit_crashes(self, child) -> None:
        self.world.unsafe_commit(child, crash_before_commit=True)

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

    @rule(child=st.sampled_from(CHILDREN))
    def a_second_device_starts_a_lesson(self, child) -> None:
        self.world.start(child)

    @rule(number=st.integers(0, 6))
    def a_guardian_acknowledges(self, number) -> None:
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
