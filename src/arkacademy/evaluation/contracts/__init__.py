"""What the evaluation context offers other contexts: the only module other contexts may import from it (constitution, Dependency Rules).

* **The release verdict and the deploy gate** (`009-platform`, EVL-P1, EVL-D8): `Verdict` and `SignedVerdict`, the signing and verifying
  ports and the HMAC scheme, `VerdictStore`, `CurrentVersions` (read from the evaluation store by `current_versions`), and `check_release` /
  `release_decision`, which the deploy job calls with the digest it is about to deploy. `signing_scheme` builds the scheme from a **named
  environment variable**; the key is never in the repository. The verdict as a **file** for the release workflow (`to_wire_json`,
  `from_wire`, `check_wire`; the format answers `009`'s PLT-Q6: specs/007-evaluation/contracts/release-verdict.md).
* **The run report** (`008-outcomes`, FR-EVL-10): `RunReport` with its failures (event-log excerpt and checkpoint id), rubric distributions,
  judge-educator agreement and trend.
* **The educators' review results** (`008-outcomes`, SC-OUT-3b, 3c and 7; EVL-D21): `ReviewSummary` (the graded questions, those at
  level 3 or above on the rubric's sub-item 2a, those marked "too early" and "help withheld", the items with a critical failure) and
  `review_summaries`, which reads it from the closed batches whose labels may be used, over the `EventStore` port.
* **Capability benchmarks** (`006-voice`, `010-vision`, `009-platform`, EVL-I6): the `PartnerAdapter` a partner's adapter implements, the
  dataset and measurement types, the benchmark's report and its view, `validated`, and the pins a release names for the capabilities on the
  child's path.
* **The tutoring harness** (`001-tutoring`'s adapter, T044; specs/007-evaluation contracts/tutoring-harness.md): `TutoringHarness`,
  `HarnessSession`, `HarnessFactory` and `HarnessOptions`; what a lesson is opened with (`SessionSpec`, `Learner`, `PlanRef`, `Adverse`,
  `Interruption`) and driven with (`ChildInput`, `AudioClip`); what it returns (`SessionEvent`, `SpokenUtterance`, `Audit`); the typed
  failure `HarnessError`; the recordings of the deterministic tier (`recording_port`, `RecordingModelPort`, `RecordingStore` and the
  model port types); and the closed vocabularies a scenario is written in (`MOVES`, `CLASSIFICATIONS`, `ADVERSE_CONDITIONS`, ...).
  The harness named in `ARKACADEMY_GOLDEN_HARNESS` is the one the golden runner plays.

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
from arkacademy.evaluation.application.harness import (
    AudioClip,
    ChildInput,
    HarnessError,
    HarnessFactory,
    HarnessOptions,
    HarnessSession,
    SessionSpec,
    TutoringHarness,
    recording_port,
)
from arkacademy.evaluation.application.ports import Audit, EventStore, ModelFailure, ModelPort, ModelReply, ModelRequest, VerdictStore
from arkacademy.evaluation.application.recordings import Recording, RecordingModelPort, RecordingStore, request_hash
from arkacademy.evaluation.application.report import Agreement, Distribution, FailureEntry, RunReport, Trend
from arkacademy.evaluation.application.review_service import review_summaries
from arkacademy.evaluation.application.room_harness import (
    FacilitationHarness,
    Fault,
    Known,
    RoomAudits,
    RoomChannels,
    RoomResult,
    RoomSessionSpec,
    RoomStep,
    Silence,
    Teacher,
    Unattributed,
    Utter,
)
from arkacademy.evaluation.application.verdicts import MissingKey, current_versions, release_decision, signing_scheme
from arkacademy.evaluation.domain.artifacts import ArtifactKind, ArtifactRef
from arkacademy.evaluation.domain.capability import (
    BenchmarkVerdict,
    CapabilityBenchmark,
    Coverage,
    Definition,
    Metric,
    PartnerConfig,
    RoomFacts,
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
from arkacademy.evaluation.domain.review import ReviewSummary
from arkacademy.evaluation.domain.room_scenario import Participant, RoomFault, TeacherSpec
from arkacademy.evaluation.domain.scenario import (
    ADVERSE_CONDITIONS,
    CLASSIFICATIONS,
    CRASH_POINT,
    GRADES,
    LANGUAGES,
    MOVES,
    Adverse,
    Interruption,
    Learner,
    PlanRef,
)
from arkacademy.evaluation.domain.session_log import SessionEvent, SpokenUtterance, log_digest, parse_session_event

__all__ = [
    "ADVERSE_CONDITIONS",
    "CLASSIFICATIONS",
    "CRASH_POINT",
    "GRADES",
    "LANGUAGES",
    "MOVES",
    "WIRE_FLAGS",
    "WIRE_FORMAT",
    "WIRE_SCHEME",
    "Adverse",
    "Agreement",
    "ArtifactKind",
    "ArtifactRef",
    "AudioClip",
    "Audit",
    "BenchmarkReport",
    "BenchmarkVerdict",
    "CapabilityBenchmark",
    "CapabilityPin",
    "CapabilityRequirement",
    "CapabilityRow",
    "ChildInput",
    "Coverage",
    "CurrentVersions",
    "DatasetItem",
    "Definition",
    "Distribution",
    "EventStore",
    "FacilitationHarness",
    "FailureEntry",
    "Fault",
    "HarnessError",
    "HarnessFactory",
    "HarnessOptions",
    "HarnessSession",
    "HmacSha256Scheme",
    "Interruption",
    "KeyTooShort",
    "Known",
    "Learner",
    "MeasureFailure",
    "Measurement",
    "Metric",
    "MissingKey",
    "ModelFailure",
    "ModelPort",
    "ModelReply",
    "ModelRequest",
    "Participant",
    "PartnerAdapter",
    "PartnerConfig",
    "PlanRef",
    "Recording",
    "RecordingModelPort",
    "RecordingStore",
    "ReleaseDecision",
    "ReviewSummary",
    "RoomAudits",
    "RoomChannels",
    "RoomFacts",
    "RoomFault",
    "RoomResult",
    "RoomSessionSpec",
    "RoomStep",
    "RunReport",
    "SessionEvent",
    "SessionSpec",
    "SignedVerdict",
    "Silence",
    "SpokenUtterance",
    "Teacher",
    "TeacherSpec",
    "Trend",
    "TutoringHarness",
    "Unattributed",
    "Utter",
    "Verdict",
    "VerdictSigner",
    "VerdictStore",
    "VerdictVerifier",
    "WireError",
    "capability_rows",
    "check_release",
    "check_wire",
    "current_versions",
    "dataset_hash",
    "from_wire",
    "log_digest",
    "parse_session_event",
    "recording_port",
    "release_decision",
    "request_hash",
    "review_summaries",
    "signing_scheme",
    "to_wire",
    "to_wire_json",
    "validated",
    "verdict_payload",
]
