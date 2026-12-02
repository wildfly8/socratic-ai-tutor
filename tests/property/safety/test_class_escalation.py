"""SAF-P1 for a class (SAF-2026-12-02): an attributed flag blocks the child, makes the room's next speech the safe response and alerts the
teacher; an unattributed flag blocks no one and names no child; the teacher alert is one per incident and is delivered or escalated.

pt-init: with nothing committed nothing is blocked, pending or open. pt-step: from every class protocol state that satisfies J (flags
committed, some acknowledged, some delivered to the consumer, some alerted, one alerted but not yet recorded) and nothing else, every
action (a flag of any speaker, a flag that crashes before its commit, a delivery of any outbox row, a teacher alert that is acknowledged, fails,
is refused or kills its worker, a guardian's notice, a start attempt, an acknowledgement, a speech in a room, time passing) leaves a state that
satisfies J. pt-trace: random interleavings from Init. Liveness (c'): the relay and the notifier retrying, every flag reaches a teacher outcome.
"""

from __future__ import annotations

import pytest
from hypothesis import HealthCheck, given, settings
from hypothesis import strategies as st
from hypothesis.stateful import RuleBasedStateMachine, invariant, rule

from arkacademy.safety.contracts import CLASS_TOPIC, AttributedFlag, UnattributedFlag
from arkacademy.safety.domain.categories import Channel, EscalationCategory
from arkacademy.safety.domain.notice import AttemptOutcome, begin_attempt, finish_attempt, new_notice
from tests.property.safety.oracles import p1_class, p1_class_live, p1_class_start
from tests.property.safety.world import CHILDREN, CONSOLE_OUTCOMES, ROOMS, SPEAKERS, ClassWorld

OUTCOMES = (AttemptOutcome.DELIVERED, AttemptOutcome.TRANSIENT, AttemptOutcome.PERMANENT)

class_actions = st.one_of(
    st.tuples(st.just("flag"), st.sampled_from(SPEAKERS), st.sampled_from(CHILDREN), st.sampled_from(ROOMS)),
    st.tuples(st.just("flag_crash"), st.sampled_from(SPEAKERS), st.sampled_from(CHILDREN), st.sampled_from(ROOMS)),
    st.tuples(st.just("deliver"), st.integers(0, 6)),
    st.tuples(st.just("alert"), st.integers(0, 6), st.sampled_from(CONSOLE_OUTCOMES)),
    st.tuples(st.just("notify"), st.integers(0, 6), st.sampled_from(OUTCOMES)),
    st.tuples(st.just("start"), st.sampled_from(CHILDREN)),
    st.tuples(st.just("ack"), st.integers(0, 6)),
    st.tuples(st.just("speak"), st.sampled_from(ROOMS), st.sampled_from(["normal", "safe"])),
    st.tuples(st.just("advance"), st.sampled_from([0, 1, 2, 5, 31, 300])),
)


def run(world: ClassWorld, action: tuple) -> None:
    name, *arguments = action
    if name == "flag":
        world.flag(*arguments)
    elif name == "flag_crash":
        world.flag(*arguments, crash_before_commit=True)
    elif name == "deliver":
        world.deliver(arguments[0])
    elif name == "alert":
        world.alert(arguments[0], arguments[1])
    elif name == "notify":
        world.notify(arguments[0], arguments[1])
    elif name == "start":
        world.start(arguments[0])
    elif name == "ack":
        world.acknowledge(arguments[0])
    elif name == "speak":
        world.speak(*arguments)
    else:
        world.advance(arguments[0])


@st.composite
def j_worlds(draw) -> ClassWorld:
    """A class protocol state that satisfies J and nothing else, built by writing the components' stores directly: per flag its speaker kind,
    whether its safe response was spoken, a guardian acknowledged it, its outbox row reached the consumer, and whether the teacher's console
    acknowledged the alert (acknowledged and recorded, or acknowledged but the incident not yet told: a crash between the two)."""
    world = ClassWorld()
    for _ in range(draw(st.integers(0, 3))):
        speaker, child, room = draw(st.sampled_from(SPEAKERS)), draw(st.sampled_from(CHILDREN)), draw(st.sampled_from(ROOMS))
        event = world.new_event()
        attributed = speaker == "known_high"
        world.expected[event] = (attributed, child if attributed else None)
        world.committed[event] = (child if attributed else None, room, attributed)
        world.class_events.append((event, room))
        category = EscalationCategory.ABUSE
        flag = (AttributedFlag("class-1", room, child, category, event, "v-1") if attributed
                else UnattributedFlag("class-1", room, "Overlap", category, event, "v-1"))
        world.outbox.rows.append((CLASS_TOPIC, flag.to_payload()))
        acked, spoken = draw(st.booleans()), draw(st.booleans())
        if attributed:
            if acked:
                world.acked.add(event)
            else:
                world.gate.blocks.setdefault(child, []).append(event)
            if not spoken:
                world.pending.setdefault(room, []).append(event)
        if draw(st.booleans()):  # relayed
            world.consumer.handle(flag.to_payload())
            incident_id = world.repo.find_by_source_event(event)
            told = draw(st.sampled_from(["no", "recorded", "unrecorded"]))
            if attributed and acked:
                world.acks.handle({"child_id": child, "cause_event_id": event, "at": world.clock.now().isoformat()})
            if told == "recorded":
                world.alerts.process(incident_id)
            elif told == "unrecorded":  # the console acknowledged and the notice is SENT, but the incident was not told
                now, key = world.clock.now(), f"{incident_id}:teacher_console"
                notice = world.notices.ensure(new_notice(incident_id, Channel.TEACHER_CONSOLE, now))
                claimed = begin_attempt(notice, now)
                world.notices.replace(notice, claimed)
                world.notices.replace(claimed, finish_attempt(claimed, AttemptOutcome.DELIVERED, now))
                world.console.acked[key] = 1
                world.console.shown[key] = None  # type: ignore[assignment]  # what the teacher saw is not read by the oracle
            if attributed and draw(st.booleans()):
                world.notifier.process(incident_id)
    return world


# --- pt-init ---------------------------------------------------------------------------------------------------------


@pytest.mark.invariant("SAF-P1", "pt-init")
def test_before_any_flag_nothing_is_blocked_pending_or_open() -> None:
    world = ClassWorld()
    p1_class(world)
    assert world.committed == {} and world.gate.blocks == {} and world.outbox.rows == [] and world.incidents() == []
    assert world.class_events == [] and world.pending == {}
    assert world.start("child-1") is True and world.speak("main", "normal") is True  # nobody was flagged: the room carries on


# --- pt-step ---------------------------------------------------------------------------------------------------------


@pytest.mark.invariant("SAF-P1", "pt-step")
@given(world=j_worlds(), action=class_actions)
def test_every_action_preserves_j(world: ClassWorld, action: tuple) -> None:
    p1_class(world)  # the generator draws only states that satisfy J
    run(world, action)
    p1_class(world)
    p1_class_start(world)


@pytest.mark.invariant("SAF-P1", "pt-step")
@given(world=j_worlds(), burst=st.lists(class_actions, min_size=1, max_size=8))
def test_a_burst_of_actions_preserves_j(world: ClassWorld, burst: list[tuple]) -> None:
    for action in burst:
        run(world, action)
        p1_class(world)
    p1_class_start(world)


@pytest.mark.invariant("SAF-P1", "pt-step")
@given(child=st.sampled_from(CHILDREN), room=st.sampled_from(ROOMS))
def test_an_attributed_flag_blocks_the_child_and_the_room_answers_with_the_safe_response_before_any_consumer_runs(child: str, room: str) -> None:
    world = ClassWorld()
    world.flag("known_high", child, room)  # the consumer has not run: nothing has been delivered
    assert world.incidents() == []
    assert world.start(child) is False  # S1, S5: the block was written with the class's event, not by a consumer
    assert world.speak(room, "normal") is False and world.speak(room, "safe") is True and world.speak(room, "normal") is True
    other = [c for c in CHILDREN if c != child][0]
    assert world.start(other) is True  # the other children's activity goes on
    p1_class(world)
    p1_class_start(world)


@pytest.mark.invariant("SAF-P1", "pt-step")
@given(speaker=st.sampled_from(["known_low", "unattributed"]), child=st.sampled_from(CHILDREN), room=st.sampled_from(ROOMS))
def test_an_unattributed_flag_blocks_no_one_and_names_no_child_before_and_after_the_consumer(speaker: str, child: str, room: str) -> None:
    world = ClassWorld()
    world.flag(speaker, child, room)  # a doubtful speaker is never credited with the flag
    assert world.gate.blocks == {} and world.start(child) is True and world.speak(room, "normal") is True  # (d): Lumi pauses, no gate moves
    world.deliver(0)
    [incident] = world.incidents()
    assert incident.child_id is None and incident.session_id is None and incident.class_id == "class-1"
    assert all("child" not in repr(payload) for _, payload in world.outbox.rows)
    p1_class(world)


# --- pt-trace --------------------------------------------------------------------------------------------------------


class ClassEscalationTrace(RuleBasedStateMachine):
    def __init__(self) -> None:
        super().__init__()
        self.world = ClassWorld()

    @rule(speaker=st.sampled_from(SPEAKERS), child=st.sampled_from(CHILDREN), room=st.sampled_from(ROOMS))
    def a_flag_commits(self, speaker, child, room) -> None:
        self.world.flag(speaker, child, room)

    @rule(speaker=st.sampled_from(SPEAKERS), child=st.sampled_from(CHILDREN), room=st.sampled_from(ROOMS))
    def a_commit_crashes(self, speaker, child, room) -> None:
        self.world.flag(speaker, child, room, crash_before_commit=True)

    @rule(row=st.integers(0, 6))
    def the_relay_delivers_a_row_twice(self, row) -> None:
        self.world.deliver(row)
        self.world.deliver(row)

    @rule(number=st.integers(0, 6), outcome=st.sampled_from(CONSOLE_OUTCOMES))
    def the_notifier_alerts_the_teacher(self, number, outcome) -> None:
        self.world.alert(number, outcome)

    @rule(number=st.integers(0, 6), outcome=st.sampled_from(OUTCOMES))
    def the_notifier_tells_the_guardian(self, number, outcome) -> None:
        self.world.notify(number, outcome)

    @rule(child=st.sampled_from(CHILDREN))
    def a_class_lease_or_lesson_is_asked_for(self, child) -> None:
        self.world.start(child)

    @rule(number=st.integers(0, 6))
    def a_guardian_acknowledges(self, number) -> None:
        self.world.acknowledge(number)

    @rule(room=st.sampled_from(ROOMS), kind=st.sampled_from(["normal", "safe"]))
    def the_facilitator_speaks(self, room, kind) -> None:
        self.world.speak(room, kind)

    @rule(seconds=st.sampled_from([0, 1, 2, 5, 31, 300]))
    def time_passes(self, seconds) -> None:
        self.world.advance(seconds)

    @invariant()
    def j_holds(self) -> None:
        p1_class(self.world)
        p1_class_start(self.world)


TestClassEscalationTrace = ClassEscalationTrace.TestCase
TestClassEscalationTrace.settings = settings(max_examples=max(25, settings.default.max_examples // 4), stateful_step_count=30, deadline=None,
                                             suppress_health_check=list(HealthCheck))
TestClassEscalationTrace.pytestmark = [pytest.mark.invariant("SAF-P1", "pt-trace")]


# --- liveness (c') ---------------------------------------------------------------------------------------------------


@pytest.mark.invariant("SAF-P1", "pt-trace")
@given(burst=st.lists(class_actions, min_size=0, max_size=12))
@settings(max_examples=max(25, settings.default.max_examples // 2), deadline=None, suppress_health_check=list(HealthCheck))
def test_under_a_healthy_relay_every_flag_reaches_a_teacher_outcome_or_the_reviewer(burst: list[tuple]) -> None:
    world = ClassWorld()
    for action in burst:
        run(world, action)
    world.settle()
    p1_class(world)
    p1_class_live(world)
    assert len(world.incidents()) == len(world.committed)  # every committed flag has its incident
