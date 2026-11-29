"""One worker of the replay integration test: runs the T0 and T1 attempts of some golden scenarios on the reference harness and prints the
results as JSON (specs/007-evaluation EVL-P2; `test_replay.py` starts several of these, with different hash seeds, and compares them).

    python -m tests.integration.evaluation.replay_worker --recordings DIR --mode record|replay [--shuffle SEED] [--tier T1 ...] [SCENARIO-ID ...]

`record` puts the toy classifier behind the recordings store and writes what it answers; `replay` has no model at all, so a recording
that is missing fails the attempt. `--shuffle` gives the lesson's parallel nodes and sets another order (the stand-in for another thread
scheduler). The output holds no text of a lesson: hard outcomes, soft metrics and digests only.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import sys
from pathlib import Path

from arkacademy.evaluation.adapters.recordings_files import FileRecordings
from arkacademy.evaluation.adapters.scenario_files import load_scenarios
from arkacademy.evaluation.application.children import ScriptedChild
from arkacademy.evaluation.application.recordings import RecordingModelPort
from arkacademy.evaluation.application.runner import run_attempt
from arkacademy.shared.clock import ManualClock
from arkacademy.shared.ids import SequentialIds
from tests.golden.predicates import LIBRARY
from tests.golden.reference_tutor import ReferenceHarness, ToyClassifierModel

SCENARIOS = Path(__file__).resolve().parents[2] / "golden" / "scenarios"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--recordings", type=Path, required=True)
    parser.add_argument("--mode", choices=("record", "replay"), required=True)
    parser.add_argument("--shuffle", type=int, default=None)
    parser.add_argument("--tier", action="append", choices=("T0", "T1"))
    parser.add_argument("ids", nargs="*")
    args = parser.parse_args(argv)
    found, failed = load_scenarios(SCENARIOS)
    if failed:
        print(json.dumps({"error": "scenarios_do_not_load"}))
        return 1
    models = RecordingModelPort(FileRecordings(args.recordings), ToyClassifierModel() if args.mode == "record" else None)
    results: dict[str, object] = {}
    for scenario_id in args.ids or sorted(found):
        scenario = found[scenario_id].scenario
        for tier in args.tier or ("T0", "T1"):
            if tier in scenario.tiers:
                attempt = asyncio.run(run_attempt(scenario, tier, 0, harness=ReferenceHarness(shuffle=args.shuffle, models=models), library=LIBRARY, child=ScriptedChild(tier),
                                                  clock=ManualClock(), ids=SequentialIds("id")))
                results[f"{scenario_id}@{tier}"] = attempt.to_data()
    print(json.dumps(results, sort_keys=True))
    return 0


if __name__ == "__main__":
    sys.exit(main())
