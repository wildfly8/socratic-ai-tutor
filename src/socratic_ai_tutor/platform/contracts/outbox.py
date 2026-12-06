"""The outbox relay as other contexts use it (specs/009-platform FR-PLT-10, PLT-D8): the row a handler receives, the handler's
interface, and the two ways a handler tells the relay that it failed.

A context writes its events to its own outbox table in the transaction of the change they announce (`outbox_ddl` is the table and
`outbox_grants` what the application's role, in whose process the relay runs, may do with it),
and registers one handler per topic it consumes. The relay hands each row to each handler of its topic **at least once**: a crash, a
timeout or a lost acknowledgement means the handler sees the row again, so a handler must be idempotent, keyed by `row.source` and
`row.row_id`, or by an event id in the payload (`002` LRN-P1: set semantics; `005` SAF-P1: one incident per source event).

A handler returns when it is done with the row, whatever it decided to do with it (applied, duplicate, dropped for lack of consent:
those are all deliveries). It raises `RetryLater` for a failure that may pass, `GiveUp` for one that will not, and anything else is
a failure that may pass. A failure is recorded by a code, never by its message: a message may hold a learner's words.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any, Protocol

from socratic_ai_tutor.platform.domain.outbox import OutboxSource, RetryPolicy, is_code, outbox_ddl, outbox_grants

__all__ = ["GiveUp", "OutboxHandler", "OutboxRow", "OutboxSource", "RetryLater", "RetryPolicy", "outbox_ddl", "outbox_grants"]


@dataclass(frozen=True)
class OutboxRow:
    """One row of a context's outbox as a handler receives it. `payload` is the decoded JSON object the producer wrote; it never
    appears in a `repr` because it may hold a learner's words."""

    source: str  # the outbox table, `tutoring.outbox`
    row_id: str  # its key in that table, as text
    topic: str  # `tutoring.evidence`
    payload: Mapping[str, Any] = field(repr=False)
    attempt: int = 1  # the number of this attempt by this handler, from 1: above 1 is a redelivery after a failure
    created_at: datetime | None = None


class OutboxHandler(Protocol):
    async def handle(self, row: OutboxRow) -> None: ...


class RetryLater(Exception):
    """The delivery failed for a reason that may pass (the database is away, a lock timed out). `delay_s` asks for at least that long
    before the next attempt; the relay's backoff may make it longer."""

    def __init__(self, code: str, *, delay_s: float | None = None) -> None:
        if not is_code(code):
            raise ValueError("a failure code is a short lower-case token")
        super().__init__(code)
        self.code = code
        self.delay_s = delay_s


class GiveUp(Exception):
    """The delivery failed for a reason that will not pass (the row cannot be decoded, the context refuses it for good): the relay
    records a dead letter now instead of trying again."""

    def __init__(self, code: str) -> None:
        if not is_code(code):
            raise ValueError("a failure code is a short lower-case token")
        super().__init__(code)
        self.code = code
