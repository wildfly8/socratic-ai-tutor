"""`AssessmentSession`: a feedback-free test of the assessed claims (specs/008-outcomes FR-OUT-4, OUT-D2, OUT-D33; invariants OUT-I2 and
OUT-I4). The code still says `learner_id` where the learner's id is meant.

An assessment is a scripted conversation that measures without teaching. Its items are the assessment questions of `003-curriculum` about
the claims of the item sets, in two formats: `choice` (a stem and options, exactly one of which holds) and `explain` (a stem the learner
answers in their own words). Its envelope offers four moves and nothing else (`Prompted`, `Repeated`, `Acknowledged`, `Ended`); a
learner's answer is recorded as a response, not as a move. The sequence is fixed:

    Prompt(i) [Repeat(i)]  response(i)  Acknowledge(i)  Prompt(i+1) ...  End

The acknowledgement after item `i` is `ACKS[i mod |ACKS|]`, a function of the index alone, so it cannot tell the learner whether the
answer was right (OUT-I2 (b), S2: `ack_text` takes an `int` and nothing else). Items are prompted in their locked order, each once
and repeated at most once, and the session ends only when every item has a response, an answer, `Refused` or `NoResponse`
(S1). The stem of a question never states a concealed term of the claim it is about (`stem_leaks`, the term matcher of the shared
kernel, (d)); its options may, as a published `choice` question's do (CUR-D6). A learner may stop at any time: `Withdraw` ends the
session as withdrawn, an incomplete test, which is not an `End` and is never scored.

A response carries its score, an exact fraction in [0, 1]: 0 or 1 for a `choice` answer (the option that holds), and for an `explain`
answer the share of the claim's rubric elements that the deterministic matcher found in the words, with the elements it found and the
grade of the hearing (`confident` or `doubtful`: a doubtful answer goes to a blind reviewer).

The items of a *delayed* session are prompted only when the claim's last exposure is seven days old, judged on the exposure index
that the caller read in the prompt's own transaction (OUT-I4): `Prompt` carries it, and without it a delayed item is refused.

Event-sourced like the other aggregates: `decide` returns events, none for a repeat, or a `Rejection`; `evolve` applies one.
The learner's words (`transcript`) are learner data (`shared.learnerdata`): hidden in every `repr`, never in an error.
"""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass, replace
from datetime import datetime, timedelta
from enum import Enum
from fractions import Fraction

from socratic_ai_tutor.shared.ids import require_id
from socratic_ai_tutor.shared.learnerdata import RedactedText
from socratic_ai_tutor.shared.lexicon import TermSpec, states
from socratic_ai_tutor.shared.result import Rejection

from .canonical import digest, sha256_hex
from .claims import ClaimKey, ClaimPin
from .exposure import Exposure
from .schedule import AssessmentKind

# The neutral acknowledgements. Draft wording: lines the learner hears need a pre-approval verdict of `005-safety` before use
# (TUT-P1); none praises, corrects or hints (a unit test pins that).
ACKS = ("Thank you.", "Okay, thank you.", "Thanks.", "Got it, thank you.")
MIN_OPTIONS = 2  # a `choice` question has at least two options, exactly one of which holds (CUR-D6)


def ack_text(index: int) -> str:
    """OUT-I2 S2: the acknowledgement after item `index`, a function of the index alone."""
    return ACKS[index % len(ACKS)]


class Format(Enum):
    CHOICE = "choice"  # a stem and options, exactly one of which holds: scored 0 or 1, no grader
    EXPLAIN = "explain"  # a stem answered in the learner's own words: scored by the rubric's share found


class Outcome(Enum):
    ANSWERED = "answered"
    REFUSED = "refused"
    NO_RESPONSE = "no_response"


class Grade(Enum):
    """How the learner's words were heard (`001` TUT-D7, band Low is doubtful): doubtful answers go to a blind reviewer."""

    CONFIDENT = "confident"
    DOUBTFUL = "doubtful"


@dataclass(frozen=True)
class Option:
    """An option of a `choice` question: the learner is shown the text only."""

    option_id: str
    text: str
    correct: bool


@dataclass(frozen=True)
class Element:
    """A rubric element of an `explain` question: covered when the learner's words state one of the `accepts` specs."""

    element_id: str
    accepts: tuple[TermSpec, ...]

    def __post_init__(self) -> None:
        object.__setattr__(self, "accepts", tuple(self.accepts))


@dataclass(frozen=True)
class Item:
    """One probe: the assessment question of `003` about one claim. `concealed` are the claim's concealed terms, for the leak check of
    the stem; a `choice` item has options, an `explain` item the rubric of its claim."""

    question_id: str
    claim: ClaimPin
    format: Format
    prompt: str
    options: tuple[Option, ...] = ()
    rubric: tuple[Element, ...] = ()
    concealed: tuple[TermSpec, ...] = ()

    def __post_init__(self) -> None:
        for name in ("options", "rubric", "concealed"):
            object.__setattr__(self, name, tuple(getattr(self, name)))

    @property
    def claim_key(self) -> ClaimKey:
        return ClaimKey.of(self.claim)

    def problems(self) -> tuple[str, ...]:
        found = []
        if not self.prompt.strip():
            found.append("prompt_empty")
        if self.format is Format.CHOICE:
            ids = [option.option_id for option in self.options]
            holding = sum(1 for option in self.options if option.correct)
            if len(ids) < MIN_OPTIONS or len(set(ids)) != len(ids) or holding != 1 or self.rubric:
                found.append("choice_options")
        else:
            ids = [element.element_id for element in self.rubric]
            if not ids or len(set(ids)) != len(ids) or self.options:
                found.append("explain_shape")
        return tuple(found)


def stem_leaks(item: Item) -> bool:
    """OUT-I2 (d): whether the stem states a concealed term of the claim the question is about (the options are not checked)."""
    return any(states(item.prompt, spec) for spec in item.concealed)


@dataclass(frozen=True)
class Response:
    index: int
    outcome: Outcome
    choice_id: str | None = None  # a `choice` answer: the option picked
    transcript: RedactedText | None = None  # an `explain` answer: the learner's words, learner data
    found: tuple[str, ...] = ()  # an `explain` answer: the rubric elements the matcher found in them
    score: Fraction = Fraction(0)  # in [0, 1]: 0 or 1 for `choice`, the share of the rubric found for `explain`; 0 for no answer
    grade: Grade | None = None  # an `explain` answer's hearing

    def __post_init__(self) -> None:
        object.__setattr__(self, "found", tuple(self.found))

    def fits(self, item: Item) -> bool:
        """Whether this is a response an item of this format can have, with the score its content gives."""
        if self.outcome is not Outcome.ANSWERED:
            return self.choice_id is None and self.transcript is None and not self.found and self.score == 0 and self.grade is None
        if item.format is Format.CHOICE:
            option = next((o for o in item.options if o.option_id == self.choice_id), None)
            return (option is not None and self.transcript is None and not self.found and self.grade is None
                    and self.score == (1 if option.correct else 0))
        ids = [element.element_id for element in item.rubric]
        return (self.choice_id is None and self.transcript is not None and self.grade is not None
                and len(set(self.found)) == len(self.found) and set(self.found) <= set(ids)
                and self.score == Fraction(len(self.found), len(ids)))


@dataclass(frozen=True)
class ItemScore:
    index: int
    question_id: str
    claim: ClaimPin
    format: Format
    score: Fraction
    needs_review: bool  # a doubtful `explain` answer: a reviewer blind to condition scores it


def score(index: int, item: Item, response: Response) -> ItemScore:
    """An unanswered item scores 0; an answer scores what it was recorded with (`Response.fits` holds it to its content); a doubtful
    `explain` answer is flagged for the blind reviewer."""
    if response.outcome is not Outcome.ANSWERED:
        return ItemScore(index, item.question_id, item.claim, item.format, Fraction(0), False)
    return ItemScore(index, item.question_id, item.claim, item.format, response.score,
                     item.format is Format.EXPLAIN and response.grade is Grade.DOUBTFUL)


def blind_review_sampled(session_id: str, index: int, percent: int) -> bool:
    """Whether an item is in the deterministic sample that a reviewer scores besides the doubtful ones (pilot-protocol.md)."""
    return int(sha256_hex(f"{session_id}:{index}"), 16) % 100 < percent


def order_items(items: Iterable[Item], protocol_hash: str, seq: int, kind: AssessmentKind) -> tuple[Item, ...]:
    """The locked order of one learner's test: a fixed function of the locked protocol, the learner's sequence number and the kind of
    test, so that it never depends on when or by whom the session is started (OUT-I2 (c))."""
    return tuple(sorted(items, key=lambda item: sha256_hex(f"{protocol_hash}|{seq}|{kind.value}|{digest(item)}")))


# --- state ---------------------------------------------------------------------------------------------------------------


class Status(Enum):
    RUNNING = "Running"
    ENDED = "Ended"
    WITHDRAWN = "Withdrawn"


class Phase(Enum):
    PROMPT_DUE = "prompt_due"  # the next item can be prompted, or the session can end
    AWAITING_RESPONSE = "awaiting_response"  # an item has been prompted
    ACK_DUE = "ack_due"  # a response has been recorded and the acknowledgement is next


@dataclass(frozen=True)
class Prompted:
    index: int
    text: str
    at: datetime


@dataclass(frozen=True)
class Repeated:
    index: int
    text: str
    at: datetime


@dataclass(frozen=True)
class Acknowledged:
    index: int
    text: str
    at: datetime


@dataclass(frozen=True)
class Ended:
    at: datetime


Move = Prompted | Repeated | Acknowledged | Ended


@dataclass(frozen=True)
class Begun:
    session_id: str
    learner_id: str
    kind: AssessmentKind
    items: tuple[Item, ...]
    at: datetime


@dataclass(frozen=True)
class ResponseRecorded:
    response: Response
    at: datetime


@dataclass(frozen=True)
class Withdrawn:
    reason: str
    at: datetime


Event = Begun | Prompted | Repeated | ResponseRecorded | Acknowledged | Ended | Withdrawn


@dataclass(frozen=True)
class AssessmentSession:
    session_id: str
    learner_id: str
    kind: AssessmentKind
    items: tuple[Item, ...]
    status: Status
    phase: Phase
    moves: tuple[Move, ...]  # the moves committed, in order
    responses: tuple[Response, ...]  # one per item before the cursor (OUT-I2 S1)
    last_at: datetime
    version: int

    @property
    def cursor(self) -> int:
        """The index of the item the session is at: the number of items that have a response."""
        return len(self.responses)

    def scores(self) -> tuple[ItemScore, ...]:
        """The score of every item of a session that ended; a session that did not end, or was withdrawn, has none."""
        if self.status is not Status.ENDED:
            return ()
        return tuple(score(i, item, response) for i, (item, response) in enumerate(zip(self.items, self.responses, strict=True)))


# --- commands ------------------------------------------------------------------------------------------------------------


def _is_utc(value: object) -> bool:
    return isinstance(value, datetime) and value.utcoffset() == timedelta(0)


@dataclass(frozen=True)
class Begin:
    session_id: str
    learner_id: str
    kind: AssessmentKind
    items: tuple[Item, ...]
    at: datetime

    def __post_init__(self) -> None:
        require_id(self.session_id, "a session id")
        require_id(self.learner_id, "a learner id")
        if not _is_utc(self.at):
            raise ValueError("a command is made at a UTC time")


@dataclass(frozen=True)
class Prompt:
    index: int
    at: datetime
    exposure: Exposure | None = None  # the exposure index as read in this transaction: required for a delayed item (OUT-I4)

    def __post_init__(self) -> None:
        if not _is_utc(self.at):
            raise ValueError("a command is made at a UTC time")


@dataclass(frozen=True)
class Repeat:
    index: int
    at: datetime

    def __post_init__(self) -> None:
        if not _is_utc(self.at):
            raise ValueError("a command is made at a UTC time")


@dataclass(frozen=True)
class RecordResponse:
    response: Response
    at: datetime

    def __post_init__(self) -> None:
        if not _is_utc(self.at):
            raise ValueError("a command is made at a UTC time")


@dataclass(frozen=True)
class Acknowledge:
    index: int
    at: datetime

    def __post_init__(self) -> None:
        if not _is_utc(self.at):
            raise ValueError("a command is made at a UTC time")


@dataclass(frozen=True)
class End:
    at: datetime

    def __post_init__(self) -> None:
        if not _is_utc(self.at):
            raise ValueError("a command is made at a UTC time")


@dataclass(frozen=True)
class Withdraw:
    reason: str
    at: datetime

    def __post_init__(self) -> None:
        require_id(self.reason, "a withdrawal reason")
        if not _is_utc(self.at):
            raise ValueError("a command is made at a UTC time")


Command = Begin | Prompt | Repeat | RecordResponse | Acknowledge | End | Withdraw


class AssessmentLogError(ValueError):
    """A log that the session's commands cannot have produced. It never quotes the log."""

    def __init__(self) -> None:
        super().__init__("the log is not one that the assessment's commands produce")


# --- decide and evolve -----------------------------------------------------------------------------------------------------


def decide(state: AssessmentSession | None, command: Command) -> tuple[Event, ...] | Rejection:
    """The events a command causes, none for a repeat of a withdrawal, or why it is refused."""
    if isinstance(command, Begin):
        return _begin(state, command)
    if state is None:
        return Rejection("no_such_session", "the session has not begun")
    if isinstance(command, Withdraw):
        if state.status is Status.WITHDRAWN:
            return ()
        if state.status is Status.ENDED:
            return Rejection("session_over", "the assessment has ended")
        return (Withdrawn(command.reason, command.at),)
    if state.status is not Status.RUNNING:
        return Rejection("session_over", "the assessment is over")
    if not isinstance(command, (Prompt, Repeat, RecordResponse, Acknowledge, End)):
        raise TypeError("not an assessment command")
    if command.at < state.last_at:
        return Rejection("time_went_back", "time moves forward within a session")
    if isinstance(command, Prompt):
        return _prompt(state, command)
    if isinstance(command, Repeat):
        if state.phase is not Phase.AWAITING_RESPONSE or command.index != state.cursor:
            return Rejection("nothing_to_repeat", "only the item being asked is repeated")
        if any(isinstance(move, Repeated) and move.index == command.index for move in state.moves):
            return Rejection("repeat_used", "an item is repeated at most once")
        return (Repeated(command.index, state.items[command.index].prompt, command.at),)
    if isinstance(command, RecordResponse):
        if state.phase is not Phase.AWAITING_RESPONSE or command.response.index != state.cursor:
            return Rejection("no_open_prompt", "a response answers the item being asked")
        if not command.response.fits(state.items[state.cursor]):
            return Rejection("response_does_not_fit", "the response is not one this item can have")
        return (ResponseRecorded(command.response, command.at),)
    if isinstance(command, Acknowledge):
        if state.phase is not Phase.ACK_DUE or command.index != state.cursor - 1:
            return Rejection("no_ack_due", "the acknowledgement follows the response")
        return (Acknowledged(command.index, ack_text(command.index), command.at),)
    if state.cursor < len(state.items):  # End
        return Rejection("items_remaining", "every item needs a response before the session ends")
    if state.phase is Phase.ACK_DUE:
        return Rejection("acknowledgement_due", "the last response is acknowledged before the session ends")
    return (Ended(command.at),)


def _begin(state: AssessmentSession | None, command: Begin) -> tuple[Event, ...] | Rejection:
    if state is not None:
        return () if (state.session_id, state.learner_id, state.kind) == (command.session_id, command.learner_id, command.kind) \
            else Rejection("session_exists", "the session id is taken")
    if not command.items:
        return Rejection("no_items", "an assessment has items")
    if any(item.problems() for item in command.items):
        return Rejection("item_malformed", "an item is not a well-formed choice or explain question")
    if any(stem_leaks(item) for item in command.items):
        return Rejection("stem_leaks", "a question's stem states a concealed term of its own claim")
    return (Begun(command.session_id, command.learner_id, command.kind, command.items, command.at),)


def _prompt(state: AssessmentSession, command: Prompt) -> tuple[Event, ...] | Rejection:
    if state.phase is not Phase.PROMPT_DUE:
        return Rejection("prompt_not_due", "the item being asked is answered first")
    if state.cursor >= len(state.items):
        return Rejection("no_more_items", "every item has been asked")
    if command.index != state.cursor:
        return Rejection("prompt_out_of_order", "items are asked in their locked order")
    item = state.items[command.index]
    if state.kind is AssessmentKind.DELAYED:
        if command.exposure is None:
            return Rejection("exposure_unknown", "a delayed item is given on the exposure index of its own transaction")
        if not command.exposure.spaced(item.claim_key, command.at):
            return Rejection("delayed_item_too_soon", "the claim was exposed less than seven days ago")
    return (Prompted(command.index, item.prompt, command.at),)


def evolve(state: AssessmentSession | None, event: Event) -> AssessmentSession:
    """Apply one event. An event that `decide` could not have produced from this state is a corrupt log (O4)."""
    if isinstance(event, Begun):
        if state is not None:
            raise AssessmentLogError()
        return AssessmentSession(event.session_id, event.learner_id, event.kind, event.items, Status.RUNNING, Phase.PROMPT_DUE, (), (),
                                 event.at, 1)
    if state is None or state.status is not Status.RUNNING:
        raise AssessmentLogError()
    step = state.version + 1
    if isinstance(event, Withdrawn):
        return replace(state, status=Status.WITHDRAWN, last_at=event.at, version=step)
    if isinstance(event, Prompted) and state.phase is Phase.PROMPT_DUE and event.index == state.cursor < len(state.items):
        return replace(state, phase=Phase.AWAITING_RESPONSE, moves=(*state.moves, event), last_at=event.at, version=step)
    if isinstance(event, Repeated) and state.phase is Phase.AWAITING_RESPONSE and event.index == state.cursor:
        return replace(state, moves=(*state.moves, event), last_at=event.at, version=step)
    if isinstance(event, ResponseRecorded) and state.phase is Phase.AWAITING_RESPONSE and event.response.index == state.cursor:
        return replace(state, phase=Phase.ACK_DUE, responses=(*state.responses, event.response), last_at=event.at, version=step)
    if isinstance(event, Acknowledged) and state.phase is Phase.ACK_DUE and event.index == state.cursor - 1:
        return replace(state, phase=Phase.PROMPT_DUE, moves=(*state.moves, event), last_at=event.at, version=step)
    if isinstance(event, Ended) and state.phase is Phase.PROMPT_DUE and state.cursor == len(state.items):
        return replace(state, status=Status.ENDED, moves=(*state.moves, event), last_at=event.at, version=step)
    raise AssessmentLogError()


def fold(log: Iterable[Event]) -> AssessmentSession | None:
    state: AssessmentSession | None = None
    for event in log:
        state = evolve(state, event)
    return state
