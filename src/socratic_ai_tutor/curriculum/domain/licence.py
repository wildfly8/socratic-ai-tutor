"""The licence table: which sources this product may use, and for what (specs/003-curriculum FR-CUR-8).

Fixed and versioned with the code (invariants.md S4): the product's own content admits commercial and noncommercial use; a licence
that is not in the table admits nothing, and neither does a use that is not in it.
"""

from __future__ import annotations

COMMERCIAL = "commercial"
NONCOMMERCIAL = "noncommercial"
OWNED = frozenset({"in-house"})


def admits(licence: str, use: str) -> bool:
    """Whether `licence` admits `use`."""
    if use not in (COMMERCIAL, NONCOMMERCIAL):
        return False
    return licence in OWNED
