"""The adapters from an outbox row to a context's consumer (009 T094): the relay hands every handler an `OutboxRow`; the contexts' consumers
take what their own contracts say. Each adapter does that translation and nothing else, and says in a recorded code (never a message) when a
row is not what its contract describes: a payload that cannot be read does not become readable by another delivery, so it is `GiveUp`."""

from __future__ import annotations

from collections.abc import Callable
from datetime import datetime
from typing import Any

from socratic_ai_tutor.platform.contracts.outbox import GiveUp, OutboxHandler, OutboxRow
from socratic_ai_tutor.progress.application.consumer import EvidenceConsumer
from socratic_ai_tutor.progress.application.intake import Delivery
from socratic_ai_tutor.safety.application.incidents import AcknowledgementConsumer, IncidentConsumer

__all__ = ["PayloadHandler", "ProgressHandler", "acknowledgement", "incident", "progress"]


class ProgressHandler:
    """`002`'s evidence consumer for `tutoring.evidence` and `tutoring.lifecycle`: the row's payload carries the envelope (`001`'s
    session-events.md): `event_id`, `learner_id`, `session_id`, `schema`, `at` and the event's own `payload`."""

    def __init__(self, consumer: EvidenceConsumer) -> None:
        self._consumer = consumer

    async def handle(self, row: OutboxRow) -> None:
        body = row.payload
        try:
            delivery = Delivery(row.topic, body["event_id"], body["learner_id"], body["session_id"], body["schema"],
                                datetime.fromisoformat(body["at"]), body["payload"])
        except (KeyError, ValueError, TypeError) as error:
            raise GiveUp("malformed_envelope") from error
        await self._consumer.handle(delivery)


class PayloadHandler:
    """A consumer whose `handle(payload)` takes the row's payload as published (`005`'s three consumers decode and record a rejection
    themselves, so a row they reject is counted by them and is not retried)."""

    def __init__(self, handle: Callable[[object], Any]) -> None:
        self._handle = handle

    async def handle(self, row: OutboxRow) -> None:
        self._handle(row.payload)


def progress(consumer: EvidenceConsumer) -> OutboxHandler:
    return ProgressHandler(consumer)


def incident(consumer: IncidentConsumer) -> OutboxHandler:
    return PayloadHandler(consumer.handle)


def acknowledgement(consumer: AcknowledgementConsumer) -> OutboxHandler:
    return PayloadHandler(consumer.handle)
