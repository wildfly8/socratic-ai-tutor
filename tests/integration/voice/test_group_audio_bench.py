"""The group-audio benchmark harness over synthetic fixtures (006-voice FR-VOX-10, VOX-D27, T092, SC-VOX-6 to SC-VOX-9): the harness itself is
tested here, on synthetic tones. A real classroom recording is never read: it is the owner's (VOX-Q4)."""

from __future__ import annotations

import functools
import json
from pathlib import Path

import pytest

from arkacademy.voice.adapters import group_audio_bench as bench

FIXTURES = Path(__file__).resolve().parents[2] / "fixtures" / "voice" / "group_audio"


def fixture(seed: int = 1) -> dict:
    return bench.load_fixture((FIXTURES / f"synthetic_class_{seed}.json").read_text(encoding="utf-8"))


@functools.cache
def report_of(seed: int, kind: str, reference: bool = True) -> bench.Report:
    """One run of the harness per configuration for the whole module (a run replays a class second by second)."""
    data = fixture(seed)
    goertzel = bench.GoertzelDiarizer(data["voices"])
    diarizer = {"goertzel": goertzel, "confused": bench.ConfusedDiarizer(goertzel), "none": None}[kind]
    return bench.run_benchmark(data, diarizer, reference=reference)


def test_the_frozen_fixtures_are_what_the_generator_builds_and_carry_no_recording() -> None:
    for seed in (1, 2):
        text = (FIXTURES / f"synthetic_class_{seed}.json").read_text(encoding="utf-8")
        assert text == bench.fixture_text(bench.build_synthetic_class(seed)), "regenerate with: build SEED > synthetic_class_SEED.json"
        data = json.loads(text)
        assert data["version"] == 1 and set(data["voices"]) == {"ann", "ben", "eli", "cho", "dae"}  # frequencies of tones, invented names
        assert all(isinstance(f, int) for f in data["voices"].values()) and "pcm" not in text and "audio" not in {k for k in data}
    assert bench.build_synthetic_class(1) != bench.build_synthetic_class(2)


def test_a_document_that_is_not_a_fixture_is_refused_without_quoting_it() -> None:
    for text in ("", "[]", "{", '{"version": 2}', json.dumps({"version": 1}), '{"version": 1, "roster": 1, "voices": 1, "tracks": 1, "echo": 1, "script": [{"op": "x"}]}',
                 '{"version": 1, "roster": 1, "voices": 1, "tracks": 1, "echo": 1, "script": [3]}'):
        with pytest.raises(ValueError, match="^not a group-audio fixture$"):
            bench.load_fixture(text)


def test_a_diarizer_that_separates_the_voices_passes_the_thresholds_on_every_fixture() -> None:
    for seed in (1, 2):
        report = report_of(seed, "goertzel")
        m = report.metrics
        assert m["utterances"] == m["delivered"] == 28 and m["lost"] == 0 and m["known_wrong"] == 0 and m["echo_delivered"] == 0
        assert m["known_by_track"] == 12 and m["known_by_diarization"] > 0 and m["echo_dropped"] >= 8 and m["lumi_ms"] > 0
        assert all(0.8 <= float(bucket) <= 1.0 for bucket in m["calibration"]) and sum(c["n"] for c in m["calibration"].values()) == m["known"]
        assert all(c["correct"] == c["n"] for c in m["calibration"].values())
        assert len(m["yield_ms"]) == 4 and m["yield_worst_ms"] <= 600 and m["yield_p95_ms"] <= 400
        assert all(bench.evaluate(report).values()) and m["diarizer"] == "goertzel-0" and m["reference"] is True and m["seed"] == seed
        assert json.loads(report.json()) == m


def test_without_a_diarizer_the_shared_microphone_is_unattributed_and_nobody_is_credited_wrongly() -> None:
    m = report_of(1, "none").metrics
    assert m["known_by_diarization"] == 0 and m["known"] == 12 and m["unattributed"] == 16 and m["known_wrong"] == 0 and m["diarizer"] == "none"


def test_a_diarizer_that_confuses_children_fails_the_attribution_thresholds_and_the_harness_says_so() -> None:
    report = report_of(2, "confused")
    verdict = bench.evaluate(report)
    assert report.metrics["known_wrong"] > 0 and verdict["known_wrong_share"] is False and verdict["wrong_of_all_share"] is False
    assert verdict["echo_leak_share"] and verdict["yield_p95"] and verdict["yield_worst"]  # the other measures are unaffected


def test_without_a_reference_signal_no_echo_is_delivered_either() -> None:
    m = report_of(1, "goertzel", False).metrics
    assert m["echo_delivered"] == 0 and m["echo_leak_share"] == 0.0 and m["reference"] is False


def test_the_thresholds_are_inclusive_and_each_is_judged_alone() -> None:
    base = {"known_wrong_share": 0.01, "wrong_of_all_share": 0.005, "echo_leak_share": 0.005, "yield_p95_ms": 400, "yield_worst_ms": 600}
    assert all(bench.evaluate(bench.Report(dict(base))).values())
    for key, name in (("known_wrong_share", "known_wrong_share"), ("wrong_of_all_share", "wrong_of_all_share"), ("echo_leak_share", "echo_leak_share"),
                      ("yield_p95_ms", "yield_p95"), ("yield_worst_ms", "yield_worst")):
        worse = dict(base, **{key: base[key] * 1.01 + 0.0001})
        verdict = bench.evaluate(bench.Report(worse))
        assert verdict[name] is False and [k for k, ok in verdict.items() if not ok] == [name]


def test_percentiles_and_the_command_line() -> None:
    assert bench.percentile([], 0.95) == 0 and bench.percentile([5], 0.95) == 5
    assert bench.percentile([1, 2, 3, 4, 5, 6, 7, 8, 9, 10], 0.95) == 10 and bench.percentile([1, 2, 3, 4, 5, 6, 7, 8, 9, 10], 0.5) == 5
    assert bench.percentile([10, 1, 5], 0.0) == 1
    assert bench.main([]) == 2 and bench.main(["build", "x"]) == 2 and bench.main(["run"]) == 2


def test_the_harness_reads_no_file_but_the_fixture_it_is_given(capsys) -> None:
    assert bench.main(["build", "3"]) == 0
    built = capsys.readouterr().out
    assert built == bench.fixture_text(bench.build_synthetic_class(3))
    assert bench.main(["run", str(FIXTURES / "synthetic_class_1.json"), "--diarizer", "none"]) == 0
    out = capsys.readouterr().out.splitlines()
    assert json.loads("\n".join(out[:-1]))["diarizer"] == "none" and set(json.loads(out[-1])) == {
        "known_wrong_share", "wrong_of_all_share", "echo_leak_share", "yield_p95", "yield_worst"}
