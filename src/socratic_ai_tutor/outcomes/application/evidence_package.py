"""The evidence package for the fundraising review (specs/008-outcomes FR-OUT-14, OUT-D14, OUT-Q6; T040).

Three parts, each labelled for what it shows and none standing in for another (constitution VI, X): *capability* (the technical track's
benchmarks of the partners' exact configurations), *reliability* (the signed release verdict) and *value* (the acceptance metrics of the
decision, learning and willingness to pay included). The value part is computed from the decision alone: the decision's numbers against the
protocol's thresholds; the capability and reliability parts come from `007` through ports. The owner's other revenue is not in the
package, a demonstration is not evidence of anything but capability, and the volunteers' own pull on willingness to pay is stated in it.
The package is deterministic data with a hash; `render` is its plain-text form (the form the review wants is OUT-Q6).
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from fractions import Fraction

from socratic_ai_tutor.outcomes.domain import decision as D
from socratic_ai_tutor.outcomes.domain.canonical import digest
from socratic_ai_tutor.outcomes.domain.protocol import Endpoint, Op, ProtocolState

from .ports import CapabilityReport, ReleaseVerdict

CAPABILITY, RELIABILITY, VALUE = "capability", "reliability", "value"

SHOWS = {
    CAPABILITY: "what the technology can do on the exact partner configurations that were benchmarked; it says nothing about children, "
                "families or the product's value",
    RELIABILITY: "that the product stays within its safety and behaviour bounds: the signed release verdict of a full evaluation run",
    VALUE: "whether children learn, return and are satisfied, and whether families pay, measured in the pilot on the AI product itself",
}
CHANNEL_CAVEAT = ("The pilot's learners are volunteers, a self-selected and engaged group: the share that accepted the paid "
                  "offer is a directional signal for learners like them and an upper-side estimate for learners outside that group; "
                  "no claim beyond the cohort is made.")
NOT_EVIDENCE = (
    "the owner's other revenue and customer base: the channel through which the pilot reached learners, not evidence of the "
    "product's value",
    "a demonstration: it shows that something can work, not that it does",
)


@dataclass(frozen=True)
class Part:
    kind: str
    shows: str
    available: bool
    lines: tuple[str, ...]


@dataclass(frozen=True)
class EvidencePackage:
    protocol_hash: str
    snapshot_hash: str
    analysis_digest: str
    decision: str  # go, iterate or no_go
    generated_at: datetime
    parts: tuple[Part, ...]
    caveats: tuple[str, ...]
    not_evidence: tuple[str, ...]

    @property
    def hash(self) -> str:
        return digest(self)


def _fraction(value: Fraction | None) -> str:
    if value is None:
        return "no value"
    return str(value.numerator) if value.denominator == 1 else f"{float(value):.4g} ({value})"


def _value_line(endpoint: Endpoint, observation: D.Observation | None) -> str:
    seen = _fraction(None if observation is None else observation.value)
    interval = ""
    if observation is not None and observation.lower is not None and observation.upper is not None:
        interval = f", interval {_fraction(observation.lower)} to {_fraction(observation.upper)}"
    wanted = "reported" if endpoint.op is Op.REPORTED else f"{endpoint.op.value} {_fraction(endpoint.threshold)}"
    verdict = "reported" if endpoint.op is Op.REPORTED else "met" if D.met(endpoint, observation) else "not met"
    return f"{endpoint.endpoint_id} ({endpoint.role.value}): {seen}{interval}; threshold {wanted}; {verdict}"


def build_evidence_package(decision: D.Decision, protocol: ProtocolState, capability: CapabilityReport | None,
                           release: ReleaseVerdict | None, at: datetime) -> EvidencePackage:
    numbers = dict(decision.numbers)
    value = (f"decision rule: {decision.outcome.result.value}",
             *(f"failed guardrail: {endpoint_id}" for endpoint_id in decision.outcome.failed_guardrails),
             *(f"primary group not met: {group}" for group in decision.outcome.missed_groups),
             *(_value_line(e, numbers.get(e.endpoint_id)) for e in protocol.content.endpoints))
    capability_lines = () if capability is None else tuple(
        f"{e.partner}: {e.metric} = {e.value} ({'passed' if e.passed else 'not passed'}; configuration {e.configuration_hash[:12]})"
        for e in capability.entries)
    reliability_lines = () if release is None else (
        f"release verdict: {'pass' if release.passed else 'not a pass'} for build {release.build_digest[:12]}",
        f"every hard assertion passed: {release.hard_assertions_passed}", f"rubric floors met: {release.rubric_floors_met}",
        f"safety review signed: {release.safety_signed}")
    parts = (Part(CAPABILITY, SHOWS[CAPABILITY], capability is not None, capability_lines),
             Part(RELIABILITY, SHOWS[RELIABILITY], release is not None, reliability_lines),
             Part(VALUE, SHOWS[VALUE], True, value))
    return EvidencePackage(decision.protocol_hash, decision.snapshot_hash, decision.analysis_digest, decision.outcome.result.value, at,
                           parts, (CHANNEL_CAVEAT,), NOT_EVIDENCE)


def render(package: EvidencePackage) -> str:
    """The package as plain text: each part under its label and what it shows, then the caveats and what is not evidence."""
    out = [f"Evidence package for the fundraising review ({package.decision})",
           f"protocol {package.protocol_hash[:12]}, snapshot {package.snapshot_hash[:12]}, analysis {package.analysis_digest[:12]}", ""]
    for part in package.parts:
        lines = [f"  {line}" for line in part.lines] or ["  not provided"]
        out += [f"[{part.kind}] shows {part.shows}", *lines, ""]
    out += ["Caveats", *(f"  {line}" for line in package.caveats), "",
            "Not used as evidence", *(f"  {line}" for line in package.not_evidence)]
    return "\n".join(out) + "\n"
