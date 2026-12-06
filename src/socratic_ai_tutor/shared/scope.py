"""Scopes: whose data a repository call may touch (`009-platform` PLT-P2, `004-family` guardianship).

Every learner-data repository method takes one; the learner id of a row comes from the scope, never from input. A guardian
has a `GuardianScope`; to act on one learner, `GuardianScope.learner` narrows it, and refuses a learner who is not theirs.
"""

from __future__ import annotations

from dataclasses import dataclass

from .ids import GuardianId, LearnerId, require_id


class ScopeError(Exception):
    """A request for data outside the scope it was made under."""


@dataclass(frozen=True)
class LearnerScope:
    learner_id: LearnerId

    def __post_init__(self) -> None:
        require_id(self.learner_id, "a learner id")


@dataclass(frozen=True)
class GuardianScope:
    guardian_id: GuardianId
    learner_ids: frozenset[LearnerId]

    def __post_init__(self) -> None:
        require_id(self.guardian_id, "a guardian id")
        if not isinstance(self.learner_ids, frozenset):
            raise ValueError("learner_ids is a frozenset")
        for learner_id in self.learner_ids:
            require_id(learner_id, "a learner id")

    def covers(self, learner_id: str) -> bool:
        return learner_id in self.learner_ids

    def learner(self, learner_id: str) -> LearnerScope:
        if not self.covers(learner_id):
            raise ScopeError("the learner is not in this guardian's scope")
        return LearnerScope(LearnerId(learner_id))
