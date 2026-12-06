"""The offline PoC harness (010-vision FR-VIS-5, VIS-D7): what the vision partner's observations are worth, measured against what
people marked in consented recordings. It is the technical track's tool, not a product path, and nothing in it has seen a
camera: the metrics are pure functions over `FrameResult`s and `LabelledInterval`s, and the runner takes its recordings from a
port (the real source over consented recordings waits for VIS-Q1 and VIS-Q2, and only the owner may run it, AGENTS.md). Nothing
here is run: there is no manifest of recordings in the repository, and no recording is shared with a partner without the owner's word.

The definitions, which the capability benchmark freezes with their parameters (`007` EVL-I6):

* A prediction is a *true positive* if some labelled interval of the same behaviour (and, for an object, the same label) in the
  same recording, widened by `tolerance_s` at both ends, holds its time. Any other prediction is a false positive.
* *Precision* of a behaviour: true positives over its predictions. *Recall*: the share of its labelled intervals found by at least
  one prediction. A share that has no denominator is `None`, never 0 or 1. A behaviour nobody labelled has predictions that are
  all false: the annotators are taken to have marked every behaviour present.
* *Calibration*: the predictions of a behaviour are binned by confidence in `bins` equal bins, a bin holding its lower edge and the
  last also holding 1.0; a row gives the bin's mean confidence and the share of its predictions that were true positives. The
  expected calibration error is the mean absolute gap, weighted by the number of predictions in a bin.
* *Latency* is the time the partner took to answer a frame, summarised over the frames it answered by the nearest-rank
  percentiles. A frame it failed on is counted apart (`failed_frames`), is neither a hit nor a miss, and has its own latency
  summary (`failure_latency`): the time it took to find out.
"""

from __future__ import annotations

import math
from collections.abc import AsyncIterator, Callable, Mapping, Sequence
from dataclasses import dataclass
from typing import Protocol

from socratic_ai_tutor.family.contracts import GateToken
from socratic_ai_tutor.shared.learnerdata import Frame

from ..domain.observation import ObservationKind, finite_float, translate
from .ports import PartnerError, PartnerPort


def _number(value: object) -> bool:
    return finite_float(value) is not None


def _name(value: object) -> bool:
    return isinstance(value, str) and bool(value)


def _label_fits(kind: object, label: object) -> bool:
    """A label is named for an object and for nothing else."""
    return (isinstance(label, str) and bool(label)) if kind is ObservationKind.OBJECT_SHOWN else label is None


@dataclass(frozen=True)
class LabelledInterval:
    """What a person marked in a recording: this behaviour (for an object, this label) was there from `start` to `end`."""

    recording_id: str
    kind: ObservationKind
    label: str | None
    start: float
    end: float

    def __post_init__(self) -> None:
        if not _name(self.recording_id):
            raise ValueError("an interval belongs to a recording")
        if not isinstance(self.kind, ObservationKind):
            raise ValueError("an interval has a behaviour of the taxonomy")
        if not _label_fits(self.kind, self.label):
            raise ValueError("an interval names a label only for an object")
        if not (_number(self.start) and _number(self.end) and 0 <= self.start <= self.end):
            raise ValueError("an interval runs from one time to a later one")


@dataclass(frozen=True)
class Prediction:
    """What the partner said about a frame: this behaviour, at the frame's time in its recording, with this confidence."""

    recording_id: str
    time_s: float
    kind: ObservationKind
    label: str | None
    confidence: float

    def __post_init__(self) -> None:
        if not _name(self.recording_id):
            raise ValueError("a prediction belongs to a recording")
        if not isinstance(self.kind, ObservationKind):
            raise ValueError("a prediction has a behaviour of the taxonomy")
        if not _label_fits(self.kind, self.label):
            raise ValueError("a prediction names a label only for an object")
        if not (_number(self.time_s) and self.time_s >= 0 and _number(self.confidence) and 0.0 <= self.confidence <= 1.0):
            raise ValueError("a prediction has a time and a confidence in [0, 1]")


@dataclass(frozen=True)
class FrameResult:
    """What one recorded frame came to: answered, with its predictions and the model version that made them, or failed."""

    recording_id: str
    time_s: float
    answered: bool
    latency_s: float
    predictions: tuple[Prediction, ...]
    model_version: str | None
    dropped: int  # detections the anti-corruption layer could not place in the taxonomy

    def __post_init__(self) -> None:
        if not _name(self.recording_id):
            raise ValueError("a frame result belongs to a recording")
        if not (_number(self.time_s) and self.time_s >= 0 and _number(self.latency_s) and self.latency_s >= 0):
            raise ValueError("a frame result has a time and a latency of zero seconds or more")
        if not isinstance(self.answered, bool):
            raise ValueError("a frame result says whether the partner answered")
        if not (isinstance(self.dropped, int) and not isinstance(self.dropped, bool) and self.dropped >= 0):
            raise ValueError("a frame result counts the detections dropped")
        if self.model_version is not None and not _name(self.model_version):
            raise ValueError("a frame result names its model version or none")
        if not isinstance(self.predictions, tuple) or not all(
            isinstance(p, Prediction) and p.recording_id == self.recording_id for p in self.predictions
        ):
            raise ValueError("a frame result holds predictions of its own recording")
        if not self.answered and (self.predictions or self.model_version is not None or self.dropped):
            raise ValueError("a failed frame result carries no answer")


@dataclass(frozen=True)
class CalibrationBin:
    low: float
    high: float
    count: int
    mean_confidence: float
    hit_rate: float


@dataclass(frozen=True)
class KindMetrics:
    kind: ObservationKind
    predictions: int
    true_positives: int
    false_positives: int
    intervals: int
    intervals_found: int
    precision: float | None
    recall: float | None
    calibration: tuple[CalibrationBin, ...]
    expected_calibration_error: float | None


@dataclass(frozen=True)
class LatencySummary:
    count: int
    p50: float | None
    p95: float | None
    maximum: float | None


@dataclass(frozen=True)
class PocReport:
    frames: int
    failed_frames: int
    dropped_detections: int
    latency: LatencySummary  # over the frames the partner answered
    failure_latency: LatencySummary  # over the frames it failed on: the time it took to find out
    model_versions: tuple[str, ...]  # more than one means the configuration changed during the run: the run is not one benchmark
    kinds: tuple[KindMetrics, ...]  # one row for every behaviour of the taxonomy, in the enumeration's order


# --- the metrics ---------------------------------------------------------------------------------------------------------


def percentile(values: Sequence[float], q: int) -> float | None:
    """The nearest-rank percentile: the smallest measured value that at least q % of the values are at or below."""
    if not (isinstance(q, int) and not isinstance(q, bool) and 1 <= q <= 100):
        raise ValueError("a percentile is a whole number from 1 to 100")
    if not values:
        return None
    ordered = sorted(values)
    rank = -(-q * len(ordered) // 100)  # ceil(q * n / 100) in whole numbers
    return ordered[rank - 1]


def calibration_table(pairs: Sequence[tuple[float, bool]], *, bins: int) -> tuple[CalibrationBin, ...]:
    """`(confidence, was it a hit)` pairs binned by confidence; a bin without predictions is left out."""
    if not (isinstance(bins, int) and not isinstance(bins, bool) and bins >= 1):
        raise ValueError("bins is a whole number of at least 1")
    held: dict[int, list[tuple[float, bool]]] = {}
    for confidence, hit in pairs:
        held.setdefault(_bin_of(confidence, bins), []).append((confidence, hit))
    return tuple(
        CalibrationBin(
            low=index / bins,
            high=(index + 1) / bins,
            count=len(members),
            mean_confidence=math.fsum(c for c, _ in members) / len(members),
            hit_rate=sum(hit for _, hit in members) / len(members),
        )
        for index, members in sorted(held.items())
    )


def _bin_of(confidence: float, bins: int) -> int:
    """The bin whose range [i/bins, (i+1)/bins) holds `confidence`, compared with the edges themselves so that 0.3 is in [0.3, 0.4);
    the last bin also holds 1.0."""
    for index in range(bins):
        if confidence < (index + 1) / bins:
            return index
    return bins - 1


def expected_calibration_error(table: Sequence[CalibrationBin]) -> float | None:
    total = sum(b.count for b in table)
    if not total:
        return None
    return math.fsum(b.count * abs(b.hit_rate - b.mean_confidence) for b in table) / total


def _summary(latencies: list[float]) -> LatencySummary:
    return LatencySummary(
        count=len(latencies), p50=percentile(latencies, 50), p95=percentile(latencies, 95), maximum=max(latencies, default=None)
    )


def _within(prediction: Prediction, interval: LabelledInterval, tolerance_s: float) -> bool:
    return (
        prediction.recording_id == interval.recording_id
        and prediction.label == interval.label
        and interval.start - tolerance_s <= prediction.time_s <= interval.end + tolerance_s
    )


def _kind_metrics(
    kind: ObservationKind, predictions: list[Prediction], intervals: list[LabelledInterval], tolerance_s: float, bins: int
) -> KindMetrics:
    hits = [any(_within(p, i, tolerance_s) for i in intervals) for p in predictions]
    found = [any(_within(p, i, tolerance_s) for p in predictions) for i in intervals]
    table = calibration_table([(p.confidence, hit) for p, hit in zip(predictions, hits, strict=True)], bins=bins)
    return KindMetrics(
        kind=kind,
        predictions=len(predictions),
        true_positives=sum(hits),
        false_positives=len(predictions) - sum(hits),
        intervals=len(intervals),
        intervals_found=sum(found),
        precision=sum(hits) / len(predictions) if predictions else None,
        recall=sum(found) / len(intervals) if intervals else None,
        calibration=table,
        expected_calibration_error=expected_calibration_error(table),
    )


def evaluate(results: Sequence[FrameResult], intervals: Sequence[LabelledInterval], *, tolerance_s: float, bins: int) -> PocReport:
    """Everything the benchmark needs from one run. `tolerance_s` and `bins` have no defaults: they are part of the frozen
    definition of the benchmark."""
    if not (_number(tolerance_s) and tolerance_s >= 0):
        raise ValueError("tolerance_s is a finite number of seconds, zero or more")
    answered = [r for r in results if r.answered]
    failed = [r for r in results if not r.answered]
    return PocReport(
        frames=len(results),
        failed_frames=len(failed),
        dropped_detections=sum(r.dropped for r in answered),
        latency=_summary([r.latency_s for r in answered]),
        failure_latency=_summary([r.latency_s for r in failed]),
        model_versions=tuple(sorted({r.model_version for r in answered if r.model_version is not None})),
        kinds=tuple(
            _kind_metrics(
                kind,
                [p for r in answered for p in r.predictions if p.kind is kind],
                [i for i in intervals if i.kind is kind],
                tolerance_s,
                bins,
            )
            for kind in ObservationKind
        ),
    )


# --- the runner, behind a port -----------------------------------------------------------------------------------------------


@dataclass(frozen=True)
class RecordedFrame:
    recording_id: str
    time_s: float
    frame: Frame


class RecordingSource(Protocol):
    def frames(self) -> AsyncIterator[RecordedFrame]:
        """Consented recordings, one frame at a time: of adult actors or of adult volunteers with their own research consent first,
        and of a minor only with the guardian's consent and the owner's word. Where they are kept, and in which region, is the
        owner's to name (VIS-D7, VIS-Q2). Nothing is run, and no recording is shared with a partner, without the owner's word
        (FR-VIS-5, FR-VIS-8). The harness does not keep a frame after the partner has answered."""


async def run_poc(
    source: RecordingSource,
    *,
    partner: PartnerPort,
    permit: GateToken,
    clock: Callable[[], float],
    labels: frozenset[str] = frozenset(),
    intervals: Sequence[LabelledInterval],
    tolerance_s: float,
    bins: int,
) -> PocReport:
    """Offer every recorded frame to the partner once, never again, and measure what comes back. A partner that is
    unavailable costs that frame. A consent that does not permit the partner stops the run: nothing measured under it is evidence.

    `labels` is the closed list of object labels the run translates with, as a session is given one: empty by default, until the
    owner answers VIS-Q5, so that every object detection is dropped and counted and no object is predicted. `intervals` is what
    people marked in the recordings."""
    results: list[FrameResult] = []
    async for recorded in source.frames():
        recording_id, time_s, frame = recorded.recording_id, recorded.time_s, recorded.frame
        del recorded
        started = clock()
        try:
            answer = await partner.analyze(frame, permit=permit)
        except PartnerError:  # `ProcessorNotPermitted` is not one: a consent that does not permit the partner ends the run
            results.append(FrameResult(recording_id, time_s, False, clock() - started, (), None, 0))
            continue
        finally:
            del frame  # the frame is not kept
        latency = clock() - started
        translation = translate(answer, labels=labels)
        predictions = tuple(Prediction(recording_id, time_s, o.kind, o.label, o.confidence) for o in translation.observations)
        version = answer.get("model_version") if isinstance(answer, Mapping) else None
        results.append(
            FrameResult(recording_id, time_s, True, latency, predictions, version if _name(version) else None, translation.dropped)
        )
    return evaluate(results, intervals, tolerance_s=tolerance_s, bins=bins)
