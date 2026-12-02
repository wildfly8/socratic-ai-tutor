"""The pinned analysis of the pilot (specs/008-outcomes OUT-D9, OUT-I5; T036).

A pure function of a snapshot's tables, the protocol's analysis plan and a seed: the same input gives the same output on every machine, in
every process, whatever the hash seed or the clock. Standard library only; it imports nothing of the product and reads nothing but
its arguments. `digest()` identifies the code (the SHA-256 of its source files), which a decision records so that it can be
recomputed by the same code.

    run(tables, plan, seed) -> {"digest": ..., "estimates": {...}, "commercial": {...}, "sensitivity": {...}}

`tables` is the JSON form of `SnapshotTables` (lists of rows as objects); every fraction in the result is the text `"n/d"` (or
`"n"`), so that the result is JSON and exact. The mixed-effects logistic model of pilot-protocol.md is not here: it needs a
statistics library that the repository does not carry (specs/008-outcomes OUT-D15, OUT-Q9); the primary estimand is the same.
"""

from __future__ import annotations

import hashlib
from collections.abc import Mapping
from fractions import Fraction
from pathlib import Path
from typing import Any

from .endpoints import class_estimate, learning, sensitivity
from .intervals import wilson

ESTIMATOR = "cluster-bootstrap-v1"
CLASS_ESTIMATOR = "two-stage-cluster-bootstrap-v1"


def digest() -> str:
    """SHA-256 over the names and contents of this package's source files, in name order."""
    hasher = hashlib.sha256()
    for path in sorted(Path(__file__).resolve().parent.glob("*.py")):
        hasher.update(path.name.encode("utf-8") + b"\0" + path.read_bytes() + b"\0")
    return hasher.hexdigest()


def _text(value: Any) -> Any:
    """Fractions as text, containers recursively: the JSON form of a result."""
    if isinstance(value, Fraction):
        return str(value)
    if isinstance(value, dict):
        return {key: _text(item) for key, item in value.items()}
    return value


def commercial(tables: Mapping[str, Any]) -> dict[str, Any]:
    """SC-OUT-11: the Wilson interval of the share of completing families that accepted the offer within its window."""
    completing = sum(1 for e in tables["enrollments"] if e["status"] == "completed")
    accepted = sum(1 for offer in tables["offers"] if offer["accepted_within_window"])
    interval = wilson(accepted, completing)
    return {"SC-OUT-11": {"accepted": accepted, "completing": completing, "lower": None if interval is None else interval[0],
                          "upper": None if interval is None else interval[1]}}


def run(tables: Mapping[str, Any], plan: Mapping[str, Any], seed: int) -> dict[str, Any]:
    """The endpoints, the commercial interval and the sensitivity analyses of a snapshot, for the plan's draws and interval and this
    seed."""
    if plan.get("estimator") != ESTIMATOR:
        raise ValueError("the plan names an estimator that this analysis does not have")
    draws, percent = plan["draws"], plan["interval_percent"]
    if isinstance(draws, bool) or not isinstance(draws, int) or draws < 1 or not isinstance(percent, int) or not 0 < percent < 100:
        raise ValueError("the plan's draws and interval are not usable")
    result = {
        "digest": digest(),
        "estimates": learning(tables, draws, percent, seed),
        "commercial": commercial(tables),
        "sensitivity": sensitivity(tables, draws, percent, seed),
    }
    return dict(_text(result))


def run_class(clusters: list[list[Fraction]], plan: Mapping[str, Any], seed: int) -> dict[str, Any]:
    """The class pilot's child-level gain difference with its two-stage cluster-bootstrap interval (OUT-D30): `clusters` holds, for
    each class, the
    gain difference of each of its children (a number of points as a fraction of one hundred, as `endpoints.gain_difference` gives it)."""
    if plan.get("estimator") != CLASS_ESTIMATOR:
        raise ValueError("the plan names an estimator that this analysis does not have")
    draws, percent = plan["draws"], plan["interval_percent"]
    if isinstance(draws, bool) or not isinstance(draws, int) or draws < 1 or not isinstance(percent, int) or not 0 < percent < 100:
        raise ValueError("the plan's draws and interval are not usable")
    return dict(_text({"digest": digest(), "estimate": class_estimate(clusters, draws, percent, seed)}))
