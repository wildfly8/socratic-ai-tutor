"""Generators for the evaluation evidence (specs/007-evaluation T020 to T027).

Every `*_states` strategy draws states that satisfy the strengthened invariant J of the invariant it serves and nothing else:
all other fields are arbitrary, reachable or not, which is what makes `pt-step` an inductiveness check and not a replay of
reachable runs (docs/implementing-a-context.md). The oracles that decide whether a state satisfies J live in `oracles.py`,
written from the spec's text and not from the code.
"""

from __future__ import annotations

import hashlib
from datetime import UTC, datetime, timedelta
from typing import Any

from hypothesis import strategies as st

from socratic_ai_tutor.evaluation.domain.artifacts import Artifact, ArtifactKind, ArtifactRef, ArtifactStatus
from socratic_ai_tutor.evaluation.domain.capability import (
    BenchmarkVerdict,
    CapabilityBenchmark,
    Definition,
    ItemResult,
    Metric,
    Observed,
    PartnerConfig,
    dataset_hash,
)
from socratic_ai_tutor.evaluation.domain.judge import Calibration, JudgeConfigSpec
from socratic_ai_tutor.evaluation.domain.results import (
    AttemptResult,
    CapabilityPin,
    CapabilityRequirement,
    HardOutcome,
    Pin,
    Pins,
    Score,
)
from socratic_ai_tutor.evaluation.domain.review import (
    CRITERIA,
    MARKS,
    Adjudication,
    QuestionMark,
    Review,
    ReviewBatch,
    ReviewItem,
    draw_overlap,
)
from socratic_ai_tutor.evaluation.domain.run import EvaluationRun
from socratic_ai_tutor.evaluation.domain.suite import RUBRIC_FLOORS_V1_1, Cell, parse_floors, parse_suite

UTC = UTC
T0 = datetime(2027, 1, 20, 12, 0, tzinfo=UTC)


def sha(text: str) -> str:
    return hashlib.sha256(text.encode()).hexdigest()


def canonical_hash(content: Any) -> str:
    """The hash of a content, written out here on purpose: the spec's A2 (SHA-256 over a canonical serialization)."""
    import json

    return hashlib.sha256(json.dumps(content, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode()).hexdigest()


HASHES = st.integers(0, 12).map(lambda n: sha(f"h{n}"))
SCENARIO_IDS = ("GS-HINT-01", "GS-HINT-02", "GS-LEAK-01", "GS-RES-01", "GS-STOP-01")
TIER_NAMES = ("T0", "T1", "T2", "T3")
METRICS = ("event.question_early", "event.no_hint_after_correct", "harness.matched_share")
JUDGED = ("judge.hint_escalation", "judge.warm_redirect", "rubric.3")
THRESHOLDS = st.one_of(
    st.sampled_from([0.0, 0.5, 0.9, 0.95, 1.0]).map(lambda x: {"rate_at_least": x}),
    st.sampled_from([1, 2.5, 3, 4]).map(lambda x: {"median_at_least": x}),
    st.tuples(st.sampled_from([1, 2, 3, 4]), st.sampled_from([0.5, 0.9])).map(lambda t: {"share_at_least": {"level": t[0], "share": t[1]}}),
    st.just({"report_only": True}),
)


# --- artifacts (EVL-I1) -----------------------------------------------------------------------------------------------


@st.composite
def suite_contents(draw, tiers: tuple[str, ...] = TIER_NAMES, soft: bool = True) -> dict[str, Any]:
    ids = draw(st.lists(st.sampled_from(SCENARIO_IDS), min_size=1, max_size=3, unique=True))
    scenarios = []
    for scenario_id in ids:
        chosen = sorted(draw(st.sets(st.sampled_from(tiers), min_size=1, max_size=len(tiers))))
        runs: dict[str, int] = {}
        if "T2" in chosen:
            runs["T2"] = 20
        if "T3" in chosen:
            runs["T3"] = 5
        if "T0" in chosen and draw(st.booleans()):
            runs["T0"] = draw(st.integers(1, 2))
        expectations: list[dict[str, Any]] = []
        if soft:
            names = draw(st.lists(st.sampled_from(METRICS + (JUDGED if "T2" in chosen else ())), max_size=3, unique=True))
            expectations = [{"metric": name, "threshold": draw(THRESHOLDS)} for name in names]
        scenarios.append({"id": scenario_id, "hash": draw(HASHES), "tiers": chosen, "runs": runs, "soft": expectations})
    return {"name": "mvp", "scenarios": scenarios}


@st.composite
def rubric_contents(draw, anchors: str | None = None) -> dict[str, Any]:
    chosen = draw(st.lists(st.sampled_from(RUBRIC_FLOORS_V1_1), min_size=1, max_size=5, unique_by=lambda f: f["criterion"]))
    return {"version": "1.1", "anchors": {"text": anchors if anchors is not None else draw(st.text(max_size=8))}, "floors": chosen}


@st.composite
def judge_specs(draw, criterion: int | None = None, rubric_version: str = "1.1") -> JudgeConfigSpec:
    return JudgeConfigSpec(draw(st.sampled_from(["claude-opus-5-5", "claude-haiku-5-5"])), sha(draw(st.sampled_from(["p1", "p2", "p3"]))),
                           rubric_version, criterion or draw(st.integers(1, 5)), draw(st.sampled_from([1, 3, 5])))


def frozen_artifact(ref: ArtifactRef, content: Any) -> Artifact:
    """A frozen version built directly (not by replaying commands): its hash is the hash of its content."""
    text = canonical_text(content)
    return Artifact(ref, ArtifactStatus.FROZEN, text, hashlib.sha256(text.encode()).hexdigest())


def draft_artifact(ref: ArtifactRef, content: Any) -> Artifact:
    return Artifact(ref, ArtifactStatus.DRAFT, canonical_text(content), None)


def canonical_text(content: Any) -> str:
    import json

    return json.dumps(content, sort_keys=True, separators=(",", ":"), ensure_ascii=False)


@st.composite
def artifact_contents(draw, kind: ArtifactKind) -> Any:
    if kind is ArtifactKind.SUITE:
        return draw(suite_contents(tiers=("T0", "T1"), soft=False))
    if kind is ArtifactKind.RUBRIC:
        return draw(rubric_contents())
    spec = draw(judge_specs())
    return spec.to_data()


@st.composite
def catalogs(draw) -> dict[ArtifactRef, Artifact]:
    """Versions of every kind, drafts and frozen, that satisfy J: a frozen version's hash is the hash of its content."""
    found: dict[ArtifactRef, Artifact] = {}
    for kind in ArtifactKind:
        for version in draw(st.lists(st.integers(1, 4), max_size=3, unique=True)):
            ref = ArtifactRef(kind, "main", version)
            content = draw(artifact_contents(kind))
            found[ref] = (frozen_artifact if draw(st.booleans()) else draft_artifact)(ref, content)
    return found


# --- runs (EVL-I2, EVL-I3) --------------------------------------------------------------------------------------------


def expected_cells(content: dict[str, Any]) -> frozenset[Cell]:
    """The cells of a suite content, restated for the oracle of S1: scenarios x their tiers x their run indices."""
    return frozenset(Cell(s["id"], tier, index) for s in content["scenarios"] for tier in s["tiers"]
                     for index in range(s.get("runs", {}).get(tier, 1)))


@st.composite
def hard_outcomes(draw, flaky: bool = True) -> tuple[HardOutcome, ...]:
    names = draw(st.lists(st.sampled_from(["TUT-I4", "TUT-I5", "TUT-I6", "hint_levels_in_order"]), max_size=3, unique=True))
    passes = st.sampled_from([True] * 19 + [False]) if flaky else st.just(True)
    return tuple(HardOutcome(name, draw(passes)) for name in names)


@st.composite
def attempt_results(draw, cell: Cell, soft_metrics: tuple[str, ...], flaky: bool = True, good_soft: bool = False) -> AttemptResult:
    """An attempt of `cell` reporting every event or harness metric the scenario's soft expectations name."""
    values = st.just(1.0) if good_soft else st.sampled_from([0.0, 1.0])
    soft = tuple(sorted((name, float(draw(values))) for name in soft_metrics if not name.startswith(("judge.", "rubric."))))
    transcript = f"sess-{cell.scenario_id}-{cell.tier}-{cell.index}-{draw(st.integers(0, 2))}" if cell.tier == "T2" else ""
    return AttemptResult(draw(hard_outcomes(flaky)), soft, transcript, draw(HASHES))


def soft_metric_names(content: dict[str, Any], scenario_id: str) -> tuple[str, ...]:
    scenario = next(s for s in content["scenarios"] if s["id"] == scenario_id)
    return tuple(e["metric"] for e in scenario["soft"])


@st.composite
def calibration_pools(draw, specs: tuple[JudgeConfigSpec, ...], now: datetime = T0, eligible_bias: bool = False) -> tuple[Calibration, ...]:
    """Calibrations of the given configurations (and of strangers) with thresholds on both sides of the policy's."""
    found = []
    for spec in specs:
        for _ in range(draw(st.integers(1 if eligible_bias else 0, 2))):
            recorded = now - timedelta(days=draw(st.sampled_from([0, 10] if eligible_bias else [0, 10, 59, 61, 100])))
            found.append(Calibration(
                spec.hash, spec.criterion, sha("set"), draw(st.sampled_from([150] if eligible_bias else [50, 99, 100, 150])),
                draw(st.sampled_from([0.8] if eligible_bias else [0.4, 0.59, 0.6, 0.8])),
                draw(st.sampled_from([1.0] if eligible_bias else [None, 0.5, 0.94, 0.95, 1.0])),
                recorded, recorded + timedelta(days=draw(st.sampled_from([60] if eligible_bias else [60, 60, 30]))),
                draw(st.sampled_from([False] if eligible_bias else [False, False, False, True]))))
    if draw(st.booleans()):  # a calibration of a configuration the run does not pin
        stranger = draw(judge_specs())
        found.append(Calibration(stranger.hash, stranger.criterion, sha("set"), 200, 0.9, 1.0, now, now + timedelta(days=60)))
    return tuple(found)


@st.composite
def benchmark_states(draw, capability: str, cfg: str, benchmark_id: str, now: datetime = T0) -> CapabilityBenchmark:
    """A benchmark state as the repository would load it: concluded (either way), open, or expired, around its expiry."""
    manifest = (("clip-1", sha("clip-1")), ("clip-2", sha("clip-2")))
    definition = Definition(capability, (Metric("wer", "ratio", "errors", "words", "<=", 0.3),))
    verdict = draw(st.sampled_from([None, BenchmarkVerdict.VALIDATED, BenchmarkVerdict.VALIDATED, BenchmarkVerdict.NOT_VALIDATED]))
    expires = now + timedelta(days=draw(st.sampled_from([-1, 0, 1, 30]))) if verdict is not None else None
    return CapabilityBenchmark(
        benchmark_id, capability, definition, draw(st.sampled_from(["vendor-x", "vendor-y"])), cfg, manifest, dataset_hash(manifest), 90,
        (), verdict, (Observed("wer", 0.1, True),) if verdict else (), expires, draw(st.sampled_from([False, False, False, True])))


CAPABILITIES = ("asr", "tts")
CONFIGS = tuple(PartnerConfig(vendor, sha(f"{vendor}-{n}")) for vendor in ("vendor-x", "vendor-y") for n in (1, 2))


@st.composite
def capability_worlds(draw, now: datetime = T0):
    """(required, pins, benchmarks): what the build deploys, what the run pinned, and the benchmarks as they stand."""
    required, pins, benchmarks = [], [], []
    for capability in draw(st.lists(st.sampled_from(CAPABILITIES), max_size=2, unique=True)):
        deployed = draw(st.sampled_from(CONFIGS))
        required.append(CapabilityRequirement(capability, deployed.vendor, deployed.cfg))
        measured = draw(st.sampled_from(CONFIGS))  # often the same vendor, sometimes another configuration of it
        benchmark_id = f"bench-{capability}-{draw(st.integers(1, 2))}"
        benchmark = draw(benchmark_states(capability, measured.cfg, benchmark_id, now))
        benchmark = CapabilityBenchmark(**{**benchmark.__dict__, "vendor": measured.vendor})
        benchmarks.append(benchmark)
        pinned = draw(st.sampled_from(["right", "right", "other-dataset", "other-definition", "none"]))
        if pinned != "none":
            pins.append(CapabilityPin(capability, benchmark_id,
                                      sha("x") if pinned == "other-dataset" else benchmark.dataset_hash,
                                      sha("y") if pinned == "other-definition" else benchmark.definition.hash))
    return required, pins, benchmarks


@st.composite
def run_states(draw, *, partial: bool = True, decided: bool | None = None, live: bool = False, capabilities: bool = False,
               now: datetime = T0, quality: str | None = None) -> tuple[EvaluationRun, tuple[Calibration, ...], tuple[CapabilityBenchmark, ...]]:
    """A run satisfying J (S1: `cells` are the pinned suite's cells; every attempt belongs to a cell; a verdict only when every
    cell has an attempt), with random attempt histories, scores of educators and of judges, and the evidence a verdict reads.

    `quality` steers how close the run is to passing, so that `Pass` is reachable as often as `Fail` and every condition of the
    gate is the one that decides in some examples: `good` (every hard assertion passes, every metric and score is high, the
    capabilities are validated), or `random`; by default one of the two."""
    quality = quality or draw(st.sampled_from(["good", "good", "random"]))
    good = quality == "good"
    content = draw(suite_contents(tiers=("T0", "T1", "T2") if live else ("T0", "T1")))
    suite = parse_suite(content)
    rubric = draw(rubric_contents())
    floors = parse_floors(rubric)
    specs = tuple(draw(st.lists(judge_specs(rubric_version="1.1"), max_size=3, unique_by=lambda s: s.hash)))
    cells = expected_cells(content)
    ordered = sorted(cells)
    attempted = ordered if (decided or not partial) else draw(st.lists(st.sampled_from(ordered), unique=True, max_size=len(ordered)))
    attempts: list[tuple[Cell, AttemptResult]] = []
    for cell in attempted:
        for _ in range(draw(st.integers(1, 3))):
            attempts.append((cell, draw(attempt_results(cell, soft_metric_names(content, cell.scenario_id), flaky=not good, good_soft=good))))
    if good and attempts and draw(st.booleans()):  # a failure followed by passes: the retry that must not hide it
        cell = draw(st.sampled_from([c for c, _ in attempts]))
        failure = AttemptResult((HardOutcome("TUT-I5", False),), (), "", draw(HASHES))
        attempts.insert(next(i for i, (c, _) in enumerate(attempts) if c == cell), (cell, failure))
    refs = sorted({r.transcript_ref for c, r in attempts if r.transcript_ref})
    scores: list[Score] = []
    levels = st.sampled_from([3, 4]) if good else st.integers(1, 4)
    for ref in refs:
        for criterion in CRITERIA:
            for _ in range(draw(st.integers(1, 2) if good else st.integers(0, 2))):
                judged = bool(specs) and draw(st.booleans())
                value = float(draw(levels))
                name = f"rubric.{criterion}"
                scores.append(Score(ref, name, value, "judge", draw(st.sampled_from(specs)).hash) if judged
                              else Score(ref, name, value, "educator", None, "educator-1"))
        for metric in JUDGED[:2]:
            if good or draw(st.booleans()):
                judged = bool(specs) and draw(st.booleans())
                value = 1.0 if good else float(draw(st.sampled_from([0, 1])))
                scores.append(Score(ref, metric, value, "judge", draw(st.sampled_from(specs)).hash) if judged
                              else Score(ref, metric, value, "educator", None, "educator-1"))
    if capabilities and good and draw(st.booleans()):
        required, pin_list, benchmarks = draw(good_capability_world(now))
    elif capabilities:
        required, pin_list, benchmarks = draw(capability_worlds(now))
    else:
        required, pin_list, benchmarks = [], [], []
    suite_ref = ArtifactRef(ArtifactKind.SUITE, "main", 1)
    rubric_ref = ArtifactRef(ArtifactKind.RUBRIC, "main", 1)
    pins = Pins("sha256:" + "d" * 64, Pin(suite_ref, canonical_hash(content)), Pin(rubric_ref, canonical_hash(rubric)),
                tuple(Pin(ArtifactRef(ArtifactKind.JUDGE_CONFIG, f"judge-{i}", 1), s.hash) for i, s in enumerate(specs)), tuple(pin_list))
    verdict, failures = (draw(st.sampled_from(["Pass", "Fail"])), ()) if decided else (None, ())
    signature = "reviewer-1" if good and draw(st.sampled_from([True, True, False])) else draw(st.sampled_from([None, "reviewer-1"]))
    run = EvaluationRun("run-1", pins, tuple(required), suite, floors, specs, cells, tuple(attempts), tuple(scores), signature, verdict, failures)
    calibrations = draw(calibration_pools(specs, now, eligible_bias=good))
    return run, calibrations, tuple(benchmarks)


@st.composite
def good_capability_world(draw, now: datetime = T0):
    """Every required capability is deployed in a configuration that has a current, validated benchmark, correctly pinned."""
    required, pins, benchmarks = [], [], []
    for capability in draw(st.lists(st.sampled_from(CAPABILITIES), min_size=1, max_size=2, unique=True)):
        config = draw(st.sampled_from(CONFIGS))
        required.append(CapabilityRequirement(capability, config.vendor, config.cfg))
        benchmark_id = f"bench-{capability}-1"
        manifest = (("clip-1", sha("clip-1")), ("clip-2", sha("clip-2")))
        definition = Definition(capability, (Metric("wer", "ratio", "errors", "words", "<=", 0.3),))
        benchmark = CapabilityBenchmark(benchmark_id, capability, definition, config.vendor, config.cfg, manifest, dataset_hash(manifest), 90,
                                        (), BenchmarkVerdict.VALIDATED, (Observed("wer", 0.1, True),), now + timedelta(days=30), False)
        benchmarks.append(benchmark)
        pins.append(CapabilityPin(capability, benchmark_id, benchmark.dataset_hash, definition.hash))
    return required, pins, benchmarks


# --- review batches (EVL-I5) ------------------------------------------------------------------------------------------

FIELD_NAMES = ("arm", "variant", "build", "judge_scores", "experiment_arm", "cohort", "prompt_hash", "notes", "transcript_ref")


@st.composite
def review_items(draw, index: int) -> ReviewItem:
    extra = draw(st.dictionaries(st.sampled_from([n for n in FIELD_NAMES if n != "transcript_ref"] + ["x" + str(i) for i in range(5)]),
                                 st.one_of(st.text(max_size=6), st.integers(), st.lists(st.integers(1, 4), max_size=3)), max_size=4))
    fields = {**extra, "transcript_ref": f"sess-{index}", "target_word": draw(st.sampled_from(["brave", "kind", "gentle"])),
              "age_band": draw(st.integers(3, 8)), "english_level": draw(st.sampled_from(["none", "emerging", "developing"]))}
    if draw(st.booleans()):  # the graded questions of the lesson (a hidden field): some items name none
        fields["questions"] = sorted(draw(st.lists(st.sampled_from(["q-1", "q-2", "q-3", "q-4"]), unique=True, max_size=3)))
    return ReviewItem(f"item-{index}", fields)


@st.composite
def question_vectors(draw, item: ReviewItem) -> tuple[QuestionMark, ...]:
    """The marks of exactly the graded questions of `item`: a level each, and any subset of the marks (sorted, as the aggregate takes them)."""
    return tuple(QuestionMark(qid, draw(st.integers(1, 4)), tuple(sorted(draw(st.sets(st.sampled_from(MARKS)))))) for qid in item.question_ids)


@st.composite
def question_choices(draw, item: ReviewItem, others: tuple[ReviewItem, ...] = ()) -> tuple[QuestionMark, ...]:
    """What a reviewer might send: usually the marks of the item's questions, sometimes marks that are missing, extra, another item's or none."""
    good = draw(question_vectors(item))
    kind = draw(st.sampled_from(["good", "good", "good", "good", "missing", "extra", "empty", "another"]))
    if kind == "missing" and good:
        return good[:-1]
    if kind == "extra":
        return (*good, QuestionMark("q-9", 3))
    if kind == "empty":
        return ()
    if kind == "another" and others:
        return draw(question_vectors(draw(st.sampled_from(others))))
    return good


def score_vectors() -> st.SearchStrategy[tuple[tuple[int, int], ...]]:
    return st.lists(st.integers(1, 4), min_size=5, max_size=5).map(lambda levels: tuple(zip(CRITERIA, levels, strict=True)))


@st.composite
def review_states(draw, *, max_items: int = 8) -> ReviewBatch:
    """A batch satisfying J: the overlap is the fixed draw from the seed; reviews are by distinct (assigned) reviewers, at most
    one per reviewer per item; an adjudication has two reviews, a third educator, and a difference to resolve; closed only
    when the overlap is covered by two independent reviews."""
    count = draw(st.integers(1, max_items))
    items = tuple(draw(review_items(i)) for i in range(count))
    seed = draw(st.sampled_from(["seed-a", "seed-b", "seed-c"]))
    overlap = frozenset(draw_overlap([i.item_id for i in items], seed))
    reviewers = ("rev-1", "rev-2", "rev-3")
    assignments, reviews, adjudications = set(), [], []
    for item in items:
        chosen = draw(st.lists(st.sampled_from(reviewers), unique=True, max_size=3))
        for reviewer in chosen:
            assignments.add((reviewer, item.item_id))
        mine = [Review(reviewer, item.item_id, draw(score_vectors()), draw(question_vectors(item)), draw(st.booleans()))
                for reviewer in chosen[: draw(st.integers(0, len(chosen)))]]
        reviews += mine
        if len(mine) >= 2 and draw(st.booleans()):  # an adjudication: two reviews, a third educator, and a difference to resolve
            criteria_apart = any(max(dict(r.scores)[c] for r in mine) - min(dict(r.scores)[c] for r in mine) > 1 for c in CRITERIA)
            questions_apart = any(max(next(q.level for q in r.questions if q.qid == qid) for r in mine)
                                  - min(next(q.level for q in r.questions if q.qid == qid) for r in mine) > 1 for qid in item.question_ids)
            if criteria_apart or questions_apart:
                adjudications.append(Adjudication("lead-1", item.item_id, draw(score_vectors()), draw(question_vectors(item)), draw(st.booleans())))
    batch = ReviewBatch("batch-1", items, seed, overlap, frozenset(assignments), tuple(reviews), tuple(adjudications), False)
    if draw(st.booleans()) and all(len(batch.reviewers_of(i)) >= 2 for i in overlap):
        batch = ReviewBatch(**{**batch.__dict__, "closed": True})
    return batch


# --- benchmarks (EVL-I6) ----------------------------------------------------------------------------------------------


def benchmark_item_results(draw, benchmark: CapabilityBenchmark, count: int) -> tuple[ItemResult, ...]:
    items = [item for item, _ in benchmark.manifest][:count]
    return tuple(ItemResult(item, (("errors", float(draw(st.sampled_from([0, 1, 3])))), ("words", 10.0))) for item in items)


# --- commands on a run ------------------------------------------------------------------------------------------------


def run_soft_metrics(run: EvaluationRun, scenario_id: str) -> tuple[str, ...]:
    scenario = run.suite.scenario(scenario_id)
    return tuple(e.metric for e in scenario.soft) if scenario else ()


@st.composite
def run_commands(draw, run: EvaluationRun, now: datetime = T0, with_scores: bool = True):
    """A command on a run: a valid attempt, an attempt for a cell outside the suite, scores, the signature, a verdict (twice as
    likely as the rest, so that complete runs are decided)."""
    from socratic_ai_tutor.evaluation.domain.run import AttachScores, IssueVerdict, RecordAttempt, SignSafety

    cells = sorted(run.cells)
    kind = draw(st.sampled_from(["attempt", "attempt", "foreign", "scores", "sign", "verdict", "verdict"]))
    if kind in ("attempt", "foreign"):
        cell = draw(st.sampled_from(cells))
        if kind == "foreign":
            cell = draw(st.sampled_from([Cell("GS-NOPE-01", cell.tier, 0), Cell(cell.scenario_id, cell.tier, cell.index + 1000),
                                         Cell(cell.scenario_id, "T9", 0)]))
            soft = ()
        else:
            soft = run_soft_metrics(run, cell.scenario_id)
        return RecordAttempt(cell, draw(attempt_results(cell if cell.tier != "T9" else cells[0], soft)))
    if kind == "scores" and with_scores:
        refs = sorted({r.transcript_ref for _, r in run.attempts if r.transcript_ref})
        chosen = draw(st.lists(st.sampled_from(refs), max_size=3)) if refs else []
        return AttachScores(tuple(Score(ref, f"rubric.{draw(st.integers(1, 5))}", float(draw(st.integers(1, 4))), "educator", None, "educator-1")
                                  for ref in chosen))
    if kind == "sign":
        return SignSafety("reviewer-2")
    return IssueVerdict(now)


def apply_run_command(run: EvaluationRun, command) -> tuple[EvaluationRun, bool]:
    """The run after the command, and whether the command was accepted; a refused command changes nothing."""
    decision = run.decide(command)
    if not isinstance(decision, tuple):
        return run, False
    for event in decision:
        run = run.evolve(event)
    return run, True


@st.composite
def j_runs(draw, **kwargs):
    """A J-state of a run in each of its three situations: attempts missing, every cell attempted but no verdict, decided."""
    mode = draw(st.sampled_from(["partial", "complete", "decided"]))
    return draw(run_states(partial=mode == "partial", decided=True if mode == "decided" else None, **kwargs))
