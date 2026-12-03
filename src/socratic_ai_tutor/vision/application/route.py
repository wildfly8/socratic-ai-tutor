"""`VisionRoute`: the gate's rhythm, the frames' ephemeral store and the partner call (010-vision VIS-D8, VIS-I2, VIS-P1).

The route holds the pixels (a `Frame`, which refuses to become text) in memory only, for as long as the session says, and
never retries a frame. Every step starts from the session's state machine; the route performs its effects in order
(a frame is handed to the partner before its `Drop`). Counters hold counts only.

The loop that drives it, at most once a second, is: `tick` (a fresh gate view), then `process_next` for the frames held. A
frame captured in the propagation window of a revocation is dropped by the next `tick` before `process_next` can send it, and a
call that is made first takes a permit from the gate (VIS-D11) that the revocation has already changed: the adapter refuses.
"""

from __future__ import annotations

import asyncio
import itertools
from collections.abc import Callable, Mapping
from typing import Any

from socratic_ai_tutor.family.contracts import ProcessorNotPermitted
from socratic_ai_tutor.shared.childdata import Frame

from ..domain.observation import translate
from ..domain.session import MAX_FRAME_AGE_S, CallPartner, CameraOff, CameraOn, Drop, Refused, Step, VisionSession
from .ports import CameraPort, GateReader, GateUnavailable, PartnerError, PartnerPort

EVENTS = frozenset({"revoked", "scope_changed", "gate_changed", "fenced"})


class VisionRoute:
    def __init__(
        self,
        session: VisionSession,
        *,
        gate: GateReader,
        partner: PartnerPort,
        camera: CameraPort,
        clock: Callable[[], float],
        new_frame_id: Callable[[], str],
    ) -> None:
        self.session = session
        self._gate, self._partner, self._camera = gate, partner, camera
        self._clock, self._new_frame_id = clock, new_frame_id
        self._pixels: dict[str, Frame] = {}
        self._numbers = itertools.count(1)  # numbers every batch when it starts and every event when it arrives
        self._current_from = 0  # a view whose read began before this number is older than what was applied since: it is not applied
        self.partner_failures = 0
        self.gate_failures = 0
        self.dropped_detections = 0
        self.refused = 0

    @property
    def held_frames(self) -> int:
        return len(self._pixels)

    async def tick(self) -> None:
        """At most once a second: a fresh gate view decides whether the camera may be on.

        No view, no camera: a gate that cannot be read closes the camera. A view is applied only if no event, and no batch
        that started after it, has been applied since its token was taken: batches overlap (the gateway's loop and a client's
        request to open the camera), and an older token must not undo what a newer one, or an event, has done (S-P1.3: an
        event acts on receipt, and nothing undoes it but a later batch)."""
        number = next(self._numbers)
        try:
            view = await self._gate.read()
        except GateUnavailable:
            self.gate_failures += 1
            await self._apply(self.session.gate_changed())
            return
        if number < self._current_from:
            return
        self._current_from = number
        await self._apply(self.session.batch(view, self._clock()))

    async def open_camera(self) -> None:
        await self.tick()
        await self._apply(self.session.camera_on())

    async def close_camera(self) -> None:
        """The tap on the camera indicator: the camera closes and what was held is forgotten."""
        await self._apply(self.session.camera_off())

    async def close(self) -> None:
        """The connection ends: the camera closes, every frame is forgotten and nothing arms the session again."""
        await self._apply(self.session.close())

    async def on_event(self, name: str, *arguments: int) -> None:
        """A revocation, a scope change, a gate change or a fence: stop at once, without waiting for the next batch."""
        if name not in EVENTS:
            raise ValueError("an event of the vision route is revoked, scope_changed, gate_changed or fenced")
        self._current_from = next(self._numbers)
        await self._apply(getattr(self.session, name)(*arguments))

    async def on_frame(self, frame: Frame) -> None:
        frame_id = self._new_frame_id()
        step = self.session.capture(frame_id, self._clock())
        await self._apply(step)  # first, so that the Drop of an expired frame cannot take the pixels of a new one that reuses its id
        if not any(isinstance(e, Refused) for e in step[1]):
            self._pixels[frame_id] = frame  # stored only after the session has accepted it

    async def process_next(self) -> None:
        """Send the oldest held frame to the partner, once, and publish what comes back.

        The call may last only as long as the frame has left to live: a frame is never held, in flight included, more than two
        seconds after its capture (VIS-I2). An answer that comes back after the check has been withdrawn is not used."""
        if not self.session.buffer:
            return
        held = self.session.buffer[0]
        now = self._clock()
        step = self.session.process(held.frame_id, now)
        call = next((e for e in step[1] if isinstance(e, CallPartner)), None)
        frame = self._pixels.pop(call.frame_id, None) if call else None  # the route lets go of it before the call
        await self._apply(step)
        if call is None or frame is None:
            return
        try:
            answer = await asyncio.wait_for(self._exchange(frame), held.captured_at + MAX_FRAME_AGE_S - now)
        except GateUnavailable:
            self.gate_failures += 1  # no permit, no frame leaves: the gate cannot be shown to hold, as for a batch that cannot read it
            await self._apply(self.session.gate_changed())
            return
        except (PartnerError, ProcessorNotPermitted, TimeoutError):
            self.partner_failures += 1  # not retried: a newer frame replaces it (a refusal by the consent is a failed frame too)
            return
        finally:
            del frame
        if not self.session.armed:
            return  # revoked, fenced or closed while the frame was with the partner
        translation = translate(answer, word_list=self.session.word_list)
        self.dropped_detections += translation.dropped
        await self._apply(self.session.publish(list(translation.observations)))

    async def _exchange(self, frame: Frame) -> Mapping[str, Any]:
        """The partner call under the permit of its own (VIS-D11): the gate gives a token for the length of the call, and it is in
        the time the frame has left, so a slow gate cannot keep a frame beyond its two seconds either."""
        async with self._gate.permit() as permit:
            return await self._partner.analyze(frame, permit=permit)

    async def _apply(self, step: Step) -> None:
        """Perform a step's effects in order. The partner call is `process_next`'s: it has already taken the frame."""
        self.session, effects = step
        for effect in effects:
            if isinstance(effect, Drop):
                self._pixels.pop(effect.frame_id, None)
            elif isinstance(effect, CameraOn):
                await self._camera.send("camera_on")
            elif isinstance(effect, CameraOff):
                await self._camera.send("camera_off")
            elif isinstance(effect, Refused):
                self.refused += 1
