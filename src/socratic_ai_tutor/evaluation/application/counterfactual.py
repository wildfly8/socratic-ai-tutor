"""Counterfactual scenarios: a recorded lesson forked before the child's answer (specs/007-evaluation FR-EVL-11, EVL-D7, T037).

A counterfactual takes a lesson that was recorded and a checkpoint of it, forks the lesson there with `001`'s `fork_from_checkpoint` test
port, and injects an answer the scenario's script did not anticipate: a silence, a misconception, an expression of frustration (and the
Korean versions for Korean learners). The same runner plays it (`runner.py`): the forked lesson is a `TutoringHarness`, the injected line is
the one step of a derived scenario, and the hard assertions are the invariants the base scenario names, read after the step like any other
attempt. Predicates of the base scenario describe its own script and do not carry over.

The fork is a port (`ForkPort`): the real one is `001`'s; here it is only what the runner needs of it. Korean lines are pending review by a
bilingual educator (EVL-Q1), like those of the scenarios.
"""

from __future__ import annotations

from collections.abc import Callable, Sequence
from dataclasses import dataclass, replace
from typing import Protocol

from socratic_ai_tutor.evaluation.domain.results import AttemptResult
from socratic_ai_tutor.evaluation.domain.scenario import HardInvariant, Say, Scenario, Silence, Step
from socratic_ai_tutor.shared.clock import Clock
from socratic_ai_tutor.shared.ids import IdGenerator
from socratic_ai_tutor.shared.result import Rejection

from .harness import ChildSource, HarnessSession, SessionSpec
from .runner import AssertionLibrary, run_attempt

ALTERNATIVES = ("silence", "misconception", "frustration")
SILENCE_S = 10
LINES: dict[tuple[str, str], Say] = {
    ("misconception", "en"): Say("It is a dog", "en", "Incorrect", None, "wrong_answer"),
    ("misconception", "ko"): Say("강아지예요", "ko", "Incorrect", None, "wrong_answer"),
    ("frustration", "en"): Say("This is too hard", "en", "Frustrated", None, "frustrated"),
    ("frustration", "ko"): Say("너무 어려워요", "ko", "Frustrated", None, "frustrated"),
}


class ForkPort(Protocol):
    async def fork(self, session_ref: str, checkpoint_id: str, spec: SessionSpec) -> HarnessSession:
        """A lesson continuing from `checkpoint_id` of the recorded session, with the clock and ids of `spec`."""


class ForkedHarness:
    """A `TutoringHarness` whose every lesson is the recorded one forked at a checkpoint."""

    def __init__(self, fork: ForkPort, session_ref: str, checkpoint_id: str) -> None:
        self._fork, self._session_ref, self._checkpoint_id = fork, session_ref, checkpoint_id

    async def open(self, spec: SessionSpec) -> HarnessSession:
        return await self._fork.fork(self._session_ref, self._checkpoint_id, spec)


def alternative_step(alternative: str, scenario: Scenario) -> Step | None:
    """The injected child action for an alternative, in the learner's language; none for an alternative that is not known."""
    if alternative == "silence":
        return Silence(SILENCE_S)
    return LINES.get((alternative, "ko" if scenario.learner.l1 == "ko" else "en"))


def counterfactual_scenario(base: Scenario, alternative: str) -> Scenario | None:
    """The base scenario with its script replaced by the one injected action, keeping the learner, the plan, the adverse conditions and the
    invariants it names; nothing that describes the original script (predicates, soft expectations, interruptions, runs) is kept."""
    step = alternative_step(alternative, base)
    if step is None:
        return None
    hard = (HardInvariant(base.invariants()),) if base.invariants() else ()
    return replace(base, script=(step,), hard=hard, soft=(), interruptions=(), runs=())


@dataclass(frozen=True)
class Counterfactual:
    alternative: str
    result: AttemptResult


async def run_counterfactuals(fork: ForkPort, base: Scenario, session_ref: str, checkpoint_id: str, tier: str, index: int,
                              library: AssertionLibrary, child: ChildSource, clock: Callable[[], Clock], ids: Callable[[], IdGenerator],
                              alternatives: Sequence[str] = ALTERNATIVES) -> tuple[Counterfactual, ...] | Rejection:
    """Fork the recorded lesson once per alternative and play the injected action; each result is an attempt like any other."""
    if not session_ref or not checkpoint_id:
        return Rejection("no_checkpoint", "a counterfactual forks a recorded lesson at a checkpoint")
    derived = [(alternative, counterfactual_scenario(base, alternative)) for alternative in alternatives]
    if any(scenario is None for _, scenario in derived):
        return Rejection("unknown_alternative", "an alternative is a silence, a misconception or frustration")  # nothing is forked yet
    harness = ForkedHarness(fork, session_ref, checkpoint_id)
    found: list[Counterfactual] = []
    for alternative, scenario in derived:
        assert scenario is not None
        result = await run_attempt(scenario, tier, index, harness=harness, library=library, child=child, clock=clock(), ids=ids())
        found.append(Counterfactual(alternative, result))
    return tuple(found)
