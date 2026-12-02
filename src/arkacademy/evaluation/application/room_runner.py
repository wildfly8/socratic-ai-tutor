"""The room runner and the long-horizon runner (specs/007-evaluation FR-EVL-15, FR-EVL-17, EVL-D24, EVL-D26).

`run_room_attempt` plays one room scenario against a `FacilitationHarness`: the timeline, the faults and the drift injections in the
order of their
minutes on the harness's virtual clock (nothing waits: a 45-minute class is a loop), the plan's timers fired between them, a crash
followed by
the resume; it reads the invariants after every step, the scenario's predicates and the owning contexts' audits at the end, and reports
the soft
measures (`room.*`) of the run. The result is an `AttemptResult` like a lesson's, so the verdict, the run report and the gate take it as
it is.
A long-horizon run is the same call over a scenario that injects drift; its `LongHorizonReport` is `room_metrics.long_horizon_report`.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any, Protocol

from arkacademy.evaluation.domain.results import AttemptResult, HardOutcome
from arkacademy.evaluation.domain.room_metrics import LongHorizonReport, long_horizon_report
from arkacademy.evaluation.domain.room_scenario import RoomScenario
from arkacademy.evaluation.domain.scenario import HardInvariant
from arkacademy.evaluation.domain.session_log import LogView, Violation, excerpt, log_digest
from arkacademy.shared.clock import Clock
from arkacademy.shared.ids import IdGenerator

from .harness import HarnessError
from .room_harness import (
    FacilitationHarness,
    Fault,
    Known,
    RoomSessionSpec,
    RoomStep,
    Silence,
    Teacher,
    Unattributed,
    Utter,
)

DEFAULT_CONFIDENCE = 0.95


class RoomAssertionLibrary(Protocol):
    def covers(self, invariant_id: str) -> bool: ...

    def check_invariant(self, invariant_id: str, view: LogView) -> list[Violation]: ...

    def check_predicate(self, name: str, args: Mapping[str, Any], view: LogView) -> list[Violation]: ...

    def metric(self, name: str, view: LogView) -> float | None: ...


@dataclass(frozen=True)
class RoomRun:
    """An attempt and what it measured: the result the run records and the long-horizon report."""

    result: AttemptResult
    report: LongHorizonReport


def attribution_of(text: str | None) -> Known | Unattributed:
    """`known:0.95` or `unattributed:overlap`, as a scenario's T0 attribution is written; a missing one is a confident known track."""
    if text is None:
        return Known("", "Track", DEFAULT_CONFIDENCE)
    kind, _, rest = text.partition(":")
    if kind == "known":
        return Known("", "Track", float(rest))
    return Unattributed(rest)


def assertion_names(scenario: RoomScenario) -> list[str]:
    names: list[str] = []
    for entry in scenario.hard:
        if isinstance(entry, HardInvariant):
            names.extend(entry.invariants)
        else:
            count = sum(1 for n in names if n == entry.name or n.startswith(f"{entry.name}#"))
            names.append(entry.name if count == 0 else f"{entry.name}#{count + 1}")
    return names


def plan_steps(scenario: RoomScenario) -> list[tuple[float, int, RoomStep]]:
    """Every action of the scenario as a step, ordered by minute (faults and drift before the timeline's step of the same minute)."""
    steps: list[tuple[float, int, RoomStep]] = []
    for fault in scenario.faults:
        steps.append((fault.at_min, 0, Fault(fault.name, fault.arg, fault.at_min)))
    for drift in scenario.drift:
        steps.append((drift.at_min, 0, Fault("drift", drift.kind, drift.at_min)))
    for step in scenario.timeline:
        if step.teacher is not None:
            steps.append((step.at_min, 1, Teacher(step.teacher, step.at_min)))
        elif step.silence and step.who:
            steps.append((step.at_min, 1, Silence(step.who, 10.0, step.at_min)))
        elif step.who and step.say is not None:
            a = attribution_of(step.t0_attribution)
            who = step.who
            a = Known(who, a.source, a.confidence) if isinstance(a, Known) else a
            steps.append((step.at_min, 1, Utter(who, step.say, step.lang or "ko", a, step.at_min)))
    return sorted(steps, key=lambda s: (s[0], s[1]))


def _view(harness: FacilitationHarness) -> LogView:
    return LogView(tuple(harness.events()), tuple(harness.spoken()), {k: v for k, v in harness.channels().records.items()})


def _evaluate(scenario: RoomScenario, library: RoomAssertionLibrary, view: LogView, failed: dict[str, Violation], *, final: bool) -> None:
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


def _unrunnable(scenario: RoomScenario, why: str) -> RoomRun:
    names = assertion_names(scenario)
    outcomes = (HardOutcome("runner", False, why), *(HardOutcome(n, False, why) for n in names))
    return RoomRun(AttemptResult(outcomes, (), "", log_digest(())), long_horizon_report((), scenario.horizon_min))


def run_room_attempt(scenario: RoomScenario, tier: str, index: int, *, harness: FacilitationHarness, library: RoomAssertionLibrary,
                     clock: Clock, ids: IdGenerator, seed: int = 0) -> RoomRun:
    spec = RoomSessionSpec(scenario.scenario_id, tier, index, scenario.roster, scenario.plan, scenario.teacher, scenario.faults, clock, ids,
                           replay=tier == "T1", seed=seed)
    failed: dict[str, Violation] = {}
    try:
        harness.start(spec)
        for at, _, step in plan_steps(scenario):
            if isinstance(step, Fault) and step.name == "crash":
                harness.run_until(at)
                harness.crash(step.arg or "floor.commit")
                harness.resume()
            else:
                harness.step(step)
            _evaluate(scenario, library, _view(harness), failed, final=False)
        harness.run_until(scenario.horizon_min)
        audits = harness.audits()
        view = _view(harness)
        _evaluate(scenario, library, view, failed, final=True)
        for invariant in scenario.invariants():
            if library.covers(invariant) or invariant in failed:
                continue
            audit = audits.get(invariant)
            if audit is None:
                failed[invariant] = Violation(invariant, None, "not_audited")
            elif not audit.holds:
                failed[invariant] = Violation(invariant, None, audit.detail or "audit_failed")
        harness.close()
        view = _view(harness)
    except HarnessError as error:
        return _unrunnable(scenario, f"running:{error.code}")
    report = long_horizon_report(view.events, scenario.horizon_min)
    outcomes = [HardOutcome(n, n not in failed, failed[n].detail if n in failed else "") for n in assertion_names(scenario)]
    soft: dict[str, float] = {}
    for expectation in scenario.soft:
        value = library.metric(expectation.metric, view) if expectation.metric.startswith("room.") else None
        if value is not None:
            soft[expectation.metric] = value
    first = next(iter(failed.values()), None)
    shape = excerpt(view.events, first.at) if first is not None else ()
    ref = f"room-{scenario.scenario_id}-{tier}-{index}"
    result = AttemptResult(tuple(outcomes), tuple(sorted(soft.items())), ref, log_digest(view.events), f"ckpt-{len(view.events)}", shape)
    return RoomRun(result, report)
