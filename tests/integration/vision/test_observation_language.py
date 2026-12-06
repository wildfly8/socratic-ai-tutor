"""VIS-I1 through the adapter and the route: recorded partner response shapes (synthetic, no image, no learner) go through the
Nuance anti-corruption layer and the route, and only observable behaviours with a confidence and a provenance come out
(GS-VIS-01). The import contract of S1.4: the anti-corruption module is the only importer of the partner client."""

from __future__ import annotations

import ast
import asyncio
import json
from pathlib import Path

import pytest

from socratic_ai_tutor.vision.adapters.nuance import ENTRY, nuance_adapter
from socratic_ai_tutor.vision.application.cues import CueConfig, cues
from socratic_ai_tutor.vision.contracts import ObjectShown
from socratic_ai_tutor.vision.domain.observation import ObservationKind
from tests.integration.vision.rig import LABELS, make_route, synthetic_frame

SRC = Path(__file__).resolve().parents[3] / "src" / "socratic_ai_tutor" / "vision"
FIXTURES = json.loads((Path(__file__).resolve().parents[2] / "fixtures" / "vision" / "partner_payloads.json").read_text(encoding="utf-8"))
CASES = FIXTURES["cases"]
VIOLATIONS = FIXTURES["contract_violations"]
CUES = CueConfig(min_confidence=0.5, hold_s=1.0, max_gap_s=1.0)  # a test's own calibration; the product's comes from the benchmark


def nuance_rig(payload: object, *, labels: frozenset[str] | None = LABELS):
    """A route whose partner is the Nuance adapter over a transport that answers with `payload`. `labels` is the closed list its
    session is given; `None` is the session as the product builds it, with the empty list (VIS-Q5 is open)."""
    sent: list[bytes] = []

    async def transport(data: bytes):
        sent.append(data)
        return payload

    rig = make_route(partner=nuance_adapter(transport, endpoints=ENTRY.endpoints, region=ENTRY.region), labels=labels)
    rig.sent = sent  # type: ignore[attr-defined]
    return rig


async def one_frame(rig) -> None:
    await rig.route.open_camera()
    await rig.clock.advance(0.1)
    await rig.route.on_frame(synthetic_frame())
    await rig.route.process_next()


@pytest.mark.invariant("VIS-I1", "integration")
@pytest.mark.parametrize("case", CASES, ids=[c["id"] for c in CASES])
def test_recorded_partner_shapes_publish_only_observable_behaviours_with_confidence_and_provenance(case: dict) -> None:
    """GS-VIS-01 at the T1 tier: the partner's answer goes through the adapter, the route and the session."""

    async def scenario() -> None:
        assert set(FIXTURES["labels"]) == {"ball", "apple", "cup"}
        rig = nuance_rig(case["payload"])
        await one_frame(rig)
        published = rig.route.session.published
        assert [(o.kind.value, o.confidence, o.label) for o in published] == [tuple(p) for p in case["published"]]
        assert rig.route.dropped_detections == case["dropped"] and rig.route.partner_failures == 0
        for observation in published:
            assert (observation.provenance.partner, observation.provenance.model_version) == (
                case["payload"]["partner"], case["payload"]["model_version"],
            ) and observation.provenance.frame_time == case["payload"]["frame_time"]
        assert len(rig.sent) == 1 and rig.route.held_frames == 0

    asyncio.run(scenario())


@pytest.mark.invariant("VIS-I1", "integration")
@pytest.mark.parametrize("case", CASES, ids=[c["id"] for c in CASES])
def test_with_the_empty_list_the_product_starts_with_no_object_reaches_the_session_and_no_object_cue_exists(case: dict) -> None:
    """VIS-Q5 is open, so a session as the product builds it has the empty list (T061): through the adapter, the route and the
    session every object the partner names is dropped and counted, the other behaviours are published as they are with a list,
    and the cue function has no object to make a cue of. The control is the same answer through a session given a list."""

    async def scenario() -> None:
        shown = [tuple(p) for p in case["published"]]  # what the answer publishes with the list of the fixtures
        objects = [p for p in shown if p[0] == ObservationKind.OBJECT_SHOWN.value]
        now = case["payload"]["frame_time"] + 0.1

        given = nuance_rig(case["payload"])  # the control: a session given the list
        await one_frame(given)
        expected = {p[2] for p in objects if p[1] >= CUES.min_confidence}
        assert {c.label for c in cues(given.route.session.published, now=now, config=CUES) if isinstance(c, ObjectShown)} == expected

        rig = nuance_rig(case["payload"], labels=None)
        assert rig.route.session.labels == frozenset()
        await one_frame(rig)
        published = rig.route.session.published
        assert [(o.kind.value, o.confidence, o.label) for o in published] == [p for p in shown if p not in objects]
        assert all(o.kind is not ObservationKind.OBJECT_SHOWN and o.label is None for o in published)
        assert rig.route.dropped_detections == case["dropped"] + len(objects), "every object the partner named was counted"
        assert not any(isinstance(c, ObjectShown) for c in cues(published, now=now, config=CUES))
        assert len(rig.sent) == 1 and rig.route.held_frames == 0 and rig.route.partner_failures == 0

    asyncio.run(scenario())


@pytest.mark.invariant("VIS-I1", "integration")
@pytest.mark.parametrize("case", VIOLATIONS, ids=[c["id"] for c in VIOLATIONS])
def test_an_answer_that_is_not_the_neutral_shape_is_a_failed_call_and_publishes_nothing(case: dict) -> None:
    async def scenario() -> None:
        rig = nuance_rig(case["payload"])
        await one_frame(rig)
        assert rig.route.session.published == ()
        assert rig.route.partner_failures == 1 and rig.route.dropped_detections == 0 and rig.route.held_frames == 0

    asyncio.run(scenario())


def imports_of_the_partner_client(source: str) -> bool:
    """Whether a module's source imports the partner client, whichever way it spells the import."""
    for node in ast.walk(ast.parse(source)):
        if isinstance(node, ast.Import) and any(a.name.split(".")[-1] == "nuance_client" for a in node.names):
            return True
        if isinstance(node, ast.ImportFrom) and (
            (node.module or "").split(".")[-1] == "nuance_client" or any(a.name == "nuance_client" for a in node.names)
        ):
            return True
    return False


@pytest.mark.invariant("VIS-I1", "integration")
def test_only_the_anti_corruption_module_imports_the_partner_client() -> None:
    """The import contract of S1.4: no partner payload reaches `published` except through `translate`, because the one module
    that can call the partner is the one that hands the answer to the neutral shape. Every module of the context is looked at,
    the adapters' package initializer included."""
    importers = sorted(
        path.relative_to(SRC).as_posix() for path in SRC.rglob("*.py") if imports_of_the_partner_client(path.read_text(encoding="utf-8"))
    )
    assert importers == ["adapters/nuance.py"], importers


def test_the_import_scan_recognizes_every_spelling_of_the_import() -> None:
    for source in (
        "from .nuance_client import NuanceClient",
        "from . import nuance_client",
        "from socratic_ai_tutor.vision.adapters.nuance_client import NuanceClient",
        "import socratic_ai_tutor.vision.adapters.nuance_client as client",
        "from socratic_ai_tutor.vision.adapters import nuance_client",
    ):
        assert imports_of_the_partner_client(source) is True, source
    for source in ("from .nuance import NuanceAdapter", "import asyncio", "x = 'nuance_client'"):
        assert imports_of_the_partner_client(source) is False, source
