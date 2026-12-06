"""The outbox relay: hands each row of a context's outbox to the handlers of its topic, at least once (specs/009-platform T011,
FR-PLT-10, PLT-D8).

One claim at a time: the store locks a row (`FOR UPDATE SKIP LOCKED`, so that two relays never take the same row), the relay runs
the row's handlers that are due, records what became of each (delivered, retry at a time, given up) and, when every handler of the
topic has delivered or been given up on, finishes the row. All of it is one transaction, so a crash anywhere before the end changes
nothing and the row is delivered again: that is the at-least-once guarantee, and idempotency is the handlers' (`contracts.outbox`).

A failed handler is tried again after an exponentially growing delay (`domain.outbox.decide`) and after `max_attempts` it is a dead
letter. What is kept and counted about a failure is a code and a number: a handler's exception message may hold a learner's words, so
it is never read. Nothing here ends the loop: a store that is away is waited for, a handler that hangs is cut off by its timeout.
"""

from __future__ import annotations

import asyncio
import contextlib
from collections.abc import Collection, Mapping
from contextlib import AbstractAsyncContextManager
from dataclasses import dataclass, replace
from datetime import datetime, timedelta
from typing import Protocol

from socratic_ai_tutor.platform.contracts.outbox import GiveUp, OutboxHandler, OutboxRow, RetryLater
from socratic_ai_tutor.shared.clock import Clock

from ..domain.outbox import Dead, OutboxSource, Retry, RetryPolicy, decide, failure_code
from ..domain.telemetry import Level, is_name
from .telemetry import Telemetry

__all__ = ["Claim", "HandlerState", "Registration", "Relay", "RelayCounts", "RelayStore"]

DELIVERED, PENDING, DEAD = "delivered", "pending", "dead"
MAX_BACKOFF_S = 30.0


@dataclass(frozen=True)
class HandlerState:
    """Where one handler stands on one row. `pending` waits for `next_attempt_at`."""

    status: str  # delivered, pending or dead
    attempts: int
    next_attempt_at: datetime | None = None


class Claim(Protocol):
    """A row the store has locked, and the means to record what became of it; all of it commits or none of it does."""

    @property
    def row(self) -> OutboxRow: ...

    @property
    def states(self) -> Mapping[str, HandlerState]: ...

    async def mark(self, handler: str, state: HandlerState, code: str | None) -> None: ...

    async def finish(self) -> None: ...


class RelayStore(Protocol):
    def claim(self, source: OutboxSource, topics: Collection[str], now: datetime) -> AbstractAsyncContextManager[Claim | None]:
        """The oldest row of `source`, of one of `topics`, that no other relay holds and that has a handler due at `now` (never tried,
        or waiting for a time that has come), locked until the block ends; `None` when there is none. The block commits when it ends
        normally and rolls back when it raises."""


@dataclass(frozen=True)
class Registration:
    """A handler and the name its delivery state is remembered by; the table and the topic it serves are the key it is kept under."""

    name: str
    handler: OutboxHandler


@dataclass(frozen=True)
class RelayCounts:
    rows: int = 0  # claimed
    delivered: int = 0
    retried: int = 0
    dead: int = 0
    finished: int = 0  # rows done

    def __add__(self, other: RelayCounts) -> RelayCounts:
        return RelayCounts(self.rows + other.rows, self.delivered + other.delivered, self.retried + other.retried,
                           self.dead + other.dead, self.finished + other.finished)


class Relay:
    def __init__(
        self,
        store: RelayStore,
        clock: Clock,
        *,
        policy: RetryPolicy | None = None,
        handler_timeout_s: float = 30.0,
        telemetry: Telemetry | None = None,
    ) -> None:
        if not handler_timeout_s > 0:
            raise ValueError("a handler's timeout is positive")
        self._store = store
        self._clock = clock
        self._policy = policy or RetryPolicy()
        self._timeout = handler_timeout_s
        self._telemetry = telemetry
        self._sources: dict[str, OutboxSource] = {}
        self._registrations: dict[tuple[str, str], list[Registration]] = {}
        self._totals = RelayCounts()

    @property
    def counts(self) -> RelayCounts:
        """What the relay has done since it started: counts, never content."""
        return self._totals

    def registrations(self) -> frozenset[tuple[str, str, str]]:
        """`(table, topic, handler name)` of every registration: what the composition root's completeness test compares with its table."""
        return frozenset((table, topic, r.name) for (table, topic), group in self._registrations.items() for r in group)

    def register(self, source: OutboxSource, topic: str, name: str, handler: OutboxHandler) -> None:
        """`handler` receives the rows of `topic` in `source`. `name` identifies it in the delivery state: keep it stable, it is
        what remembers that this handler has delivered a row."""
        if not (is_name(topic) and is_name(name)):
            raise ValueError("a topic and a handler's name are code names such as tutoring.evidence")
        known = self._sources.setdefault(source.name, source)
        if known != source:
            raise ValueError("a table is read with one set of columns")
        group = self._registrations.setdefault((source.name, topic), [])
        if any(existing.name == name for existing in group):
            raise ValueError("a topic has one handler of each name")
        group.append(Registration(name, handler))

    # -- running -----------------------------------------------------------------------------------------------------------

    async def run_once(self, limit: int = 100) -> RelayCounts:
        """Deliver what is due, at most `limit` rows, and return what this pass did."""
        done = RelayCounts()
        for name, source in self._sources.items():
            topics = sorted({topic for (table, topic) in self._registrations if table == name})
            while done.rows < limit:
                now = self._clock.now()
                async with self._store.claim(source, topics, now) as claim:
                    if claim is None:
                        break
                    done += await self._deliver(claim, now)
        self._totals += done
        return done

    async def run_forever(self, stop: asyncio.Event, *, poll_interval_s: float = 1.0) -> None:
        """Run passes until `stop` is set, waiting when there is nothing due. A store that is away is waited for, longer each time
        (at most 30 seconds); nothing but `stop` ends the loop."""
        failures = 0
        while not stop.is_set():
            try:
                passed = await self.run_once()
                failures = 0
            except Exception as error:  # noqa: BLE001  (the loop must outlive a store that is away; the error is summarised, not read)
                failures += 1
                passed = RelayCounts()
                if self._telemetry is not None:
                    self._telemetry.log(Level.ERROR, "unhandled.error", error=error, node="outbox.relay")
            if passed.rows == 0:
                wait = min(poll_interval_s * 2 ** min(failures, 8), MAX_BACKOFF_S) if failures else poll_interval_s
                with contextlib.suppress(TimeoutError):
                    await asyncio.wait_for(stop.wait(), timeout=wait)

    # -- one row -----------------------------------------------------------------------------------------------------------

    async def _deliver(self, claim: Claim, now: datetime) -> RelayCounts:
        row = claim.row
        registrations = self._registrations.get((row.source, row.topic))
        if not registrations:  # the store only returns rows of registered topics; if it did not, leave the row alone
            return RelayCounts(1)
        states = dict(claim.states)
        malformed = not isinstance(row.payload, Mapping)
        delivered = retried = dead = 0
        self._count("outbox.claimed", row, None)
        for registration in registrations:
            state = states.get(registration.name)
            if state is not None and (state.status != PENDING or (state.next_attempt_at is not None and state.next_attempt_at > now)):
                continue  # delivered, given up on, or waiting for a time that has not come
            attempts = (state.attempts if state is not None else 0) + 1
            failure: tuple[str, Retry | Dead] | None
            if malformed:  # a payload that is not an object cannot be handed to anyone: no handler can succeed
                failure = ("malformed_payload", Dead())
            else:
                failure = await self._attempt(registration, replace(row, attempt=attempts), attempts)
            if failure is None:
                states[registration.name] = HandlerState(DELIVERED, attempts)
                await claim.mark(registration.name, states[registration.name], None)
                delivered += 1
                self._count("outbox.delivered", row, registration.name)
                continue
            code, verdict = failure
            if isinstance(verdict, Retry):
                states[registration.name] = HandlerState(PENDING, attempts, now + timedelta(seconds=verdict.delay_s))
                retried += 1
                self._count("outbox.retried", row, registration.name)
            else:
                states[registration.name] = HandlerState(DEAD, attempts)
                dead += 1
                self._count("outbox.dead", row, registration.name)
                self._dead_letter(row, registration.name, attempts)
            await claim.mark(registration.name, states[registration.name], code)
        finished = all(states.get(r.name) is not None and states[r.name].status != PENDING for r in registrations)
        if finished:
            await claim.finish()
        return RelayCounts(1, delivered, retried, dead, 1 if finished else 0)

    async def _attempt(self, registration: Registration, row: OutboxRow, attempts: int) -> tuple[str, Retry | Dead] | None:
        """None when the handler delivered; else the failure's code and what to do about it."""
        try:
            await asyncio.wait_for(registration.handler.handle(row), timeout=self._timeout)
        except RetryLater as later:
            return later.code, decide(self._policy, attempts, requested_delay_s=later.delay_s)
        except GiveUp as giveup:
            return giveup.code, Dead()
        except TimeoutError:
            return "timeout", decide(self._policy, attempts)
        except Exception as error:  # noqa: BLE001  (any failure of a handler is a failure of that delivery; only its type is kept)
            return failure_code(error), decide(self._policy, attempts)
        return None

    # -- telemetry -----------------------------------------------------------------------------------------------------------

    def _count(self, metric: str, row: OutboxRow, handler: str | None) -> None:
        if self._telemetry is None:
            return
        fields = {"source": row.source, "topic": row.topic}
        if handler is not None:
            fields["handler"] = handler
        self._telemetry.count(metric, self._telemetry.attrs(**fields))

    def _dead_letter(self, row: OutboxRow, handler: str, attempts: int) -> None:
        if self._telemetry is not None:
            self._telemetry.log(
                Level.WARNING, "outbox.dead_letter",
                self._telemetry.attrs(source=row.source, topic=row.topic, handler=handler, attempts=attempts),
            )
