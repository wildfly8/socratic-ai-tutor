"""Ports of the vision context (010-vision). The processor types are `004-family`'s (`family.contracts`): the partner is called with
the learner's `GateToken` and through a `ProcessorGuard` (FAM-P2); the stand-ins this file carried until INTEGRATION 1 (2026-11-29)
are gone. `ProcessorNotPermitted` is `family.contracts`' own exception, and not a `PartnerError`: a refusal is the consent's
answer, not the partner's failure, so the route and the PoC name it where they handle partner failures."""

from __future__ import annotations

from collections.abc import Mapping
from contextlib import AbstractAsyncContextManager
from typing import Any, Protocol

from socratic_ai_tutor.family.contracts import GateToken
from socratic_ai_tutor.shared.learnerdata import Frame

from ..domain.session import GateView


class GateUnavailable(Exception):
    """A fresh gate view, or a permit, could not be had. The capture guard cannot be shown to hold, so the route closes the camera
    (VIS-P1 S-P1.2): no token, no camera."""


class PartnerError(Exception):
    """Base of the partner's typed failures; the frame is never retried (VIS-I2 S2.2)."""


class PartnerUnavailable(PartnerError):
    pass


class PartnerContractViolation(PartnerError):
    pass


class PartnerPort(Protocol):
    async def analyze(self, frame: Frame, *, permit: GateToken) -> Mapping[str, Any]:
        """One frame to the disclosed partner endpoint; the answer in the neutral payload shape of `domain.observation`.

        The adapter asks `permit` for the purpose `vision` before any byte leaves (FAM-P2 S3) and raises `ProcessorNotPermitted`
        when the consent does not permit the partner. The route cancels the call when the frame is two seconds old, and never
        offers the same frame twice."""


class GateReader(Protocol):
    async def read(self) -> GateView:
        """A fresh gate view: the deployment's flag and a new read of the learner's gate (never a cached one), for a batch. Raises
        `GateUnavailable` when none can be had; the route then closes the camera."""

    def permit(self) -> AbstractAsyncContextManager[GateToken]:
        """The token of the learner's gate for the length of one partner call (VIS-D11). A `GateToken` is bound to the transaction
        that read it and permits nothing once that has ended (FAM-P1 S2), so the permit is given for a block: the transaction stays
        open, and holds the gate row shared, until the block ends, and a revocation, which takes the row exclusively, waits for the
        call. Raises `GateUnavailable` when the gate cannot be read; then nothing is sent."""


class CameraPort(Protocol):
    async def send(self, message: str) -> None:
        """`camera_on` or `camera_off` to the client; the client opens the camera only after `camera_on` (A1)."""
