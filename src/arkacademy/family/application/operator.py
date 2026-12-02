"""The teacher as a class operator, and what an operator may not do (specs/004-family FAM-D31, FR-FAM-15; FAM-2026-12-02).

A teacher (Ark Academy staff) runs a class through `011-facilitation`'s teacher console under an operator account that belongs to
no household. Their scope is `OperatorScope` (the account) and `ClassScope` (one class of one operator), never a child's or a
household's: a repository of child records refuses both (`shared.scope.require_child_scope`), the transaction of this context refuses
both (`Database.begin`), and no function of this context takes one. This module holds what the operator has instead:

- `OperatorAuthenticator`, the port that turns what an operator presented into an `OperatorScope` (or nothing), and a development fake.
  How a teacher is known and signs in (Ark's own staff records behind an anti-corruption layer, or accounts of this product) is the
  owner's and counsel's (FAM-Q14); a production profile refuses the fake.
- `operator_may`: the console commands an operator may issue (they pause, skip, take over and end a class and remove a child from it)
  and, by default, nothing else. Granting, updating or revoking consent, acknowledging a safety block, starting a lesson and every
  read of a household, a guardian's contact, consent evidence, the ledger or progress are refused (default deny).

Pure: the standard library and `shared`; it imports no repository, no service and no household type, which a test asserts.
"""

from __future__ import annotations

from collections.abc import Mapping
from types import MappingProxyType
from typing import Protocol

from arkacademy.shared.ids import OperatorId
from arkacademy.shared.scope import OperatorScope

# What FAM-D31 lets an operator do to a class (the commands are `011`'s; this is the list this context stands behind).
OPERATOR_MAY = frozenset({"pause", "skip", "take-over", "end-class", "remove-child"})
# What an operator may not do, named so that a test and a reader can see the refusal and not only the absence.
OPERATOR_MAY_NOT = frozenset({
    "grant-consent", "update-consent", "revoke-consent", "request-deletion", "acknowledge-safety", "start-lesson",
    "set-limit", "read-household", "read-guardian-contact", "read-consent-evidence", "read-ledger", "read-progress",
})


def operator_may(action: str) -> bool:
    """Whether the operator account may issue `action`: only the listed class commands; anything else, known or not, is refused."""
    return action in OPERATOR_MAY


class OperatorAuthenticator(Protocol):
    """Turns what an operator presented (a credential the owner's sign-in produced, FAM-Q14) into their scope, or `None`."""

    def authenticate(self, credential: str) -> OperatorScope | None: ...


class FakeOperatorAuthenticator:
    """The development and test authenticator: a fixed table of credentials to operator ids. A production profile refuses it
    (`development_only`), as the parent portal refuses its own fake (FAM-D20)."""

    development_only = True  # the portal's own marker: a production profile refuses an authenticator that has it (FAM-D20)

    def __init__(self, known: Mapping[str, str]) -> None:
        self._known = MappingProxyType(dict(known))

    def authenticate(self, credential: str) -> OperatorScope | None:
        operator_id = self._known.get(credential)
        return None if operator_id is None else OperatorScope(OperatorId(operator_id))
