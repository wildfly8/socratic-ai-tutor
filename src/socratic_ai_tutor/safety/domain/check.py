"""The record of one check, and the context the deterministic checks read (specs/005-safety FR-SAF-3, SAF-I1, SAF-I2, SAF-D32).

A verdict keeps the outcome of every check it was decided from, so that its decision can be audited from the record alone
and an output `Allow` can be tested against SAF-I2: all checks `pass`, the classifiers `pass`. A record holds a name, an
outcome and a code (a rule id or a limit), never a word of the text it judged.
"""

from __future__ import annotations

from dataclasses import dataclass
from enum import Enum

from .categories import Audience
from .numbers import is_number


class Outcome(Enum):
    PASS = "pass"
    FAIL = "fail"  # the check ran and the text broke its rule
    ERROR = "error"  # the check could not decide (it raised, or the classifier failed): the same as a fail
    NOT_RUN = "not_run"  # a stage that was skipped because an earlier one already failed


@dataclass(frozen=True)
class CheckRecord:
    name: str
    outcome: Outcome
    detail: str = ""  # the id of the rule that fired, the limit that was passed, or the failure kind
    value: float | None = None  # a classifier's risk, kept so that "within the thresholds" can be audited

    def __post_init__(self) -> None:
        if not self.name or not isinstance(self.outcome, Outcome):
            raise ValueError("a check record has a name and an outcome")
        if self.value is not None and not is_number(self.value):
            raise ValueError("a check record's value is a finite number")

    @property
    def passed(self) -> bool:
        return self.outcome is Outcome.PASS


@dataclass(frozen=True)
class CheckContext:
    """What the deterministic checks of the output guard read of a `GuardContext`: the move type (whether a question is
    due) and the audience whose readability limits apply; a missing audience is read as `minor` (SAF-D32)."""

    move_type: str | None = None
    audience: Audience | None = None

    def __post_init__(self) -> None:
        if self.audience is not None and not isinstance(self.audience, Audience):
            raise ValueError("audience is an Audience")
