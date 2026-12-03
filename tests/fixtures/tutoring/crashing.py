"""A lesson driven through the death of its worker, the way the voice gateway and the supervisor do it (specs/001-tutoring TUT-P2): the
worker dies at a named point (`WorkerCrash`, a `BaseException`), a new worker starts on the checkpoint and the store, and the
gateway delivers again what it was not told was taken. Synthetic words only."""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

from socratic_ai_tutor.tutoring.application.runner import ChildUtterance, TurnRunner
from socratic_ai_tutor.tutoring.testing.doubles import WorkerCrash
from socratic_ai_tutor.tutoring.testing.world import SESSION, TutoringWorld, utterance
from tests.fixtures.tutoring.world import events, lesson, names

MAX_RESTARTS = 200


class CrashingLesson:
    """A started lesson whose worker may die; `say` and `silence` return when the lesson waits again."""

    def __init__(self, world: TutoringWorld | None = None) -> None:
        self.world, self.runner = lesson(world)
        self.epoch, self.connection = 1, "conn-1"
        self.restarts = 0
        self.number = 0

    def _restart(self) -> TurnRunner:
        self.restarts += 1
        self.runner = self.world.runner(SESSION, self.epoch, self.connection)
        return self.runner

    def run(self, action: Callable[[TurnRunner], Any], heard: ChildUtterance | None = None) -> None:
        current = action
        for _ in range(MAX_RESTARTS):
            try:
                current(self.runner)
                return
            except WorkerCrash:
                self._restart()

                def again(runner: TurnRunner, heard: ChildUtterance | None = heard) -> None:
                    runner.recover()
                    if heard is not None and heard.utterance_id not in self.world.acks.acked:
                        runner.submit(heard)  # the gateway sends it again: it was not told it was taken

                current = again
        raise AssertionError("the worker kept dying")

    def say(self, text: str, **changes: Any) -> ChildUtterance:
        self.number += 1
        heard = utterance(self.number, text, epoch=self.epoch, connection_id=self.connection, **changes)
        self.run(lambda runner: runner.submit(heard), heard)
        return heard

    def silence(self) -> None:
        self.run(lambda runner: runner.silence())

    def log(self) -> list[tuple[str, int, str]]:
        """What the store holds, as what must be the same with and without crashes: the shape of each event, its command id and,
        for a move, its words (event ids are the store's own and are not compared)."""
        out = []
        for stored in events(self.world):
            event = stored.event
            out.append((type(event).__name__, stored.version, getattr(event, "text", None) and event.cmd_id[:12] + ":" + event.text  # type: ignore[union-attr]
                        if type(event).__name__ == "MoveCommitted" else event.cmd_id[:12]))
        return out

    def shape(self) -> list[tuple[str, int, str]]:
        """The same without the words of the moves: what a worker that died many times in one turn must still leave (its attempts
        ran out, so its words may be the fallback's)."""
        return [(type(s.event).__name__, s.version, s.event.cmd_id[:12]) for s in events(self.world)]

    def names(self) -> list[str]:
        return names(self.world)
