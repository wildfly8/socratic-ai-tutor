"""A class run through the application layer over the in-memory reference and the fakes of the neighbours (specs/011-facilitation T045):
the store, the committer, the gateway with its hash check, a clock, and one `RoomRunner` per room. Everything is synthetic."""

from __future__ import annotations

from dataclasses import dataclass, field

from arkacademy.facilitation.adapters.memory import InMemoryClassStore, MemoryCheckpoints
from arkacademy.facilitation.application import ids
from arkacademy.facilitation.application.committer import ClassCommitter
from arkacademy.facilitation.application.runner import RoomObservation, RoomRunner
from arkacademy.facilitation.domain import AcknowledgeTeacher, AdmitChild, Known, OpenClass, StartClass
from arkacademy.facilitation.domain.values import AttributionSource, SpeakerKind
from arkacademy.facilitation.testing import FakeClock, FakeRoomGateway, RecordingAlerts, ScriptedGuard, ScriptedInput
from arkacademy.shared.childdata import Nickname
from tests.property.facilitation.factories import CLASS, PLAN_REF, TEACHER, facets, make_plan

PLAN = make_plan()


@dataclass
class World:
    children: int = 3
    store: InMemoryClassStore = field(default_factory=InMemoryClassStore)
    gateway: FakeRoomGateway = field(default_factory=FakeRoomGateway)
    clock: FakeClock = field(default_factory=FakeClock)
    alerts: RecordingAlerts = field(default_factory=RecordingAlerts)
    checkpoints: MemoryCheckpoints = field(default_factory=MemoryCheckpoints)
    guard: ScriptedGuard = field(default_factory=ScriptedGuard)
    room_input: ScriptedInput = field(default_factory=ScriptedInput)
    n: int = 0

    def __post_init__(self) -> None:
        self.committer = ClassCommitter(self.store, self.alerts)
        self.committer.apply(CLASS, OpenClass("open", 1, self.clock.now(), CLASS, PLAN_REF, PLAN, (TEACHER,)))
        self.committer.apply(CLASS, AcknowledgeTeacher(ids.command_id(CLASS, "ack", "0"), 1, self.clock.now(), TEACHER))
        for i in range(1, self.children + 1):
            self.committer.apply(CLASS, AdmitChild(ids.command_id(CLASS, "admit", f"c{i}"), 1, self.clock.now(), f"c{i}", "main",
                                                   Nickname(f"Kid{i}"), facets(), 1))
        self.committer.apply(CLASS, StartClass(ids.command_id(CLASS, "start", "0"), 1, self.clock.now()))

    def runner(self, room: str = "main", **kw: object) -> RoomRunner:
        return RoomRunner(CLASS, room, self.store, self.committer, self.gateway, self.clock, self.checkpoints, guard=self.guard,
                          room_input=self.room_input, **kw)  # type: ignore[arg-type]

    @property
    def s(self):  # type: ignore[no-untyped-def]
        state = self.store.load(CLASS)
        assert state is not None
        return state

    def says(self, who: str, utterance: str, text: str = "apple", conf: float = 0.95) -> RoomObservation:
        return RoomObservation("main", utterance, Known(who, AttributionSource.TRACK, conf), SpeakerKind.CHILD, 800, text)
