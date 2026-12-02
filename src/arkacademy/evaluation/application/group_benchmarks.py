"""The group capability benchmarks' scaffolding (specs/007-evaluation FR-EVL-18, EVL-D27, EVL-I6 S6.5, T065).

The four group capabilities are `group-attribution` (own-device tracks: identity), `group-diarization` (a shared microphone),
`group-echo` and
`group-floor`. Each is a `Definition` of the existing form, whose thresholds are a *configuration value*: the owner's (EVL-Q11) are not
yet given,
so `GroupThresholds` carries conservative proposals that the definition freezes at `Define`; a definition made under proposals is a
different
benchmark from one made under the owner's. This module reads what the other contexts measure without importing them (a context reaches
another
only through its contracts): `006`'s group-audio bench report (`group_audio_bench.Report.metrics`) and `009`'s `LatencyReport.as_dict()`,
both
plain data, and turns them into the per-item values a `RecordItem` takes, plus the `RoomFacts` of a dataset item (the coverage, S6.5).
No child's audio or words are here: the fixtures are synthetic and the items stay outside the repository (EVL-D28).
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Any

from arkacademy.evaluation.domain.capability import GROUP_CAPABILITIES, Definition, Metric, RoomFacts


@dataclass(frozen=True)
class GroupThresholds:
    """Proposed bounds (EVL-Q11, not ratified): the definition freezes whatever values it is made with."""

    cross_credit_max: float = 0.02
    attribution_precision_min: float = 0.98
    der_max: float = 0.20
    sa_wer_max: float = 0.35
    overlap_error_max: float = 0.30
    overlap_recall_min: float = 0.70
    echo_excluded_min: float = 0.99
    floor_yield_ms_max: float = 800.0
    invitation_ms_max: float = 1500.0


def group_definition(capability: str, t: GroupThresholds = GroupThresholds()) -> Definition:
    """The frozen claim of a group capability: its metrics with the thresholds `t` gives."""
    metrics: tuple[Metric, ...]
    if capability == "group-attribution":
        metrics = (Metric("cross_credit_rate", "ratio", "wrong", "credited", "<=", t.cross_credit_max),
                   Metric("attribution_precision", "mean", "precision", None, ">=", t.attribution_precision_min))
    elif capability == "group-diarization":
        metrics = (Metric("der", "mean", "der", None, "<=", t.der_max), Metric("sa_wer", "mean", "sa_wer", None, "<=", t.sa_wer_max),
                   Metric("overlap_error", "mean", "overlap_error", None, "<=", t.overlap_error_max),
                   Metric("overlap_recall", "mean", "overlap_recall", None, ">=", t.overlap_recall_min))
    elif capability == "group-echo":
        metrics = (Metric("echo_excluded", "ratio", "excluded", "frames", ">=", t.echo_excluded_min),)
    elif capability == "group-floor":
        metrics = (Metric("floor_yield_ms", "p95", "floor_yield_ms", None, "<=", t.floor_yield_ms_max),
                   Metric("invitation_ms", "p95", "invitation_ms", None, "<=", t.invitation_ms_max))
    else:
        raise ValueError(f"not a group capability: one of {', '.join(GROUP_CAPABILITIES)}")
    return Definition(capability, metrics)


def attribution_values(report: Mapping[str, Any]) -> dict[str, float] | None:
    """The per-item values of `group-attribution` from `006`'s bench report: the known attributions and the wrong ones among them."""
    known, wrong = report.get("known"), report.get("known_wrong")
    if not isinstance(known, int) or not isinstance(wrong, int) or known < 0 or not 0 <= wrong <= known:
        return None
    return {"credited": float(known), "wrong": float(wrong), "precision": 1.0 if known == 0 else 1.0 - wrong / known}


def echo_values(report: Mapping[str, Any]) -> dict[str, float] | None:
    """The per-item values of `group-echo`: Lumi's frames, and those that did not come back as a child's voice (the leak share is of
    frames)."""
    frames, leak = report.get("lumi_ms"), report.get("echo_leak_share")
    if not isinstance(frames, (int, float)) or isinstance(frames, bool) or frames <= 0:
        return None
    if not isinstance(leak, (int, float)) or not 0 <= leak <= 1:
        return None
    return {"frames": float(frames), "excluded": float(frames) * (1.0 - float(leak))}


def floor_values(latency: Mapping[str, Any]) -> dict[str, float] | None:
    """The per-item values of `group-floor` from `009`'s `LatencyReport.as_dict()`: the p95 floor yield and the slowest variant's p95
    invitation."""
    yield_ms = latency.get("floor_yield_p95_ms")
    end_to_end = latency.get("end_to_end_p95_ms")
    if not isinstance(yield_ms, (int, float)) or isinstance(yield_ms, bool) or not isinstance(end_to_end, Mapping) or not end_to_end:
        return None
    slowest = max(end_to_end.values())
    if not isinstance(slowest, (int, float)) or isinstance(slowest, bool):
        return None
    return {"floor_yield_ms": float(yield_ms), "invitation_ms": float(slowest)}


def room_facts_of_fixture(fixture: Mapping[str, Any], languages: Sequence[str] = ("ko",)) -> RoomFacts | None:
    """The room facts of a `006` synthetic class: the layout (own devices, one shared microphone, or both), the children, the share of
    speech that
    overlaps (utterances of more than one speaker over all). None for a fixture that holds no child or no speech."""
    children = [r["participant"] for r in fixture.get("roster", []) if r.get("role") == "child"]
    speech = [s for s in fixture.get("script", []) if s.get("op") == "speak"]
    if not children or not speech:
        return None
    shared = {r["device"] for r in fixture["roster"] if r.get("role") == "child" and r.get("device")}
    own = any(r.get("role") == "child" and not r.get("device") for r in fixture["roster"])
    layout = "mixed" if shared and own else "shared_mic" if shared else "own_device"
    overlap = sum(1 for s in speech if len(s.get("speakers", ())) > 1) / len(speech)
    return RoomFacts(layout, len(children), overlap, tuple(languages))
