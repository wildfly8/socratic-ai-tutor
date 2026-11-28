"""Helpers shared by the test suites. No real child data anywhere: every utterance and audio clip is synthetic."""

from __future__ import annotations

import asyncio
import hashlib
from collections.abc import Callable, Coroutine
from dataclasses import dataclass
from typing import Any, TypeVar

import httpx

from arkacademy.voice.application.ports import ProcessorEntry
from arkacademy.voice.domain.speech import SpeakMessage

T = TypeVar("T")


def run(coroutine: Coroutine[Any, Any, T]) -> T:
    """Run one coroutine to completion on a fresh event loop."""
    return asyncio.run(coroutine)


@dataclass(frozen=True)
class SyntheticDataOnly:
    """A permit for tests whose audio and text are synthetic, so no child's data reaches the processor.

    Product code never holds an always-true permit: the gateway passes `004-family`'s gate token (FAM-P2).
    """

    def permits(self, entry: ProcessorEntry) -> bool:
        return True


@dataclass(frozen=True)
class DenyAll:
    """A permit that refuses every processor, as a revoked or narrower consent would."""

    def permits(self, entry: ProcessorEntry) -> bool:
        return False


class ScriptedTransport:
    """An httpx mock transport that records every request and answers with a scripted response."""

    def __init__(self, respond: Callable[[httpx.Request], httpx.Response]) -> None:
        self.requests: list[httpx.Request] = []
        self._respond = respond

    def _handle(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        return self._respond(request)

    def client(self) -> httpx.AsyncClient:
        return httpx.AsyncClient(transport=httpx.MockTransport(self._handle))


def speak_message(text: str, *, kind: str = "Allow", text_hash: str | None = None) -> SpeakMessage:
    """A `speak` message as `001-tutoring` sends it (voice-protocol.md), hashed correctly unless told otherwise."""
    return SpeakMessage(
        session_id="session-synthetic-1",
        event_id="event-synthetic-1",
        text=text,
        text_hash=text_hash if text_hash is not None else hashlib.sha256(text.encode("utf-8")).hexdigest(),
        policy_version="policy-synthetic-1",
        kind=kind,
    )
