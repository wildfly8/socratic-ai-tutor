"""Results and rejections: `decide` returns events or a `Rejection`, never raises for a business rule (Domain Modelling Rules)."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Generic, TypeVar

T = TypeVar("T")
E = TypeVar("E")


@dataclass(frozen=True)
class Ok(Generic[T]):
    value: T

    @property
    def is_ok(self) -> bool:
        return True


@dataclass(frozen=True)
class Err(Generic[E]):
    error: E

    @property
    def is_ok(self) -> bool:
        return False


Result = Ok[T] | Err[E]


@dataclass(frozen=True)
class Rejection:
    """A command a state machine refuses, with a stable code (what callers and tests match) and a detail for people.

    The detail never holds a learner's words or a guardian's contact (constitution I, VIII).
    """

    code: str
    detail: str = ""

    def __post_init__(self) -> None:
        if not self.code or not self.code.replace("_", "").replace("-", "").isalnum():
            raise ValueError("a rejection code is a short identifier")
