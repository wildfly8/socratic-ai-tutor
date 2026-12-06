"""The transport to Nuance Lab's API (010-vision VIS-D2). Its real endpoint, protocol and response shape wait for VIS-Q1
(the partner's capabilities, API and terms); until then the transport is injected, and nothing here guesses a vendor's URL.

The client is built for exactly one processor entry through a `ProcessorGuard` (FAM-P2 S5: it refuses to be built for endpoints
or a region that are not the entry's), takes the gate token with every frame (S3) and asks it for the purpose `vision` before any
byte leaves: a consent that holds `core` and the disclosure of this partner, but not the `vision` scope, sends nothing. A refusal
is `family.contracts.ProcessorNotPermitted`, which is not a `PartnerError`: it is the consent's answer, and it is not retried or
turned into an outage.

Only `nuance.py`, the anti-corruption layer, may import this module (VIS-I1 S1.4)."""

from __future__ import annotations

import asyncio
from collections.abc import Awaitable, Callable, Mapping
from typing import Any

from socratic_ai_tutor.family.contracts import VISION, GateToken, ProcessorEntry, ProcessorGuard, ProcessorNotPermitted
from socratic_ai_tutor.shared.learnerdata import Frame

from ..application.ports import PartnerUnavailable

Send = Callable[[bytes], Awaitable[Mapping[str, Any]]]


class NuanceClient:
    def __init__(self, send: Send, *, guard: ProcessorGuard, timeout_s: float = 1.0) -> None:
        if not timeout_s > 0:
            raise ValueError("a timeout is positive")
        self._send, self._guard, self.timeout_s = send, guard, timeout_s

    @property
    def entry(self) -> ProcessorEntry:
        """The registry entry this client was built for: what the account holder was shown and accepted."""
        return self._guard.entry

    async def post_frame(self, frame: Frame, *, permit: GateToken) -> Mapping[str, Any]:
        try:
            pending = self._guard.call(permit, VISION, lambda: self._send(frame.reveal()))  # the pixels are read only once permitted
            return await asyncio.wait_for(pending, self.timeout_s)
        except ProcessorNotPermitted:
            raise
        except TimeoutError as exc:
            raise PartnerUnavailable("the partner did not answer in time") from exc
        except PartnerUnavailable:
            raise
        except Exception as exc:  # a transport failure: one failed frame is dropped, never retried
            raise PartnerUnavailable("the partner could not be reached") from exc
