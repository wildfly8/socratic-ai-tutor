"""The group capability benchmarks' scaffolding (specs/007-evaluation FR-EVL-18, EVL-D27): the frozen claims, the values read from `006`'s bench and
`009`'s latency report, the room facts of a dataset, and a benchmark through `Define` with coverage."""

from __future__ import annotations

import pytest

from arkacademy.evaluation.application.group_benchmarks import (
    GroupThresholds,
    attribution_values,
    echo_values,
    floor_values,
    group_definition,
    room_facts_of_fixture,
)
from arkacademy.evaluation.domain.capability import (
    GROUP_CAPABILITIES,
    CapabilityBenchmark,
    Conclude,
    Define,
    RecordItem,
    RoomFacts,
    evaluate,
    validated,
)
from tests.unit.evaluation.builders import CONFIG_A, NOW, accepted, apply_all, sha


def test_each_group_capability_freezes_its_metrics_with_the_thresholds_given() -> None:
    names = {c: [m.name for m in group_definition(c).metrics] for c in GROUP_CAPABILITIES}
    assert names == {"group-attribution": ["cross_credit_rate", "attribution_precision"],
                     "group-diarization": ["der", "sa_wer", "overlap_error", "overlap_recall"], "group-echo": ["echo_excluded"],
                     "group-floor": ["floor_yield_ms", "invitation_ms"]}
    strict = GroupThresholds(floor_yield_ms_max=400.0)
    assert group_definition("group-floor", strict).metrics[0].threshold == 400.0 and group_definition("group-floor").metrics[0].threshold == 800.0
    assert group_definition("group-floor").hash != group_definition("group-floor", strict).hash  # another threshold is another claim
    with pytest.raises(ValueError, match="group capability"):
        group_definition("asr")


def test_attribution_values_come_from_the_known_and_the_wrong_counts() -> None:
    assert attribution_values({"known": 10, "known_wrong": 1}) == {"credited": 10.0, "wrong": 1.0, "precision": 0.9}
    assert attribution_values({"known": 0, "known_wrong": 0}) == {"credited": 0.0, "wrong": 0.0, "precision": 1.0}
    for bad in ({}, {"known": 2, "known_wrong": 3}, {"known": -1, "known_wrong": 0}, {"known": "2", "known_wrong": 0}):
        assert attribution_values(bad) is None


def test_echo_values_are_the_frames_of_lumi_and_those_that_did_not_come_back() -> None:
    assert echo_values({"lumi_ms": 1000, "echo_leak_share": 0.005}) == {"frames": 1000.0, "excluded": 995.0}
    for bad in ({}, {"lumi_ms": 0, "echo_leak_share": 0}, {"lumi_ms": 10, "echo_leak_share": 1.5}, {"lumi_ms": True, "echo_leak_share": 0}):
        assert echo_values(bad) is None


def test_floor_values_are_read_from_the_latency_report_of_009() -> None:
    report = {"floor_yield_p95_ms": 310.0, "end_to_end_p95_ms": {"a": 900.0, "b": 1200.0}, "invitations": {}, "findings": []}
    assert floor_values(report) == {"floor_yield_ms": 310.0, "invitation_ms": 1200.0}
    for bad in ({}, {"floor_yield_p95_ms": None, "end_to_end_p95_ms": {"a": 1}}, {"floor_yield_p95_ms": 1.0, "end_to_end_p95_ms": {}}):
        assert floor_values(bad) is None


def test_the_room_facts_of_006s_synthetic_class_are_read_from_its_roster_and_script() -> None:
    from arkacademy.voice.adapters.group_audio_bench import build_synthetic_class

    facts = room_facts_of_fixture(build_synthetic_class(1))
    assert facts is not None and facts.layout == "mixed" and facts.speakers == 5 and 0.0 < facts.overlap_share < 0.5 and facts.languages == ("ko",)
    assert room_facts_of_fixture({"roster": [], "script": []}) is None
    own = {"roster": [{"role": "child", "participant": "a", "device": None}], "script": [{"op": "speak", "speakers": ["a"]}]}
    shared = {"roster": [{"role": "child", "participant": "a", "device": "d"}], "script": [{"op": "speak", "speakers": ["a", "b"]}]}
    assert room_facts_of_fixture(own) == RoomFacts("own_device", 1, 0.0, ("ko",)) and room_facts_of_fixture(shared).layout == "shared_mic"  # type: ignore[union-attr]


def test_a_group_benchmark_validates_the_room_it_measured_and_not_a_larger_one() -> None:
    manifest = (("room-1", sha("r1")), ("room-2", sha("r2")))
    rooms = (("room-1", RoomFacts("shared_mic", 4, 0.1, ("ko",))), ("room-2", RoomFacts("shared_mic", 5, 0.2, ("ko",))))
    bench = CapabilityBenchmark("bench-d")
    bench = apply_all(bench, accepted(bench.decide(Define("group-diarization", group_definition("group-diarization"), CONFIG_A, manifest, rooms=rooms))))
    values = {"der": 0.1, "sa_wer": 0.2, "overlap_error": 0.2, "overlap_recall": 0.8}
    for item, _ in manifest:
        bench = apply_all(bench, accepted(bench.decide(RecordItem(item, CONFIG_A.cfg, bench.dataset_hash, values))))
    bench = apply_all(bench, accepted(bench.decide(Conclude(NOW))))
    assert [o.met for o in evaluate(bench.definition, bench.results)] == [True] * 4  # type: ignore[arg-type]
    assert validated([bench], "group-diarization", CONFIG_A, NOW, RoomFacts("shared_mic", 5, 0.2, ("ko",)))
    assert not validated([bench], "group-diarization", CONFIG_A, NOW, RoomFacts("shared_mic", 12, 0.2, ("ko",)))  # the class of twelve was never measured
