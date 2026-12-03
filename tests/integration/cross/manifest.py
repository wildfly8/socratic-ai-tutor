"""The deletion manifest of every context that has a target, wired to one stack's real child gate (specs/004-family T110, FR-FAM-7,
FAM-D10, SC-FAM-2): `progress` and `audio` (the stack's own), `tutoring` (`MemoryStore` and `MemoryCheckpoints` under a `TutoringWorld`),
`vision` (a live route of the child) and the two
that have no in-memory reference here: `outcomes` (its own target is tested with its store in tests/integration/outcomes) and `safety`
(its target belongs to the safety context and is pending: `PENDING`), each a recording stand-in. The job is `family.PurgeService` with
the default expected set, so that a deletion completes only when all the schemas have a target that succeeded. Synthetic data only."""

from __future__ import annotations

import asyncio
from dataclasses import dataclass, field
from typing import Any

from socratic_ai_tutor.family.application.purge import PurgeService
from socratic_ai_tutor.family.contracts import GateDeletionReader
from socratic_ai_tutor.shared.scope import LearnerScope
from socratic_ai_tutor.tutoring.adapters.purge import TutoringPurgeTarget, payload_names
from socratic_ai_tutor.tutoring.application.service import Started
from socratic_ai_tutor.tutoring.testing.world import TutoringWorld
from socratic_ai_tutor.vision.adapters.purge import VisionPurgeTarget
from tests.fixtures.family.world import RecordingTarget
from tests.integration.cross.rig import Stack

PENDING = {"safety": "005-safety: the purge target of `safety.incidents` and `safety.notifications` is the safety context's own"}


@dataclass
class Manifest:
    stack: Stack
    tutoring: TutoringWorld = field(default_factory=TutoringWorld)
    outcomes: RecordingTarget = field(default_factory=lambda: RecordingTarget("outcomes"))
    safety: RecordingTarget = field(default_factory=lambda: RecordingTarget("safety"))
    routes: dict[str, list[Any]] = field(default_factory=dict)

    def __post_init__(self) -> None:
        world = self.stack.family
        self.gate = GateDeletionReader(world.gates, lambda child: world.begin(30, child))

    def populate(self) -> None:
        """Both children have a lesson (events, index, outbox, checkpoint)."""
        for number, child in enumerate(self.stack.children, start=1):
            session = f"session-synthetic-{number}"
            assert isinstance(asyncio.run(self.tutoring.start(session, child)), Started)
            self.tutoring.checkpoints.save(LearnerScope(child), session, {"node": "ingest"})  # type: ignore[arg-type]

    def held(self, child: str) -> dict[str, int]:
        """What the in-memory contexts hold that names the child, by manifest key."""
        tutoring = sum(1 for row in self.tutoring.store.index_rows() if row.learner_id == child) + sum(
            1 for r in self.tutoring.store.outbox if payload_names(r.payload, child)) + sum(
            1 for key in self.tutoring.checkpoints.sessions() if key[0] == child)
        return {"tutoring": tutoring}

    def targets(self, *extra: Any) -> list[Any]:
        stack = self.stack
        return [stack.purge_target, stack.audio_purge_target, self.outcomes, self.safety, *extra,
                TutoringPurgeTarget(self.gate, self.tutoring.store, self.tutoring.checkpoints),
                VisionPurgeTarget(self.gate, lambda child: self.routes.get(child, ()))]

    def job(self, *extra: Any) -> PurgeService:
        world = self.stack.family
        return PurgeService(world.db, world.gates, world.households, world.purges, self.targets(*extra), world.clock)
