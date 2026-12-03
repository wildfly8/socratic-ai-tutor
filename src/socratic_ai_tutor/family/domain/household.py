"""`Household`: the guardians of a family and the pseudonymous profiles of their children (specs/004-family FR-FAM-1, FAM-D1).

A child profile holds a nickname, an age band and optional interests from a fixed list, and nothing else: no birth date,
surname, photo, school or location. Guardianship is the only thing that lets a person act for a child, and it is issued as
a `GuardianScope` that every later call is made under. Pure: the methods return the new household or a `Rejection`.
"""

from __future__ import annotations

from dataclasses import dataclass, replace

from socratic_ai_tutor.shared.childdata import GuardianContact, Interests, Nickname
from socratic_ai_tutor.shared.ids import require_id
from socratic_ai_tutor.shared.result import Rejection
from socratic_ai_tutor.shared.scope import GuardianScope

AGE_BANDS = frozenset({4, 5, 6})


@dataclass(frozen=True)
class Guardian:
    guardian_id: str
    channel: str  # how a notice reaches them: the name of a notification channel (SAF-Q4)
    contact: GuardianContact

    def __post_init__(self) -> None:
        require_id(self.guardian_id, "a guardian id")
        require_id(self.channel, "a channel")
        if not isinstance(self.contact, GuardianContact):
            raise ValueError("a guardian has a contact")


@dataclass(frozen=True)
class ChildProfile:
    child_id: str
    nickname: Nickname
    age_band: int
    interests: Interests

    def __post_init__(self) -> None:
        require_id(self.child_id, "a child id")
        if not isinstance(self.nickname, Nickname):
            raise ValueError("a child has a nickname")
        if isinstance(self.age_band, bool) or not isinstance(self.age_band, int):
            raise ValueError("an age band is a whole number")
        if not isinstance(self.interests, Interests):
            raise ValueError("a child has interests, possibly none")


@dataclass(frozen=True)
class Household:
    household_id: str
    guardians: tuple[Guardian, ...] = ()
    children: tuple[ChildProfile, ...] = ()

    def __post_init__(self) -> None:
        require_id(self.household_id, "a household id")
        if len({g.guardian_id for g in self.guardians}) != len(self.guardians):
            raise ValueError("a guardian is in a household once")
        if len({c.child_id for c in self.children}) != len(self.children):
            raise ValueError("a child is in a household once")

    def guardian(self, guardian_id: str) -> Guardian | None:
        return next((g for g in self.guardians if g.guardian_id == guardian_id), None)

    def child(self, child_id: str) -> ChildProfile | None:
        return next((c for c in self.children if c.child_id == child_id), None)

    def add_guardian(self, guardian: Guardian) -> Household | Rejection:
        if self.guardian(guardian.guardian_id) is not None:
            return Rejection("guardian-exists")
        return replace(self, guardians=(*self.guardians, guardian))

    def add_child(self, profile: ChildProfile, offered_interests: frozenset[str]) -> Household | Rejection:
        if not self.guardians:
            return Rejection("no-guardian")
        if self.child(profile.child_id) is not None:
            return Rejection("child-exists")
        problem = _profile_problem(profile, offered_interests)
        if problem is not None:
            return problem
        return replace(self, children=(*self.children, profile))

    def update_child(self, profile: ChildProfile, offered_interests: frozenset[str]) -> Household | Rejection:
        if self.child(profile.child_id) is None:
            return Rejection("unknown-child")
        problem = _profile_problem(profile, offered_interests)
        if problem is not None:
            return problem
        return replace(self, children=tuple(profile if c.child_id == profile.child_id else c for c in self.children))

    def remove_child(self, child_id: str) -> Household | Rejection:
        if self.child(child_id) is None:
            return Rejection("unknown-child")
        return replace(self, children=tuple(c for c in self.children if c.child_id != child_id))

    def scope_of(self, guardian_id: str) -> GuardianScope | Rejection:
        """Every guardian of a household acts for every child of it."""
        if self.guardian(guardian_id) is None:
            return Rejection("unknown-guardian")
        return GuardianScope(guardian_id, frozenset(c.child_id for c in self.children))


def _profile_problem(profile: ChildProfile, offered_interests: frozenset[str]) -> Rejection | None:
    if profile.age_band not in AGE_BANDS:
        return Rejection("age-band-not-supported")
    if not set(profile.interests.reveal()) <= offered_interests:
        return Rejection("interest-not-offered")
    return None
