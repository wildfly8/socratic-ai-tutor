"""The assessed unit of the pilot: a claim of a published inquiry, and the item sets A, B and C (specs/008-outcomes FR-OUT-3, FR-OUT-4,
OUT-D2, OUT-D33; data-model.md section 0).

A claim is a claim of an inquiry that the protocol pins at a version (`ClaimPin`, with `InquiryPin`: the same values as `003-curriculum`'s
`ClaimRef` and `InquiryRef`, which the application converts at the edge, `application/refs.py`: this package imports only the standard
library and the shared kernel). Two pins name the same claim when their inquiry id and claim id are equal, whatever the version
(`ClaimKey`). The pilot's design is two sets of assessed claims of one size, A
and B, each learner being taught one and held out the other (`taught`, `held_out`), and a third set C of inquiries that are taught and
never assessed, the only content of a session in the delay window. The sets are disjoint in claims and in inquiries: an inquiry that
holds an assessed claim is taught or held out as a whole, so no inquiry may hold claims of both A and B, and an inquiry of C holds none.

Every assessed claim carries the concealed terms that `003` published for it, frozen with the protocol's lock: they are what the held-out
confinement of `001` hides and what the leak check of a question's stem looks for, and a claim with no concealed term cannot be confined,
so a set that has one is refused (OUT-D28, OUT-Q20).
"""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass

from socratic_ai_tutor.shared.ids import require_id
from socratic_ai_tutor.shared.lexicon import TermSpec

ARMS = ("A", "B")  # the arm is the set that the learner is taught; the other is held out


@dataclass(frozen=True)
class InquiryPin:
    """A published inquiry at a version, as the protocol pins it (the values of `003`'s `InquiryRef`): `content_hash` is `sha256:` and 64
    hexadecimal digits, as `003` publishes it, so that a protocol names the exact text that was assessed, not "the latest"."""

    inquiry_id: str
    version: int
    content_hash: str


@dataclass(frozen=True)
class ClaimPin:
    """A claim of a pinned inquiry (the values of `003`'s `ClaimRef`)."""

    inquiry: InquiryPin
    claim_id: str


@dataclass(frozen=True, order=True)
class ClaimKey:
    """The identity of a claim for confinement and exposure: the inquiry id and the claim id, whatever the version."""

    inquiry_id: str
    claim_id: str

    @staticmethod
    def of(ref: ClaimPin) -> ClaimKey:
        return ClaimKey(ref.inquiry.inquiry_id, ref.claim_id)

    @property
    def label(self) -> str:
        """The claim as a snapshot row and the exposure ledger's table name it."""
        return f"{self.inquiry_id}/{self.claim_id}"

    @staticmethod
    def parse(label: str) -> ClaimKey:
        """The claim a `label` names; a text that is not `<inquiry id>/<claim id>` is refused."""
        inquiry_id, separator, claim_id = label.partition("/")
        if not separator:
            raise ValueError("a claim label is an inquiry id and a claim id")
        return ClaimKey(require_id(inquiry_id, "an inquiry id"), require_id(claim_id, "a claim id"))


def claim_keys(refs: Iterable[ClaimPin]) -> frozenset[ClaimKey]:
    return frozenset(ClaimKey.of(ref) for ref in refs)


@dataclass(frozen=True)
class QuestionsPerClaim:
    """How many questions of each format a learner is asked about every assessed claim at every test (the draft: 2 `choice`, 1 `explain`).
    The primary endpoint reads the `choice` questions, so at least one is asked per claim."""

    choice: int = 2
    explain: int = 1


@dataclass(frozen=True)
class AssessedClaim:
    """A claim of set A or B with the concealed terms of `003`, as they were when the protocol was locked."""

    ref: ClaimPin
    concealed: tuple[TermSpec, ...] = ()

    def __post_init__(self) -> None:
        object.__setattr__(self, "concealed", tuple(self.concealed))

    @property
    def key(self) -> ClaimKey:
        return ClaimKey.of(self.ref)


@dataclass(frozen=True)
class ItemSets:
    """A and B: assessed claims; C: inquiries taught and never assessed. All pinned: the protocol names versions, not "the latest"."""

    a: tuple[AssessedClaim, ...] = ()
    b: tuple[AssessedClaim, ...] = ()
    c: tuple[InquiryPin, ...] = ()

    def __post_init__(self) -> None:
        for name in ("a", "b", "c"):
            object.__setattr__(self, name, tuple(getattr(self, name)))

    def taught(self, arm: str) -> tuple[AssessedClaim, ...]:
        return self.a if arm == "A" else self.b

    def held_out(self, arm: str) -> tuple[AssessedClaim, ...]:
        return self.b if arm == "A" else self.a

    def assessed(self) -> tuple[AssessedClaim, ...]:
        return (*self.a, *self.b)

    def pinned(self) -> tuple[InquiryPin, ...]:
        """The inquiries of A, then of B, then C, each once, in the order they first appear: what the assessment port is asked for."""
        seen: dict[InquiryPin, None] = {}
        for ref in (*(claim.ref.inquiry for claim in self.assessed()), *self.c):
            seen.setdefault(ref)
        return tuple(seen)

    def problems(self) -> tuple[str, ...]:
        """Why these sets cannot be locked, as stable codes: empty or unequal sets, a claim in two places, an inquiry in two sets or
        pinned at two versions, and a claim with no concealed term to confine it by."""
        problems: list[str] = []
        if not self.a or not self.b:
            problems.append("empty_set")
        elif len(self.a) != len(self.b):
            problems.append("unequal_sets")
        keys = [claim.key for claim in self.assessed()]
        if len(set(keys)) != len(keys):
            problems.append("overlapping_claims")
        in_a = {claim.key.inquiry_id for claim in self.a}
        in_b = {claim.key.inquiry_id for claim in self.b}
        if in_a & in_b:
            problems.append("inquiry_in_both_sets")
        in_c = [ref.inquiry_id for ref in self.c]
        if len(set(in_c)) != len(in_c):
            problems.append("repeated_inquiry")
        if set(in_c) & (in_a | in_b):
            problems.append("assessed_inquiry_in_c")
        pinned: dict[str, InquiryPin] = {}
        for ref in (*(claim.ref.inquiry for claim in self.assessed()), *self.c):
            if pinned.setdefault(ref.inquiry_id, ref) != ref:
                problems.append("inquiry_pinned_twice")
                break
        if any(not claim.concealed for claim in self.assessed()):
            problems.append("no_concealed_term")
        return tuple(problems)
