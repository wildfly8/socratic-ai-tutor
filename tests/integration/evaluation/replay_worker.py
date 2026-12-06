"""One worker of the replay integration test: runs the T0 and T1 attempts of some golden scenarios on the reference harness and prints the
results as JSON (specs/007-evaluation EVL-P2; `test_replay.py` starts several of these, with different hash seeds, and compares them).

    python -m tests.integration.evaluation.replay_worker --recordings DIR --mode record|replay [--shuffle SEED] [--tier T1 ...] [SCENARIO-ID ...]

`record` puts the harness's stand-in models behind the recordings store and writes what they answer; `replay` has no model at all, so a
recording that is missing fails the attempt. `--shuffle` gives the session's parallel nodes and sets another order (the stand-in for another
thread scheduler). The harness is the one of `tests/golden/harness_under_test.py`: the reference unless `SOCRATIC_AI_TUTOR_GOLDEN_HARNESS` names
`001-tutoring`'s adapter (a `HarnessFactory`). The output holds no text of a lesson: hard outcomes, soft metrics and digests only.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import sys
from pathlib import Path

from socratic_ai_tutor.evaluation.adapters.recordings_files import FileRecordings
from socratic_ai_tutor.evaluation.adapters.scenario_files import load_scenarios
from socratic_ai_tutor.evaluation.application.learners import ScriptedLearner
from socratic_ai_tutor.evaluation.application.runner import run_attempt
from socratic_ai_tutor.evaluation.contracts import HarnessOptions
from socratic_ai_tutor.shared.clock import ManualClock
from socratic_ai_tutor.shared.ids import SequentialIds
from tests.golden.harness_under_test import harness_under_test
from tests.golden.predicates import LIBRARY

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
    options = HarnessOptions(recordings=FileRecordings(args.recordings), record=args.mode == "record", shuffle=args.shuffle)
    results: dict[str, object] = {}
    for scenario_id in args.ids or sorted(found):
        scenario = found[scenario_id].scenario
        for tier in args.tier or ("T0", "T1"):
            if tier in scenario.tiers:
                attempt = asyncio.run(run_attempt(scenario, tier, 0, harness=harness_under_test(options), library=LIBRARY, learner=ScriptedLearner(tier),
                                                  clock=ManualClock(), ids=SequentialIds("id")))
                results[f"{scenario_id}@{tier}"] = attempt.to_data()
    print(json.dumps(results, sort_keys=True))
    return 0


if __name__ == "__main__":
    sys.exit(main())
