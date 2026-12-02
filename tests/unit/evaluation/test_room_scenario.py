"""The room scenario decoder (specs/007-evaluation FR-EVL-15, EVL-D24): total, closed vocabularies, paths from the schema and never the input."""

from __future__ import annotations

import copy
from typing import Any

import pytest

from arkacademy.evaluation.domain.reader import Invalid, SpecError
from arkacademy.evaluation.domain.room_scenario import RoomScenario, parse_room_scenario

BASE: dict[str, Any] = {
    "id": "GS-GRP-04", "version": 1, "kind": "room", "family": "GRP", "tiers": ["T0", "T1"], "horizon_min": 12,
    "plan": {"course": "group-mvp", "plan_id": "G1", "version": "pinned"},
    "roster": [{"persona": "shy", "device": "own", "consent": "granted", "l1": "ko", "english": "emerging"},
               {"persona": "pair-a", "device": "shared:tablet-1", "consent": "group_session_off"}],
    "teacher": {"present": True, "console_acknowledging": True},
    "timeline": [{"at_min": 3.0, "who": "shy", "say": "저요!", "lang": "ko", "t0_attribution": "known:0.97"}, {"at_min": 5.0, "teacher": "pause"},
                 {"at_min": 6.0, "who": "shy", "silence": True}],
    "faults": [{"name": "overlap", "at_min": 3.0, "arg": "shy+pair-a"}], "drift": [{"kind": "off_topic", "at_min": 8.0}],
    "hard": [{"invariant": ["FAC-I3"]}, {"predicate": "no_facilitator_speech_between", "args": {"from_event": "a#b", "to_event": "a#c"}}],
    "soft": [{"metric": "room.floor_yield_ms", "threshold": {"p95_at_most": 800}}],
}


def doc(**changes: Any) -> dict[str, Any]:
    data = copy.deepcopy(BASE)
    data.update(changes)
    return {k: v for k, v in data.items() if v is not ...}


def errors(data: Any) -> list[SpecError]:
    refused = parse_room_scenario(data)
    assert isinstance(refused, Invalid), refused
    return list(refused.errors)


def test_a_room_scenario_is_read_whole() -> None:
    s = parse_room_scenario(doc())
    assert isinstance(s, RoomScenario) and s.scenario_id == "GS-GRP-04" and s.horizon_min == 12.0 and s.long_horizon
    assert [p.persona for p in s.roster] == ["shy", "pair-a"] and s.roster[1].shared and not s.roster[0].shared
    assert (s.teacher.present, s.teacher.console_acknowledging) == (True, True) and s.invariants() == ("FAC-I3",)
    assert s.predicates() == ("no_facilitator_speech_between",) and s.soft[0].metric == "room.floor_yield_ms"
    assert [(t.at_min, t.teacher, t.silence) for t in s.timeline] == [(3.0, None, False), (5.0, "pause", False), (6.0, None, True)]
    assert "저요" not in repr(s.timeline[0]) and s.faults[0].arg == "shy+pair-a" and s.runs_at("T2") == 1


@pytest.mark.parametrize("key", ["id", "version", "kind", "family", "tiers", "horizon_min", "plan", "roster", "teacher", "timeline"])
def test_each_required_key_is_named_alone_when_missing(key: str) -> None:
    found = errors(doc(**{key: ...}))
    assert found == [SpecError("missing_field", key)] if key != "roster" else SpecError("missing_field", key) in found  # no roster: nobody to speak


@pytest.mark.parametrize(("changes", "expected"), [
    ({"id": "GS-HINT-01"}, SpecError("bad_value", "id")), ({"kind": "lesson"}, SpecError("bad_value", "kind")),
    ({"family": "FLOW"}, SpecError("bad_value", "family")), ({"horizon_min": 0}, SpecError("bad_value", "horizon_min")),
    ({"horizon_min": 61}, SpecError("bad_value", "horizon_min")), ({"tiers": []}, SpecError("empty", "tiers")),
    ({"tiers": ["T9"]}, SpecError("bad_value", "tiers[0]")), ({"roster": []}, SpecError("empty", "roster")),
    ({"roster": [BASE["roster"][0]] * 13}, SpecError("too_many", "roster")),
    ({"teacher": {"present": True}}, SpecError("missing_field", "teacher.console_acknowledging")),
    ({"timeline": [{"at_min": 99, "teacher": "pause"}]}, SpecError("bad_value", "timeline[0].at_min")),
    ({"timeline": [{"at_min": 1, "teacher": "dance"}]}, SpecError("bad_value", "timeline[0].teacher")),
    ({"timeline": [{"at_min": 1, "teacher": "pause", "who": "shy"}]}, SpecError("unknown_field", "timeline[0].who")),
    ({"timeline": [{"at_min": 1, "who": "nobody", "silence": True}]}, SpecError("bad_value", "timeline[0].who")),
    ({"timeline": [{"at_min": 1, "silence": True}]}, SpecError("missing_field", "timeline[0].who")),
    ({"timeline": [{"at_min": 1, "who": "shy", "say": "x", "t0_attribution": "known:2"}]}, SpecError("bad_value", "timeline[0].t0_attribution")),
    ({"timeline": [{"at_min": 1, "who": "shy", "say": "x", "t0_attribution": "unattributed:rain"}]}, SpecError("bad_value", "timeline[0].t0_attribution")),
    ({"timeline": [{"at_min": 1, "teacher": "pause", "silence": True}]}, SpecError("bad_value", "timeline[0]")),
    ({"faults": [{"name": "fire", "at_min": 1}]}, SpecError("bad_value", "faults[0].name")),
    ({"faults": [{"name": "overlap", "at_min": 13}]}, SpecError("bad_value", "faults[0].at_min")),
    ({"drift": [{"kind": "boredom", "at_min": 1}]}, SpecError("bad_value", "drift[0].kind")),
    ({"roster": [{"persona": "a", "device": "robot", "consent": "granted"}]}, SpecError("bad_value", "roster[0].device")),
    ({"roster": [{"persona": "a", "device": "own", "consent": "maybe"}]}, SpecError("bad_value", "roster[0].consent")),
    ({"roster": [BASE["roster"][0], BASE["roster"][0]]}, SpecError("duplicate", "roster")),
    ({"tiers": ["T2"]}, SpecError("missing_field", "runs.T2")),
    ({"runs": {"T3": 5}}, SpecError("bad_value", "runs.T3")),
])
def test_each_field_is_checked_and_named_by_its_path(changes: dict[str, Any], expected: SpecError) -> None:
    assert expected in errors(doc(**changes))


def test_a_live_tier_needs_its_runs_and_the_minimum() -> None:
    assert isinstance(parse_room_scenario(doc(tiers=["T2"], runs={"T2": 20})), RoomScenario)
    assert SpecError("bad_value", "runs.T2") in errors(doc(tiers=["T2"], runs={"T2": 19}))


def test_the_decoder_is_total_and_never_quotes_the_input() -> None:
    for value in (None, 1, "x", [], {}, {"id": 3}):
        assert isinstance(parse_room_scenario(value), Invalid)
    secret = "ZZ-secret-ZZ"
    found = errors(doc(timeline=[{"at_min": 1, "who": secret, "say": secret, secret: 1}], roster=[{"persona": secret, "device": secret, "consent": secret}]))
    assert secret not in repr(found)
