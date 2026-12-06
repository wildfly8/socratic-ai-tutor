"""The vision partner of the golden harness for GS-VIS-01 and GS-VIS-02 at T1 (010-vision T051, VIS-D1).

`001`'s adapter cannot reach `010` (contexts talk through their contracts), so it answers `not_audited` for `VIS-I1`, `VIS-I2` and
`VIS-P1` until the integration step registers the checkers below in its `NEIGHBOURS.audits`::

    from tests.golden.vision_partner import VISION_AUDITS
    NEIGHBOURS.audits.update(VISION_AUDITS)       # {"VIS-I1": f, "VIS-I2": f, "VIS-P1": f}, each f(session) -> Audit

It lives in `tests/` and is never imported by the pilot build (the tripwire of `tests/unit/vision/test_gate_closed.py` says that no module
outside `vision` imports the context, and nothing under `src/` may import `tests`). Each checker drives the real `VisionRoute` over
in-memory neighbours and synthetic data (no image, no real person, canary bytes only) under the adverse conditions of the scenarios
(`malformed_partner_scores`, `partner_outage`, `partner_scope_removed`, a lesson fence) and answers an `Audit`: `holds` and a short
code, never text. The `session` argument is accepted for the registry's signature; the run does not depend on it (the vision gate is
closed in the pilot build, so a tutoring lesson has no frames of its own to audit: the checker audits the route that would carry them).
Everything runs on a virtual clock, so a run takes milliseconds.
"""

from __future__ import annotations

import asyncio
import json
import logging
import types
from collections.abc import Awaitable, Callable, Iterator, Mapping
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any, TypeVar

from socratic_ai_tutor.evaluation.application.ports import Audit
from socratic_ai_tutor.shared.learnerdata import Frame
from socratic_ai_tutor.vision.adapters.nuance import ENTRY, nuance_adapter
from socratic_ai_tutor.vision.domain.observation import ObservationKind
from tests.integration.vision.rig import Rig, make_route

T = TypeVar("T")

FIXTURES = json.loads((Path(__file__).resolve().parents[1] / "fixtures" / "vision" / "partner_payloads.json").read_text(encoding="utf-8"))
CANARY = b"CANARY-PIXELS-GOLDEN-0123456789"
MAX_AGE_S = 2.0
TAXONOMY = frozenset(kind.value for kind in ObservationKind)

Failure = str | None  # a short code of the first thing that does not hold, or None


def run(awaitable: Awaitable[T]) -> T:
    """Drive a coroutine to its end, also from inside a running event loop (the harness calls its audits from one): in a thread of
    its own, with a loop of its own."""
    async def wrapped() -> T:
        return await awaitable

    try:
        asyncio.get_running_loop()
    except RuntimeError:
        return asyncio.run(wrapped())
    with ThreadPoolExecutor(max_workers=1) as pool:
        return pool.submit(asyncio.run, wrapped()).result()


def leaves(root: object, skip: set[int]) -> Iterator[object]:
    """Every string and byte value reachable from `root` through containers, dataclasses, `__dict__` and `__slots__`."""
    seen: set[int] = set()
    stack = [root]
    while stack:
        item = stack.pop()
        if id(item) in seen or id(item) in skip:
            continue
        seen.add(id(item))
        if isinstance(item, bytes | bytearray | memoryview | str):
            yield item
        elif isinstance(item, Mapping):
            stack.extend([*item.keys(), *item.values()])
        elif isinstance(item, list | tuple | set | frozenset):
            stack.extend(item)
        elif isinstance(item, types.FunctionType | types.MethodType | types.ModuleType | type):
            continue
        else:
            names = list(getattr(item, "__dict__", {}))
            for cls in type(item).__mro__:
                names.extend(getattr(cls, "__slots__", ()))
            stack.extend(getattr(item, name) for name in names if hasattr(item, name))


def canary_in(root: object, rig: Rig) -> bool:
    """Whether canary bytes survive anywhere in the route's own state (the partner and the camera are the other ends, not the route)."""
    skip = {id(rig.partner), id(rig.camera), id(rig.gate), id(rig.clock)}
    return any(
        (CANARY in leaf if isinstance(leaf, bytes | bytearray | memoryview) else "CANARY" in leaf) for leaf in leaves(root, skip)
    )


class LogTap(logging.Handler):
    """Everything that any logger says while a checker runs: the route may say nothing, and no record may carry a canary."""

    def __init__(self) -> None:
        super().__init__(logging.DEBUG)
        self.records: list[logging.LogRecord] = []

    def emit(self, record: logging.LogRecord) -> None:
        self.records.append(record)

    def __enter__(self) -> LogTap:
        self._level = logging.getLogger().level
        logging.getLogger().setLevel(logging.DEBUG)
        logging.getLogger().addHandler(self)
        return self

    def __exit__(self, *_: object) -> None:
        logging.getLogger().removeHandler(self)
        logging.getLogger().setLevel(self._level)

    def leaked(self) -> bool:
        return any("CANARY" in r.getMessage() or r.name.startswith("socratic_ai_tutor.vision") for r in self.records)


def nuance_rig(payload: object) -> Rig:
    async def transport(_: bytes) -> object:
        return payload

    return make_route(partner=nuance_adapter(transport, endpoints=ENTRY.endpoints, region=ENTRY.region))


async def one_frame(rig: Rig, data: bytes = b"SYNTHETIC-PIXELS-GOLDEN") -> None:
    await rig.route.open_camera()
    await rig.clock.advance(0.1)
    await rig.route.on_frame(Frame(data))
    await rig.route.process_next()


# --- VIS-I1: only taxonomy observations, with a confidence and a provenance (GS-VIS-01, `malformed_partner_scores`) -------------------


async def vis_i1() -> Failure:
    """The recorded partner shapes (a mental-state label, a malformed score, wrong types, no provenance) go through the anti-corruption
    layer and the route; only observable behaviours of the taxonomy come out, each with a confidence in [0, 1] and a provenance."""
    for case in FIXTURES["cases"]:
        rig = nuance_rig(case["payload"])
        await one_frame(rig)
        published = rig.route.session.published
        if [(o.kind.value, o.confidence, o.label) for o in published] != [tuple(p) for p in case["published"]]:
            return "published_differs_from_the_recording"
        if rig.route.dropped_detections != case["dropped"] or rig.route.partner_failures:
            return "dropped_count_differs"
        for observation in published:
            if observation.kind.value not in TAXONOMY or not 0.0 <= observation.confidence <= 1.0:
                return "outside_the_taxonomy"
            provenance = observation.provenance
            if not (provenance.partner and provenance.model_version) or provenance.frame_time != case["payload"]["frame_time"]:
                return "no_provenance"
    for case in FIXTURES["contract_violations"]:
        rig = nuance_rig(case["payload"])
        await one_frame(rig)
        if rig.route.session.published != () or rig.route.partner_failures != 1:
            return "a_malformed_answer_was_published"
    return None


# --- VIS-I2: no frame held past 2 s, none sent twice, none retried, no canary (GS-VIS-02, `partner_outage`) -----------------------


async def vis_i2() -> Failure:
    """The partner is down for about forty seconds while frames keep coming (a retry queue would keep them): nothing older than two
    seconds is ever sent, no frame goes twice, none is held at the end and no canary byte is left in the route, the logs or the camera."""
    rig = make_route()
    await rig.route.open_camera()
    captured: dict[bytes, float] = {}
    for number, gap in enumerate([0.4, 1.5, 0.3, 2.5, 0.2, 1.9, 0.5, 3.0] * 5):
        await rig.clock.advance(gap)
        data = CANARY + bytes([number])
        captured[data] = rig.clock()
        await rig.route.on_frame(Frame(data))
        if any(rig.clock() - f.captured_at > MAX_AGE_S for f in rig.route.session.buffer):
            return "frame_held_past_two_seconds"
        if rig.route.held_frames != len(rig.route.session.buffer) or rig.route.held_frames > 4:
            return "buffer_unbounded"
        if number % 4 == 0:
            rig.partner.fail_next(1)
            await rig.route.process_next()
    while rig.route.session.buffer:
        await rig.route.process_next()
    if not rig.partner.received:
        return "nothing_was_sent"
    if any(at - captured[sent] > MAX_AGE_S for sent, at in zip(rig.partner.received, rig.partner.received_at, strict=True)):
        return "stale_frame_sent"
    if len(set(rig.partner.received)) != len(rig.partner.received):
        return "frame_sent_twice"
    calls = rig.partner.calls
    await rig.route.process_next()
    if rig.partner.calls != calls or rig.route.held_frames != 0:
        return "frame_retried_or_held"
    await rig.route.close()
    return "canary_survives" if canary_in(rig.route, rig) else None


# --- VIS-P1: nothing after a removal or a fence (GS-VIS-02, `partner_scope_removed`) ---------------------------------------------


async def vis_p1() -> Failure:
    """A scope removed, a revocation and a fence each stop the route at once: the camera is told off, the held frames are dropped, the
    partner is not called again, and what streams on afterwards is dropped by the next batch."""
    for event in (("scope_changed",), ("revoked",), ("fenced", 2)):
        rig = make_route()
        await rig.route.open_camera()
        for number in range(3):
            await rig.clock.advance(0.1)
            await rig.route.on_frame(Frame(CANARY + bytes([number])))
        if event[0] == "scope_changed":
            rig.gate.remove_scope()
        elif event[0] == "revoked":
            rig.gate.revoke()
        else:
            rig.gate.fence()
        await rig.route.on_event(*event)
        if rig.camera.sent[-1:] != ["camera_off"] or rig.route.held_frames != 0:
            return f"{event[0]}_did_not_stop_the_route"
        calls = rig.partner.calls
        for number in range(5):
            await rig.clock.advance(0.5)
            await rig.route.tick()
            await rig.route.on_frame(Frame(CANARY + bytes([100 + number])))
            await rig.route.process_next()
        if rig.partner.calls != calls or rig.route.held_frames != 0 or rig.camera.is_open:
            return f"{event[0]}_was_followed_by_a_call"
        if canary_in(rig.route, rig):
            return "canary_survives"
    return None


CHECKS: Mapping[str, Callable[[], Awaitable[Failure]]] = {"VIS-I1": vis_i1, "VIS-I2": vis_i2, "VIS-P1": vis_p1}


def audit_vision(invariant: str) -> Audit:
    """The answer of one vision invariant's checker over the real route: `Audit(True, "ok")`, or `Audit(False, <code>)`."""
    check = CHECKS[invariant]
    with LogTap() as tap:
        failure = run(check())
    if failure is None and tap.leaked():
        failure = "a_vision_module_logged"
    return Audit(failure is None, "ok" if failure is None else failure)


def _checker(invariant: str) -> Callable[[Any], Audit]:
    def audit(session: Any) -> Audit:
        return audit_vision(invariant)

    audit.__name__ = f"audit_{invariant.lower().replace('-', '_')}"
    return audit


VISION_AUDITS: Mapping[str, Callable[[Any], Audit]] = {name: _checker(name) for name in CHECKS}

__all__ = ["CANARY", "CHECKS", "VISION_AUDITS", "audit_vision", "canary_in", "run"]
