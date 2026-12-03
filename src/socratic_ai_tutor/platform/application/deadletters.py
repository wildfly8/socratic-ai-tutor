"""Dead letters: looking at the deliveries the relay gave up on, and putting them back for delivery (specs/009-platform T044, FR-PLT-10,
PLT-D20).

The relay buries a delivery after the policy's attempts, or at its handler's word, and keeps a code and a count and never the payload,
which stays in the context's own outbox row (`domain.outbox`). An operator looks at the dead letters here (`dead_letters`) and, once the
cause is mended (a handler that was fixed, a database that came back), puts the delivery back (`requeue`): it waits for the relay as a
delivery that failed once, so that the handler is called again with `attempt` above 1, and the context's outbox row is open again. Delivery
stays at least once: a handler that saw the row before sees it again, so it is idempotent (`contracts.outbox`).

A requeue names what it puts back: one row (all its dead handlers, or one), or everything of one outbox table when it says so. Nothing
here reads a payload, and what it reports is the same codes, counts and ids the table holds.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime
from typing import Protocol

from socratic_ai_tutor.shared.clock import Clock

__all__ = ["DeadLetter", "DeadLetterStore", "NothingNamed", "Requeued", "Selection", "dead_letters", "requeue"]


@dataclass(frozen=True)
class DeadLetter:
    """A delivery that is dead now: the handler on the row of `source`, why it was given up on (a code), and when."""

    id: int
    source: str  # the outbox table, `tutoring.outbox`
    row_id: str
    handler: str
    topic: str
    attempts: int
    code: str
    dead_at: datetime


class DeadLetterStore(Protocol):
    async def dead(self, source: str | None) -> Sequence[DeadLetter]:
        """The deliveries that are dead, one per (row, handler) and the latest burial of each, oldest first; of one outbox table, or
        of all of them."""
        ...

    async def requeue(self, letter: DeadLetter, now: datetime) -> bool:
        """Put the delivery back: due at `now`, the attempts of a fresh start, and the context's outbox row open again, all in one
        transaction. False, and nothing changed, when it is not dead any more (another operator was first) or its row is gone."""
        ...


class NothingNamed(ValueError):
    """A requeue that names neither a row nor everything: it would put back whatever happens to be dead."""


@dataclass(frozen=True)
class Selection:
    """Which dead letters of one outbox table to put back: those of `row_id` (of `handler` only, when it is given), or all of them."""

    source: str
    row_id: str | None = None
    handler: str | None = None
    everything: bool = False

    def __post_init__(self) -> None:
        if self.everything and (self.row_id is not None or self.handler is not None):
            raise NothingNamed("everything is not a row or a handler")
        if not self.everything and self.row_id is None:  # a handler alone is not a row either: it is named with its row
            raise NothingNamed("name a row, or say everything")

    def selects(self, letter: DeadLetter) -> bool:
        return (
            letter.source == self.source
            and (self.everything or letter.row_id == self.row_id)
            and (self.handler is None or letter.handler == self.handler)
        )


@dataclass(frozen=True)
class Requeued:
    requeued: int = 0
    skipped: int = 0  # not dead any more, or its outbox row is gone


async def dead_letters(store: DeadLetterStore, source: str | None = None) -> list[DeadLetter]:
    """What is dead now, of `source` or of every outbox table."""
    return list(await store.dead(source))


async def requeue(store: DeadLetterStore, clock: Clock, selection: Selection) -> Requeued:
    """Put back what `selection` names. Each delivery goes back in its own transaction, so what was put back before a failure stays
    back, and a delivery that someone else put back meanwhile is counted as skipped."""
    now = clock.now()
    done = skipped = 0
    for letter in await store.dead(selection.source):
        if not selection.selects(letter):
            continue
        if await store.requeue(letter, now):
            done += 1
        else:
            skipped += 1
    return Requeued(done, skipped)
