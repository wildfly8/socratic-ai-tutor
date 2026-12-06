"""The PoC runner (010-vision FR-VIS-5, VIS-D7) over a fake source of recordings and a scripted partner: synthetic frames, no
camera, no recording, no network. The real source waits for VIS-Q1 and VIS-Q2 and for the owner's word to share any recording
with a partner (AGENTS.md): consented recordings of adult actors or of adult volunteers with their own research consent first, a
minor's only with the guardian's consent and the owner's word, kept where the owner names. What is built is the port and what the
runner does with it; nothing here runs the real harness."""

from __future__ import annotations

import asyncio
import math
from collections.abc import AsyncIterator, Mapping
from dataclasses import dataclass, fields, is_dataclass
from enum import Enum

import pytest

from socratic_ai_tutor.family.contracts import GateToken, ProcessorNotPermitted
from socratic_ai_tutor.shared.learnerdata import Frame
from socratic_ai_tutor.vision.adapters.nuance import ENTRY, nuance_adapter
from socratic_ai_tutor.vision.application.poc import (
    LabelledInterval,
    PocReport,
    RecordedFrame,
    run_poc,
)
from socratic_ai_tutor.vision.application.ports import PartnerContractViolation, PartnerUnavailable
from socratic_ai_tutor.vision.domain.observation import ObservationKind
from tests.integration.vision.rig import FakeClock, permit_all

LABELS = frozenset({"ball", "apple", "cup"})  # a closed list a test gives the run; the product has none until VIS-Q5 is answered
GAZE, HAND, OBJECT = ObservationKind.GAZE_OFF_SCREEN, ObservationKind.HAND_RAISED, ObservationKind.OBJECT_SHOWN


def payload(*detections: dict, version: str = "m-7") -> dict:
    return {"partner": "nuance", "model_version": version, "frame_time": 0.0, "detections": list(detections)}


class ScriptedSource:
    """A `RecordingSource` of invented frames; it hands them over one at a time and keeps nothing it has handed over."""

    def __init__(self, *frames: tuple[str, float]) -> None:
        self._frames = list(frames)
        self.offered = 0

    async def frames(self) -> AsyncIterator[RecordedFrame]:
        while self._frames:
            recording_id, time_s = self._frames.pop(0)
            self.offered += 1
            yield RecordedFrame(recording_id, time_s, Frame(b"SYNTHETIC-%s-%05.1f" % (recording_id.encode(), time_s)))


@dataclass
class Step:
    answer: Mapping | Exception
    latency: float = 0.1


class ScriptedPartner:
    """Answers frame by frame from a script, and takes the time each step says on the clock it was given."""

    def __init__(self, clock: FakeClock, *steps: Step) -> None:
        self._clock, self._steps = clock, list(steps)
        self.calls: list[bytes] = []
        self.permits: list[object] = []

    async def analyze(self, frame: Frame, *, permit: object) -> Mapping:
        self.calls.append(frame.reveal())
        self.permits.append(permit)
        step = self._steps.pop(0)
        self._clock.now += step.latency
        if isinstance(step.answer, Exception):
            raise step.answer
        return step.answer


def intervals() -> list[LabelledInterval]:
    """What people marked in the (invented) recordings."""
    return [LabelledInterval("r1", GAZE, None, 1.0, 3.0), LabelledInterval("r1", HAND, None, 5.0, 5.0),
            LabelledInterval("r2", OBJECT, "ball", 0.0, 2.0)]


def adapter_over(transport):
    """The real Nuance adapter over a fake transport, configured for the endpoint and region of its own entry."""
    return nuance_adapter(transport, endpoints=ENTRY.endpoints, region=ENTRY.region)


def run(source, partner, clock, permit=None, labels=LABELS):
    return asyncio.run(run_poc(source, partner=partner, permit=permit or permit_all(), clock=clock, labels=labels,
                               intervals=intervals(), tolerance_s=0.25, bins=2))


def test_a_run_measures_precision_recall_calibration_latency_and_failures() -> None:
    clock = FakeClock()
    source = ScriptedSource(("r1", 0.0), ("r1", 1.0), ("r1", 2.0), ("r1", 3.0), ("r1", 4.0), ("r1", 5.0), ("r2", 1.0), ("r2", 6.0))
    partner = ScriptedPartner(
        clock,
        Step(payload({"name": "face", "score": 0.9}), 0.1),
        Step(payload({"name": "gaze_off_screen", "score": 0.9}, {"name": "confused", "score": 0.8}), 0.2),
        Step(PartnerUnavailable("the partner did not answer in time"), 1.0),
        Step(payload({"name": "gaze_off_screen", "score": 0.6}), 0.3),
        Step(payload({"name": "gaze_off_screen", "score": 0.7}), 0.4),
        Step(payload({"name": "hand_raised", "score": 0.8}), 0.5),
        Step(payload({"name": "object", "score": 0.95, "object": "ball"}, {"name": "object", "score": 0.4, "object": "cat"}), 0.6),
        Step(payload({"name": "object", "score": 0.5, "object": "apple"}, version="m-8"), 0.7),
    )
    report = run(source, partner, clock)
    assert (report.frames, report.failed_frames, report.dropped_detections) == (8, 1, 2)
    assert report.model_versions == ("m-7", "m-8"), "the version changed during the run, and the report says so"
    kinds = {m.kind: m for m in report.kinds}
    gaze = kinds[GAZE]  # predictions at 1.0 (hit), 3.0 (hit), 4.0 (miss: the interval ends at 3.0, 0.25 of tolerance)
    assert (gaze.predictions, gaze.true_positives, gaze.false_positives) == (3, 2, 1)
    assert gaze.precision == pytest.approx(2 / 3) and gaze.recall == 1.0
    assert [(b.low, b.count) for b in gaze.calibration] == [(0.5, 3)]  # all three are at or above 0.5
    hand = kinds[HAND]
    assert (hand.predictions, hand.true_positives, hand.recall) == (1, 1, 1.0)
    obj = kinds[OBJECT]  # r2's ball at 1.0 (hit); the apple at 6.0 has no interval
    assert (obj.predictions, obj.true_positives, obj.false_positives, obj.intervals_found) == (2, 1, 1, 1)
    assert kinds[ObservationKind.FACE_PRESENT].precision == 0.0, "a face nobody labelled is a false prediction"
    assert report.latency.count == 7 and report.latency.maximum == pytest.approx(0.7)
    assert report.latency.p50 == pytest.approx(0.4) and report.latency.p95 == pytest.approx(0.7)
    assert report.failure_latency.count == 1 and report.failure_latency.maximum == pytest.approx(1.0), "it took a second to find out"


def test_a_run_with_no_labels_predicts_no_object_and_counts_every_object_detection_as_dropped() -> None:
    """VIS-Q5 is open: the list is empty until the owner answers, so no object is ever predicted whatever the partner saw; the
    behaviours go on being measured, and the interval of a ball that no list let through is simply not found."""
    clock = FakeClock()
    answer = payload({"name": "object", "score": 0.95, "object": "ball"}, {"name": "gaze_off_screen", "score": 0.9})
    report = run(ScriptedSource(("r2", 1.0)), ScriptedPartner(clock, Step(answer)), clock, labels=frozenset())
    kinds = {m.kind: m for m in report.kinds}
    assert report.dropped_detections == 1 and kinds[GAZE].predictions == 1
    assert (kinds[OBJECT].predictions, kinds[OBJECT].intervals, kinds[OBJECT].intervals_found) == (0, 1, 0)
    assert kinds[OBJECT].precision is None and kinds[OBJECT].recall == 0.0
    later = FakeClock()
    unasked = asyncio.run(run_poc(ScriptedSource(("r2", 1.0)), partner=ScriptedPartner(later, Step(answer)), permit=permit_all(),
                                  clock=later, intervals=intervals(), tolerance_s=0.25, bins=2))  # no list given: the empty one
    assert unasked.dropped_detections == 1 and {m.kind: m for m in unasked.kinds}[OBJECT].predictions == 0


def test_a_run_with_a_list_measures_the_objects_of_the_list_and_drops_the_others() -> None:
    clock = FakeClock()
    answer = payload({"name": "object", "score": 0.95, "object": "ball"}, {"name": "object", "score": 0.9, "object": "cat"})
    report = run(ScriptedSource(("r2", 1.0)), ScriptedPartner(clock, Step(answer)), clock, labels=frozenset({"ball"}))
    obj = {m.kind: m for m in report.kinds}[OBJECT]
    assert report.dropped_detections == 1 and (obj.predictions, obj.true_positives, obj.recall) == (1, 1, 1.0)


def test_every_frame_is_offered_once_and_a_failed_one_is_never_tried_again() -> None:
    clock = FakeClock()
    source = ScriptedSource(("r1", 0.0), ("r1", 0.5), ("r1", 1.0))
    partner = ScriptedPartner(clock, Step(PartnerUnavailable("down"), 0.1), Step(PartnerContractViolation("odd"), 0.1),
                              Step(payload(), 0.1))
    report = run(source, partner, clock)
    assert source.offered == 3 and len(partner.calls) == 3 and len(set(partner.calls)) == 3
    assert (report.frames, report.failed_frames, report.latency.count) == (3, 2, 1)


def test_the_partner_gets_the_permit_with_every_frame() -> None:
    clock = FakeClock()
    permit = permit_all()
    partner = ScriptedPartner(clock, Step(payload()), Step(payload()))
    run(ScriptedSource(("r1", 0.0), ("r1", 1.0)), partner, clock, permit)
    assert partner.permits == [permit, permit]


def test_a_consent_that_does_not_permit_the_partner_stops_the_run_before_the_next_frame() -> None:
    clock = FakeClock()
    source = ScriptedSource(("r1", 0.0), ("r1", 1.0), ("r1", 2.0))
    partner = ScriptedPartner(clock, Step(payload()), Step(ProcessorNotPermitted("the consent does not permit this partner")),
                              Step(payload()))
    with pytest.raises(ProcessorNotPermitted, match="^the consent does not permit this partner$"):
        run(source, partner, clock)
    assert source.offered == 2 and len(partner.calls) == 2


@pytest.mark.parametrize("refusing", [
    GateToken(False, frozenset(), 2, frozenset({ENTRY.hash}), consent_status="revoked"),  # the consent was revoked
    GateToken(True, frozenset({"core"}), 1, frozenset({ENTRY.hash})),  # no `vision` scope: `core` and the disclosure are not enough
    GateToken(True, frozenset({"core", "vision"}), 1, frozenset()),  # the account holder was not shown this partner
], ids=["revoked", "no-vision-scope", "partner-not-disclosed"])
def test_the_real_adapter_sends_no_frame_at_all_when_the_permit_refuses(refusing: GateToken) -> None:
    sent: list[bytes] = []

    async def transport(data: bytes):
        sent.append(data)
        return payload()

    clock = FakeClock()
    with pytest.raises(ProcessorNotPermitted):
        run(ScriptedSource(("r1", 0.0), ("r1", 1.0)), adapter_over(transport), clock, refusing)
    assert sent == [], "a frame left although the consent does not permit the partner"


def test_the_real_adapter_over_a_transport_gives_the_same_measurements() -> None:
    answers = [payload({"name": "gaze_off_screen", "score": 0.9}), {"detections": "not a list"}, payload({"name": "bored", "score": 0.9})]

    async def transport(data: bytes):
        return answers.pop(0)

    report = run(ScriptedSource(("r1", 1.0), ("r1", 2.0), ("r1", 3.0)), adapter_over(transport), FakeClock())
    kinds = {m.kind: m for m in report.kinds}
    assert (report.frames, report.failed_frames, report.dropped_detections) == (3, 1, 1)
    assert kinds[GAZE].true_positives == 1 and kinds[GAZE].precision == 1.0


def test_an_answer_with_nothing_the_taxonomy_knows_is_an_answered_frame_with_no_predictions() -> None:
    clock = FakeClock()
    partner = ScriptedPartner(clock, Step(payload({"name": "sad", "score": 0.9}, {"name": "clever", "score": 0.8})))
    report = run(ScriptedSource(("r1", 0.0)), partner, clock)
    assert (report.frames, report.failed_frames, report.dropped_detections, report.latency.count) == (1, 0, 2, 1)
    assert all(m.predictions == 0 for m in report.kinds)


def test_an_answer_that_is_not_even_a_mapping_is_an_answered_frame_with_one_dropped_detection() -> None:
    """The port promises a mapping; a partner that breaks the promise costs a detection, not the run."""
    clock = FakeClock()
    partner = ScriptedPartner(clock, Step(["face", 0.9]), Step("text"), Step(None))  # type: ignore[arg-type]
    report = run(ScriptedSource(("r1", 0.0), ("r1", 1.0), ("r1", 2.0)), partner, clock)
    assert (report.frames, report.failed_frames, report.dropped_detections, report.latency.count) == (3, 0, 3, 3)
    assert report.model_versions == ()


@pytest.mark.parametrize("version", ["", 5, None, ["m-1"], {"v": 1}])
def test_a_model_version_that_is_not_a_name_is_none_and_never_stops_the_run(version: object) -> None:
    clock = FakeClock()
    answer = {"partner": "nuance", "model_version": version, "frame_time": 0.0, "detections": [{"name": "face", "score": 0.9}]}
    report = run(ScriptedSource(("r1", 0.0)), ScriptedPartner(clock, Step(answer)), clock)
    assert report.model_versions == () and report.frames == 1


def test_a_run_with_no_frames_is_an_empty_report_not_an_error() -> None:
    report = run(ScriptedSource(), ScriptedPartner(FakeClock()), FakeClock())
    assert (report.frames, report.failed_frames, report.model_versions) == (0, 0, ())
    assert report.latency.count == 0 and report.latency.p50 is None


def numbers_and_names_only(value: object) -> bool:
    """Whether everything a report holds is a number, a name, an enumeration member, a dataclass of those, or a tuple of them."""
    if value is None or isinstance(value, (bool, int, float, str, Enum)):
        return not (isinstance(value, float) and not math.isfinite(value))
    if isinstance(value, tuple):
        return all(numbers_and_names_only(v) for v in value)
    if is_dataclass(value):
        return all(numbers_and_names_only(getattr(value, f.name)) for f in fields(value))
    return False


def test_the_report_holds_numbers_and_names_and_no_image() -> None:
    clock = FakeClock()
    partner = ScriptedPartner(clock, Step(payload({"name": "face", "score": 0.9})), Step(PartnerUnavailable("down")))
    report = run(ScriptedSource(("r1", 0.0), ("r1", 1.0)), partner, clock)
    assert isinstance(report, PocReport) and numbers_and_names_only(report)
    assert "SYNTHETIC" not in repr(report)
