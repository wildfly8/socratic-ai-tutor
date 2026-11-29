"""The licence table: which sources this product may use, and for what (specs/003-curriculum CUR-D9, FR-CUR-8).

Fixed and versioned with the code (invariants.md S4): Ark Academy's proprietary licence and the product's own content admit
commercial use; MIT Day of AI's CC BY-NC-SA 4.0 (noncommercial) admits it only with a recorded written agreement; a licence
that is not in the table admits nothing, and neither does a use that is not in it.
"""

from __future__ import annotations

COMMERCIAL = "commercial"
NONCOMMERCIAL = "noncommercial"
OWNED = frozenset({"ark-proprietary", "in-house"})
CC_BY_NC_SA = "CC-BY-NC-SA-4.0"


def admits(licence: str, agreement_ref: str | None, use: str) -> bool:
    """Whether `licence`, with the reference of a recorded written agreement if there is one, admits `use`."""
    if use not in (COMMERCIAL, NONCOMMERCIAL):
        return False
    if licence in OWNED:
        return True
    if licence == CC_BY_NC_SA:
        return use == NONCOMMERCIAL or bool(agreement_ref)
    return False
