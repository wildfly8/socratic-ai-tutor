"""The dead letters of the outbox relay: what is looked at, what a requeue may name, and the loop of a delivery that dies, is put back and is
delivered (specs/009-platform T044, FR-PLT-10, PLT-D20). The store is in memory; `tests/integration/platform/test_deadletters_pg.py` runs the
same scenarios on PostgreSQL. Synthetic rows only."""

from __future__ import annotations

import asyncio
from datetime import UTC, datetime

import pytest

from socratic_ai_tutor.platform.application.deadletters import DeadLetter, NothingNamed, Requeued, Selection, dead_letters, requeue
from socratic_ai_tutor.platform.application.relay import Relay
from socratic_ai_tutor.platform.contracts.outbox import GiveUp, OutboxRow
from socratic_ai_tutor.platform.domain.outbox import OutboxSource, RetryPolicy
from socratic_ai_tutor.shared.clock import ManualClock
from tests.unit.platform.doubles import MemoryDeadLetters, MemoryRelayStore

SOURCE, OTHER = "tutoring.outbox", "family.outbox"
EVIDENCE = "tutoring.evidence"
AT = datetime(2027, 1, 18, 3, 0, tzinfo=UTC)


def letter(number: int, source: str = SOURCE, row: str = "1", handler: str = "progress.evidence", code: str = "timeout") -> DeadLetter:
    return DeadLetter(number, source, row, handler, EVIDENCE, 4, code, AT)


class ScriptedStore:
    """A store whose dead letters are given, that puts back the ones it is told to, and remembers what it was asked."""

    def __init__(self, letters: list[DeadLetter], refuses: set[int] | None = None) -> None:
        self.letters, self.refuses = letters, refuses or set()
        self.listed: list[str | None] = []
        self.put_back: list[tuple[int, datetime]] = []

    async def dead(self, source: str | None) -> list[DeadLetter]:
        self.listed.append(source)
        return [item for item in self.letters if source is None or item.source == source]

    async def requeue(self, item: DeadLetter, now: datetime) -> bool:
        if item.id in self.refuses:
            return False
        self.put_back.append((item.id, now))
        return True


def run(coroutine):
    return asyncio.run(coroutine)


# --- what a requeue may name -------------------------------------------------------------------------------------------------------


def test_a_requeue_names_a_row_or_says_everything_and_nothing_else() -> None:
    with pytest.raises(NothingNamed, match="^name a row, or say everything$"):
        Selection(SOURCE)
    with pytest.raises(NothingNamed, match="^name a row, or say everything$"):
        Selection(SOURCE, handler="progress.evidence")  # a handler is named with its row
    with pytest.raises(NothingNamed, match="^everything is not a row or a handler$"):
        Selection(SOURCE, row_id="1", everything=True)
    with pytest.raises(NothingNamed, match="^everything is not a row or a handler$"):
        Selection(SOURCE, handler="progress.evidence", everything=True)
    assert Selection(SOURCE, row_id="1") and Selection(SOURCE, row_id="1", handler="progress.evidence") and Selection(SOURCE, everything=True)
    assert isinstance(NothingNamed("x"), ValueError)  # the command line reports it as a bad request


def test_a_selection_selects_by_table_row_and_handler() -> None:
    row = Selection(SOURCE, row_id="1")
    assert row.selects(letter(1)) and row.selects(letter(2, handler="family.portal"))
    assert not row.selects(letter(3, row="2")) and not row.selects(letter(4, source=OTHER))  # another row; another table, same row id
    one = Selection(SOURCE, row_id="1", handler="progress.evidence")
    assert one.selects(letter(1)) and not one.selects(letter(2, handler="family.portal"))
    everything = Selection(SOURCE, everything=True)
    assert everything.selects(letter(1)) and everything.selects(letter(2, row="9", handler="family.portal"))
    assert not everything.selects(letter(3, source=OTHER))  # everything of one table, never of the others


# --- looking and putting back ------------------------------------------------------------------------------------------------------


def test_the_dead_letters_are_those_the_store_says_of_one_table_or_of_all() -> None:
    store = ScriptedStore([letter(1), letter(2, source=OTHER, row="5")])
    assert [item.id for item in run(dead_letters(store))] == [1, 2] and store.listed == [None]
    assert [item.id for item in run(dead_letters(store, OTHER))] == [2] and store.listed == [None, OTHER]
    assert run(dead_letters(ScriptedStore([]))) == []


def test_a_requeue_puts_back_what_the_selection_names_at_the_time_of_now_and_counts_what_it_could_not() -> None:
    store = ScriptedStore(
        [letter(1), letter(2, handler="family.portal"), letter(3, row="2"), letter(4, source=OTHER, row="1"), letter(5, row="3")],
        refuses={5},
    )
    clock = ManualClock(AT)
    assert run(requeue(store, clock, Selection(SOURCE, row_id="1"))) == Requeued(2, 0)
    assert store.put_back == [(1, AT), (2, AT)] and store.listed == [SOURCE]  # the table's letters only are even looked at
    clock.advance(60)
    assert run(requeue(store, clock, Selection(SOURCE, everything=True))) == Requeued(3, 1)  # 1, 2, 3 again; 5 was put back by another
    assert [number for number, _ in store.put_back[2:]] == [1, 2, 3] and {at for _, at in store.put_back[2:]} == {clock.now()}
    assert run(requeue(store, clock, Selection(SOURCE, row_id="7"))) == Requeued(0, 0)  # nothing dead there: nothing happens
    assert run(requeue(store, clock, Selection(SOURCE, row_id="1", handler="family.portal"))) == Requeued(1, 0)
    assert store.put_back[-1][0] == 2


def test_every_delivery_that_someone_put_back_meanwhile_is_counted_and_not_only_the_first() -> None:
    store = ScriptedStore([letter(1), letter(2, row="2"), letter(3, row="3"), letter(4, row="4")], refuses={2, 3, 4})
    assert run(requeue(store, ManualClock(AT), Selection(SOURCE, everything=True))) == Requeued(1, 3)


def test_the_result_of_a_requeue_is_two_counts() -> None:
    assert Requeued() == Requeued(0, 0) and Requeued(3, 1).requeued == 3 and Requeued(3, 1).skipped == 1


# --- the loop: dies, is put back, is delivered -----------------------------------------------------------------------------------------


class Handler:
    def __init__(self, broken: bool) -> None:
        self.broken, self.attempts = broken, []

    async def handle(self, row: OutboxRow) -> None:
        self.attempts.append(row.attempt)
        if self.broken:
            raise GiveUp("cannot_apply")


def wire(handlers: dict[str, Handler]) -> tuple[Relay, MemoryRelayStore, MemoryDeadLetters, ManualClock]:
    store, clock = MemoryRelayStore(), ManualClock(AT)
    relay = Relay(store, clock, policy=RetryPolicy(max_attempts=3, base_delay_s=1.0))
    for name, handler in handlers.items():
        relay.register(OutboxSource(SOURCE), EVIDENCE, name, handler)
    return relay, store, MemoryDeadLetters(store), clock


def test_a_delivery_that_died_is_put_back_and_delivered_with_the_attempt_of_a_redelivery_and_the_row_is_done_again() -> None:
    broken, steady = Handler(broken=True), Handler(broken=False)
    relay, store, dead, clock = wire({"progress.evidence": broken, "family.portal": steady})
    row = store.add(SOURCE, EVIDENCE, {"event_id": "evt-1"})
    run(relay.run_once())
    assert store.done(SOURCE) == [row] and steady.attempts == [1] and broken.attempts == [1]  # given up on at the handler's word: done
    listed = run(dead_letters(dead))
    assert [(item.source, item.row_id, item.handler, item.topic, item.code) for item in listed] == [(SOURCE, row, "progress.evidence", EVIDENCE, "cannot_apply")]
    broken.broken = False  # the cause is mended
    assert run(requeue(dead, clock, Selection(SOURCE, row_id=row))) == Requeued(1, 0)
    assert store.done(SOURCE) == []  # the row is open again, and only the dead handler is due
    assert run(relay.run_once()).delivered == 1
    assert broken.attempts == [1, 2] and steady.attempts == [1]  # the redelivery says so (attempt 2); the delivered handler is not called again
    assert store.done(SOURCE) == [row] and run(dead_letters(dead)) == []  # nothing is dead any more


def test_a_delivery_that_dies_again_after_a_requeue_is_listed_once_with_its_latest_burial() -> None:
    broken = Handler(broken=True)
    relay, store, dead, clock = wire({"progress.evidence": broken})
    row = store.add(SOURCE, EVIDENCE, {"event_id": "evt-1"})
    run(relay.run_once())
    first = run(dead_letters(dead))[0].id
    run(requeue(dead, clock, Selection(SOURCE, row_id=row)))
    run(relay.run_once())  # still broken: buried again
    listed = run(dead_letters(dead))
    assert len(listed) == 1 and listed[0].id > first and len(store.dead_letters) == 2  # the history keeps both burials


def test_a_row_that_was_purged_cannot_be_put_back_and_one_put_back_twice_is_put_back_once() -> None:
    broken = Handler(broken=True)
    relay, store, dead, clock = wire({"progress.evidence": broken})
    kept, purged = store.add(SOURCE, EVIDENCE, {"n": 1}), store.add(SOURCE, EVIDENCE, {"n": 2})
    run(relay.run_once())
    store.tables[SOURCE] = [r for r in store.tables[SOURCE] if str(r.id) != purged]
    assert run(requeue(dead, clock, Selection(SOURCE, everything=True))) == Requeued(1, 1)
    assert run(requeue(dead, clock, Selection(SOURCE, row_id=kept))) == Requeued(0, 0)  # it is pending now, not dead
