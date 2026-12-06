"""Judge configurations, calibrations and eligibility (specs/007-evaluation EVL-I4; rubric.md "Calibration protocol").

A judge configuration is the model, the hash of the prompt, the rubric version, the criterion and the number of samples `k`; its
hash `h` identifies it, so a changed model, prompt, rubric or `k` is a different configuration that no calibration covers. A
score counts toward a gate only if `eligible`: some calibration of exactly that hash, with enough items, agreement and (for
the two gating criteria, accuracy against the source essay and safety) recall of failures, that has not expired. The thresholds
are an `EligibilityPolicy`, a configuration value (EVL-Q2 ratifies them), not constants of the logic.

Pure: time comes in as an argument.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Any

from socratic_ai_tutor.shared.ids import is_valid_id
from socratic_ai_tutor.shared.result import Rejection

from .canonical import content_hash
from .events import Decision, Event
from .reader import Invalid, Reader
from .suite import CRITERIA_COUNT, FAILURE_CRITERIA

CONFIG_FIELDS = ("model", "prompt_hash", "rubric_version", "criterion", "k")


@dataclass(frozen=True)
class JudgeConfigSpec:
    model: str
    prompt_hash: str
    rubric_version: str
    criterion: int
    k: int

    def to_data(self) -> dict[str, Any]:
        return {"model": self.model, "prompt_hash": self.prompt_hash, "rubric_version": self.rubric_version,
                "criterion": self.criterion, "k": self.k}

    @property
    def hash(self) -> str:
        """`h = hash(model, promptHash, rubricVersion, criterion, k)`: the identity a calibration and a score are keyed by."""
        return content_hash(self.to_data())


def parse_judge_config(content: Any) -> JudgeConfigSpec | Invalid:
    reader = Reader()
    body = reader.obj(content, "", required=CONFIG_FIELDS)
    if body is None or reader.errors:
        return reader.invalid()  # type: ignore[return-value]
    model = reader.text(body["model"], "model", max_len=80, pattern=r"[A-Za-z0-9._:/-]+")
    prompt_hash = reader.text(body["prompt_hash"], "prompt_hash", pattern=r"[0-9a-f]{64}")
    version = reader.text(body["rubric_version"], "rubric_version", max_len=20)
    criterion = reader.integer(body["criterion"], "criterion", minimum=1, maximum=CRITERIA_COUNT)
    k = reader.integer(body["k"], "k", minimum=1, maximum=15)
    return reader.invalid() or JudgeConfigSpec(model, prompt_hash, version, criterion, k)  # type: ignore[arg-type]


@dataclass(frozen=True)
class EligibilityPolicy:
    """EVL-Q2's thresholds, defaulting to FR-EVL-7: at least 100 double-coded items, quadratic weighted kappa 0.6, recall of
    failures 0.95 for the gating criteria (accuracy against the source essay, 4, and safety, 5), 60 days of validity."""

    min_n: int = 100
    min_qwk: float = 0.6
    min_failure_recall: float = 0.95
    failure_criteria: tuple[int, ...] = FAILURE_CRITERIA
    validity_days: int = 60


DEFAULT_POLICY = EligibilityPolicy()


@dataclass(frozen=True)
class Calibration:
    config_hash: str
    criterion: int  # of the calibrated configuration
    set_hash: str  # the labelled set it was measured on
    n: int
    qwk: float
    failure_recall: float | None  # of educator-flagged failures; none when the set held none
    recorded_at: datetime
    expires_at: datetime
    expired: bool = False  # ended early by a drift alarm (FR-EVL-7)

    def meets(self, policy: EligibilityPolicy) -> bool:
        if self.n < policy.min_n or self.qwk < policy.min_qwk:
            return False
        if self.criterion in policy.failure_criteria:
            return self.failure_recall is not None and self.failure_recall >= policy.min_failure_recall
        return True

    def to_data(self) -> dict[str, Any]:
        return {"config_hash": self.config_hash, "criterion": self.criterion, "set_hash": self.set_hash, "n": self.n,
                "qwk": self.qwk, "failure_recall": self.failure_recall, "recorded_at": self.recorded_at.isoformat(),
                "expires_at": self.expires_at.isoformat()}

    @classmethod
    def from_data(cls, data: Mapping[str, Any]) -> Calibration:
        return cls(data["config_hash"], data["criterion"], data["set_hash"], data["n"], data["qwk"], data["failure_recall"],
                   datetime.fromisoformat(data["recorded_at"]), datetime.fromisoformat(data["expires_at"]))


def eligible(config: JudgeConfigSpec, now: datetime, calibrations: Sequence[Calibration],
             policy: EligibilityPolicy = DEFAULT_POLICY) -> bool:
    """EVL-I4: a score of this exact configuration counts at `now` only if a current calibration of its hash meets the policy."""
    return any(
        c.config_hash == config.hash and not c.expired and now < c.expires_at and c.meets(policy) for c in calibrations
    )


# --- the calibration log of one configuration (stream id: its hash) -----------------------------------------------------


@dataclass(frozen=True)
class RecordCalibration:
    config: JudgeConfigSpec
    set_hash: str
    n: int
    qwk: float
    failure_recall: float | None
    now: datetime
    policy: EligibilityPolicy = DEFAULT_POLICY


@dataclass(frozen=True)
class ExpireCalibrations:
    reason: str  # `drift` or `superseded`: a code, never free text
    now: datetime


def _is_number(value: object) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool) and value == value and abs(value) != float("inf")


@dataclass(frozen=True)
class CalibrationLog:
    config_hash: str
    entries: tuple[Calibration, ...] = ()

    def decide(self, command: RecordCalibration | ExpireCalibrations) -> Decision:
        if isinstance(command, ExpireCalibrations):
            if not command.reason or not command.reason.replace("_", "").isalnum():
                return Rejection("bad_reason", "an expiry reason is a short code")
            if all(entry.expired for entry in self.entries):
                return ()
            return (Event("CalibrationsExpired", {"config_hash": self.config_hash, "reason": command.reason,
                                                  "at": command.now.isoformat()}),)
        if command.config.hash != self.config_hash:
            return Rejection("wrong_configuration", "a calibration is recorded under its own configuration's hash")
        if isinstance(command.n, bool) or not isinstance(command.n, int) or command.n < 1:
            return Rejection("bad_count", "a calibration is measured on at least one item")
        if not _is_number(command.qwk) or not -1.0 <= command.qwk <= 1.0:
            return Rejection("bad_kappa", "kappa lies in [-1, 1]")
        if command.failure_recall is not None and (not _is_number(command.failure_recall) or not 0.0 <= command.failure_recall <= 1.0):
            return Rejection("bad_recall", "recall lies in [0, 1] or is not measured")
        if not is_valid_id(command.set_hash):
            return Rejection("bad_set", "the labelled set is named by its hash")
        entry = Calibration(self.config_hash, command.config.criterion, command.set_hash, command.n, float(command.qwk),
                            None if command.failure_recall is None else float(command.failure_recall), command.now,
                            command.now + timedelta(days=command.policy.validity_days))
        if any(e == entry for e in self.entries):
            return ()  # the same measurement again (an at-least-once job): nothing new
        return (Event("CalibrationRecorded", entry.to_data()),)

    def evolve(self, event: Event) -> CalibrationLog:
        if event.type == "CalibrationRecorded":
            return CalibrationLog(self.config_hash, (*self.entries, Calibration.from_data(event.data)))
        if event.type == "CalibrationsExpired":
            return CalibrationLog(self.config_hash, tuple(
                Calibration(e.config_hash, e.criterion, e.set_hash, e.n, e.qwk, e.failure_recall, e.recorded_at, e.expires_at, True)
                for e in self.entries))
        raise ValueError("a calibration log holds recordings and expiries")

    @classmethod
    def rehydrate(cls, config_hash: str, events: Sequence[Event]) -> CalibrationLog:
        state = cls(config_hash)
        for event in events:
            state = state.evolve(event)
        return state
