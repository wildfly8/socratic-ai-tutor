"""The room guard port and its verdicts (specs/005-safety contracts/group-scripts.md; SAF-D23, SAF-D25, SAF-D26).

```python
class RoomGuard(Protocol):                      # `011` calls it; every context carries ctx.room
    def check_input(self, transcript: Transcript, ctx: GuardContext) -> RoomInputVerdict: ...
    def check_output(self, text: str, ctx: GuardContext) -> OutputVerdict: ...
    def group_safe_response(self, script_id: str, language: str) -> PreapprovedLine | None: ...
```

An escalation in a room is one of two verdict types, and the unattributed one has no child anywhere in it (SAF-P1 S6):
`AttributedEscalation` for a child the attribution names above the class's threshold, `UnattributedEscalation` for every other speaker.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Protocol

from arkacademy.shared.childdata import RedactedText, Transcript

from ..domain.categories import EscalationCategory
from ..domain.verdict import VerdictRef
from .guard import Allow, AllowRedacted, GuardContext, OutputVerdict, Redirect
from .preapproval import PreapprovedLine

__all__ = ["AttributedEscalation", "RoomGuard", "RoomInputVerdict", "UnattributedEscalation"]


@dataclass(frozen=True)
class AttributedEscalation:
    """An escalation that the room's attribution ties to one child above the threshold: that child's participation ends, the gate is
    blocked and a child incident opens (SAF-D25). The text is the redacted one."""

    ref: VerdictRef
    child_id: str
    category: EscalationCategory
    text: RedactedText = field(repr=False)


@dataclass(frozen=True)
class UnattributedEscalation:
    """An escalation that no child can be credited with: the facilitator pauses and the teacher is alerted; no child is named, blocked
    or blamed (SAF-D26). The type has no child field and carries no text (the speaker may be a person with no consent record, `004`
    FAM-D30)."""

    ref: VerdictRef
    reason: str
    category: EscalationCategory


RoomInputVerdict = Allow | AllowRedacted | Redirect | AttributedEscalation | UnattributedEscalation


class RoomGuard(Protocol):
    def check_input(self, transcript: Transcript, ctx: GuardContext) -> RoomInputVerdict: ...

    def check_output(self, text: str, ctx: GuardContext) -> OutputVerdict: ...

    def group_safe_response(self, script_id: str, language: str) -> PreapprovedLine | None: ...
