"""The turn driver (specs/001-tutoring contracts/turn-graph.md "The driver (not a node)"; TUT-D6, TUT-Q8, TUT-Q11; T162): what is not a step
of the turn and still has to happen for a lesson to go on. It imports no framework: it feeds the graph through the facade of `graph.py`
(`run`, `deliver`) and reads the event store, which is the truth.

* **Held utterances.** A contribution that arrives while a run is in progress is held (at most `max_held`, in arrival order; one more is
  refused, never dropped silently). When the session waits, the first held one is offered to `ingest`; the input guard runs when it is
  taken, because it is the graph's own `guard_in`, not a check of the driver.
* **The silence timer.** Armed when the session waits for an answer; it fires after `silence_s` and delivers a `Silence` whose id derives
  from the prompt's (`nodes.silence`, TUT-D3), so a restart that fires it again records nothing twice. After two consecutive silences with
  no speech in between (counted from the log, so a restart does not forget them) the session is paused, `NoResponse`, through the service's
  `pause`. `silence_s` is configuration and **must be longer than the voice gateway's silence window**: a value that is not longer than
  `END_SILENCE_MS_MAX` (006 VOX-D23, 6,000 ms) is refused.
* **The budget timer.** Armed from the log's active time (the domain accrues time only from the commands it receives); when it fires, the
  silence of the open prompt carries the instant to the log, the budget is then spent, and the turn that follows decides `WrapUp` (TUT-I9);
  a session that is not waiting starts a fresh run at `entry`.
* **Fencing.** The driver holds the epoch of its connection; once the store's epoch is another, it does nothing more: no run, no timer, no
  held utterance is delivered (S-P2.5).
* **Connections.** The first run of a started session begins at `entry`; a (re)connection begins at `resume`, which ends at `entry`
  (the welcome back is the first move). After a restart `rearm()` re-derives the timers from `next(rehydrate(store))`.

The defaults are PROVISIONAL configuration (TUT-Q8: three held utterances; TUT-Q11: 20 s of silence): nothing else in the application
reads them. Time comes from the injected clock, and `tick()` is the only thing that looks at it, so a test drives the timers with a fake
clock."""

from __future__ import annotations

import threading
from collections import deque
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Any, Protocol

from socratic_ai_tutor.shared.clock import Clock
from socratic_ai_tutor.shared.scope import LearnerScope
from socratic_ai_tutor.tutoring.domain import PauseReason, rehydrate
from socratic_ai_tutor.tutoring.domain.resume import NextKind, next_step

from .nodes import silence
from .ports import StoredEvent

END_SILENCE_MS_MAX = 6_000
"""The upper bound of the voice gateway's silence window (`end_silence_ms`, 800 to 6,000 ms; 006 VOX-D23, VOX-Q18)."""
CONSECUTIVE_SILENCES_TO_PAUSE = 2

TAKEN, HELD, REFUSED, FENCED, PAUSED, CLOSED, IDLE = "taken", "held", "refused", "fenced", "paused", "closed", "idle"


class DriverConfigError(ValueError):
    """The configuration would make the driver step on the voice gateway or hold nothing."""


@dataclass(frozen=True)
class DriverConfig:
    silence_s: float = 20.0  # PROVISIONAL (TUT-D6, TUT-Q11)
    max_held: int = 3  # PROVISIONAL (TUT-Q8)

    def __post_init__(self) -> None:
        if self.silence_s * 1000 <= END_SILENCE_MS_MAX:
            raise DriverConfigError("the silence timer must be longer than the voice gateway's silence window")
        if self.max_held < 0:
            raise DriverConfigError("a driver holds no fewer than none")


class Runner(Protocol):
    """What the driver needs of the graph (`graph.TurnGraph` is one)."""

    def run(self, session_id: str, learner_id: str, epoch: int, connection_id: str, feed: Any = None, *, start: str = "entry") -> Any: ...

    def deliver(self, session_id: str, learner_id: str, epoch: int, connection_id: str, contribution: Mapping[str, Any]) -> Any: ...


class Reader(Protocol):
    def read(self, scope: LearnerScope, session_id: str) -> Sequence[StoredEvent]: ...


class Pauser(Protocol):
    def pause(self, scope: LearnerScope, session_id: str, reason: Any, cause: str) -> Any: ...


@dataclass(frozen=True)
class Delivered:
    """What `hear` did with a contribution: `outcome` is `taken`, `held`, `refused` (the hold is full, or the session is paused or
    closed) or `fenced`."""

    outcome: str


class TurnDriver:
    def __init__(
        self,
        runner: Runner,
        store: Reader,
        pauser: Pauser,
        clock: Clock,
        scope: LearnerScope,
        session_id: str,
        connection_id: str,
        config: DriverConfig | None = None,
    ) -> None:
        self._runner, self._store, self._pauser, self._clock = runner, store, pauser, clock
        self._scope, self._session, self._connection = scope, session_id, connection_id
        self._config = config or DriverConfig()
        self._held: deque[Mapping[str, Any]] = deque()
        self._lock = threading.Lock()
        self._busy = False
        self._epoch: int | None = None
        self._fenced = False
        self._waiting = False
        self._silence_at: datetime | None = None
        self._silence_prompt: str | None = None
        self._budget_at: datetime | None = None

    # --- reading the store ------------------------------------------------------------------------------------------------------

    def _state(self) -> tuple[Sequence[StoredEvent], Any]:
        events = self._store.read(self._scope, self._session)
        return events, rehydrate(item.event for item in events)

    @property
    def config(self) -> DriverConfig:
        return self._config

    @property
    def held(self) -> int:
        return len(self._held)

    @property
    def fenced(self) -> bool:
        return self._fenced

    @property
    def silence_due_at(self) -> datetime | None:
        return self._silence_at

    @property
    def budget_due_at(self) -> datetime | None:
        return self._budget_at

    def _check_fence(self, state: Any) -> bool:
        if self._epoch is not None and (state is None or state.epoch != self._epoch):
            self._fenced, self._silence_at, self._budget_at = True, None, None
            self._held.clear()
        return self._fenced

    # --- connecting -------------------------------------------------------------------------------------------------------------

    def connect(self) -> str:
        """The first run of the connection: `entry` for a session that has only started, `resume` for one that has gone on (a reconnection,
        a restart of the process). Returns what the driver is now: `idle` (waiting for the learner), `paused`, `closed` or `fenced`."""
        events, state = self._state()
        if state is None:
            return CLOSED
        start = "entry" if len(events) <= 1 else "resume"
        with self._running():
            self._runner.run(self._session, self._scope.learner_id, state.epoch, self._connection, None, start=start)
        _, state = self._state()
        self._epoch = state.epoch
        return self._settle(state)

    def rearm(self) -> str:
        """After a restart of the process: the epoch and the timers, re-derived from `next(rehydrate(store))`; no run is started."""
        _, state = self._state()
        if state is None:
            return CLOSED
        self._epoch = state.epoch
        return self._settle(state)

    # --- the learner ------------------------------------------------------------------------------------------------------------

    def hear(self, contribution: Mapping[str, Any]) -> Delivered:
        """A contribution of the learner. While a run is in progress it is held; otherwise it is delivered to the waiting thread."""
        with self._lock:
            if self._busy:
                return self._hold(contribution)
        _, state = self._state()
        if self._check_fence(state):
            return Delivered(FENCED)
        if state.status.terminal or state.status.value == "Paused":
            return Delivered(REFUSED)
        self._silence_at = None  # the learner speaks: the timer of the prompt is over
        self._deliver(contribution)
        return Delivered(TAKEN)

    def _hold(self, contribution: Mapping[str, Any]) -> Delivered:
        if len(self._held) >= self._config.max_held:
            return Delivered(REFUSED)
        self._held.append(dict(contribution))
        return Delivered(HELD)

    def _deliver(self, contribution: Mapping[str, Any]) -> None:
        with self._running():
            assert self._epoch is not None
            self._runner.deliver(self._session, self._scope.learner_id, self._epoch, self._connection, contribution)
        self._offer_held()

    def _offer_held(self) -> None:
        while self._held:
            _, state = self._state()
            if self._check_fence(state) or state is None or state.status.terminal or not state.phase.awaiting:
                break
            with self._running():
                assert self._epoch is not None
                self._runner.deliver(self._session, self._scope.learner_id, self._epoch, self._connection, self._held.popleft())
        _, state = self._state()
        if state is not None:
            self._settle(state)

    # --- the timers -------------------------------------------------------------------------------------------------------------

    def _settle(self, state: Any) -> str:
        """Arm or clear the timers for the state the store holds now and say what the driver is."""
        if self._check_fence(state):
            return FENCED
        if state.status.terminal:
            self._silence_at = self._budget_at = None
            return CLOSED
        if state.status.value == "Paused":
            self._silence_at = self._budget_at = None
            return PAUSED
        following = next_step(state)  # the log alone says whether the session waits for the learner (`ReAsk`)
        self._waiting = following is not None and following.kind is NextKind.REASK
        now = self._clock.now()
        prompt = state.last_prompt
        if self._waiting and prompt is not None:
            if self._silence_prompt != prompt.pid or self._silence_at is None:
                self._silence_at, self._silence_prompt = now + timedelta(seconds=self._config.silence_s), prompt.pid
        else:
            self._silence_at = None
        params = state.plan.params
        left = timedelta(seconds=params.budget_s - params.wrap_up_reserve_s) - state.active
        self._budget_at = now + max(left, timedelta(0))
        return IDLE

    def tick(self) -> str:
        """Fire the timers that are due now (the only place the driver reads the clock for its timers)."""
        with self._lock:
            if self._busy or self._fenced:
                return FENCED if self._fenced else IDLE
        events, state = self._state()
        if self._check_fence(state):
            return FENCED
        if state is None or state.status.terminal:
            return CLOSED
        now = self._clock.now()
        if self._budget_at is not None and now >= self._budget_at and state.status.value == "Active":
            self._budget_at = None
            if self._waiting and self._silence_prompt is not None:
                # time reaches the log only through a command: the silence of the open prompt carries this instant, the active time
                # then passes the budget, and the turn that follows decides `WrapUp` (TUT-I9)
                self._deliver(silence(self._silence_prompt, now))
            else:
                with self._running():
                    assert self._epoch is not None
                    self._runner.run(self._session, self._scope.learner_id, self._epoch, self._connection, None, start="entry")
            return self._settle(self._state()[1])
        if self._silence_at is not None and now >= self._silence_at and self._waiting and self._silence_prompt is not None:
            prompt, self._silence_at = self._silence_prompt, None
            self._deliver(silence(prompt, now))
            events, state = self._state()
            if state is not None and not state.status.terminal and self._consecutive_silences(events) >= CONSECUTIVE_SILENCES_TO_PAUSE:
                self._pauser.pause(self._scope, self._session, PauseReason.NO_RESPONSE, f"silence-{prompt}")
            return self._settle(self._state()[1])
        return IDLE

    @staticmethod
    def _consecutive_silences(events: Sequence[StoredEvent]) -> int:
        """The responses at the end of the log that are silences, with no speech between them (the log is the memory, not the driver)."""
        count = 0
        for item in reversed(events):
            label = getattr(getattr(item.event, "label", None), "value", None)
            if label is None:
                continue
            if label != "Silence":
                break
            count += 1
        return count

    # --- a run in progress ------------------------------------------------------------------------------------------------------

    def _running(self) -> _Running:
        return _Running(self)


class _Running:
    def __init__(self, driver: TurnDriver) -> None:
        self._driver = driver

    def __enter__(self) -> None:
        with self._driver._lock:
            self._driver._busy = True

    def __exit__(self, *exc: object) -> None:
        with self._driver._lock:
            self._driver._busy = False


__all__ = [
    "CLOSED",
    "CONSECUTIVE_SILENCES_TO_PAUSE",
    "END_SILENCE_MS_MAX",
    "FENCED",
    "HELD",
    "IDLE",
    "PAUSED",
    "REFUSED",
    "TAKEN",
    "Delivered",
    "DriverConfig",
    "DriverConfigError",
    "TurnDriver",
]
