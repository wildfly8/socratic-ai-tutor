"""The cue function (010-vision FR-VIS-6, VIS-D5; 001 TUT-D22): two cues and no other, made only from observations that are
confident enough, current, and (for a look-away) held without a break. Thresholds are required and have no defaults."""

from __future__ import annotations

import ast
import math
import re
import sys
from dataclasses import MISSING, fields
from pathlib import Path

import pytest
from hypothesis import given
from hypothesis import strategies as st

from socratic_ai_tutor.vision.application.cues import CueConfig, cues
from socratic_ai_tutor.vision.contracts import AttentionCheckSuggested, ObjectShown
from socratic_ai_tutor.vision.domain.observation import Observation, ObservationKind, Provenance, translate

CONFIG = CueConfig(min_confidence=0.8, hold_s=5.0, max_gap_s=1.0)


def exactly(text: str) -> str:
    return "^" + re.escape(text) + "$"


def seen(kind: ObservationKind, at: float, confidence: float = 0.9, label: str | None = None) -> Observation:
    return Observation(kind, confidence, Provenance("nuance", "m-1", at), label)


def gaze(at: float, confidence: float = 0.9) -> Observation:
    return seen(ObservationKind.GAZE_OFF_SCREEN, at, confidence)


def face(at: float, confidence: float = 0.9) -> Observation:
    return seen(ObservationKind.FACE_PRESENT, at, confidence)


def obj(label: str, at: float, confidence: float = 0.9) -> Observation:
    return seen(ObservationKind.OBJECT_SHOWN, at, confidence, label)


def stream(start: float, end: float, step: float = 0.5, confidence: float = 0.9) -> list[Observation]:
    """Gaze off screen at every frame from `start` to `end`."""
    count = round((end - start) / step)
    return [gaze(start + i * step, confidence) for i in range(count + 1)]


# --- the configuration: required, with no defaults -------------------------------------------------------------------


def test_the_thresholds_are_required_and_have_no_defaults() -> None:
    assert [f.name for f in fields(CueConfig)] == ["min_confidence", "hold_s", "max_gap_s"]
    assert all(f.default is MISSING and f.default_factory is MISSING for f in fields(CueConfig)), "a threshold has a default"
    for missing in ({}, {"min_confidence": 0.8}, {"hold_s": 5.0}, {"min_confidence": 0.8, "hold_s": 5.0},
                    {"min_confidence": 0.8, "max_gap_s": 1.0}, {"hold_s": 5.0, "max_gap_s": 1.0}):
        with pytest.raises(TypeError):
            CueConfig(**missing)
    with pytest.raises(TypeError):
        CueConfig(0.8, 5.0, 1.0)  # type: ignore[misc]  # by name only: three floats in a row are easy to swap


@pytest.mark.parametrize(
    ("arguments", "message"),
    [
        ({"min_confidence": -0.1, "hold_s": 5.0, "max_gap_s": 1.0}, "min_confidence is a number in [0, 1]"),
        ({"min_confidence": 1.1, "hold_s": 5.0, "max_gap_s": 1.0}, "min_confidence is a number in [0, 1]"),
        ({"min_confidence": math.nan, "hold_s": 5.0, "max_gap_s": 1.0}, "min_confidence is a number in [0, 1]"),
        ({"min_confidence": True, "hold_s": 5.0, "max_gap_s": 1.0}, "min_confidence is a number in [0, 1]"),
        ({"min_confidence": "0.8", "hold_s": 5.0, "max_gap_s": 1.0}, "min_confidence is a number in [0, 1]"),
        ({"min_confidence": 0.8, "hold_s": 0.0, "max_gap_s": 1.0}, "hold_s is a positive number of seconds"),
        ({"min_confidence": 0.8, "hold_s": -1.0, "max_gap_s": 1.0}, "hold_s is a positive number of seconds"),
        ({"min_confidence": 0.8, "hold_s": math.inf, "max_gap_s": 1.0}, "hold_s is a positive number of seconds"),
        ({"min_confidence": 0.8, "hold_s": True, "max_gap_s": 1.0}, "hold_s is a positive number of seconds"),
        ({"min_confidence": 0.8, "hold_s": 5.0, "max_gap_s": 0.0}, "max_gap_s is a positive number of seconds"),
        ({"min_confidence": 0.8, "hold_s": 5.0, "max_gap_s": math.nan}, "max_gap_s is a positive number of seconds"),
        ({"min_confidence": 0.8, "hold_s": 5.0, "max_gap_s": None}, "max_gap_s is a positive number of seconds"),
        ({"min_confidence": 10**400, "hold_s": 5.0, "max_gap_s": 1.0}, "min_confidence is a number in [0, 1]"),
        ({"min_confidence": 0.8, "hold_s": 10**400, "max_gap_s": 1.0}, "hold_s is a positive number of seconds"),
        ({"min_confidence": 0.8, "hold_s": 5.0, "max_gap_s": 10**400}, "max_gap_s is a positive number of seconds"),
    ],
)
def test_a_threshold_outside_its_range_is_refused(arguments: dict, message: str) -> None:
    with pytest.raises(ValueError, match=exactly(message)):
        CueConfig(**arguments)


def test_the_edges_of_the_ranges_are_allowed() -> None:
    assert CueConfig(min_confidence=0.0, hold_s=0.001, max_gap_s=0.001).min_confidence == 0.0
    assert CueConfig(min_confidence=1.0, hold_s=1e9, max_gap_s=1e9).min_confidence == 1.0
    assert CueConfig(min_confidence=1, hold_s=5, max_gap_s=1).hold_s == 5


@pytest.mark.parametrize("bad", [math.nan, math.inf, -math.inf, None, "1", True, 10**400, -(10**400)])
def test_the_time_is_a_finite_number(bad: object) -> None:
    with pytest.raises(ValueError, match=exactly("now is a finite number of seconds")):
        cues([], now=bad, config=CONFIG)  # type: ignore[arg-type]


# --- the attention cue: a look-away held above the confidence ------------------------------------------------------------


def test_a_look_away_held_for_exactly_hold_s_suggests_one_check_in() -> None:
    result = cues(stream(10.0, 15.0), now=15.0, config=CONFIG)
    assert result == (AttentionCheckSuggested(confidence=0.9, since=10.0, held_s=5.0),)


def test_a_look_away_held_a_little_less_suggests_nothing() -> None:
    assert cues(stream(10.0, 14.5), now=14.5, config=CONFIG) == ()
    assert cues([gaze(10.0)], now=10.0, config=CONFIG) == (), "one observation holds nothing"


def test_the_cue_says_how_long_and_since_when_and_keeps_saying_it_while_the_look_away_lasts() -> None:
    first = cues(stream(10.0, 16.0), now=16.0, config=CONFIG)
    later = cues(stream(10.0, 19.0), now=19.5, config=CONFIG)
    assert first == (AttentionCheckSuggested(confidence=0.9, since=10.0, held_s=6.0),)
    assert later == (AttentionCheckSuggested(confidence=0.9, since=10.0, held_s=9.0),)  # the same episode: the same `since`


def test_its_confidence_is_the_weakest_frame_the_look_away_rests_on() -> None:
    observations = stream(10.0, 15.0)  # 0.9 in every frame
    observations[3] = gaze(11.5, 0.83)
    observations.append(gaze(11.5, 0.99))  # the partner gave a better detection for that same frame: the better one counts
    observations[5] = gaze(12.5, 0.85)
    assert cues(observations, now=15.0, config=CONFIG)[0].confidence == 0.85
    observations[7] = gaze(13.5, 0.81)
    assert cues(observations, now=15.0, config=CONFIG)[0].confidence == 0.81


def test_an_observation_exactly_at_the_minimum_confidence_counts_and_one_below_it_breaks_the_hold() -> None:
    assert cues(stream(10.0, 15.0, confidence=0.8), now=15.0, config=CONFIG) != ()
    weak = stream(10.0, 15.0)
    weak[4] = gaze(12.0, 0.79)
    assert cues(weak, now=15.0, config=CONFIG) == (), "a doubtful frame in the middle is not evidence of a look-away"


def test_a_frame_that_shows_the_learner_looking_back_breaks_the_hold() -> None:
    before = stream(10.0, 11.5)  # away from 10.0 to 11.5
    looking_back = [face(12.0)]  # at 12.0 the partner saw a face and no look-away
    assert cues(before + looking_back + stream(12.5, 15.0), now=15.0, config=CONFIG) == (), "2.5 s since the break is not enough"
    result = cues(before + looking_back + stream(12.5, 18.0), now=18.0, config=CONFIG)
    assert result == (AttentionCheckSuggested(confidence=0.9, since=12.5, held_s=5.5),), "away again, and the hold counts from there"


def test_a_gap_longer_than_max_gap_breaks_the_hold_and_exactly_max_gap_does_not() -> None:
    lost_one = [o for o in stream(10.0, 15.0) if o.provenance.frame_time != 12.0]  # a 1.0 s gap: allowed
    assert cues(lost_one, now=15.0, config=CONFIG) == (AttentionCheckSuggested(confidence=0.9, since=10.0, held_s=5.0),)
    lost_two = [o for o in stream(10.0, 15.0) if o.provenance.frame_time not in (12.0, 12.5)]  # 1.5 s: a break
    assert cues(lost_two, now=15.0, config=CONFIG) == ()
    assert cues(lost_two + [gaze(15.5 + 0.5 * i) for i in range(10)], now=20.0, config=CONFIG) == (
        AttentionCheckSuggested(confidence=0.9, since=13.0, held_s=7.0),
    )


def test_a_look_away_that_is_no_longer_current_suggests_nothing() -> None:
    observations = stream(10.0, 16.0)
    assert cues(observations, now=17.0, config=CONFIG) != (), "exactly max_gap_s after the last frame it is still current"
    assert cues(observations, now=17.01, config=CONFIG) == (), "a moment later it is not"


def test_observations_from_the_future_are_not_evidence() -> None:
    assert cues(stream(10.0, 15.0), now=14.0, config=CONFIG) == ()
    assert cues([*stream(10.0, 15.0), face(15.5)], now=15.0, config=CONFIG) == (
        AttentionCheckSuggested(confidence=0.9, since=10.0, held_s=5.0),
    ), "a frame that has not happened yet cannot end the look-away"


def test_the_order_the_observations_arrive_in_does_not_matter() -> None:
    forward = stream(10.0, 15.0)
    assert cues(list(reversed(forward)), now=15.0, config=CONFIG) == cues(forward, now=15.0, config=CONFIG) != ()


def test_other_behaviours_say_nothing_about_a_look_away() -> None:
    noise = [seen(kind, t) for t in (10.0, 12.0, 14.0) for kind in ObservationKind if kind is not ObservationKind.OBJECT_SHOWN
             and kind is not ObservationKind.GAZE_OFF_SCREEN]
    assert cues(noise, now=15.0, config=CONFIG) == ()
    assert cues([*stream(10.0, 15.0), seen(ObservationKind.HAND_RAISED, 15.5, 0.95)], now=15.5, config=CONFIG) == (), (
        "the last frame shows a raised hand and no look-away: the learner is back"
    )


def test_a_shorter_hold_and_a_wider_gap_are_what_the_configuration_says() -> None:
    quick = CueConfig(min_confidence=0.5, hold_s=1.0, max_gap_s=2.0)
    assert cues([gaze(10.0, 0.5), gaze(11.0, 0.6)], now=11.0, config=quick) == (
        AttentionCheckSuggested(confidence=0.5, since=10.0, held_s=1.0),
    )
    assert cues([gaze(10.0), gaze(12.0)], now=12.0, config=quick) == (
        AttentionCheckSuggested(confidence=0.9, since=10.0, held_s=2.0),
    )
    assert cues([gaze(10.0), gaze(12.5)], now=12.5, config=quick) == ()


# --- the object cue ----------------------------------------------------------------------------------------------------


def test_an_object_shown_above_the_confidence_is_a_cue_with_its_label_confidence_and_time() -> None:
    assert cues([obj("ball", 10.0, 0.93)], now=10.2, config=CONFIG) == (ObjectShown("ball", 0.93, 10.0),)


def test_with_no_labels_nothing_the_partner_saw_makes_an_object_cue() -> None:
    """VIS-Q5 is open and the list is empty: `translate` drops every object detection, so no object observation reaches the cue
    function and no object cue is made, however sure the partner was; with the label in a list the same answer makes the cue."""
    answer = {"partner": "nuance", "model_version": "m-1", "frame_time": 10.0,
              "detections": [{"name": "object", "score": 1.0, "object": "ball"}, {"name": "object", "score": 1.0, "object": "cup"}]}
    for given_list in ({}, {"labels": frozenset()}):  # no list given, and the empty one
        assert cues(translate(answer, **given_list).observations, now=10.2, config=CONFIG) == ()
    shown = cues(translate(answer, labels=frozenset({"ball"})).observations, now=10.2, config=CONFIG)
    assert shown == (ObjectShown("ball", 1.0, 10.0),)


def test_an_object_below_the_confidence_or_no_longer_current_is_not_a_cue() -> None:
    assert cues([obj("ball", 10.0, 0.79)], now=10.0, config=CONFIG) == ()
    assert cues([obj("ball", 10.0, 0.8)], now=10.0, config=CONFIG) == (ObjectShown("ball", 0.8, 10.0),)
    assert cues([obj("ball", 10.0)], now=11.0, config=CONFIG) == (ObjectShown("ball", 0.9, 10.0),)
    assert cues([obj("ball", 10.0)], now=11.01, config=CONFIG) == ()
    assert cues([obj("ball", 10.0)], now=9.0, config=CONFIG) == (), "an object of the future"


def test_each_label_gives_its_latest_and_strongest_observation_and_labels_come_sorted() -> None:
    observations = [
        obj("cup", 10.0, 0.99), obj("ball", 10.0, 0.85), obj("ball", 10.5, 0.82), obj("ball", 10.5, 0.91), obj("apple", 10.4, 0.9),
        obj("apple", 10.0, 0.99),
    ]
    assert cues(observations, now=10.6, config=CONFIG) == (
        ObjectShown("apple", 0.9, 10.4), ObjectShown("ball", 0.91, 10.5), ObjectShown("cup", 0.99, 10.0),
    )
    stronger_first = [obj("ball", 10.5, 0.91), obj("ball", 10.5, 0.82), obj("ball", 10.0, 0.99)]
    assert cues(stronger_first, now=10.6, config=CONFIG) == (ObjectShown("ball", 0.91, 10.5),), "the weaker one that came after lost"
    assert cues(list(reversed(stronger_first)), now=10.6, config=CONFIG) == (ObjectShown("ball", 0.91, 10.5),)


def test_an_object_cue_does_not_need_a_hold_and_an_attention_cue_comes_first() -> None:
    both = [*stream(10.0, 15.0), obj("ball", 15.0)]
    assert cues(both, now=15.0, config=CONFIG) == (
        AttentionCheckSuggested(confidence=0.9, since=10.0, held_s=5.0), ObjectShown("ball", 0.9, 15.0),
    )


def test_no_observations_no_cues() -> None:
    assert cues([], now=0.0, config=CONFIG) == ()
    assert cues((), now=100.0, config=CONFIG) == ()


# --- the cue types ------------------------------------------------------------------------------------------------------


def test_a_cue_carries_a_confidence_and_times_and_nothing_that_names_a_mind() -> None:
    assert {f.name for f in fields(AttentionCheckSuggested)} == {"confidence", "since", "held_s"}
    assert {f.name for f in fields(ObjectShown)} == {"label", "confidence", "at"}


@pytest.mark.parametrize(
    "build",
    [
        lambda: AttentionCheckSuggested(confidence=1.1, since=0.0, held_s=1.0),
        lambda: AttentionCheckSuggested(confidence=-0.1, since=0.0, held_s=1.0),
        lambda: AttentionCheckSuggested(confidence=math.nan, since=0.0, held_s=1.0),
        lambda: AttentionCheckSuggested(confidence=True, since=0.0, held_s=1.0),
        lambda: AttentionCheckSuggested(confidence=0.9, since=-1.0, held_s=1.0),
        lambda: AttentionCheckSuggested(confidence=0.9, since=0.0, held_s=-1.0),
        lambda: AttentionCheckSuggested(confidence=0.9, since=math.inf, held_s=1.0),
        lambda: ObjectShown("", 0.9, 1.0),
        lambda: ObjectShown(None, 0.9, 1.0),  # type: ignore[arg-type]
        lambda: ObjectShown("ball", 2.0, 1.0),
        lambda: ObjectShown("ball", 0.9, -1.0),
        lambda: ObjectShown("ball", 0.9, math.nan),
        lambda: ObjectShown("ball", 10**400, 1.0),
        lambda: ObjectShown("ball", 0.9, 10**400),
        lambda: AttentionCheckSuggested(confidence=0.9, since=10**400, held_s=1.0),
        lambda: AttentionCheckSuggested(confidence=0.9, since=0.0, held_s=-(10**400)),
    ],
)
def test_a_cue_that_is_not_well_formed_cannot_be_built(build) -> None:
    with pytest.raises(ValueError, match="^a cue "):
        build()


def test_the_edges_of_a_cue_are_allowed() -> None:
    assert AttentionCheckSuggested(confidence=0.0, since=0.0, held_s=0.0).held_s == 0.0
    assert AttentionCheckSuggested(confidence=1.0, since=0.0, held_s=0.0).confidence == 1.0
    assert ObjectShown("x", 0.0, 0.0).at == 0.0 and ObjectShown("x", 1, 0).confidence == 1


def test_the_contracts_package_imports_only_the_standard_library_and_itself() -> None:
    """What other contexts import must not drag this context's domain, application or adapters with it."""
    contracts = Path(__file__).resolve().parents[3] / "src" / "socratic_ai_tutor" / "vision" / "contracts"
    found = list(contracts.glob("*.py"))
    assert len(found) >= 2, "the scan would pass vacuously"
    for path in found:
        for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
            if isinstance(node, ast.Import):
                assert all(a.name.split(".")[0] in sys.stdlib_module_names for a in node.names), path.name
            elif isinstance(node, ast.ImportFrom):
                sibling = node.level == 1 and "." not in (node.module or "")
                stdlib = node.level == 0 and (node.module or "").split(".")[0] in sys.stdlib_module_names
                assert sibling or stdlib, path.name


# --- properties --------------------------------------------------------------------------------------------------------

GRID = [0.5 * i for i in range(0, 25)]
PLAIN = [k for k in ObservationKind if k is not ObservationKind.OBJECT_SHOWN]
observations_st = st.one_of(
    st.builds(lambda t, c: gaze(t, c), st.sampled_from(GRID), st.sampled_from([0.2, 0.5, 0.79, 0.8, 0.85, 1.0])),
    st.builds(lambda t, c: gaze(t, c), st.sampled_from(GRID), st.sampled_from([0.9, 0.95])),
    st.builds(lambda k, t, c: seen(k, t, c), st.sampled_from(PLAIN), st.sampled_from(GRID), st.sampled_from([0.2, 0.9])),
    st.builds(lambda w, t, c: obj(w, t, c), st.sampled_from(["ball", "apple", "cup"]), st.sampled_from(GRID),
              st.sampled_from([0.5, 0.8, 0.9, 1.0])),
)
configs = st.builds(
    lambda m, h, g: CueConfig(min_confidence=m, hold_s=h, max_gap_s=g),
    st.sampled_from([0.0, 0.5, 0.8, 0.9, 1.0]), st.sampled_from([0.5, 1.0, 2.0, 5.0]), st.sampled_from([0.5, 1.0, 1.5]),
)
times = st.sampled_from([*GRID, 12.25, 13.75, 30.0])


@st.composite
def scenes(draw) -> tuple[list[Observation], float]:
    """A scene and the moment it is looked at: runs of looking away at frames half a second apart (about a tenth of the
    frames lost, the confidence varying), a few objects and other behaviours, and `now` just after, at, or before the end."""
    observations: list[Observation] = []
    for _ in range(draw(st.integers(0, 3))):
        start, length = draw(st.integers(0, 14)), draw(st.integers(1, 16))
        confidence = draw(st.sampled_from([0.79, 0.8, 0.9, 1.0]))
        for step in range(length):
            if draw(st.integers(0, 9)) > 0:
                observations.append(gaze(0.5 * (start + step), confidence))
    observations.extend(draw(st.lists(observations_st, max_size=6)))
    latest = max((o.provenance.frame_time for o in observations), default=0.0)
    for _ in range(draw(st.integers(0, 3))):  # objects shown around the end of the scene
        label, confidence = draw(st.sampled_from(["ball", "apple", "cup"])), draw(st.sampled_from([0.5, 0.8, 0.9, 1.0]))
        observations.append(obj(label, max(0.0, latest + 0.5 * draw(st.integers(-3, 1))), confidence))
    return observations, max(0.0, latest + draw(st.sampled_from([-1.0, -0.25, 0.0, 0.25, 0.5, 1.0, 1.25, 2.0])))


def reference_attention(observations: list[Observation], now: float, config: CueConfig):
    """Runs of qualifying frames found by a forward scan (the function itself walks backwards from the latest frame)."""
    frames: dict[float, list[Observation]] = {}
    for o in observations:
        if o.provenance.frame_time <= now:
            frames.setdefault(o.provenance.frame_time, []).append(o)
    run: list[tuple[float, float]] = []  # (time, the frame's best qualifying confidence) of the run that ends at the latest frame
    latest = None
    for time in sorted(frames):
        qualifying = [o.confidence for o in frames[time] if o.kind is ObservationKind.GAZE_OFF_SCREEN and o.confidence >= config.min_confidence]
        latest = time
        if not qualifying:
            run = []
        elif run and time - run[-1][0] > config.max_gap_s:
            run = [(time, max(qualifying))]
        else:
            run.append((time, max(qualifying)))
    if latest is None or not run or run[-1][0] != latest or now - latest > config.max_gap_s:
        return None
    held = run[-1][0] - run[0][0]
    if held < config.hold_s:
        return None
    return AttentionCheckSuggested(confidence=min(c for _, c in run), since=run[0][0], held_s=held)


@given(scenes(), configs)
def test_property_the_attention_cue_is_exactly_the_held_look_away_the_definition_describes(scene, config) -> None:
    observations, now = scene
    result = [c for c in cues(observations, now=now, config=config) if isinstance(c, AttentionCheckSuggested)]
    expected = reference_attention(observations, now, config)
    assert result == ([] if expected is None else [expected])


@given(scenes(), configs)
def test_property_a_cue_is_one_of_two_types_made_of_confident_current_observations(scene, config) -> None:
    observations, now = scene
    result = cues(observations, now=now, config=config)
    assert isinstance(result, tuple) and all(isinstance(c, (AttentionCheckSuggested, ObjectShown)) for c in result)
    assert sum(isinstance(c, AttentionCheckSuggested) for c in result) <= 1
    labels = [c.label for c in result if isinstance(c, ObjectShown)]
    assert labels == sorted(set(labels))
    current = {o.label for o in observations if o.kind is ObservationKind.OBJECT_SHOWN and o.confidence >= config.min_confidence
               and 0 <= now - o.provenance.frame_time <= config.max_gap_s}
    assert set(labels) == current, "an object that was shown confidently and just now is a cue, and nothing else is"
    for cue in result:
        assert config.min_confidence <= cue.confidence <= 1.0
        if isinstance(cue, ObjectShown):
            assert 0 <= now - cue.at <= config.max_gap_s
            assert any(o.kind is ObservationKind.OBJECT_SHOWN and o.label == cue.label and o.confidence == cue.confidence
                       and o.provenance.frame_time == cue.at for o in observations), "a cue the observations never made"
            rivals = [o for o in observations if o.kind is ObservationKind.OBJECT_SHOWN and o.label == cue.label
                      and o.confidence >= config.min_confidence and 0 <= now - o.provenance.frame_time <= config.max_gap_s]
            assert all((o.provenance.frame_time, o.confidence) <= (cue.at, cue.confidence) for o in rivals), "a later or stronger one lost"
        else:
            assert cue.held_s >= config.hold_s and cue.since >= 0 and cue.since + cue.held_s <= now


@given(scenes(), configs, st.randoms(use_true_random=False))
def test_property_the_order_of_the_observations_changes_nothing(scene, config, random) -> None:
    observations, now = scene
    shuffled = list(observations)
    random.shuffle(shuffled)
    assert cues(shuffled, now=now, config=config) == cues(observations, now=now, config=config)


@given(scenes(), configs)
def test_property_a_stricter_confidence_never_makes_a_cue_appear(scene, config) -> None:
    observations, now = scene
    stricter = CueConfig(min_confidence=min(1.0, config.min_confidence + 0.1), hold_s=config.hold_s, max_gap_s=config.max_gap_s)
    loose, strict = cues(observations, now=now, config=config), cues(observations, now=now, config=stricter)
    assert {type(c) for c in strict} <= {type(c) for c in loose}
    assert {c.label for c in strict if isinstance(c, ObjectShown)} <= {c.label for c in loose if isinstance(c, ObjectShown)}


@given(scenes(), st.lists(observations_st, max_size=5), configs)
def test_property_what_has_not_happened_yet_changes_nothing(scene, extra, config) -> None:
    observations, now = scene
    future = [
        Observation(o.kind, o.confidence, Provenance("nuance", "m-1", now + 0.25 + o.provenance.frame_time), o.label) for o in extra
    ]
    assert cues(observations + future, now=now, config=config) == cues(observations, now=now, config=config)


OTHER = [k for k in ObservationKind if k not in (ObservationKind.GAZE_OFF_SCREEN, ObservationKind.OBJECT_SHOWN)]


@given(st.lists(st.builds(lambda k, t, c: seen(k, t, c), st.sampled_from(OTHER), st.sampled_from(GRID), st.sampled_from([0.2, 0.9, 1.0])),
                max_size=20), times, configs)
def test_property_no_look_away_and_no_object_means_no_cue(observations, now, config) -> None:
    assert cues(observations, now=now, config=config) == ()
