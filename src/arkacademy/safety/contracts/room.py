"""The guard in a class room (specs/005-safety contracts/group-scripts.md; SAF-D23, SAF-D25, SAF-D26, FR-SAF-9).

`RoomGuardContext` is what the room adds to a `GuardContext` (`GuardContext.room`): who said it (`Known` or `Unattributed`, `006`'s
shape), the permits of every child the track may carry (the classifier runs only if all of them permit it, `004` FAM-P2 S6, FAM-D32),
the words the room's text must not contain and the one nickname it may.
"""

from __future__ import annotations

from dataclasses import dataclass, field

from arkacademy.family.contracts import ProcessorEntry, ProcessorPermit

from ..domain.room import Attribution, Known, Unattributed, effective

__all__ = ["AllPermits", "Attribution", "Known", "RoomGuardContext", "Unattributed"]


class AllPermits:
    """`permits_all`: a transfer of a room's track is permitted only if every child it may carry permits it. No permit at all (a
    track that may carry a guest's voice, or whose speakers are not known) permits nothing: it fails closed."""

    def __init__(self, permits: tuple[ProcessorPermit, ...]) -> None:
        self._permits = tuple(permits)

    def permits(self, entry: ProcessorEntry) -> bool:
        return bool(self._permits) and all(permit.permits(entry) for permit in self._permits)


@dataclass(frozen=True)
class RoomGuardContext:
    attribution: Attribution
    permits: tuple[ProcessorPermit, ...] = field(default=(), repr=False, compare=False)  # one per child the track may carry
    forbidden_terms: frozenset[str] = field(default=frozenset(), repr=False)  # held-out words of the roster, canaries of records
    named_child: str | None = field(default=None, repr=False)  # the one nickname the text may contain: the child invited
    roster_nicknames: frozenset[str] = field(default=frozenset(), repr=False)  # every nickname of the room: none but the invited
    tau: float | None = None  # the class's threshold: a `Known` below it is unattributed (VOX-I4)
    slots_allowed: bool = False  # set only to pre-approve a facilitation template (`003`): its slots are filled before it is spoken

    def __post_init__(self) -> None:
        if not isinstance(self.attribution, (Known, Unattributed)):
            raise ValueError("an attribution is Known or Unattributed")
        if not isinstance(self.permits, tuple):
            raise ValueError("permits are a tuple, one per child the track may carry")
        for name in ("forbidden_terms", "roster_nicknames"):
            terms = getattr(self, name)
            if not isinstance(terms, frozenset) or not all(isinstance(term, str) for term in terms):
                raise ValueError(f"{name} is a frozenset of text")
        if self.named_child is not None and not isinstance(self.named_child, str):
            raise ValueError("the named child is a nickname")
        if not isinstance(self.slots_allowed, bool):
            raise ValueError("slots_allowed is a boolean")
        if self.tau is not None and (isinstance(self.tau, bool) or not isinstance(self.tau, (int, float)) or not 0 < self.tau <= 1):
            raise ValueError("a threshold lies in (0, 1]")

    @property
    def permit(self) -> ProcessorPermit | None:
        """The one permit a classifier call carries: every possible speaker's, or none."""
        return AllPermits(self.permits) if self.permits else None

    @property
    def speaker(self) -> Attribution:
        """The attribution a flag may rest on (the class's threshold applied again)."""
        return effective(self.attribution, self.tau)
