"""The commands of an inquiry session (specs/001-tutoring data-model.md §4).

Every command carries `cmd_id` (derived by the application from the input that caused it, TUT-D3), `epoch` (the lease number of
the connection that issues it) and `now` (the application passes `max(clock, last_now)`, so a regression never happens in
practice). A command is a value: it refuses what cannot be read at all (a field of the wrong type) when it is made, and
`decide` refuses everything else by returning a `Rejection`, so `decide` never raises for a command it is given.
Anything a guard needs from outside the aggregate arrives as a field: the verdict, the policies that were revoked, the gap, the
label and the band of a contribution.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime

from socratic_ai_tutor.shared.ids import require_id
from socratic_ai_tutor.shared.learnerdata import RedactedText

from .events import MoveMeta, ResponseMeta, require_count, require_utc
from .plan import SessionPlan
from .values import Band, EndReason, Label, MoveType, PauseReason, VerdictRef


@dataclass(frozen=True)
class Command:
    cmd_id: str
    epoch: int
    now: datetime

    def __post_init__(self) -> None:
        require_id(self.cmd_id, "a command id")
        require_count(self.epoch, "an epoch", 1)
        require_utc(self.now, "a command's time")


@dataclass(frozen=True)
class StartSession(Command):
    """A session starts on `plan` (assembled from the published inquiries it names as sources), under the consent epoch the learner
    gate granted it (`GateGrant.consent_epoch`, `004-family`): the session keeps it as `epochAtStart`, and every commit is checked
    against it."""

    session_id: str
    learner_id: str
    plan: SessionPlan = field(repr=False)
    consent_epoch_at_start: int

    def __post_init__(self) -> None:
        Command.__post_init__(self)
        require_id(self.session_id, "a session id")
        require_id(self.learner_id, "a learner id")
        if not isinstance(self.plan, SessionPlan):
            raise ValueError("a session starts on a plan")
        require_count(self.consent_epoch_at_start, "a consent epoch")


@dataclass(frozen=True)
class RecordResponse(Command):
    """The learner's contribution to the prompt `pid`: its redacted words (none exactly when the label is `Silence`; a Stop control
    carries the text of the control itself), the `label` and the `band` the application's classifier and recognizer gave. What the
    words say against the open question is read by `decide` (data-model §5a), never given."""

    pid: str
    text: RedactedText | None = field(repr=False)
    label: Label
    band: Band
    meta: ResponseMeta = field(default_factory=ResponseMeta)

    def __post_init__(self) -> None:
        Command.__post_init__(self)
        require_id(self.pid, "a prompt id")
        if self.text is not None and not isinstance(self.text, RedactedText):
            raise ValueError("the learner's words are redacted text")
        if not isinstance(self.label, Label) or not isinstance(self.band, Band):
            raise ValueError("a response has a label and a band")
        if not isinstance(self.meta, ResponseMeta):
            raise ValueError("response meta is ResponseMeta")


@dataclass(frozen=True)
class CommitMove(Command):
    """The tutor's move `move`, in `text`, with the output guard's `verdict` (none: a draft nobody judged). `revoked_policies`
    are the guard policy versions `005-safety` has revoked, as the application read them when it built the command. The level,
    the counters and the misconception of the move are derived from the state, not given."""

    move: MoveType
    text: str = field(repr=False)
    verdict: VerdictRef | None
    revoked_policies: frozenset[str] = frozenset()
    meta: MoveMeta = field(default_factory=MoveMeta)

    def __post_init__(self) -> None:
        Command.__post_init__(self)
        if not isinstance(self.move, MoveType) or not isinstance(self.text, str) or not self.text.strip():
            raise ValueError("a move has a type and a text")
        if self.verdict is not None and not isinstance(self.verdict, VerdictRef):
            raise ValueError("a verdict is a VerdictRef")
        object.__setattr__(self, "revoked_policies", frozenset(self.revoked_policies))
        if not all(isinstance(version, str) for version in self.revoked_policies) or not isinstance(self.meta, MoveMeta):
            raise ValueError("revoked policies are policy versions")


@dataclass(frozen=True)
class PauseSession(Command):
    reason: PauseReason

    def __post_init__(self) -> None:
        Command.__post_init__(self)
        if not isinstance(self.reason, PauseReason):
            raise ValueError("a pause has a reason")


@dataclass(frozen=True)
class ResumeSession(Command):
    """A connection takes the session over: `epoch` must be the epoch in force plus one, and `gap_s` is the seconds since the
    learner last took part (the application measures it); a longer gap than the plan's discards a pending contribution."""

    connection_id: str
    gap_s: int

    def __post_init__(self) -> None:
        Command.__post_init__(self)
        require_id(self.connection_id, "a connection id")
        require_count(self.gap_s, "a gap")


@dataclass(frozen=True)
class EndSession(Command):
    reason: EndReason

    def __post_init__(self) -> None:
        Command.__post_init__(self)
        if not isinstance(self.reason, EndReason):
            raise ValueError("an end has a reason")


COMMANDS = (StartSession, RecordResponse, CommitMove, PauseSession, ResumeSession, EndSession)
