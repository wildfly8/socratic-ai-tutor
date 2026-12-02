"""The record of one check, and the context the deterministic checks read (specs/005-safety FR-SAF-3, SAF-I1, SAF-I2).

A verdict keeps the outcome of every check it was decided from, so that its decision can be audited from the record alone
and an output `Allow` can be tested against SAF-I2: all checks `pass`, the classifiers `pass`. A record holds a name, an
outcome and a code (a rule id or a limit), never a word of the text it judged.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum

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
class RoomRules:
    """What the `room-addressing` check reads of a class room (SAF-D23, FAC-I5, OUT-P1): the words the room's text must not
    contain (the roster's held-out words and the canaries of private records), every roster nickname, and the one nickname
    the text may contain (the child invited). Held as data of the call only: nothing here is stored or logged."""

    forbidden_terms: tuple[str, ...] = field(default=(), repr=False)
    roster_nicknames: tuple[str, ...] = field(default=(), repr=False)
    named_child: str | None = field(default=None, repr=False)
    slots_allowed: bool = False  # only to pre-approve a facilitation template: its slots are speakable (never live)

    def __post_init__(self) -> None:
        for name in ("forbidden_terms", "roster_nicknames"):
            value = getattr(self, name)
            if not isinstance(value, tuple) or not all(isinstance(term, str) for term in value):
                raise ValueError(f"{name} is a tuple of text")
        if self.named_child is not None and not isinstance(self.named_child, str):
            raise ValueError("the named child is a nickname")


@dataclass(frozen=True)
class CheckContext:
    """What the deterministic checks of the output guard read of a `GuardContext`: the move type (whether a question is
    due) and the approved first-language lines the draft may quote verbatim (TUT-D19). No check reads the language: the
    Korean check finds Hangul in the text itself."""

    move_type: str | None = None
    l1_lines: tuple[str, ...] = ()
    room: RoomRules | None = None  # set for a class room: the `room-addressing` check runs (SAF-D23)

    def __post_init__(self) -> None:
        if self.room is not None and not isinstance(self.room, RoomRules):
            raise ValueError("room is RoomRules")
        if not isinstance(self.l1_lines, tuple) or not all(isinstance(line, str) for line in self.l1_lines):
            raise ValueError("l1_lines is a tuple of text")
