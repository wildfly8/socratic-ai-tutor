"""What the outcomes context offers other contexts: the only module other contexts may import from it (constitution, Dependency Rules).

`HeldOutPort` is what `001-tutoring`'s lesson assembler reads in its start transaction (specs/001-tutoring contracts/ports.md): the claims
an enrolled learner's lessons must not include or state before the delayed test, plus the taught claims during the delay window; empty for a
learner who is not enrolled (specs/008-outcomes OUT-P1). `ClaimRef` is `003-curriculum`'s: the claim of a published inquiry, which `001`
compares with a claim of its plan by inquiry id and claim id, whatever the version.

The optional `tx` is additive: a caller that holds the platform's transaction handle (`family.contracts.Tx`) passes it, so that an
implementation over PostgreSQL reads the held-out set, and takes the learner's share lock, in the start transaction itself (OUT-P1 S1). A
caller without one gets a read of its own. Nothing is ever cached by the port (`HeldOutService` reads the enrollment every time).
"""

from __future__ import annotations

from typing import Protocol

from socratic_ai_tutor.curriculum.contracts import ClaimRef
from socratic_ai_tutor.family.contracts import Tx


class HeldOutPort(Protocol):
    def held_out(self, learner_id: str, tx: Tx | None = None) -> frozenset[ClaimRef]:
        """The claims `learner_id`'s lessons must not include, plan or state; empty unless the learner is enrolled (OUT-P1)."""


HeldOut = HeldOutPort  # the name `specs/008-outcomes` section 2 uses for the same port

__all__ = ["ClaimRef", "HeldOut", "HeldOutPort"]
