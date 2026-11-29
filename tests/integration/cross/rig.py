"""The contexts that are swapped by now (INTEGRATION 1), wired to one real child gate of `004-family`, for the scenarios that cross
them: the family context's gate, consent flow and purge job (in memory or on PostgreSQL), the progress consumer and its store, the
vision route with its gate reader and the Nuance adapter over a fake transport, and `005-safety`'s escalation commit. What is not
swapped stays out: voice, and `001-tutoring`, whose lesson is only a lease taken through the gate here. A guardian with consent for
`core` and `vision` and two children (the second is the sibling whose data must be left alone). Synthetic data only: invented ids, no
frame, no recording, no network, no real child."""

from __future__ import annotations

import asyncio
import itertools
import threading
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any

from arkacademy.family.application.consent import ConsentDone, ConsentPolicy
from arkacademy.family.contracts import RegistryRow
from arkacademy.progress.adapters.family import FamilyGate, ProgressPurgeTarget
from arkacademy.progress.adapters.memory import InMemoryProgressStore
from arkacademy.progress.application.consumer import DeliveryResult, EvidenceConsumer
from arkacademy.progress.domain.evidence import Evidence, LessonFact
from arkacademy.progress.domain.progress import LearnerProgress
from arkacademy.safety.application.notifier import EscalationCommit
from arkacademy.safety.contracts import Escalation
from arkacademy.safety.domain.categories import EscalationCategory as E
from arkacademy.shared.scope import GuardianScope
from arkacademy.vision.adapters.family_gate import FamilyGateReader
from arkacademy.vision.adapters.nuance import ENTRY, nuance_adapter
from arkacademy.vision.application.route import VisionRoute
from arkacademy.vision.domain.session import VisionSession
from tests.fixtures.family.world import World, registry_rows
from tests.integration.progress.harness import KST, closed_row, evidence_row
from tests.integration.progress.pg_world import PgWorld
from tests.integration.vision.rig import WORDS, FakeCamera, FakeClock, synthetic_frame

CORE_AND_VISION = frozenset({"core", "vision"})
ANSWER = {"partner": "nuance", "model_version": "m-1", "frame_time": 0.0, "detections": [{"name": "face", "score": 0.9}]}


class Staged:
    """An outbox whose rows exist only once the transaction that wrote them has committed (`Tx.after_commit`)."""

    def __init__(self) -> None:
        self.rows: list[tuple[str, dict[str, Any]]] = []

    def add(self, tx: Any, topic: str, payload: Any) -> None:
        tx.after_commit(lambda seq: self.rows.append((topic, dict(payload))))


@dataclass
class Stack:
    backend: str
    family: World
    guardian: GuardianScope
    children: list[str]
    store: Any  # the progress store: in memory, or `PgProgressStore` as the application role
    consumer: EvidenceConsumer
    gate: FamilyGate
    purge_target: ProgressPurgeTarget
    route: VisionRoute
    clock: FakeClock
    camera: FakeCamera
    sent: list[bytes]
    outbox: Staged
    escalation: EscalationCommit
    lesson_epoch: list[int] = field(default_factory=lambda: [1])  # what `001` says the connection's lesson epoch is
    hold: list[asyncio.Event | None] = field(default_factory=lambda: [None])  # a transport that waits for it: a call in flight
    in_call: Any = None  # a threading.Event set when a frame is with the partner
    _close: Callable[[], None] = lambda: None
    _pg: PgWorld | None = None

    @property
    def child(self) -> str:
        return self.children[0]

    @property
    def sibling(self) -> str:
        return self.children[1]

    def consent(self, scopes: frozenset[str] = CORE_AND_VISION, *, evidence: str = "form-synthetic-1") -> Any:
        """A consent request that shows the guardian everything the scopes need (the registry's `required`)."""
        return self.family.request(scopes, disclosure=self.family.consent.offer(scopes).required, evidence=evidence)

    async def deliver(self, *records: Evidence | LessonFact, child: str | None = None) -> list[DeliveryResult]:
        who = child or self.child
        return [await self.consumer.handle(closed_row(r, learner=who) if isinstance(r, LessonFact) else evidence_row(r, learner=who))
                for r in records]

    async def progress_of(self, child: str | None = None) -> LearnerProgress:
        async with self.store.begin(child or self.child, read_only=True) as tx:
            return await tx.load()

    def unsafe_response(self, event_id: str, child: str | None = None) -> None:
        """`001`'s commit of an unsafe response, as far as safety's part of it goes: the block and the row, in one transaction."""
        who = child or self.child
        with self.family.begin(30, who) as tx:
            self.escalation.record(tx, Escalation(f"sess-{event_id}", who, event_id, f"v-{event_id}", E.ABUSE))

    async def open_camera(self, frames: int = 3) -> None:
        """The client obeys `camera_on` and sends frames."""
        await self.route.open_camera()
        for number in range(frames):
            await self.clock.advance(0.1)
            await self.route.on_frame(synthetic_frame(number))

    def close(self) -> None:
        self._close()


def build(backend: str, pg_database: Any = None) -> Stack:
    rows = (*registry_rows(), RegistryRow(ENTRY, frozenset({"vision"})))  # the registry lists the partner the adapter is built for
    options = {"rows": rows, "policy": ConsentPolicy(vision_gate_open=True)}  # the family's own switch, in a test world
    pg: PgWorld | None = None
    if backend == "pg":
        pg = PgWorld(pg_database, app_role=True, audit_role=True, family_options=options)
        asyncio.run(pg.setup(grant=False))
        world, store, consumer, gate = pg.family, pg.store, pg.consumer, pg.gate
    else:
        world = World(**options)
        gate = FamilyGate(world.gates, lambda who: world.begin(30, who))
        store = InMemoryProgressStore(gate)
        consumer = EvidenceConsumer(store, KST)
    guardian, children = world.family(children=2)
    for child in children:
        done = world.consent.grant(guardian, child, world.request(CORE_AND_VISION, disclosure=world.consent.offer(CORE_AND_VISION).required))
        assert done == ConsentDone(child, 1, "granted"), done
    clock, camera, sent, outbox = FakeClock(), FakeCamera(), [], Staged()
    stack = Stack(backend, world, guardian, children, store, consumer, gate, ProgressPurgeTarget(consumer), None,  # type: ignore[arg-type]
                  clock, camera, sent, outbox, EscalationCommit(world.gates, outbox))
    stack.in_call = threading.Event()

    async def transport(data: bytes) -> dict[str, Any]:
        sent.append(data)
        stack.in_call.set()
        if stack.hold[0] is not None:
            await stack.hold[0].wait()
        return ANSWER

    reader = FamilyGateReader(world.gates, lambda who: world.begin(30, who), children[0], gate_open=lambda: True,
                              lesson_epoch=lambda: stack.lesson_epoch[0])
    numbers = itertools.count(1)
    stack.route = VisionRoute(VisionSession(1, WORDS), gate=reader, partner=nuance_adapter(transport, endpoints=ENTRY.endpoints, region=ENTRY.region),
                              camera=camera, clock=clock, new_frame_id=lambda: f"frame-{next(numbers)}")
    stack._pg = pg
    stack._close = pg.close if pg is not None else (lambda: None)
    return stack
