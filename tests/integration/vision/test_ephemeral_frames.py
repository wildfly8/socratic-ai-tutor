"""VIS-I2 through the route: a frame lives in memory for two seconds at most, goes to the partner once and nowhere else, and
leaves no trace (SC-VIS-2: canary bytes searched for in files, logs, output and the route's own state). GS-VIS-02: a partner
outage during a session with canary images. The container audit with a real OpenTelemetry collector waits for the gateway
(tasks T040); here the same search runs in process."""

from __future__ import annotations

import ast
import asyncio
import builtins
import logging
import time
import types
from collections.abc import Iterator, Mapping
from pathlib import Path

import pytest
from hypothesis import given
from hypothesis import strategies as st

from socratic_ai_tutor.shared.learnerdata import Frame
from tests.integration.vision.rig import Rig, make_route
from tests.property.vision.strategies import DT

SRC = Path(__file__).resolve().parents[3] / "src" / "socratic_ai_tutor" / "vision"
CANARY = b"CANARY-PIXELS-0123456789"

# no vision module may store, serialize or log anything; the layers below the adapters may not open a network either
STORAGE_AND_LOGGING = {
    "pickle", "shelve", "sqlite3", "logging", "tempfile", "shutil", "io", "os", "pathlib", "json", "base64", "marshal",
    "subprocess", "zipfile", "tarfile", "gzip", "csv", "mmap", "ctypes", "copyreg", "dbm",
}
NETWORK = {"socket", "ssl", "http", "urllib", "httpx", "httpcore", "requests", "aiohttp", "websockets", "ftplib", "smtplib"}
FORBIDDEN_CALLS = {"open", "print", "__import__", "eval", "exec", "compile", "breakpoint"}


def imports_in(source: str) -> set[str]:
    found: set[str] = set()
    for node in ast.walk(ast.parse(source)):
        if isinstance(node, ast.Import):
            found.update(a.name.split(".")[0] for a in node.names)
        elif isinstance(node, ast.ImportFrom) and node.level == 0 and node.module:
            found.add(node.module.split(".")[0])
    return found


def forbidden_calls_in(source: str) -> set[str]:
    return {
        node.func.id
        for node in ast.walk(ast.parse(source))
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and node.func.id in FORBIDDEN_CALLS
    }


@pytest.mark.invariant("VIS-I2", "integration")
def test_no_vision_module_can_persist_log_or_serialize_a_frame_and_the_inner_layers_open_no_network() -> None:
    """S2.4 by inspection: the route has no storage or logging at all, and the layers below the adapters have no network."""
    offenders: dict[str, list[str]] = {}
    scanned = 0
    for layer in ("domain", "application", "contracts", "adapters"):
        for path in sorted((SRC / layer).glob("*.py")):
            scanned += 1
            source = path.read_text(encoding="utf-8")
            bad = imports_in(source) & (STORAGE_AND_LOGGING | (NETWORK if layer != "adapters" else set()))
            calls = forbidden_calls_in(source)
            if bad or calls:
                offenders[f"{layer}/{path.name}"] = sorted(bad | calls)
    assert scanned >= 10, "the scan would pass vacuously"
    assert offenders == {}, offenders


def test_the_scan_sees_the_ways_a_frame_could_be_written_or_logged() -> None:
    sneaky = 'import logging\nfrom os import path\nx = __import__("json")\nopen("f", "wb").write(b"x")\nprint(x)\n'
    assert imports_in(sneaky) == {"logging", "os"}
    assert forbidden_calls_in(sneaky) == {"__import__", "open", "print"}
    assert imports_in("from . import x\nimport asyncio") == {"asyncio"} and forbidden_calls_in("def f():\n    return 1") == set()


# --- the canary audit ------------------------------------------------------------------------------------------------


def leaves(root: object, skip: set[int]) -> Iterator[object]:
    """Every value reachable from `root` through containers, dataclasses, `__dict__` and `__slots__`, except what `skip` names."""
    seen: set[int] = set()
    stack = [root]
    while stack:
        item = stack.pop()
        if id(item) in seen or id(item) in skip:
            continue
        seen.add(id(item))
        if isinstance(item, (bytes, bytearray, memoryview, str)):
            yield item
        elif isinstance(item, Mapping):
            stack.extend(list(item.keys()) + list(item.values()))
        elif isinstance(item, (list, tuple, set, frozenset)):
            stack.extend(item)
        elif isinstance(item, (types.FunctionType, types.MethodType, types.ModuleType, type)):
            continue
        else:
            names = list(getattr(item, "__dict__", {}))
            for cls in type(item).__mro__:
                names.extend(getattr(cls, "__slots__", ()))
            stack.extend(getattr(item, name) for name in names if hasattr(item, name))


def canary_in(root: object, rig: Rig) -> bool:
    skip = {id(rig.partner), id(rig.camera), id(rig.gate), id(rig.clock)}
    return any(
        (CANARY in leaf if isinstance(leaf, (bytes, bytearray, memoryview)) else "CANARY" in leaf) for leaf in leaves(root, skip)
    )


def test_the_canary_search_finds_a_canary_where_there_is_one() -> None:
    """The audit must be able to fail: it finds a frame that is still held."""

    async def scenario() -> None:
        rig = make_route()
        await rig.route.open_camera()
        await rig.route.on_frame(Frame(CANARY))
        assert canary_in(rig.route, rig) is True
        await rig.route.process_next()
        assert canary_in(rig.route, rig) is False

    asyncio.run(scenario())


@pytest.mark.invariant("VIS-I2", "integration")
def test_canary_frames_reach_the_partner_once_each_and_leave_no_trace(monkeypatch, caplog, capfd) -> None:
    caplog.set_level(logging.DEBUG)  # the root logger and its handler take everything, debug included
    opened: list = []
    real_open = builtins.open
    monkeypatch.setattr(builtins, "open", lambda *a, **k: (opened.append(a), real_open(*a, **k))[1])

    async def scenario() -> Rig:
        rig = make_route(detections=[{"name": "face", "score": 0.9}, {"name": "gaze_off_screen", "score": 0.7}])
        await rig.route.open_camera()
        for number in range(6):
            await rig.clock.advance(0.1)
            await rig.route.on_frame(Frame(CANARY + bytes([number])))
        assert rig.route.held_frames == 4  # six arrived, four are held
        for _ in range(3):
            await rig.route.process_next()
        assert rig.partner.received == [CANARY + bytes([n]) for n in (2, 3, 4)] and rig.route.held_frames == 1
        await rig.clock.advance(3.0)
        await rig.route.process_next()  # the last frame is stale: it is dropped, never sent
        assert rig.route.held_frames == 0 and len(rig.partner.received) == 3
        await rig.route.close()
        return rig

    rig = asyncio.run(scenario())
    out, err = capfd.readouterr()
    assert opened == [], "a file was opened while frames were in flight"
    assert "CANARY" not in out + err and "CANARY" not in caplog.text
    assert [r for r in caplog.records if not r.name.startswith("asyncio")] == [], "a vision module logged"
    assert len(rig.route.session.published) == 6  # the observations the partner gave back are all there is
    assert canary_in(rig.route, rig) is False, "pixels survive in the route's state"
    for place in (repr(rig.route.session), repr(rig.camera.sent), repr(rig.route.session.published)):
        assert "CANARY" not in place


@pytest.mark.invariant("VIS-I2", "integration")
def test_a_partner_that_fails_costs_that_frame_and_nothing_is_retried() -> None:
    async def scenario() -> None:
        rig = make_route(partner_fails=2)
        await rig.route.open_camera()
        for _ in range(3):
            await rig.route.on_frame(Frame(b"pixels-pixels"))
        for _ in range(3):
            await rig.route.process_next()
        assert rig.partner.calls == 3 and rig.route.partner_failures == 2 and rig.route.held_frames == 0
        await rig.route.process_next()
        assert rig.partner.calls == 3, "a failed frame was queued for a retry"
        assert len(rig.route.session.published) == 1, "only the frame the partner answered produced an observation"

    asyncio.run(scenario())


@pytest.mark.invariant("VIS-I2", "integration")
def test_a_partner_outage_never_lets_a_stale_frame_through_after_it_ends() -> None:
    """GS-VIS-02, the counterexample to induction of VIS-I2: the partner is down for thirty seconds, frames keep arriving, a
    retry queue would keep them; when the partner is back, nothing older than two seconds is sent."""

    async def scenario() -> None:
        rig = make_route()
        await rig.route.open_camera()
        captured: dict[bytes, float] = {}
        for number, gap in enumerate([0.4, 1.5, 0.3, 2.5, 0.2, 1.9, 0.5, 3.0] * 5):  # about 40 s of an irregular client
            await rig.clock.advance(gap)
            data = b"FRAME-%03d" % number
            captured[data] = rig.clock()
            await rig.route.on_frame(Frame(data))
            assert rig.route.held_frames == len(rig.route.session.buffer) <= 4
            assert all(rig.clock() - f.captured_at <= 2.0 for f in rig.route.session.buffer)
            if number % 4 == 0:
                rig.partner.fail_next(1)
                await rig.route.process_next()  # the partner is down: that call fails
        while rig.route.session.buffer:  # the partner is back
            await rig.route.process_next()
        assert rig.partner.received, "the scenario must send something"
        for sent, at in zip(rig.partner.received, rig.partner.received_at, strict=True):
            assert at - captured[sent] <= 2.0, "a stale frame was sent after an outage"
        assert len(set(rig.partner.received)) == len(rig.partner.received), "a frame went to the partner twice"
        assert rig.route.held_frames == 0

    asyncio.run(scenario())


@pytest.mark.invariant("VIS-I2", "integration")
def test_a_call_to_a_slow_partner_is_cut_when_the_frame_is_two_seconds_old() -> None:
    """The frame is held, in flight included, for two seconds at most: a call may last only as long as the frame has left."""

    async def scenario() -> None:
        rig = make_route()
        await rig.route.open_camera()
        await rig.route.on_frame(Frame(b"slow-frame"))  # captured at 0.0
        await rig.clock.advance(1.95)  # 0.05 s to live
        rig.partner.hold = asyncio.Event()  # a partner that does not answer
        started = time.monotonic()
        await asyncio.wait_for(rig.route.process_next(), 3.0)  # a route that waits for the partner is stopped here
        assert time.monotonic() - started < 2.0, "the call waited for the partner"
        assert rig.partner.calls == 1 and rig.route.partner_failures == 1 and rig.route.held_frames == 0
        assert rig.route.session.published == ()

    asyncio.run(scenario())


@pytest.mark.invariant("VIS-I2", "integration")
def test_an_id_that_is_free_again_after_its_frame_expired_keeps_the_new_frames_pixels() -> None:
    """The session lets an id be used again once its frame has expired; the `Drop` for the old frame must not take the new one's pixels."""

    async def scenario() -> None:
        rig = make_route(frame_ids=lambda: "same-id")
        await rig.route.open_camera()
        await rig.route.on_frame(Frame(b"first-frame"))
        await rig.clock.advance(3.0)  # the first is stale: the next capture expires it, and the id is free
        await rig.route.on_frame(Frame(b"second-frame"))
        assert rig.route.held_frames == 1 and [f.frame_id for f in rig.route.session.buffer] == ["same-id"]
        await rig.route.process_next()
        assert rig.partner.received == [b"second-frame"] and rig.route.held_frames == 0

    asyncio.run(scenario())


@pytest.mark.invariant("VIS-I2", "integration")
def test_a_frame_the_route_no_longer_has_is_forgotten_by_the_session_and_nothing_is_sent_or_raised() -> None:
    """The session and the route hold the same frames by construction; if they ever differ, the frame is dropped, not sent."""

    async def scenario() -> None:
        rig = make_route()
        await rig.route.open_camera()
        await rig.route.on_frame(Frame(b"vanishing-frame"))
        rig.route._pixels.clear()  # the divergence: the session still holds an id whose pixels are gone
        await rig.route.process_next()
        assert rig.partner.calls == 0 and rig.route.session.buffer == () and rig.route.held_frames == 0

    asyncio.run(scenario())


@pytest.mark.invariant("VIS-I2", "integration")
def test_a_frame_that_is_exactly_two_seconds_old_is_not_sent_at_all() -> None:
    async def scenario() -> None:
        rig = make_route()
        await rig.route.open_camera()
        await rig.route.on_frame(Frame(b"old-frame"))
        await rig.clock.advance(2.0)  # not older than two seconds, so the session still holds it; there is no time left for a call
        await rig.route.process_next()
        assert rig.partner.calls == 0 and rig.partner.received == []
        assert rig.route.held_frames == 0 and rig.route.session.published == () and rig.route.partner_failures == 1

    asyncio.run(scenario())


ops = st.one_of(
    st.tuples(st.just("frame"), DT),
    st.tuples(st.just("process"), DT),
    st.tuples(st.just("tick"), DT),
    st.tuples(st.just("open"), DT),
    st.tuples(st.just("outage"), st.integers(1, 3)),
    st.tuples(st.just("event"), st.sampled_from(["revoked", "scope_changed", "gate_changed", "fenced"])),
)


@pytest.mark.invariant("VIS-I2", "integration")
@given(st.lists(ops, max_size=40))
def test_whatever_the_client_the_partner_and_the_events_do_the_route_keeps_the_frames_ephemeral(script: list) -> None:
    async def scenario() -> None:
        rig = make_route()
        await rig.route.open_camera()
        captured: dict[bytes, float] = {}
        for number, (name, argument) in enumerate(script):
            if name == "frame":
                await rig.clock.advance(argument)
                data = b"F%05d" % number
                captured[data] = rig.clock()
                await rig.route.on_frame(Frame(data))
            elif name == "process":
                await rig.clock.advance(argument)
                await rig.route.process_next()
            elif name == "tick":
                await rig.clock.advance(argument)
                await rig.route.tick()
            elif name == "open":
                await rig.clock.advance(argument)
                await rig.route.open_camera()
            elif name == "outage":
                rig.partner.fail_next(argument)
            else:
                await rig.route.on_event(argument, *([1] if argument == "fenced" else []))
            assert rig.route.held_frames == len(rig.route.session.buffer) <= 4
            assert all(rig.clock() - f.captured_at <= 2.0 + 1e-9 for f in rig.route.session.buffer)
        for sent, at in zip(rig.partner.received, rig.partner.received_at, strict=True):
            assert at - captured[sent] <= 2.0 + 1e-9, "a stale frame was sent"
        assert len(set(rig.partner.received)) == len(rig.partner.received), "a frame went to the partner twice"

    asyncio.run(scenario())


def test_the_canary_search_looks_inside_containers_and_slots() -> None:
    rig = make_route()
    holder = types.SimpleNamespace(inner=[{"k": Frame(CANARY)}])
    assert canary_in(holder, rig) is True and canary_in(types.SimpleNamespace(inner=[1, "x"]), rig) is False
