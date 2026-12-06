"""The deletion manifest of every context that has a target, wired to one stack's real learner gate (specs/004-family T110, FR-FAM-7,
FAM-D10, SC-FAM-2): `progress` and `audio` (the stack's own), `tutoring` (one `MemoryStore` under a `TutoringWorld` per learner),
`vision` (a live route of the learner), `tutoring_cp` (the real `ThreadsPurgeTarget` over a purger that records its calls: the library's tables
are PostgreSQL's, tests/integration/platform/test_checkpoint_purge_pg.py) and the two
that have no in-memory reference here: `outcomes` (its own target is tested with its store in tests/integration/outcomes) and `safety`
(its target belongs to the safety context and is pending: `PENDING`), each a recording stand-in. The job is `family.PurgeService` with
the default expected set, so that a deletion completes only when all the schemas have a target that succeeded. Synthetic data only."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from socratic_ai_tutor.family.application.purge import PurgeService
from socratic_ai_tutor.family.contracts import GateDeletionReader
from socratic_ai_tutor.tutoring.adapters.memory import MemoryStore
from socratic_ai_tutor.tutoring.adapters.purge import TutoringPurgeTarget, payload_names
from socratic_ai_tutor.tutoring.adapters.thread_purge import ThreadsPurgeTarget
from socratic_ai_tutor.tutoring.testing.world import TutoringWorld
from socratic_ai_tutor.vision.adapters.purge import VisionPurgeTarget
from tests.fixtures.family.world import RecordingTarget
from tests.integration.cross.rig import Stack
from tests.property.tutoring.factories import validity_plan

PENDING = {"safety": "005-safety: the purge target of `safety.incidents` and `safety.notifications` is the safety context's own"}


@dataclass
class RecordingThreads:
    """A `LearnerRowsPurger` for `tutoring_cp` that records whom it was asked to purge: the library's tables have no in-memory reference."""

    purged: list[str] = field(default_factory=list)

    def purge_learner(self, learner_id: str) -> int:
        self.purged.append(learner_id)
        return 0


@dataclass
class Manifest:
    stack: Stack
    tutoring: MemoryStore = field(default_factory=MemoryStore)
    threads: RecordingThreads = field(default_factory=RecordingThreads)
    outcomes: RecordingTarget = field(default_factory=lambda: RecordingTarget("outcomes"))
    safety: RecordingTarget = field(default_factory=lambda: RecordingTarget("safety"))
    routes: dict[str, list[Any]] = field(default_factory=dict)

    def __post_init__(self) -> None:
        world = self.stack.family
        self.gate = GateDeletionReader(world.gates, lambda learner: world.begin(30, learner))

    def populate(self) -> None:
        """Both learners have a lesson (events, index, outbox) in the one store."""
        for number, learner in enumerate(self.stack.learners, start=1):
            world = TutoringWorld(validity_plan(), session_id=f"session-synthetic-{number}", learner_id=learner, store=self.tutoring,
                                  event_prefix=f"event-{number}")
            assert world.start().ok

    def held(self, learner: str) -> dict[str, int]:
        """What the in-memory contexts hold that names the learner, by manifest key."""
        tutoring = sum(1 for row in self.tutoring.index_rows() if row.learner_id == learner) + sum(
            1 for r in self.tutoring.outbox if payload_names(r.payload, learner))
        return {"tutoring": tutoring}

    def targets(self, *extra: Any) -> list[Any]:
        stack = self.stack
        return [stack.purge_target, stack.audio_purge_target, self.outcomes, self.safety, *extra,
                TutoringPurgeTarget(self.gate, self.tutoring), ThreadsPurgeTarget(self.gate, self.threads),
                VisionPurgeTarget(self.gate, lambda learner: self.routes.get(learner, ()))]

    def job(self, *extra: Any) -> PurgeService:
        world = self.stack.family
        return PurgeService(world.db, world.gates, world.households, world.purges, self.targets(*extra), world.clock)
