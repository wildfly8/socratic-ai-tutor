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
  learner's path.
* **The tutoring harness** (`001-tutoring`'s adapter; specs/007-evaluation contracts/tutoring-harness.md, format 2 for inquiry sessions):
  `TutoringHarness`, `HarnessSession`, `HarnessFactory` and `HarnessOptions`; what a session is opened with (`SessionSpec` with its
  `profile: LearnerProfile` and `inquiry: InquiryRef`, `Adverse`, `Interruption`) and driven with (`LearnerInput` with its label, covered
  elements and grade at T0, `AudioClip` with the stretches of speech of a synthetic voice at T3); what it returns (`SessionEvent`,
  `SpokenUtterance`, `Audit`); the typed failure `HarnessError`; the recordings of the deterministic tier (`recording_port`,
  `RecordingModelPort`, `RecordingStore` and the model port types); and the closed vocabularies a scenario is written in (`MOVES`, `LABELS`,
  `GRADES`, `AGE_BANDS`, `INTENTS`, `ADVERSE_CONDITIONS`, `BARGE_INS`, `CRASH_POINT`) with the two helpers of a thinking pause
  (`strip_pauses`, `utterance_segments`). The persona type is `LearnerProfile` (not `Learner`: the later mechanical rename of `learner` to
  `learner` would collide with it). The harness named in `SOCRATIC_AI_TUTOR_GOLDEN_HARNESS` is the one the golden runner plays.

Specs: `specs/007-evaluation/spec.md` (section 2), `invariants.md`.
"""

from __future__ import annotations

from socratic_ai_tutor.evaluation.application.benchmarks import (
    BenchmarkReport,
    CapabilityRow,
    DatasetItem,
    MeasureFailure,
    Measurement,
    PartnerAdapter,
    capability_rows,
)
from socratic_ai_tutor.evaluation.application.harness import (
    AudioClip,
    HarnessError,
    HarnessFactory,
    HarnessOptions,
    HarnessSession,
    LearnerInput,
    SessionSpec,
    TutoringHarness,
    recording_port,
)
from socratic_ai_tutor.evaluation.application.ports import (
    Audit,
    EventStore,
    ModelFailure,
    ModelPort,
    ModelReply,
    ModelRequest,
    VerdictStore,
)
from socratic_ai_tutor.evaluation.application.recordings import Recording, RecordingModelPort, RecordingStore, request_hash
from socratic_ai_tutor.evaluation.application.report import Agreement, Distribution, FailureEntry, RunReport, Trend
from socratic_ai_tutor.evaluation.application.review_service import review_summaries
from socratic_ai_tutor.evaluation.application.verdicts import MissingKey, current_versions, release_decision, signing_scheme
from socratic_ai_tutor.evaluation.domain.artifacts import ArtifactKind, ArtifactRef
from socratic_ai_tutor.evaluation.domain.capability import (
    BenchmarkVerdict,
    CapabilityBenchmark,
    Definition,
    Metric,
    PartnerConfig,
    dataset_hash,
    validated,
)
from socratic_ai_tutor.evaluation.domain.release import (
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
from socratic_ai_tutor.evaluation.domain.results import CapabilityPin, CapabilityRequirement
from socratic_ai_tutor.evaluation.domain.review import ReviewSummary
from socratic_ai_tutor.evaluation.domain.scenario import (
    ADVERSE_CONDITIONS,
    AGE_BANDS,
    BARGE_INS,
    CRASH_POINT,
    GRADES,
    INTENTS,
    LABELS,
    MOVES,
    Adverse,
    InquiryRef,
    Interruption,
    LearnerProfile,
    strip_pauses,
    utterance_segments,
)
from socratic_ai_tutor.evaluation.domain.session_log import SessionEvent, SpokenUtterance, log_digest, parse_session_event

__all__ = [
    "ADVERSE_CONDITIONS",
    "AGE_BANDS",
    "BARGE_INS",
    "CRASH_POINT",
    "GRADES",
    "INTENTS",
    "LABELS",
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
    "CurrentVersions",
    "DatasetItem",
    "Definition",
    "Distribution",
    "EventStore",
    "FailureEntry",
    "HarnessError",
    "HarnessFactory",
    "HarnessOptions",
    "HarnessSession",
    "HmacSha256Scheme",
    "InquiryRef",
    "Interruption",
    "KeyTooShort",
    "LearnerInput",
    "LearnerProfile",
    "MeasureFailure",
    "Measurement",
    "Metric",
    "MissingKey",
    "ModelFailure",
    "ModelPort",
    "ModelReply",
    "ModelRequest",
    "PartnerAdapter",
    "PartnerConfig",
    "Recording",
    "RecordingModelPort",
    "RecordingStore",
    "ReleaseDecision",
    "ReviewSummary",
    "RunReport",
    "SessionEvent",
    "SessionSpec",
    "SignedVerdict",
    "SpokenUtterance",
    "Trend",
    "TutoringHarness",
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
    "strip_pauses",
    "to_wire",
    "to_wire_json",
    "utterance_segments",
    "validated",
    "verdict_payload",
]
