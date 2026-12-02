"""The owner's word: the explicit command value that every owner-only transition requires (AGENTS.md; specs/008-outcomes).

Anything that reaches real children or families runs only on the owner's word: a pilot enrollment, locking the protocol, an
offer to families, an acceptance decision. This context builds the state machines, guards and records for those transitions and
nothing that performs them: each guard here requires an `OwnerWord` for its own action, and **no production module constructs
one**. A test constructs it; the owner's console (not built, and not in this repository's scope) will. A scan in
`tests/unit/outcomes/test_owner_only.py` fails the build if a module of `src/arkacademy/outcomes` other than this one calls
`OwnerWord(...)`, or if the package gains an entry point, a scheduler or a client that could send something.

An `OwnerWord` names what was authorised and where the owner said it (`reference`: an identifier of the message, never its text),
and the time. The guard's event keeps the reference, so the record shows what each transition rests on.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta
from enum import Enum

from arkacademy.shared.ids import require_id


class OwnerAction(Enum):
    LOCK_PROTOCOL = "lock_protocol"  # OUT-I1: the protocol is locked before the first enrollment
    ENROLL = "enroll"  # FR-OUT-2, FR-OUT-3: a child enters the pilot
    RECORD_OFFER = "record_offer"  # FR-OUT-12, OUT-D12: Ark Academy's paid continuation offer was made
    IMPORT_ACCEPTANCE = "import_acceptance"  # SC-OUT-11: an acceptance in Ark Academy's billing record is counted
    ISSUE_DECISION = "issue_decision"  # OUT-I5: the acceptance decision
    LOCK_CLASS_PROTOCOL = "lock_class_protocol"  # OUT-I1 for the class pilot (OUT-D30, FR-OUT-17): locked before any class is entered
    ENROLL_CLASS = "enroll_class"  # OUT-I3 for the class pilot: a class enters the locked list (a record; reaches no family or teacher)


@dataclass(frozen=True)
class OwnerWord:
    action: OwnerAction
    reference: str
    given_at: datetime

    def __post_init__(self) -> None:
        if not isinstance(self.action, OwnerAction):
            raise ValueError("the owner's word names an action")
        require_id(self.reference, "the reference of the owner's word")
        if not isinstance(self.given_at, datetime) or self.given_at.utcoffset() != timedelta(0):
            raise ValueError("the owner's word is given at a UTC time")


def reference_for(word: object, action: OwnerAction) -> str | None:
    """The reference of `word` when it is the owner's word for `action`; none for anything else, a missing word included."""
    if isinstance(word, OwnerWord) and word.action is action:
        return word.reference
    return None
