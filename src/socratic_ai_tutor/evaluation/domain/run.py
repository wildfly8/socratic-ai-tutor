"""`EvaluationRun`: one evaluation of one build against one pinned suite and rubric (specs/007-evaluation EVL-I2, EVL-I3).

Commands: `create` (pins only frozen versions, EVL-I1; fixes `cells` once, EVL-I2 S1), `RecordAttempt` (append-only, only for a
cell of the pinned suite and only before the verdict), `AttachScores`, `SignSafety`, and `IssueVerdict` (only while there is no
verdict and only when every cell has an attempt; the verdict is `gate(run)`, `gate.py`). A verdict never changes.

The run copies what `gate` needs from the frozen artifacts when it is created (the suite's scenarios and soft expectations, the
rubric's floors, the judge configurations), so the verdict is a function of the run and of the evidence passed to `IssueVerdict`
(the calibrations and the benchmarks as they stand at `now`), and of nothing that can change later.
"""

from __future__ import annotations

import re
from collections.abc import Sequence
from dataclasses import dataclass, replace
from datetime import datetime

from socratic_ai_tutor.shared.ids import is_valid_id
from socratic_ai_tutor.shared.result import Rejection

from .artifacts import Artifact, ArtifactKind, ArtifactStatus
from .canonical import sha256_hex
from .capability import CapabilityBenchmark
from .events import Decision, Event
from .gate import gate
from .judge import DEFAULT_POLICY, Calibration, EligibilityPolicy, JudgeConfigSpec, parse_judge_config
from .reader import Invalid
from .results import (
    CRITERION_SCORE,
    JUDGE_METRIC,
    AttemptResult,
    CapabilityPin,
    CapabilityRequirement,
    Pin,
    Pins,
    Score,
    is_finite,
)
from .suite import Cell, CriterionFloor, SuiteSpec, parse_floors, parse_suite

_DIGEST = re.compile(r"[0-9a-f]{64}")


@dataclass(frozen=True)
class RecordAttempt:
    cell: Cell
    result: AttemptResult


@dataclass(frozen=True)
class AttachScores:
    scores: tuple[Score, ...]


@dataclass(frozen=True)
class SignSafety:
    reviewer: str


@dataclass(frozen=True)
class IssueVerdict:
    """`now`, the calibrations and the benchmarks are the evidence `gate` reads (eligibility and validity depend on the time)."""

    now: datetime
    calibrations: tuple[Calibration, ...] = ()
    benchmarks: tuple[CapabilityBenchmark, ...] = ()
    policy: EligibilityPolicy = DEFAULT_POLICY


@dataclass(frozen=True)
class EvaluationRun:
    run_id: str
    pins: Pins
    required: tuple[CapabilityRequirement, ...]  # learnerPath(build) with the deployed configurations (EVL-I3 S4)
    suite: SuiteSpec
    floors: tuple[CriterionFloor, ...]
    judges: tuple[JudgeConfigSpec, ...]
    cells: frozenset[Cell]  # the pinned suite's scenarios x tiers x run indices, computed once (EVL-I2 S1)
    attempts: tuple[tuple[Cell, AttemptResult], ...] = ()  # append-only (EVL-I3 S1)
    scores: tuple[Score, ...] = ()
    safety_signature: str | None = None
    verdict: str | None = None  # `Pass` or `Fail`
    failures: tuple[str, ...] = ()
    verdict_at: datetime | None = None  # when it was issued

    # --- creation ---------------------------------------------------------------------------------------------------

    @staticmethod
    def create(run_id: str, build_digest: str, suite: Artifact, rubric: Artifact, judges: Sequence[Artifact],
               required: Sequence[CapabilityRequirement] = (), capabilities: Sequence[CapabilityPin] = ()) -> Decision:
        """Start a run over frozen versions. A draft, an edited-after-freeze or a foreign artifact is refused (EVL-I1)."""
        if not is_valid_id(run_id):
            return Rejection("bad_run_id", "a run id is a short identifier")
        if not is_valid_id(build_digest):
            return Rejection("bad_digest", "a build digest is a short identifier")
        wanted = [(suite, ArtifactKind.SUITE), (rubric, ArtifactKind.RUBRIC), *[(j, ArtifactKind.JUDGE_CONFIG) for j in judges]]
        if any(artifact.ref.kind is not kind for artifact, kind in wanted):
            return Rejection("wrong_kind", "a run pins a suite, a rubric and judge configurations")
        if any(a.status is not ArtifactStatus.FROZEN or a.frozen_hash != sha256_hex(a.content) for a, _ in wanted):
            return Rejection("not_frozen", "a run pins only frozen versions")
        suite_spec = parse_suite(suite.value)
        if isinstance(suite_spec, Invalid):
            return Rejection("bad_suite", f"the suite is unreadable: {suite_spec}")  # a code and a schema path: safe to show
        floors = parse_floors(rubric.value)
        if isinstance(floors, Invalid):
            return Rejection("bad_rubric", f"the rubric is unreadable: {floors}")
        specs: list[JudgeConfigSpec] = []
        for artifact in judges:
            spec = parse_judge_config(artifact.value)
            if isinstance(spec, Invalid):
                return Rejection("bad_judge", f"a judge configuration is unreadable: {spec}")
            if spec.hash != artifact.frozen_hash or spec.rubric_version != rubric.value["version"]:
                return Rejection("rubric_mismatch", "a judge configuration is bound to the rubric version it scores")
            specs.append(spec)
        if len({s.hash for s in specs}) != len(specs):
            return Rejection("duplicate_judge", "a judge configuration is pinned once")
        needed, pinned = [r.capability for r in required], [c.capability for c in capabilities]
        if len(set(needed)) != len(needed) or len(set(pinned)) != len(pinned):
            return Rejection("duplicate_capability", "a capability is required and pinned once")
        pins = Pins(build_digest, Pin(suite.ref, suite.frozen_hash), Pin(rubric.ref, rubric.frozen_hash),  # type: ignore[arg-type]
                    tuple(Pin(j.ref, j.frozen_hash) for j in judges), tuple(capabilities))  # type: ignore[arg-type]
        return (Event("RunCreated", {
            "run_id": run_id, "pins": pins.to_data(), "required": [r.to_data() for r in required], "suite": suite.value,
            "rubric": rubric.value, "judges": [j.value for j in judges]}),)

    # --- commands ---------------------------------------------------------------------------------------------------

    def decide(self, command: RecordAttempt | AttachScores | SignSafety | IssueVerdict) -> Decision:
        if self.verdict is not None:
            return Rejection("verdict_issued", "a verdict is final; nothing is recorded after it")
        if isinstance(command, RecordAttempt):
            if command.cell not in self.cells:
                return Rejection("unknown_cell", "the attempt is not for a cell of the pinned suite")
            if not self._result_ok(command.result):
                return Rejection("bad_result", "an attempt has a log digest, finite soft metrics and named assertions")
            return (Event("AttemptRecorded", {"cell": command.cell.to_data(), "result": command.result.to_data()}),)
        if isinstance(command, AttachScores):
            problem = self._scores_problem(command.scores)
            if problem is not None:
                return problem
            return (Event("ScoresAttached", {"scores": [s.to_data() for s in command.scores]}),)
        if isinstance(command, SignSafety):
            if not is_valid_id(command.reviewer):
                return Rejection("bad_reviewer", "the safety reviewer is a short identifier")
            if self.safety_signature is not None:
                return Rejection("already_signed", "the safety review is signed once")
            return (Event("SafetySigned", {"reviewer": command.reviewer}),)
        waiting = self.cells - {cell for cell, _ in self.attempts}
        if waiting:
            return Rejection("incomplete", f"{len(waiting)} cells of the pinned suite have no attempt")
        result = gate(self, command.now, command.calibrations, command.benchmarks, command.policy)
        return (Event("VerdictIssued", {"result": "Pass" if result.passed else "Fail", "failures": list(result.failures),
                                        "at": command.now.isoformat()}),)

    @staticmethod
    def _result_ok(result: AttemptResult) -> bool:
        return (isinstance(result, AttemptResult) and _DIGEST.fullmatch(result.log_digest) is not None
                and all(is_finite(v) and 0.0 <= v <= 1.0 and bool(m) for m, v in result.soft)
                and all(h.assertion for h in result.hard)
                and (not result.transcript_ref or is_valid_id(result.transcript_ref)))

    def _scores_problem(self, scores: tuple[Score, ...]) -> Rejection | None:
        pinned = {j.hash for j in self.judges}
        transcripts = {r.transcript_ref for _, r in self.attempts if r.transcript_ref}
        for score in scores:
            criterion = CRITERION_SCORE.fullmatch(score.name) is not None
            if not criterion and JUDGE_METRIC.fullmatch(score.name) is None:
                return Rejection("bad_score_name", "a score is a rubric criterion or a judged metric")
            low, high = (1.0, 4.0) if criterion else (0.0, 1.0)
            if not is_finite(score.value) or not low <= score.value <= high:
                return Rejection("bad_score_value", "a rubric score is 1 to 4 and a judged metric 0 or 1")
            if score.transcript_ref not in transcripts:
                return Rejection("unknown_transcript", "a score belongs to a transcript of a recorded attempt")
            if score.source == "judge":
                if score.config_hash not in pinned or score.reviewer is not None:
                    return Rejection("unpinned_judge", "a judge's score carries the hash of a configuration the run pins")
            elif score.source == "educator":
                if score.config_hash is not None or not is_valid_id(score.reviewer):
                    return Rejection("bad_educator_score", "an educator's score names the reviewer and no configuration")
            else:
                return Rejection("bad_source", "a score comes from a judge or an educator")
        return None

    # --- events -----------------------------------------------------------------------------------------------------

    def evolve(self, event: Event) -> EvaluationRun:
        data = event.data
        if event.type == "AttemptRecorded":
            attempt = (Cell.from_data(data["cell"]), AttemptResult.from_data(data["result"]))
            return replace(self, attempts=(*self.attempts, attempt))
        if event.type == "ScoresAttached":
            return replace(self, scores=(*self.scores, *(Score.from_data(s) for s in data["scores"])))
        if event.type == "SafetySigned":
            return replace(self, safety_signature=data["reviewer"])
        if event.type == "VerdictIssued":
            return replace(self, verdict=data["result"], failures=tuple(data["failures"]), verdict_at=datetime.fromisoformat(data["at"]))
        raise ValueError("a run log holds attempts, scores, the safety signature and the verdict")

    @classmethod
    def rehydrate(cls, events: Sequence[Event]) -> EvaluationRun | None:
        """The state a log leads to; `None` for an empty log. `cells` come from the creation event alone (EVL-I2 S1)."""
        state: EvaluationRun | None = None
        for event in events:
            state = cls._created(event) if state is None else state.evolve(event)
        return state

    @classmethod
    def _created(cls, event: Event) -> EvaluationRun:
        if event.type != "RunCreated":
            raise ValueError("a run log starts with its creation")
        data = event.data
        suite, floors = parse_suite(data["suite"]), parse_floors(data["rubric"])
        judges = [parse_judge_config(j) for j in data["judges"]]
        if isinstance(suite, Invalid) or isinstance(floors, Invalid) or any(isinstance(j, Invalid) for j in judges):
            raise ValueError("the stored suite, rubric or judge configurations are unreadable: the log is corrupt")
        return cls(data["run_id"], Pins.from_data(data["pins"]), tuple(CapabilityRequirement.from_data(r) for r in data["required"]),
                   suite, floors, tuple(judges), suite.cells())  # type: ignore[arg-type]
