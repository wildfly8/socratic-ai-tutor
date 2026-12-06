"""Pre-approval, the safe response and verdict purge: what `003-curriculum`, `001-tutoring` and the deletion flow use
(specs/005-safety FR-SAF-5, FR-SAF-8, FR-SAF-9, SAF-D4, SAF-D34; contracts/guard-port.md).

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

from ..domain.categories import Audience, EscalationCategory, VerdictKind
from ..domain.verdict import ApprovalClaim, PreapprovalRefusal, Refused, VerdictRef
from .guard import GuardContext

ApprovalRef = ApprovalClaim  # the approval record's id and the hash the approval was for
PreapprovalRefused = Refused  # why the text is not pre-approved


class Preapproval(Protocol):
    def preapprove(
        self, text: str, approval_ref: ApprovalRef, ctx: GuardContext | None = None
    ) -> VerdictRef | PreapprovalRefused: ...


@dataclass(frozen=True)
class Resource:
    """A crisis line or service that a safe response names, as the talk screen shows it beside the text (SAF-D34)."""

    name: str
    how_to_reach: str
    region: str

    def __post_init__(self) -> None:
        if not all(isinstance(v, str) and v.strip() for v in (self.name, self.how_to_reach, self.region)):
            raise ValueError("a resource has a name, a way to reach it and a region")


@dataclass(frozen=True)
class PreapprovedLine:
    """A pre-approved text, its verdict and the resources it names: what `001` speaks as a fallback without a live guard
    (TUT-P1) and what it shows after an escalation. The resources are part of the text: a changed one is another text."""

    text: str
    ref: VerdictRef
    resources: tuple[Resource, ...] = ()

    def __post_init__(self) -> None:
        if not self.text.strip():
            raise ValueError("a pre-approved line has text")
        if self.ref.kind is not VerdictKind.PREAPPROVED:
            raise ValueError("a pre-approved line carries a Preapproved verdict")
        if not isinstance(self.resources, tuple) or not all(isinstance(r, Resource) for r in self.resources):
            raise ValueError("resources are a tuple of resources")


class SafeResponseSource(Protocol):
    """The safe response for an audience and the learner's declared jurisdiction, with its `Preapproved` verdict and its
    resources. The lookup is fixed (SAF-D34): the exact entry, else the audience's entry for no jurisdiction (which names no
    number), else the audience's general line, else `None`; a resource past its review date is not offered; none until a
    person has approved a text. A missing audience is read as `minor`."""

    def safe_response(
        self, audience: Audience | None, jurisdiction: str | None, category: EscalationCategory | None = None
    ) -> PreapprovedLine | None: ...


class VerdictPurge(Protocol):
    """Remove the input verdicts a deleted learner's session events refer to (`004-family` FAM-P1)."""

    def purge_inputs(self, refs: Sequence[VerdictRef]) -> int: ...


__all__ = [
    "ApprovalRef", "Preapproval", "PreapprovalRefusal", "PreapprovalRefused", "PreapprovedLine", "Resource",
    "SafeResponseSource", "VerdictPurge",
]
