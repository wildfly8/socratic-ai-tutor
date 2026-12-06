"""Executing the cells of a run, and judging its T2 transcripts (specs/007-evaluation FR-EVL-3, FR-EVL-6, EVL-I2).

`execute_run` plays every cell of the run's pinned suite that has no attempt yet (so a job that died resumes where it stopped): the scenario
is the one the suite pinned, by its content hash (a scenario file edited after the suite was frozen is refused, never run); each attempt
gets a fresh clock and id generator (EVL-P2 S1), is played by the runner (`runner.py`), and is recorded on the run; recording is one writer
at a time, the attempts themselves run side by side up to `concurrency`.

`judge_run` scores the T2 transcripts of a run with the judge configurations the run pins, one criterion per configuration, and attaches
the scores (EVL-I4 decides later which of them count). A transcript a judge could not score is reported, never invented; a transcript whose
samples disagree is reported as flagged for an educator. Re-running it scores only what is not scored yet.
"""

from __future__ import annotations

import asyncio
from collections.abc import Callable, Collection, Coroutine, Mapping, Sequence
from dataclasses import dataclass
from datetime import datetime
from typing import Protocol

from socratic_ai_tutor.evaluation.domain.results import Score
from socratic_ai_tutor.evaluation.domain.scenario import Scenario
from socratic_ai_tutor.evaluation.domain.suite import Cell
from socratic_ai_tutor.shared.clock import Clock
from socratic_ai_tutor.shared.ids import IdGenerator
from socratic_ai_tutor.shared.result import Rejection

from .harness import LearnerSource, TutoringHarness
from .judging import JudgedScore, JudgedTranscript, JudgeRunner
from .ports import EventStore
from .runner import AssertionLibrary, run_attempt
from .runs import attach_scores, load_run, record_attempt


@dataclass(frozen=True)
class PinnedScenario:
    """A scenario as loaded, with the content hash it is known by; `execute_run` compares it with the hash the suite pinned."""

    scenario: Scenario
    hash: str


@dataclass(frozen=True)
class Tools:
    """What playing an attempt needs besides the scenario: the harness, the assertion library, a learner source per tier, and fresh sources
    of time and ids for every attempt."""

    harness: TutoringHarness
    library: AssertionLibrary
    learner_for: Callable[[str], LearnerSource]
    clock: Callable[[], Clock]
    ids: Callable[[], IdGenerator]
    attempt_timeout_s: float | None = None  # a lesson that does not come back in this time is a failed attempt, `running:timeout`


@dataclass(frozen=True)
class Execution:
    executed: tuple[Cell, ...]
    skipped: tuple[Cell, ...]  # had an attempt already
    refused: tuple[tuple[Cell, str], ...]  # `unknown_scenario`, `scenario_changed`, or why the run refused the attempt


async def execute_run(store: EventStore, run_id: str, scenarios: Mapping[str, PinnedScenario], tools: Tools, tiers: Collection[str],
                      now: Callable[[], datetime], concurrency: int = 1) -> Execution | Rejection:
    run = await load_run(store, run_id)
    if run is None:
        return Rejection("unknown_stream", "there is no such run")
    done = {cell for cell, _ in run.attempts}
    wanted = [cell for cell in sorted(run.cells) if cell.tier in tiers]
    skipped = tuple(cell for cell in wanted if cell in done)
    refused: list[tuple[Cell, str]] = []
    todo: list[tuple[Cell, Scenario]] = []
    for cell in wanted:
        if cell in done:
            continue
        pinned = scenarios.get(cell.scenario_id)
        suite_entry = run.suite.scenario(cell.scenario_id)
        if pinned is None or suite_entry is None:
            refused.append((cell, "unknown_scenario"))
        elif pinned.hash != suite_entry.hash:
            refused.append((cell, "scenario_changed"))
        else:
            todo.append((cell, pinned.scenario))
    executed: list[Cell] = []
    gate, write = asyncio.Semaphore(concurrency), asyncio.Lock()

    async def play(cell: Cell, scenario: Scenario) -> None:
        async with gate:
            result = await run_attempt(scenario, cell.tier, cell.index, harness=tools.harness, library=tools.library,
                                       learner=tools.learner_for(cell.tier), clock=tools.clock(), ids=tools.ids(),
                                       timeout_s=tools.attempt_timeout_s)
        async with write:
            recorded = await record_attempt(store, run_id, cell, result, now())
        if isinstance(recorded, Rejection):
            refused.append((cell, recorded.code))
        else:
            executed.append(cell)

    await asyncio.gather(*(play(cell, scenario) for cell, scenario in todo))
    return Execution(tuple(sorted(executed)), skipped, tuple(sorted(refused)))


class TranscriptSource(Protocol):
    """The redacted transcripts of lessons (`001`'s store through its redaction): what a judge is shown."""

    async def transcript(self, ref: str) -> JudgedTranscript | None: ...


@dataclass(frozen=True)
class JudgingReport:
    scored: int
    failures: tuple[tuple[str, int, str], ...]  # (transcript ref, criterion, failure kind)
    flagged: tuple[tuple[str, int], ...]  # (transcript ref, criterion) whose samples disagreed: for an educator
    skipped: int  # already scored by that configuration


async def judge_run(store: EventStore, run_id: str, runners: Sequence[JudgeRunner], transcripts: TranscriptSource, at: datetime,
                    concurrency: int = 4) -> JudgingReport | Rejection:
    run = await load_run(store, run_id)
    if run is None:
        return Rejection("unknown_stream", "there is no such run")
    pinned = {judge.hash for judge in run.judges}
    if any(runner.config.hash not in pinned for runner in runners):
        return Rejection("unpinned_judge", "a run is judged only by the configurations it pins")
    refs = sorted({r.transcript_ref for cell, r in run.attempts if cell.tier == "T2" and r.transcript_ref})
    have = {(s.transcript_ref, s.name, s.config_hash) for s in run.scores if s.source == "judge"}
    gate = asyncio.Semaphore(concurrency)
    found: list[Score] = []
    failures: list[tuple[str, int, str]] = []
    flagged: list[tuple[str, int]] = []
    skipped = 0

    async def judge(ref: str, runner: JudgeRunner, transcript: JudgedTranscript | None) -> None:
        criterion = runner.config.criterion
        if transcript is None:
            failures.append((ref, criterion, "transcript_unavailable"))
            return
        async with gate:
            result = await runner.score(transcript)
        if not isinstance(result, JudgedScore):
            failures.append((ref, criterion, result.kind))
            return
        found.append(result.to_score())
        if result.flagged:
            flagged.append((ref, criterion))

    jobs: list[Coroutine[None, None, None]] = []
    for ref in refs:
        wanting = [r for r in runners if (ref, f"rubric.{r.config.criterion}", r.config.hash) not in have]
        skipped += len(runners) - len(wanting)
        if wanting:
            transcript = await transcripts.transcript(ref)
            jobs.extend(judge(ref, runner, transcript) for runner in wanting)
    await asyncio.gather(*jobs)
    if found:
        attached = await attach_scores(store, run_id, sorted(found, key=lambda s: (s.transcript_ref, s.name)), at)
        if isinstance(attached, Rejection):
            return attached
    return JudgingReport(len(found), tuple(sorted(failures)), tuple(sorted(flagged)), skipped)
