"""The published reads of the guard policy that `001-tutoring` needs (specs/005-safety contracts/guard-port.md; SAF-D31, T091; `001`
TUT-D25).

```python
class RevokedPolicies(Protocol):
    def revoked(self) -> frozenset[str]: ...                         # the guard policy versions revoked as of now; raises when it cannot
    be read

class FallbackVerdicts(Protocol):
    def verdict_for(self, verdict_ref: str, text: str) -> VerdictRef | None: ...   # a curriculum fallback's `Preapproved` verdict, or none
```

`revoked()` only grows (SAF-I1 (d1)); a version in it is one whose `Allow` and `Preapproved` verdicts a commit must not accept and a
speech must not
say. It **raises** `StoreError` when the store is away: a reader that cannot tell must stop the commit, never read an empty set.
`verdict_for` gives
the verdict that the curriculum's `verdict_ref` names only if it is a `Preapproved` output verdict bound to this very text and made under
a version that is
not revoked; every other case, and a store that is away, is `None` (the fallback is not approved). Both are consumed by `001`'s ports of
the same names.
"""

from __future__ import annotations

from typing import Protocol

from ..domain.verdict import VerdictRef


class RevokedPolicies(Protocol):
    def revoked(self) -> frozenset[str]:
        """The guard policy versions that have been revoked, as of now."""


class FallbackVerdicts(Protocol):
    def verdict_for(self, verdict_ref: str, text: str) -> VerdictRef | None:
        """The `Preapproved` verdict that a curriculum fallback's reference names, bound to `text`; none when it is not one."""


__all__ = ["FallbackVerdicts", "RevokedPolicies"]
