"""Room coverage of a group benchmark (specs/007-evaluation EVL-I6 S6.5, EVL-D27): a validation covers only the rooms its dataset measured."""

from __future__ import annotations

import pytest

from arkacademy.evaluation.domain.capability import (
    CapabilityBenchmark,
    Conclude,
    Coverage,
    Define,
    PartnerConfig,
    RecordItem,
    RoomFacts,
    validated,
)
from arkacademy.evaluation.domain.results import CapabilityRequirement
from arkacademy.shared.result import Rejection
from tests.unit.evaluation.builders import CONFIG_A, DEFINITION, NOW, accepted, apply_all, sha

SMALL = RoomFacts("own_device", 4, 0.1, ("en",))
BIG = RoomFacts("shared_mic", 8, 0.3, ("en", "ko"))
MANIFEST = (("room-1", sha("r1")), ("room-2", sha("r2")))


def concluded(rooms: tuple[tuple[str, RoomFacts], ...], config: PartnerConfig = CONFIG_A) -> CapabilityBenchmark:
    bench = CapabilityBenchmark("bench-g")
    bench = apply_all(bench, accepted(bench.decide(Define("asr", DEFINITION, config, MANIFEST, rooms=rooms))))
    for item, _ in MANIFEST:
        bench = apply_all(bench, accepted(bench.decide(RecordItem(item, config.cfg, bench.dataset_hash, {"errors": 1.0, "words": 10.0}))))
    return apply_all(bench, accepted(bench.decide(Conclude(NOW))))


def test_the_coverage_is_computed_from_every_item_and_frozen_with_the_definition() -> None:
    bench = concluded((("room-1", SMALL), ("room-2", BIG)))
    assert bench.coverage == Coverage(("own_device", "shared_mic"), 8, 0.3, ("en", "ko"))
    assert Coverage.from_data(bench.coverage.to_data()) == bench.coverage
    assert concluded(()).coverage is None


def test_a_room_is_validated_only_inside_the_coverage() -> None:
    bench = concluded((("room-1", SMALL), ("room-2", BIG)))
    ok = lambda room: validated([bench], "asr", CONFIG_A, NOW, room)  # noqa: E731
    assert ok(None) and ok(SMALL) and ok(BIG) and ok(RoomFacts("own_device", 8, 0.3, ("ko",)))
    assert not ok(RoomFacts("own_device", 9, 0.1, ("en",)))  # larger than any measured room
    assert not ok(RoomFacts("own_device", 4, 0.31, ("en",)))  # more overlap
    assert not ok(RoomFacts("own_device", 4, 0.1, ("en", "fr")))  # a new language
    assert ok(RoomFacts("mixed", 4, 0.1, ("en",)))  # both kinds were measured
    only_own = concluded((("room-1", SMALL), ("room-2", SMALL)))
    assert not validated([only_own], "asr", CONFIG_A, NOW, RoomFacts("shared_mic", 4, 0.1, ("en",)))
    assert not validated([only_own], "asr", CONFIG_A, NOW, RoomFacts("mixed", 4, 0.1, ("en",)))


def test_a_benchmark_with_no_room_facts_covers_no_room() -> None:
    assert not validated([concluded(())], "asr", CONFIG_A, NOW, SMALL)


def test_the_coverage_is_by_the_largest_item_not_the_first() -> None:
    bench = concluded((("room-1", SMALL), ("room-2", BIG)))
    assert bench.coverage.max_speakers == 8 and bench.coverage.max_overlap_share == 0.3


@pytest.mark.parametrize("rooms", [
    (("room-1", SMALL),),  # one item has no facts
    (("room-1", SMALL), ("room-1", SMALL)),
    (("room-1", SMALL), ("room-9", SMALL)),
    (("room-1", SMALL), ("room-2", RoomFacts("circle", 4, 0.1, ("en",)))),
    (("room-1", SMALL), ("room-2", RoomFacts("own_device", 0, 0.1, ("en",)))),
    (("room-1", SMALL), ("room-2", RoomFacts("own_device", 4, 1.5, ("en",)))),
    (("room-1", SMALL), ("room-2", RoomFacts("own_device", 4, 0.1, ()))),
])
def test_a_group_dataset_gives_valid_facts_for_every_item_once(rooms) -> None:
    assert CapabilityBenchmark("b").decide(Define("asr", DEFINITION, CONFIG_A, MANIFEST, rooms=rooms)) == Rejection(
        "bad_rooms", "a group dataset gives the room facts of every item, once, and they are valid")


def test_a_requirement_names_the_room_it_deploys_and_round_trips() -> None:
    need = CapabilityRequirement("group-diarization", "v", "c" * 64, BIG)
    assert CapabilityRequirement.from_data(need.to_data()) == need
    assert "room" not in CapabilityRequirement("asr", "v", "c").to_data()


def test_the_gate_refuses_a_build_whose_deployed_room_the_benchmark_did_not_measure() -> None:
    from tests.unit.evaluation.builders import passing_run, pin_for
    from tests.unit.evaluation.test_gate import evaluate

    bench = concluded((("room-1", SMALL), ("room-2", SMALL)))
    for room, failures in ((SMALL, ()), (BIG, ("capability:asr:not-validated",)), (None, ())):
        need = CapabilityRequirement("asr", CONFIG_A.vendor, CONFIG_A.cfg, room)
        run = passing_run(required=[need], capabilities=[pin_for(bench)])
        assert evaluate(run, benchmarks=[bench]).failures == failures, room
