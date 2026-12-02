"""EVL-P2 integration evidence: the T0 and T1 suites run twice, with different worker counts and different hash seeds, give identical logs.

Every worker is a separate process (`replay_worker.py`) on the harness of `tests/golden/harness_under_test.py` (the reference harness, or
`001-tutoring`'s adapter when `ARKACADEMY_GOLDEN_HARNESS` names its `HarnessFactory`: the workers inherit the variable); the first pass records
the stand-in models' outputs, the following passes replay them with no model behind the store, so a recording that was not made is a failed
attempt and a difference. What is compared is each attempt's whole result: the hard outcomes, the soft metrics and the SHA-256 of the canonical
event log.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

from arkacademy.evaluation.domain.session_log import log_digest

ROOT = Path(__file__).resolve().parents[3]
GOLDEN = ROOT / "tests" / "golden" / "scenarios"
HASH_SEEDS = ("1", "4242", "98765", "31337")


def scenario_ids() -> list[str]:
    return sorted(path.stem for path in GOLDEN.glob("*/*.yaml") if path.parent.name != "grp")  # room scenarios have their own runner


def worker(recordings: Path, mode: str, hash_seed: str, ids: list[str], shuffle: int | None) -> subprocess.Popen[str]:
    env = dict(os.environ, PYTHONHASHSEED=hash_seed, PYTHONPATH=os.pathsep.join([str(ROOT / "src"), str(ROOT)]), PYTHONDONTWRITEBYTECODE="1")
    env.pop("HYPOTHESIS_PROFILE", None)
    order = [] if shuffle is None else ["--shuffle", str(shuffle)]
    return subprocess.Popen([sys.executable, "-m", "tests.integration.evaluation.replay_worker", "--recordings", str(recordings), "--mode", mode, *order, *ids],
                            cwd=ROOT, env=env, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)


def run_suite(recordings: Path, mode: str, workers: int, seeds: tuple[str, ...], shuffles: tuple[int | None, ...] = (None,)) -> dict[str, dict]:
    """The attempts of every T0 and T1 scenario, split over `workers` processes that run side by side (each with its own hash seed and its own
    completion order of the lesson's parallel nodes), merged."""
    ids = scenario_ids()
    running = [worker(recordings, mode, seeds[k % len(seeds)], ids[k::workers], shuffles[k % len(shuffles)]) for k in range(workers)]
    merged: dict[str, dict] = {}
    for process in running:
        out, err = process.communicate(timeout=300)
        assert process.returncode == 0, err[-2000:]
        merged.update(json.loads(out))
    return merged


@pytest.mark.invariant("EVL-P2", "integration")
def test_the_t0_and_t1_suites_run_twice_with_different_worker_counts_give_identical_logs(tmp_path: Path) -> None:
    recordings = tmp_path / "recordings"
    recorded = run_suite(recordings, "record", 1, HASH_SEEDS[:1])
    replayed_by_one = run_suite(recordings, "replay", 1, HASH_SEEDS[1:2], (17,))
    replayed_by_three = run_suite(recordings, "replay", 3, HASH_SEEDS[1:], (5, 90210, 4))
    assert recorded.keys() == replayed_by_one.keys() == replayed_by_three.keys()
    assert len(recorded) >= 80  # 60 scenarios, T0 and/or T1 each
    for key in sorted(recorded):
        assert replayed_by_one[key] == recorded[key], f"{key}: the replay differs from the run that recorded it"
        assert replayed_by_three[key] == recorded[key], f"{key}: three workers differ from one"
    empty = log_digest(())
    ran = [key for key, result in recorded.items() if result["log_digest"] != empty]
    assert len(ran) >= 60, "most attempts must have played a lesson, or the comparison says nothing"
    assert {key.split("@")[1] for key in ran} == {"T0", "T1"}
    assert any(path.suffix == ".json" for path in recordings.iterdir())  # the first pass recorded what the classifier said


@pytest.mark.invariant("EVL-P2", "integration")
def test_a_replay_without_the_recordings_is_a_failed_attempt_and_not_a_silent_live_call(tmp_path: Path) -> None:
    replayed = run_suite(tmp_path / "nothing-recorded", "replay", 1, HASH_SEEDS[:1])
    failed = {key: result for key, result in replayed.items() if key.endswith("@T1") and result["hard"][0]["assertion"] == "runner"}
    assert failed, "a T1 scenario that reads text needs its recorded classification"
    assert all(result["hard"][0]["detail"] in ("running:recording_missing", "opening:recording_missing")  # where a harness first needs a model
               and result["log_digest"] == log_digest(()) for result in failed.values())
