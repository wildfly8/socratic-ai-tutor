"""What a use case answers when it will not do what it was asked: a stable code, never a learner's words or a guardian's contact."""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class Refused:
    code: str
    detail: str = ""
