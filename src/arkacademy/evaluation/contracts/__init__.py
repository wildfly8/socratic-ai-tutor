"""What the evaluation context offers other contexts: the only module other contexts may import from it (constitution, Dependency Rules).

* **The release verdict and the deploy gate** (`009-platform`, EVL-P1, EVL-D8): `Verdict` and `SignedVerdict`, the signing and verifying
  ports and the HMAC scheme, `VerdictStore`, `CurrentVersions`, and `check_release` / `release_decision`, which the deploy job calls
  with the digest it is about to deploy. `signing_scheme` builds the scheme from a **named environment variable**; the key is never in
  the repository. The verdict as a **file** for the release workflow (`to_wire_json`, `from_wire`, `check_wire`; the format answers
  `009`'s PLT-Q6: specs/007-evaluation/contracts/release-verdict.md).
* **The run report** (`008-outcomes`, FR-EVL-10): `RunReport` with its failures (event-log excerpt and checkpoint id), rubric distributions,
  judge-educator agreement and trend.
* **Capability benchmarks** (`006-voice`, `010-vision`, `009-platform`, EVL-I6): the `PartnerAdapter` a partner's adapter implements, the
  dataset and measurement types, the benchmark's report and its view, `validated`, and the pins a release names for the capabilities on the
  child's path.

Specs: `specs/007-evaluation/spec.md` (section 2), `invariants.md`.
"""

from __future__ import annotations

from arkacademy.evaluation.application.benchmarks import (
    BenchmarkReport,
    CapabilityRow,
    DatasetItem,
    MeasureFailure,
    Measurement,
    PartnerAdapter,
    capability_rows,
)
from arkacademy.evaluation.application.ports import VerdictStore
from arkacademy.evaluation.application.report import Agreement, Distribution, FailureEntry, RunReport, Trend
from arkacademy.evaluation.application.verdicts import MissingKey, release_decision, signing_scheme
from arkacademy.evaluation.domain.capability import (
    BenchmarkVerdict,
    CapabilityBenchmark,
    Definition,
    Metric,
    PartnerConfig,
    dataset_hash,
    validated,
)
from arkacademy.evaluation.domain.release import (
    WIRE_FLAGS,
    WIRE_FORMAT,
    WIRE_SCHEME,
    CurrentVersions,
    HmacSha256Scheme,
    KeyTooShort,
    ReleaseDecision,
    SignedVerdict,
    Verdict,
    VerdictSigner,
    VerdictVerifier,
    WireError,
    check_release,
    check_wire,
    from_wire,
    to_wire,
    to_wire_json,
    verdict_payload,
)
from arkacademy.evaluation.domain.results import CapabilityPin, CapabilityRequirement

__all__ = [
    "WIRE_FLAGS",
    "WIRE_FORMAT",
    "WIRE_SCHEME",
    "Agreement",
    "BenchmarkReport",
    "BenchmarkVerdict",
    "CapabilityBenchmark",
    "CapabilityPin",
    "CapabilityRequirement",
    "CapabilityRow",
    "CurrentVersions",
    "DatasetItem",
    "Definition",
    "Distribution",
    "FailureEntry",
    "HmacSha256Scheme",
    "KeyTooShort",
    "MeasureFailure",
    "Measurement",
    "Metric",
    "MissingKey",
    "PartnerAdapter",
    "PartnerConfig",
    "ReleaseDecision",
    "RunReport",
    "SignedVerdict",
    "Trend",
    "Verdict",
    "VerdictSigner",
    "VerdictStore",
    "VerdictVerifier",
    "WireError",
    "capability_rows",
    "check_release",
    "check_wire",
    "dataset_hash",
    "from_wire",
    "release_decision",
    "signing_scheme",
    "to_wire",
    "to_wire_json",
    "validated",
    "verdict_payload",
]
