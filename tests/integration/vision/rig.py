"""A `VisionRoute` wired to in-memory neighbours: the learner's gate and the deployment's flag, the vision partner, the client's
camera and a clock that moves only when told to. Synthetic data only: no real frame, no real learner, no network."""

from __future__ import annotations

import asyncio
import itertools
from collections.abc import AsyncIterator, Callable, Mapping
from contextlib import asynccontextmanager
from dataclasses import dataclass, replace
from typing import Any

from socratic_ai_tutor.family.contracts import GateToken
from socratic_ai_tutor.shared.learnerdata import Frame
from socratic_ai_tutor.vision.adapters.nuance import ENTRY
from socratic_ai_tutor.vision.application.ports import PartnerUnavailable
from socratic_ai_tutor.vision.application.route import VisionRoute
from socratic_ai_tutor.vision.domain.session import GateView, VisionSession

LABELS = frozenset({"ball", "apple", "cup"})  # a closed list a test gives the session; the product has none until VIS-Q5 is answered
FACE = {"name": "face", "score": 0.9}


class FakeClock:
    """Time that moves only when told to. Calling it reads it, so it is the route's `clock` callable."""

    def __init__(self, start: float = 0.0) -> None:
        self.now = start

    def __call__(self) -> float:
        return self.now

    async def advance(self, seconds: float) -> None:
        if not seconds >= 0:
            raise ValueError("time does not go back")
        self.now += seconds
        await asyncio.sleep(0)  # let whatever is waiting on the loop run before the test goes on


def vision_token(*, granted: bool = True, scopes: frozenset[str] = frozenset({"core", "vision"}), epoch: int = 1,
                 entry: Any = ENTRY) -> GateToken:
    """A token as `004`'s gate would hand it out for a learner whose account holder accepted `entry` (unbound: a test's own)."""
    return GateToken(granted, scopes if granted else frozenset(), epoch, frozenset({entry.hash}))


class FakeGateReader:
    """The deployment's flag and a fresh token of the learner's gate (`004` FAM-P1): passing unless a test changes it.

    Every `read` is counted, so a test can show that each batch asks again, and so is every `permit`, which is what a partner call
    takes (VIS-D11). The `revoke`, `remove_scope`, `close_gate` and `fence` methods are the commits of the other contexts; the
    route hears of them through `on_event` only if a test says so, which is how the propagation window of A3 is reproduced.
    """

    def __init__(self, conn_epoch: int = 1) -> None:
        self.view = GateView(
            gate_open=True, consent_granted=True, scopes=frozenset({"core", "vision"}), consent_epoch=1, session_epoch=conn_epoch,
        )
        self.reads = 0
        self.permits_taken = 0
        self.log: list[str] = []  # `permit-enter` and `permit-exit` around each call, with the partner's `analyze` between them
        self.hold: asyncio.Event | None = None  # when set, a read waits for it after taking its token (a batch in flight)
        self.permit_hold: asyncio.Event | None = None  # when set, a permit is not given until it is
        self.permit_error: Exception | None = None  # when set, no permit can be had

    async def read(self) -> GateView:
        self.reads += 1
        view = self.view  # the token is taken now ...
        if self.hold is not None:
            await self.hold.wait()  # ... and delivered later
        return view

    @asynccontextmanager
    async def permit(self) -> AsyncIterator[GateToken]:
        """The token of the gate as it is now, for the length of one partner call: what the account holder accepted and what the scopes say."""
        self.permits_taken += 1
        if self.permit_error is not None:
            raise self.permit_error
        if self.permit_hold is not None:
            await self.permit_hold.wait()
        view = self.view
        self.log.append("permit-enter")
        try:
            yield vision_token(granted=view.consent_granted, scopes=view.scopes, epoch=view.consent_epoch)
        finally:
            self.log.append("permit-exit")

    def revoke(self) -> None:
        self.view = replace(self.view, consent_granted=False, consent_epoch=self.view.consent_epoch + 1)

    def regrant(self) -> None:
        self.view = replace(self.view, consent_granted=True, consent_epoch=self.view.consent_epoch + 1)

    def remove_scope(self, scope: str = "vision") -> None:
        self.view = replace(self.view, scopes=self.view.scopes - {scope}, consent_epoch=self.view.consent_epoch + 1)

    def grant_scope(self, scope: str = "vision") -> None:
        self.view = replace(self.view, scopes=self.view.scopes | {scope}, consent_epoch=self.view.consent_epoch + 1)

    def close_gate(self) -> None:
        self.view = replace(self.view, gate_open=False)

    def open_gate(self) -> None:
        self.view = replace(self.view, gate_open=True)

    def fence(self) -> None:
        """A newer connection took the lesson: the old connection's epoch is no longer current."""
        self.view = replace(self.view, session_epoch=self.view.session_epoch + 1)


class FakePartner:
    """A `PartnerPort` that records what it was sent and fails for its first `fails` calls with `PartnerUnavailable`.

    `received` holds the bytes of every frame sent, answered or not: a frame sent twice would show twice. `hold`, when set
    to an `asyncio.Event`, keeps an answer waiting for it (a slow partner, with the frame already gone).
    """

    def __init__(self, clock: FakeClock, *, fails: int = 0, detections: list[Mapping[str, Any]] | None = None,
                 model_version: str = "m-1", log: list[str] | None = None) -> None:
        self._clock = clock
        self._log = log
        self._fails = fails
        self.detections = [dict(FACE)] if detections is None else detections
        self.model_version = model_version
        self.calls = 0
        self.received: list[bytes] = []
        self.received_at: list[float] = []  # the clock when each frame arrived, to measure how old it was
        self.permits: list[object] = []
        self.hold: asyncio.Event | None = None

    def fail_next(self, count: int) -> None:
        """An outage that starts now: the next `count` calls fail."""
        self._fails = count

    async def analyze(self, frame: Frame, *, permit: Any) -> Mapping[str, Any]:
        self.calls += 1
        if self._log is not None:
            self._log.append("analyze")
        self.received.append(frame.reveal())
        self.received_at.append(self._clock())
        self.permits.append(permit)
        if self.hold is not None:
            await self.hold.wait()
        if self._fails > 0:
            self._fails -= 1
            raise PartnerUnavailable("simulated partner outage")
        return {
            "partner": "nuance",
            "model_version": self.model_version,
            "frame_time": self._clock(),
            "detections": [dict(d) for d in self.detections],
        }


class FakeCamera:
    """The client's end of the camera port: records every message; `is_open` is what the client would be doing (A1)."""

    def __init__(self) -> None:
        self.sent: list[str] = []

    async def send(self, message: str) -> None:
        self.sent.append(message)

    @property
    def is_open(self) -> bool:
        return bool(self.sent) and self.sent[-1] == "camera_on"


def permit_all() -> GateToken:
    """A permit for tests whose frames are synthetic: a token (unbound, so it has no transaction to end) that the account holder's
    consent makes good for the Nuance entry and the vision purpose. Product code never holds a permit of its own: the route takes
    `004-family`'s gate token for each call (FAM-P2)."""
    return vision_token()


@dataclass
class Rig:
    route: VisionRoute
    clock: FakeClock
    partner: Any  # a `FakePartner`, or whatever `partner=` was given (the Nuance adapter over a fake transport)
    camera: FakeCamera
    gate: FakeGateReader
    conn_epoch: int


def make_route(
    partner_fails: int = 0,
    *,
    conn_epoch: int = 1,
    labels: frozenset[str] | None = LABELS,
    detections: list[Mapping[str, Any]] | None = None,
    start: float = 0.0,
    partner: Any = None,
    frame_ids: Callable[[], str] | None = None,
) -> Rig:
    clock = FakeClock(start)
    gate = FakeGateReader(conn_epoch)
    partner = FakePartner(clock, fails=partner_fails, detections=detections, log=gate.log) if partner is None else partner
    camera = FakeCamera()
    numbers = itertools.count(1)
    route = VisionRoute(
        VisionSession(conn_epoch) if labels is None else VisionSession(conn_epoch, labels),  # None: the session as the product builds it
        gate=gate,
        partner=partner,
        camera=camera,
        clock=clock,
        new_frame_id=frame_ids if frame_ids is not None else (lambda: f"frame-{next(numbers)}"),
    )
    return Rig(route, clock, partner, camera, gate, conn_epoch)


def synthetic_frame(number: int = 0) -> Frame:
    """A frame of invented bytes that cannot be mistaken for anything real."""
    return Frame(b"SYNTHETIC-PIXELS-" + bytes([number % 256]))
