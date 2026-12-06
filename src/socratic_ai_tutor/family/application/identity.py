"""Under whom a transaction runs (specs/004-family FAM-D18; 009-platform PLT-P2 S2, A3, PLT-D17).

Every transaction of this context runs as a database role and in a scope. The role is the application's unless the job works
across learners (`socratic_ai_tutor_purge`, `socratic_ai_tutor_notifier`: the platform's roles, `009-platform`
`domain/roles.py`); a cross-learner role only reads, so every write is made in the scope of one learner (a `LearnerScope`) or one
guardian (a `GuardianScope`) and the database lets a scope see and change only its own learner's rows or its own household's. The
scope comes from the scope object, never from a row or a payload: `learner_scope` builds it from a learner id the caller already
holds and answers `None` for an id no learner can have, which is a transaction with no scope and so one that sees nothing.

Pure: the standard library and `shared.scope`.
"""

from __future__ import annotations

from socratic_ai_tutor.shared.ids import GuardianId, LearnerId
from socratic_ai_tutor.shared.scope import GuardianScope, LearnerScope

APP_ROLE = "socratic_ai_tutor_app"  # the default: every request runs under one learner's or one guardian's scope
PURGE_ROLE = "socratic_ai_tutor_purge"  # reads the purge jobs that are due (FAM-D10)
NOTIFIER_ROLE = "socratic_ai_tutor_notifier"  # reads households and gates to reach a household's guardians (SAF-P1, FR-FAM-8)
ROLES = frozenset({APP_ROLE, PURGE_ROLE, NOTIFIER_ROLE})


def learner_scope(learner_id: str) -> LearnerScope | None:
    """The scope of a transaction about one learner; `None` when `learner_id` is no learner id, which sees nothing."""
    try:
        return LearnerScope(LearnerId(learner_id))
    except ValueError:
        return None


def sign_in_scope(guardian_id: str) -> GuardianScope | None:
    """The scope a guardian's transaction has before the household is read: their own id and no learners yet (the household
    names them). `None` for an id no guardian can have."""
    try:
        return GuardianScope(GuardianId(guardian_id), frozenset())
    except ValueError:
        return None
