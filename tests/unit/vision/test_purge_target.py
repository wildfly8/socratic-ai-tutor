"""T056 (specs/010-vision VIS-I2; specs/004-family T110, FR-FAM-7, FAM-D10): the vision entry of the deletion manifest. The context stores
nothing, so the target proves it: it closes the learner's live routes, finds no held frame, and refuses to say "done" if anything is held.
Synthetic frames only."""

from __future__ import annotations

import ast
import asyncio
from dataclasses import dataclass, field
from pathlib import Path

import pytest

from socratic_ai_tutor.family.contracts import LEARNER_DATA_SCHEMAS, PurgeRefused
from socratic_ai_tutor.vision.adapters.purge import StillHeld, VisionPurgeTarget
from tests.integration.vision.rig import LABELS, FakeCamera, FakeClock, synthetic_frame

ROOT = Path(__file__).resolve().parents[3]
LEARNER = "learner-synthetic-1"


@dataclass
class Gate:
    deleted: set[str] = field(default_factory=set)

    def is_deleted(self, learner_id: str) -> bool:
        return learner_id in self.deleted


@dataclass
class Route:
    held: int = 0
    closed: int = 0
    stuck: bool = False  # a route whose frames cannot be dropped

    @property
    def held_frames(self) -> int:
        return self.held

    async def close(self) -> None:
        self.closed += 1
        if not self.stuck:
            self.held = 0


@pytest.mark.invariant("VIS-I2", "unit")
def test_the_target_is_the_manifest_entry_of_the_vision_context() -> None:
    assert VisionPurgeTarget(Gate()).schema == "vision" and "vision" in LEARNER_DATA_SCHEMAS


@pytest.mark.invariant("VIS-I2", "unit")
def test_a_learner_with_no_live_route_is_purged_by_proving_nothing_is_held_and_again_without_error() -> None:
    target = VisionPurgeTarget(Gate({LEARNER}))
    target.purge(LEARNER)
    target.purge(LEARNER)


@pytest.mark.invariant("VIS-I2", "unit")
def test_the_learners_live_routes_are_closed_and_hold_nothing_afterwards() -> None:
    routes = {LEARNER: [Route(held=3), Route(held=1)], "learner-synthetic-2": [Route(held=2)]}
    VisionPurgeTarget(Gate({LEARNER}), lambda learner: routes.get(learner, ())).purge(LEARNER)
    assert [(r.closed, r.held) for r in routes[LEARNER]] == [(1, 0), (1, 0)]
    assert [(r.closed, r.held) for r in routes["learner-synthetic-2"]] == [(0, 2)]  # the sibling's camera goes on


@pytest.mark.invariant("VIS-I2", "unit")
def test_a_route_that_still_holds_a_frame_or_a_store_that_holds_anything_fails_the_purge() -> None:
    with pytest.raises(StillHeld, match="^frames$"):
        VisionPurgeTarget(Gate({LEARNER}), lambda _learner: [Route(held=1, stuck=True)]).purge(LEARNER)
    with pytest.raises(StillHeld, match="^stored$"):
        VisionPurgeTarget(Gate({LEARNER}), persisted=[lambda _learner: 0, lambda _learner: 2]).purge(LEARNER)
    VisionPurgeTarget(Gate({LEARNER}), persisted=[lambda _learner: 0]).purge(LEARNER)


@pytest.mark.invariant("VIS-I2", "unit")
@pytest.mark.parametrize("learner", [LEARNER, "someone", "", "a b"])
def test_a_purge_is_refused_unless_the_gate_says_deleted_and_nothing_is_closed_then(learner: str) -> None:
    route = Route(held=2)
    with pytest.raises(PurgeRefused) as refused:
        VisionPurgeTarget(Gate({"another"}), lambda _learner: [route]).purge(learner)
    assert str(refused.value) in {"not_deleted", "invalid"} and (route.closed, route.held) == (0, 2)


@pytest.mark.invariant("VIS-I2", "unit")
def test_it_closes_a_real_route_with_frames_in_memory_and_runs_inside_a_running_loop() -> None:
    from socratic_ai_tutor.vision.application.route import VisionRoute
    from socratic_ai_tutor.vision.domain.session import GateView, VisionSession

    class Reader:
        async def read(self) -> GateView:
            return GateView(True, True, frozenset({"core", "vision"}), 1, 1)

    class Partner:
        async def analyze(self, *_args: object, **_kwargs: object) -> list[object]:
            return []

    async def scenario() -> None:
        clock = FakeClock()
        route = VisionRoute(VisionSession(1, LABELS), gate=Reader(), partner=Partner(), camera=FakeCamera(), clock=clock,  # type: ignore[arg-type]
                            new_frame_id=iter(f"f-{n}" for n in range(1, 99)).__next__)
        await route.open_camera()
        await route.on_frame(synthetic_frame(1))
        assert route.held_frames == 1
        VisionPurgeTarget(Gate({LEARNER}), lambda _learner: [route]).purge(LEARNER)  # a loop is running here: the close runs in a thread
        assert route.held_frames == 0 and route.session.closed

    asyncio.run(scenario())


# --- the proof that the context stores nothing: no way to persist anywhere in its source ---------------------------------------------------

PERSISTING_IMPORTS = {"sqlite3", "asyncpg", "psycopg", "psycopg2", "pickle", "shelve", "dbm", "tempfile", "shutil", "logging", "boto3",
                      "botocore", "aiofiles", "pathlib", "os", "io", "csv", "json"}
PERSISTING_CALLS = {"open", "print", "write_text", "write_bytes", "dump", "dumps"}


def vision_sources() -> list[Path]:
    return sorted((ROOT / "src" / "socratic_ai_tutor" / "vision").rglob("*.py"))


def persistence_in(path: Path) -> list[str]:
    found: list[str] = []
    for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
        if isinstance(node, ast.Import):
            found += [a.name for a in node.names if a.name.split(".")[0] in PERSISTING_IMPORTS]
        elif isinstance(node, ast.ImportFrom) and node.module and node.module.split(".")[0] in PERSISTING_IMPORTS:
            found.append(node.module)
        elif isinstance(node, ast.Call):
            name = node.func.id if isinstance(node.func, ast.Name) else node.func.attr if isinstance(node.func, ast.Attribute) else ""
            if name in PERSISTING_CALLS:
                found.append(name + "()")
    return found


@pytest.mark.invariant("VIS-I2", "unit")
def test_no_module_of_the_vision_context_can_persist_anything_so_the_manifest_entry_has_nothing_to_delete() -> None:
    allowed = {"purge.py": {"asyncio"}}  # the target itself closes routes; it writes nothing
    sources = vision_sources()
    assert len(sources) > 10
    offenders = {str(p.relative_to(ROOT)): persistence_in(p) for p in sources if persistence_in(p) and p.name not in allowed}
    assert offenders == {}, "a vision module can write: the deletion manifest's entry (adapters/purge.py) must purge what it writes"


def test_the_scan_sees_what_it_looks_for(tmp_path: Path) -> None:
    sample = tmp_path / "x.py"
    sample.write_text("import sqlite3\nfrom pathlib import Path\nopen('f', 'w')\nPath('a').write_text('x')\n", encoding="utf-8")
    assert persistence_in(sample) == ["sqlite3", "pathlib", "open()", "write_text()"]
