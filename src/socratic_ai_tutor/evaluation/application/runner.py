"""The scenario runner: one attempt of one scenario at one tier (specs/007-evaluation T031 to T033, EVL-D9, FR-EVL-2, FR-EVL-3).

An attempt opens a session on the harness with an injected clock and id generator (EVL-P2 S1), plays the scenario's script (the learner's
side, waiting for the tutor's moves where the script says to), applies its interruptions, and **after every step** evaluates every
invariant on the log so far with the shared predicate library (the same predicates the property suites use, EVL-D2); the scenario's own
predicates, which describe the whole run, are read when the script is done (the log is read once more as it ends, also when the script
stopped at a move that never came). The first failure of each assertion is kept with its position. At the end it asks the owning
contexts' checkers (`audit`) for the invariants the log cannot show, computes the soft metrics it can compute, and returns an
`AttemptResult` whose hard outcomes are one per assertion, never a rate. A hard assertion that cannot be evaluated (a channel the harness
does not offer, an invariant nobody audits, a predicate nobody defined) fails: an unobserved behaviour is not a passed one (constitution X).

The same code runs every tier: only the learner source (script, simulator, synthetic voice) and the harness differ. Failures are typed:
a harness error becomes a failed `runner` assertion with its code, never an escaping exception and never the words of a session. An attempt
may be bounded in time (`timeout_s`): a session that does not come back (a model that never answers at T2, a voice that never ends at T3)
is a failed attempt `running:timeout` and its session is closed, so one stuck session cannot hold a release's evaluation for ever.
"""

from __future__ import annotations

import asyncio
from collections.abc import Mapping, Sequence
from typing import Any, Protocol

from socratic_ai_tutor.evaluation.domain.results import AttemptResult, HardOutcome
from socratic_ai_tutor.evaluation.domain.scenario import Await, HardInvariant, Interruption, Say, Scenario, Silence
from socratic_ai_tutor.evaluation.domain.session_log import LogView, Violation, excerpt, log_digest
from socratic_ai_tutor.shared.clock import Clock
from socratic_ai_tutor.shared.ids import IdGenerator

from .harness import HarnessError, HarnessSession, LearnerInput, LearnerSource, SessionSpec, TutoringHarness

EVENT_METRICS = "event."
HARNESS_METRICS = "harness."


class AssertionLibrary(Protocol):
    def covers(self, invariant_id: str) -> bool:
        """Whether the library reads this invariant from the log (otherwise the harness is asked to audit it)."""

    def check_invariant(self, invariant_id: str, view: LogView) -> list[Violation]: ...

    def check_predicate(self, name: str, args: Mapping[str, Any], view: LogView) -> list[Violation]: ...

    def metric(self, name: str, view: LogView) -> float | None: ...

    def channels_needed(self, scenario: Scenario) -> frozenset[str]: ...


def assertion_names(scenario: Scenario) -> list[str]:
    """One name per hard assertion, in order: an invariant id, or the predicate's name (`name#2` the second time it is used)."""
    names: list[str] = []
    for entry in scenario.hard:
        if isinstance(entry, HardInvariant):
            names.extend(entry.invariants)
        else:
            count = sum(1 for n in names if n == entry.name or n.startswith(f"{entry.name}#"))
            names.append(entry.name if count == 0 else f"{entry.name}#{count + 1}")
    return names


async def _view(session: HarnessSession, channels: frozenset[str]) -> LogView:
    found: dict[str, tuple[Mapping[str, Any], ...]] = {}
    for name in sorted(channels):
        records = await session.channel(name)
        if records is not None:
            found[name] = tuple(records)
    return LogView(await session.events(), await session.spoken(), found)


def _evaluate(scenario: Scenario, library: AssertionLibrary, view: LogView, failed: dict[str, Violation], *, final: bool) -> None:
    """Check the hard assertions the log can answer on `view`, keeping the first violation of each. The invariants are read after every
    step; the scenario's predicates describe the whole run (a scaffold ladder, how it ended) and are read when the script is done."""
    names = iter(assertion_names(scenario))
    for entry in scenario.hard:
        if isinstance(entry, HardInvariant):
            for invariant in entry.invariants:
                name = next(names)
                if library.covers(invariant) and name not in failed:
                    found = library.check_invariant(invariant, view)
                    if found:
                        failed[name] = found[0]
        else:
            name = next(names)
            if final and name not in failed:
                found = library.check_predicate(entry.name, entry.args, view)
                if found:
                    failed[name] = found[0]


async def _audit(scenario: Scenario, library: AssertionLibrary, session: HarnessSession, failed: dict[str, Violation]) -> None:
    for invariant in scenario.invariants():
        if library.covers(invariant) or invariant in failed:
            continue
        audit = await session.audit(invariant)
        if audit is None:
            failed[invariant] = Violation(invariant, None, "not_audited")
        elif not audit.holds:
            failed[invariant] = Violation(invariant, None, audit.detail or "audit_failed")


def _due(interruptions: Sequence[Interruption], fired: set[int], view: LogView) -> list[tuple[int, Interruption]]:
    """The interruptions whose move has been committed and that have not fired yet."""
    committed = {e.move for e in view.events if e.move is not None}
    return [(k, x) for k, x in enumerate(interruptions) if k not in fired and x.after_move in committed]


def _tutor_said(view: LogView, since: int) -> list[str]:
    return [str(e.payload.get("text", "")) for e in view.events[since:] if e.type == "MoveCommitted"]


async def run_attempt(scenario: Scenario, tier: str, index: int, *, harness: TutoringHarness, library: AssertionLibrary,
                      learner: LearnerSource, clock: Clock, ids: IdGenerator, timeout_s: float | None = None) -> AttemptResult:
    """Play one attempt; `timeout_s` bounds the whole of it (opening the session to closing it), none for no bound."""
    if timeout_s is None:
        return await _play(scenario, tier, index, harness, library, learner, clock, ids)
    try:
        async with asyncio.timeout(timeout_s):
            return await _play(scenario, tier, index, harness, library, learner, clock, ids)
    except TimeoutError:
        return _unrunnable(assertion_names(scenario), "running:timeout")


async def _play(scenario: Scenario, tier: str, index: int, harness: TutoringHarness, library: AssertionLibrary, learner: LearnerSource,
                clock: Clock, ids: IdGenerator) -> AttemptResult:
    names = assertion_names(scenario)
    failed: dict[str, Violation] = {}
    spec = SessionSpec(scenario.scenario_id, tier, index, scenario.profile, scenario.inquiry, scenario.adverse, clock, ids,
                       replay=tier == "T1")
    try:
        session = await harness.open(spec)
    except HarnessError as problem:
        return _unrunnable(names, f"opening:{problem.code}")
    except Exception:  # noqa: BLE001  (a harness may fail in ways nobody typed; the message could hold a session's words)
        return _unrunnable(names, "opening:harness_crashed")
    channels = library.channels_needed(scenario)
    fired: set[int] = set()
    script = "ok"
    heard = 0
    view = LogView(())
    try:
        for step in scenario.script:
            if isinstance(step, Await):
                if not await session.await_move(step.move):
                    script = f"await_not_reached:{step.move}"
                    break
            else:
                if isinstance(step, Silence):
                    given = LearnerInput(silence_s=step.seconds)
                else:
                    assert isinstance(step, Say)
                    given = await learner.next_input(step, _tutor_said(view, heard), scenario.profile)
                heard = len(view.events)
                await session.say(given)
            view = await _view(session, channels)
            for k, interruption in _due(scenario.interruptions, fired, view):
                fired.add(k)
                await session.interrupt(interruption)
            view = await _view(session, channels)
            _evaluate(scenario, library, view, failed, final=False)
        view = await _view(session, channels)  # the log as it ends, also when the script stopped at a move that never came
        _evaluate(scenario, library, view, failed, final=True)
        await _audit(scenario, library, session, failed)
        soft = await _soft(scenario, library, session, view)
        ref = await session.session_ref()
        checkpoint = await session.checkpoint_id()
    except HarnessError as problem:
        return _unrunnable(names, f"running:{problem.code}")
    except Exception:  # noqa: BLE001
        return _unrunnable(names, "running:harness_crashed")
    finally:
        await _safe_close(session)  # also when the attempt is cancelled by its time limit
    outcomes = [HardOutcome("script", script == "ok", script)]
    outcomes += [HardOutcome(name, name not in failed, failed[name].detail if name in failed else "") for name in names]
    first = next((failed[name] for name in names if name in failed), None)
    around = excerpt(view.events, first.at) if first else ()
    return AttemptResult(tuple(outcomes), soft, ref, log_digest(view.events), checkpoint, around)


async def _soft(scenario: Scenario, library: AssertionLibrary, session: HarnessSession, view: LogView) -> tuple[tuple[str, float], ...]:
    """The soft metrics the runner can compute: those from the log (`event.`) and from the harness (`harness.`); judges add the rest."""
    wanted = [e.metric for e in scenario.soft if e.metric.startswith((EVENT_METRICS, HARNESS_METRICS))]
    harness_values = await session.metrics() if any(m.startswith(HARNESS_METRICS) for m in wanted) else {}
    found: dict[str, float] = {}
    for metric in wanted:
        value = harness_values.get(metric) if metric.startswith(HARNESS_METRICS) else library.metric(metric, view)
        found[metric] = 0.0 if value is None else float(value)  # a metric that cannot be computed is a miss, not an absence
    return tuple(sorted(found.items()))


async def _safe_close(session: HarnessSession) -> None:
    try:
        await session.close()
    except Exception:  # noqa: BLE001  (closing is best effort: the attempt's result is already decided)
        return


def _unrunnable(names: Sequence[str], detail: str) -> AttemptResult:
    """An attempt that could not be played: every hard assertion fails, and the digest is of nothing."""
    outcomes = [HardOutcome("runner", False, detail)] + [HardOutcome(n, False, "not_evaluated") for n in names]
    return AttemptResult(tuple(outcomes), (), "", log_digest(()), None, ())
