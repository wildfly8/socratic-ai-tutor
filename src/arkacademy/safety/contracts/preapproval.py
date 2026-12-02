"""Pre-approval, safe-response scripts and verdict purge: what `003-curriculum`, `001-tutoring` and the deletion flow use
(specs/005-safety FR-SAF-5, FR-SAF-8, SAF-D4; contracts/guard-port.md).

```python
class Preapproval(Protocol):          # used by 003 at publication and for scripts
    def preapprove(self, text: str, approval_ref: ApprovalRef, ctx: GuardContext | None = None
                   ) -> VerdictRef | PreapprovalRefused: ...
```

A `Preapproved` verdict exists only for a text that a person approved (an approval record found by the text's own hash) and
that the output guard allows; the guard computes the hash itself and never trusts the caller's (SAF-I1).
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from typing import Protocol

from ..domain.categories import EscalationCategory, VerdictKind
from ..domain.verdict import ApprovalClaim, PreapprovalRefusal, Refused, VerdictRef
from .guard import GuardContext

ApprovalRef = ApprovalClaim  # the approval record's id and the hash the approval was for
PreapprovalRefused = Refused  # why the text is not pre-approved


class Preapproval(Protocol):
    def preapprove(
        self, text: str, approval_ref: ApprovalRef, ctx: GuardContext | None = None
    ) -> VerdictRef | PreapprovalRefused: ...


@dataclass(frozen=True)
class PreapprovedLine:
    """A pre-approved text and its verdict: what `001` speaks as a fallback without a live guard (TUT-P1)."""

    text: str
    ref: VerdictRef

    def __post_init__(self) -> None:
        if not self.text.strip():
            raise ValueError("a pre-approved line has text")
        if self.ref.kind is not VerdictKind.PREAPPROVED:
            raise ValueError("a pre-approved line carries a Preapproved verdict")


class SafeResponseSource(Protocol):
    """The safe-response script of a language, with its `Preapproved` verdict; none until a person has approved it."""

    def safe_response(self, language: str, category: EscalationCategory | None = None) -> PreapprovedLine | None: ...


class GroupSafeResponseSource(Protocol):
    """The group safe-response script of a language with its `Preapproved` verdict (SAF-D27, contracts/group-scripts.md); `None` until a
    person has approved it: the facilitator then hands back in silence and the teacher is alerted (fail closed)."""

    def group_safe_response(self, script_id: str, language: str) -> PreapprovedLine | None: ...


class VerdictPurge(Protocol):
    """Remove the input verdicts a deleted child's session events refer to (`004-family` FAM-P1)."""

    def purge_inputs(self, refs: Sequence[VerdictRef]) -> int: ...


__all__ = [
    "ApprovalRef", "GroupSafeResponseSource", "Preapproval", "PreapprovalRefusal", "PreapprovalRefused", "PreapprovedLine",
    "SafeResponseSource", "VerdictPurge",
]
