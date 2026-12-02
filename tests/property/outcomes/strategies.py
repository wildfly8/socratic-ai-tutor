"""Factories and generators for the outcomes context (specs/008-outcomes T010): protocols, cohorts, schedules and sessions.

Everything is synthetic: invented words (`w-00`, `w-01`, ...), children (`child-synthetic-1`) and times. Times are counted from `BASE`,
10:00 in Seoul on Monday 2027-01-11, the first day of the draft protocol's enrollment window; the local day is the UTC time plus the
fixed +09:00 offset of the schedule rules.

The `*_states` strategies draw states that satisfy the strengthened invariant J of an invariant and nothing else (every other field
arbitrary, reachable or not); they are built from the oracles' text (`oracles.py`), never by running `decide`, so that `pt-step`
starts from every J-state and not only from the ones the commands reach (docs/implementing-a-context.md).
"""

from __future__ import annotations

import dataclasses
from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta
from fractions import Fraction

from hypothesis import strategies as st

from arkacademy.outcomes.domain import assessment as A
from arkacademy.outcomes.domain import enrollment as E
from arkacademy.outcomes.domain.draft_protocol import draft_content, draft_endpoints
from arkacademy.outcomes.domain.enrollment import (
    ConsentFacts,
    Enroll,
    Enrollment,
    EnrollmentRegister,
    EnrollmentStatus,
)
from arkacademy.outcomes.domain.exposure import SessionFact
from arkacademy.outcomes.domain.owner import OwnerAction, OwnerWord
from arkacademy.outcomes.domain.protocol import (
    Amend,
    Amendment,
    Close,
    Edit,
    Eligibility,
    Lock,
    Op,
    ProtocolContent,
    ProtocolState,
    Status,
)
from arkacademy.outcomes.domain.rows import SnapshotTables
from arkacademy.outcomes.domain.schedule import DateWindow
from arkacademy.outcomes.domain.words import WordRef, WordSets
from arkacademy.shared.lexicon import LeakSpec
from tests.property.outcomes import oracles

UTC = UTC
BASE = datetime(2027, 1, 11, 1, 0, tzinfo=UTC)  # a Monday; 10:00 in Seoul
BLOCKS = ("AABB", "ABAB", "ABBA", "BAAB", "BABA", "BBAA")
CHILD = "child-synthetic-1"


def at(days: float = 0, hours: float = 0, minutes: float = 0) -> datetime:
    return BASE + timedelta(days=days, hours=hours, minutes=minutes)


def owner(action: OwnerAction, reference: str = "owner-msg-1") -> OwnerWord:
    """The owner's word, as a test (and only a test) constructs it."""
    return OwnerWord(action, reference, at(-1))


def word(n: int) -> WordRef:
    return WordRef(f"w-{n:02d}", 1)


def synthetic_sets(size: int = 3) -> WordSets:
    return WordSets(tuple(word(i) for i in range(size)), tuple(word(i) for i in range(size, 2 * size)),
                    tuple(word(i) for i in range(2 * size, 2 * size + 2)))


def ratified_endpoints(tweak: int = 0):
    """The draft's endpoints, every threshold ratified; `tweak` moves the completion threshold so that two contents differ."""
    return tuple(dataclasses.replace(e, ratified=True, threshold=Fraction(70 + tweak, 100) if e.endpoint_id == "SC-OUT-1" else e.threshold)
                 for e in draft_endpoints())


def synthetic_content(*, size: int = 3, blocks: tuple[str, ...] = ("AABB",) * 6, target: int = 20, version: int = 1, seed: int = 7,
                      tweak: int = 0) -> ProtocolContent:
    """A complete, lockable protocol: the draft's calendar and rule with ratified thresholds, synthetic words and a list."""
    return dataclasses.replace(
        draft_content(), version=version, word_sets=synthetic_sets(size), randomization=tuple("".join(blocks)),
        randomization_seed=seed, endpoints=ratified_endpoints(tweak), target_enrolled=target)


def draft_state(content: ProtocolContent, protocol_id: str = "pilot-synthetic") -> ProtocolState:
    return ProtocolState(protocol_id, Status.DRAFT, content)


def locked_state(content: ProtocolContent, protocol_id: str = "pilot-synthetic", reference: str = "owner-msg-1",
                 amendments: tuple[Amendment, ...] = (), status: Status = Status.LOCKED) -> ProtocolState:
    return ProtocolState(protocol_id, status, content, oracles.oracle_hash(content), reference, amendments)


# --- protocols -------------------------------------------------------------------------------------------------------------------


@st.composite
def randomization_lists(draw, *, min_blocks: int = 1, max_blocks: int = 8) -> tuple[str, ...]:
    return tuple("".join(draw(st.lists(st.sampled_from(BLOCKS), min_size=min_blocks, max_size=max_blocks))))


@st.composite
def contents(draw, *, lockable: bool = True) -> ProtocolContent:
    """Protocol contents that differ in their thresholds, words, list, seed and version. Lockable ones are complete; the others
    leave out one of the things `lock_problems` asks for."""
    blocks = draw(st.lists(st.sampled_from(BLOCKS), min_size=1, max_size=8))
    content = synthetic_content(size=draw(st.integers(1, 4)), blocks=tuple(blocks), target=draw(st.integers(1, 4 * len(blocks))),
                                version=draw(st.integers(1, 3)), seed=draw(st.integers(0, 50)), tweak=draw(st.integers(0, 3)))
    if lockable:
        return content
    flaw = draw(st.sampled_from(["unratified", "list", "words", "primary", "schedule", "analysis", "unjudged", "reported_guardrail", "assessment",
                                 "price", "eligibility", "rule", "teaching_window"]))
    if flaw == "unjudged":  # an endpoint that the decision rule judges is left out
        gone = draw(st.sampled_from(oracles.GUARDRAILS + oracles.PRIMARIES))
        return dataclasses.replace(content, endpoints=tuple(e for e in content.endpoints if e.endpoint_id != gone))
    if flaw == "reported_guardrail":  # a guardrail that is only reported judges nothing
        gone = draw(st.sampled_from(oracles.GUARDRAILS + oracles.PRIMARIES))
        return dataclasses.replace(content, endpoints=tuple(
            dataclasses.replace(e, op=Op.REPORTED, threshold=None) if e.endpoint_id == gone else e for e in content.endpoints))
    if flaw == "assessment":
        return dataclasses.replace(content, **draw(st.sampled_from([{"receptive_sets_per_word": 0}, {"blind_review_percent": 101},
                                                                    {"blind_review_percent": -1}])))
    if flaw == "price":
        return dataclasses.replace(content, target_monthly_price_cents=draw(st.integers(-3, 0)))
    if flaw == "eligibility":
        return dataclasses.replace(content, eligibility=Eligibility(min_age_months=73, max_age_months=54))
    if flaw == "rule":
        return dataclasses.replace(content, rule=dataclasses.replace(content.rule, **draw(st.sampled_from([
            {"tolerance": Fraction(-1, 10)}, {"tolerance": Fraction(11, 10)}, {"max_missed_groups": -1}]))))
    if flaw == "teaching_window":
        teaching = DateWindow(content.schedule.teaching.start, content.schedule.teaching.end - timedelta(days=draw(st.integers(1, 3))))
        return dataclasses.replace(content, schedule=dataclasses.replace(content.schedule, teaching=teaching))
    if flaw == "unratified":
        return dataclasses.replace(content, endpoints=draft_endpoints())
    if flaw == "list":
        return dataclasses.replace(content, randomization=content.randomization[:-1])
    if flaw == "words":
        return dataclasses.replace(content, word_sets=WordSets())
    if flaw == "primary":
        return dataclasses.replace(content, rule=dataclasses.replace(content.rule, learning_endpoint="SC-OUT-404"))
    if flaw == "analysis":
        return dataclasses.replace(content, analysis=dataclasses.replace(content.analysis, draws=0))
    schedule = dataclasses.replace(content.schedule, delay_window_start=date(2027, 1, 20))
    return dataclasses.replace(content, schedule=schedule)


@st.composite
def amendments(draw) -> tuple[Amendment, ...]:
    notes = draw(st.lists(st.sampled_from(["a holiday moved a day", "a word was re-recorded", "a form was reprinted"]), max_size=3))
    return tuple(Amendment(date(2027, 1, 12) + timedelta(days=i), note, False) for i, note in enumerate(notes))


@st.composite
def protocol_states(draw, *, statuses=(Status.DRAFT, Status.LOCKED, Status.CLOSED)) -> ProtocolState:
    """A protocol in any status satisfying J of OUT-I1: a draft has no lock; a locked or closed one has the hash of its content."""
    status = draw(st.sampled_from(statuses))
    if status is Status.DRAFT:
        return draft_state(draw(contents(lockable=draw(st.booleans()))))
    return locked_state(draw(contents()), reference=draw(st.sampled_from(["owner-msg-1", "owner-msg-2"])), amendments=draw(amendments()),
                        status=status)


# --- cohorts ---------------------------------------------------------------------------------------------------------------------


@st.composite
def enrollment_lists(draw, arms: tuple[str, ...], *, max_size: int = 12) -> tuple[Enrollment, ...]:
    """A cohort that satisfies J of OUT-I3: sequence numbers 1..n, each child's arm the list's entry, any statuses (withdrawn
    children keep their number)."""
    size = draw(st.integers(0, min(max_size, len(arms))))
    cohort = []
    for seq in range(1, size + 1):
        status = draw(st.sampled_from(list(EnrollmentStatus)))
        opened = at(days=21 + seq) if status is EnrollmentStatus.COMPLETED or draw(st.booleans()) else None
        cohort.append(Enrollment(
            seq, f"child-synthetic-{seq}", f"participant-{seq}", arms[seq - 1], draw(st.sampled_from(["typical", "speech_language_difference"])),
            draw(st.integers(1, 3)), at(-1), at(seq / 10), status, opened,
            None if status is EnrollmentStatus.ACTIVE else at(days=30 + seq),
            "guardian" if status is EnrollmentStatus.WITHDRAWN else None))
    return tuple(cohort)


@st.composite
def registers_for(draw, protocol: ProtocolState, *, max_size: int = 12) -> EnrollmentRegister:
    assert protocol.locked_hash is not None
    cohort = draw(enrollment_lists(protocol.content.randomization, max_size=max_size))
    return EnrollmentRegister("register-synthetic", protocol.locked_hash, cohort, len(cohort) + 1, len(cohort) + 1)


@st.composite
def pilot_states(draw) -> tuple[ProtocolState, EnrollmentRegister | None]:
    """A protocol and a register that satisfy J of OUT-I1 together: no enrollment exists while the protocol is a draft."""
    protocol = draw(protocol_states())
    if protocol.status is Status.DRAFT or draw(st.booleans()):
        return protocol, None
    return protocol, draw(registers_for(protocol))


# --- commands --------------------------------------------------------------------------------------------------------------------


@st.composite
def protocol_commands(draw):
    kind = draw(st.sampled_from(["edit", "edit-thresholds", "lock", "lock-no-word", "lock-wrong-word", "amend", "amend-primary", "close"]))
    if kind == "edit":
        return Edit(draw(contents(lockable=draw(st.booleans()))))
    if kind == "edit-thresholds":
        return Edit(draw(contents()))
    if kind == "lock":
        return Lock(owner(OwnerAction.LOCK_PROTOCOL), at(draw(st.integers(0, 3))))
    if kind == "lock-no-word":
        return Lock(None, at())
    if kind == "lock-wrong-word":
        return Lock(owner(OwnerAction.ENROLL), at())
    if kind in ("amend", "amend-primary"):
        return Amend(date(2027, 1, 20), "a holiday moved a day", affects_primary=kind == "amend-primary")
    return Close(at(draw(st.integers(0, 40))))


@st.composite
def enroll_commands(draw, children: tuple[str, ...] = ()):
    """An enrollment that may fail any one of its conditions: no word, no or partial consent, no assent, an age or placement that
    does not qualify, a day outside the enrollment window, a child already in the register. Each condition holds most of the time."""
    owner_word = draw(st.sampled_from([owner(OwnerAction.ENROLL)] * 5 + [None, owner(OwnerAction.RECORD_OFFER)]))
    scopes = draw(st.sampled_from([frozenset({"core", "research"})] * 4 + [frozenset({"core", "research", "audio"}), frozenset({"core"}),
                                                                           frozenset({"research"}), frozenset()]))
    when = at(days=draw(st.sampled_from([-3, 0, 1, 2, 3, 4, 5, 9])), hours=draw(st.sampled_from([0, 3, 14])))
    assent = draw(st.sampled_from(["before"] * 4 + ["none", "after"]))
    return Enroll(
        draw(st.sampled_from([*children, "child-synthetic-new", "child-synthetic-other"])), draw(st.sampled_from(["part-new-1", "part-new-2"])),
        ConsentFacts(draw(st.sampled_from([True] * 5 + [False])), scopes, draw(st.integers(1, 3))),
        {"before": when - timedelta(hours=1), "none": None, "after": when + timedelta(hours=1)}[assent],
        draw(st.sampled_from([53, 54, 60, 60, 72, 73, 90])), draw(st.sampled_from([True] * 5 + [False])),
        draw(st.sampled_from(["typical", "speech_language_difference"])), owner_word, when)


@st.composite
def valid_enroll_commands(draw, register: EnrollmentRegister | None = None):
    """An enrollment that meets every condition (a new child and a new participant key, inside the enrollment window)."""
    taken = 0 if register is None else len(register.enrollments)
    number = taken + 1 + draw(st.integers(0, 5))
    when = at(days=draw(st.integers(0, 4)), hours=draw(st.sampled_from([0, 3, 12])))
    return Enroll(f"child-new-{number}", f"participant-new-{number}", ConsentFacts(True, frozenset({"core", "research"}), draw(st.integers(1, 3))),
                  when - timedelta(minutes=5), draw(st.integers(54, 72)), True,
                  draw(st.sampled_from(["typical", "speech_language_difference"])), owner(OwnerAction.ENROLL), when)


@st.composite
def register_commands(draw, register: EnrollmentRegister | None):
    """Any command on a register: valid and invalid enrollments, withdrawals, delay windows (before and after their day, with and
    without open lessons) and completions, for children in the register and for strangers."""
    children = () if register is None else tuple(e.child_id for e in register.enrollments)
    who = draw(st.sampled_from([*children, "child-synthetic-stranger"]))
    kind = draw(st.sampled_from(["enroll", "enroll", "valid", "valid", "valid", "withdraw", "window", "complete", "open"]))
    if kind == "enroll":
        return draw(enroll_commands(children))
    if kind == "valid":
        return draw(valid_enroll_commands(register))
    if kind == "withdraw":
        return E.Withdraw(who, draw(st.sampled_from(["guardian", "child_stopped", "consent_revoked"])), at(days=draw(st.integers(0, 30))))
    if kind == "window":
        still = draw(st.sampled_from([(), (), ("lesson-open-1",)]))
        return E.OpenDelayWindow(who, still, at(days=draw(st.sampled_from([5, 20, 21, 22, 30])), hours=draw(st.sampled_from([0, 14]))))
    if kind == "complete":
        return E.Complete(who, at(days=draw(st.integers(25, 32))))
    return E.OpenRegister("register-synthetic")


# --- assessment sessions -----------------------------------------------------------------------------------------------------


EXPRESSIVE_SPECS = (LeakSpec("brave"), LeakSpec("calm", variants=("calmer",)), LeakSpec("moon"))


def receptive_item(n: int) -> A.Item:
    return A.Item(word(n), A.ItemType.RECEPTIVE, f"Which picture shows word {n}?", tuple(f"pic-{n}-{k}" for k in range(4)), f"pic-{n}-1")


def expressive_item(n: int) -> A.Item:
    spec = EXPRESSIVE_SPECS[n % len(EXPRESSIVE_SPECS)]
    return A.Item(word(n), A.ItemType.EXPRESSIVE, f"What do we call someone who tries even when it is scary? (item {n})", leak_spec=spec)


def answer_for(item: A.Item, index: int, *, kind: str = "answered") -> A.Response:
    """A response of the given kind that fits the item: `answered` (right), `wrong`, `doubtful`, `refused` or `none`."""
    from arkacademy.shared.childdata import RedactedText

    if kind == "refused":
        return A.Response(index, A.Outcome.REFUSED)
    if kind == "none":
        return A.Response(index, A.Outcome.NO_RESPONSE)
    if item.item_type is A.ItemType.RECEPTIVE:
        choice = item.target_id if kind == "answered" else next(c for c in item.choices if c != item.target_id)
        return A.Response(index, A.Outcome.ANSWERED, choice_id=choice)
    grade = {"answered": A.Grade.CORRECT, "wrong": A.Grade.INCORRECT, "doubtful": A.Grade.DOUBTFUL}[kind]
    return A.Response(index, A.Outcome.ANSWERED, transcript=RedactedText("synthetic answer"), grade=grade)


@st.composite
def item_lists(draw, *, min_size: int = 1, max_size: int = 6) -> tuple[A.Item, ...]:
    kinds = draw(st.lists(st.sampled_from(["receptive", "expressive"]), min_size=min_size, max_size=max_size))
    return tuple(receptive_item(i) if kind == "receptive" else expressive_item(i) for i, kind in enumerate(kinds))


RESPONSE_KINDS = ("answered", "wrong", "doubtful", "refused", "none")


@st.composite
def assessment_sessions(draw, *, kinds=tuple(A.AssessmentKind), statuses=tuple(A.Status)) -> A.AssessmentSession:
    """A session satisfying J of OUT-I2 at any cursor, in any phase, ended, withdrawn or running, built from the spec's text:
    items prompted in order, each possibly repeated once, a response per item before the cursor, acknowledgements `ACKS[i mod |ACKS|]`."""
    items = draw(item_lists())
    kind = draw(st.sampled_from(kinds))
    status = draw(st.sampled_from(statuses))
    cursor = len(items) if status is A.Status.ENDED else draw(st.integers(0, len(items)))
    phase = A.Phase.PROMPT_DUE
    if status is not A.Status.ENDED and cursor < len(items):
        phase = draw(st.sampled_from(list(A.Phase)))
        if phase is A.Phase.ACK_DUE and cursor == 0:
            phase = A.Phase.PROMPT_DUE
    if status is not A.Status.ENDED and cursor == len(items) and phase is A.Phase.AWAITING_RESPONSE:
        phase = A.Phase.PROMPT_DUE
    answered = cursor  # in ACK_DUE the last of them is answered and not yet acknowledged
    clock = at(days=21)
    moves: list = []
    responses = []
    for i in range(answered):
        clock += timedelta(seconds=30)
        moves.append(A.Prompted(i, items[i].prompt, clock))
        if draw(st.booleans()):
            clock += timedelta(seconds=10)
            moves.append(A.Repeated(i, items[i].prompt, clock))
        responses.append(answer_for(items[i], i, kind=draw(st.sampled_from(RESPONSE_KINDS))))
        if not (phase is A.Phase.ACK_DUE and i == answered - 1):
            clock += timedelta(seconds=5)
            moves.append(A.Acknowledged(i, A.ACKS[i % len(A.ACKS)], clock))
    if phase is A.Phase.AWAITING_RESPONSE:
        clock += timedelta(seconds=30)
        moves.append(A.Prompted(cursor, items[cursor].prompt, clock))
        if draw(st.booleans()):
            clock += timedelta(seconds=10)
            moves.append(A.Repeated(cursor, items[cursor].prompt, clock))
    if status is A.Status.ENDED:
        clock += timedelta(seconds=5)
        moves.append(A.Ended(clock))
    return A.AssessmentSession("assessment-synthetic-1", CHILD, kind, items, status, phase, tuple(moves), tuple(responses), clock, 1 + len(moves) + len(responses))


@st.composite
def assessment_commands(draw, session: A.AssessmentSession, exposure=None):
    """Any command on a session: every move at the right and at the wrong index and time, responses of every kind and of the wrong
    shape, the end before and after the last item, the child's stop. `exposure` is what a delayed prompt carries."""
    n, cursor = len(session.items), len(session.responses)
    index = draw(st.sampled_from(sorted({0, max(cursor - 1, 0), cursor, cursor + 1, n})))
    when = session.last_at + timedelta(seconds=draw(st.sampled_from([-5, 0, 1, 30])))
    kind = draw(st.sampled_from(["prompt", "prompt", "repeat", "respond", "respond", "respond", "ack", "ack", "end", "withdraw"]))
    if kind == "prompt":
        return A.Prompt(index, when, exposure)
    if kind == "repeat":
        return A.Repeat(index, when)
    if kind == "ack":
        return A.Acknowledge(index, when)
    if kind == "end":
        return A.End(when)
    if kind == "withdraw":
        return A.Withdraw("child_stopped", when)
    if index >= n:
        return A.RecordResponse(A.Response(index, A.Outcome.REFUSED), when)
    item = session.items[index]
    shape = draw(st.sampled_from(["fits", "fits", "fits", "other-type", "stranger"]))
    if shape == "fits":
        return A.RecordResponse(answer_for(item, index, kind=draw(st.sampled_from(RESPONSE_KINDS))), when)
    if shape == "other-type":
        other = expressive_item(index) if item.item_type is A.ItemType.RECEPTIVE else receptive_item(index)
        return A.RecordResponse(answer_for(other, index, kind="answered"), when)
    return A.RecordResponse(A.Response(index, A.Outcome.ANSWERED, choice_id="pic-stranger"), when)


def wrong_when_right(item: A.Item, response: A.Response) -> A.Response:
    """The response with the opposite correctness (an unanswered item becomes a right answer): the shadow of a response."""
    if response.outcome is not A.Outcome.ANSWERED:
        return answer_for(item, response.index, kind="answered")
    right = response.choice_id == item.target_id if item.item_type is A.ItemType.RECEPTIVE else response.grade is A.Grade.CORRECT
    return answer_for(item, response.index, kind="wrong" if right else "answered")


# --- exposure and the delayed test ---------------------------------------------------------------------------------------------


SEVEN_DAYS = timedelta(days=7)


@st.composite
def exposure_sessions(draw, words: list[str], *, latest_start_day: int = 35, max_sessions: int = 5) -> tuple[SessionFact, ...]:
    """The lessons of one learner as the authoritative index holds them: closed after minutes, closed long after (a lesson paused for
    days), still open, with and without the words concealed (`heldOut` frozen into the lesson)."""
    sessions = []
    for n in range(draw(st.integers(0, max_sessions))):
        started = at(days=draw(st.integers(0, latest_start_day)), hours=draw(st.sampled_from([0, 6, 12])))
        shape = draw(st.sampled_from(["closed", "closed", "open", "paused"]))
        closed = None if shape == "open" else started + timedelta(minutes=draw(st.sampled_from([5, 20])) if shape == "closed"
                                                                  else draw(st.sampled_from([60 * 24 * 3, 60 * 24 * 6])))
        plan = frozenset(draw(st.lists(st.sampled_from(words), min_size=1, max_size=3)))
        concealed = frozenset(draw(st.lists(st.sampled_from(sorted(plan)), max_size=len(plan)))) if draw(st.booleans()) else frozenset()
        sessions.append(SessionFact(f"lesson-{n}", plan, concealed, started, closed))
    return tuple(sessions)


def delayed_items(count: int) -> tuple[A.Item, ...]:
    return tuple(receptive_item(i) if i % 2 == 0 else expressive_item(i) for i in range(count))


@st.composite
def delayed_worlds(draw) -> tuple[A.AssessmentSession, tuple[SessionFact, ...]]:
    """A delayed session and the learner's lessons that satisfy J of OUT-I4 together: every item already given was given at a time
    when the word's last exposure (over the lessons that had started) was seven days old; a lesson that started later may be
    exposing (it started after the item) or open. Built from the text of OUT-I4, not by running `decide`."""
    items = delayed_items(draw(st.integers(1, 5)))
    ledger = list(draw(exposure_sessions([i.word.item_id for i in items], latest_start_day=45)))
    clock = at(days=40)
    moves: list = []
    responses = []
    for index, item in enumerate(items):
        word_id = item.word.item_id
        blocked = any(s.started_at is not None and s.started_at <= clock and s.exposes(word_id)
                      and (s.closed_at is None or s.closed_at > clock - SEVEN_DAYS) for s in ledger)
        if blocked or (draw(st.booleans()) and index > 0 and draw(st.booleans())):
            break
        moves.append(A.Prompted(index, item.prompt, clock))
        responses.append(answer_for(item, index, kind=draw(st.sampled_from(RESPONSE_KINDS))))
        moves.append(A.Acknowledged(index, A.ACKS[index % len(A.ACKS)], clock + timedelta(seconds=2)))
        clock += timedelta(minutes=1)
    session = A.AssessmentSession("assessment-synthetic-d", CHILD, A.AssessmentKind.DELAYED, items, A.Status.RUNNING, A.Phase.PROMPT_DUE,
                                  tuple(moves), tuple(responses), clock - timedelta(minutes=1) + timedelta(seconds=2) if moves else clock,
                                  1 + len(moves) + len(responses))
    return session, tuple(ledger)


@st.composite
def prompt_times(draw, session: A.AssessmentSession, ledger: tuple[SessionFact, ...]):
    """A time for the next prompt: not before the session's last move or any lesson's start (time is monotone), and often exactly at,
    or one second either side of, the seven days after some lesson's close, which is where the rule turns."""
    floor = max([session.last_at, *[s.started_at for s in ledger if s.started_at is not None]])
    edges = [s.closed_at + SEVEN_DAYS + timedelta(seconds=d) for s in ledger if s.closed_at is not None for d in (-1, 0, 1)]
    candidates = [t for t in edges if t >= floor]
    if candidates and draw(st.booleans()):
        return draw(st.sampled_from(candidates))
    return floor + timedelta(hours=draw(st.sampled_from([0, 1, 24, 24 * 6, 24 * 8])))


# --- held-out confinement: a pilot's world ------------------------------------------------------------------------------------


ALL_WORDS = tuple(f"w-{n:02d}" for n in range(8))  # A: 0-2, B: 3-5, C: 6-7 of `synthetic_content(size=3)`
WINDOW_AT = at(days=21, hours=2)  # 2027-02-01 12:00 in Seoul: the day the delay window starts


@dataclass(frozen=True)
class LessonSpec:
    start: datetime
    closed_at: datetime | None
    planned: tuple[str, ...]
    said: tuple[str, ...]
    held_out: frozenset[str]


@dataclass(frozen=True)
class LearnerSpec:
    n: int
    arm: str
    enrolled_at: datetime
    window_at: datetime | None
    end_kind: str  # active, completed or withdrawn
    end_at: datetime | None
    lessons: tuple[LessonSpec, ...]


@dataclass(frozen=True)
class PilotSpec:
    learners: tuple[LearnerSpec, ...]
    now: datetime


def arm_words(arm: str) -> tuple[frozenset[str], frozenset[str]]:
    """(T, U) of an arm, by the spec's text: set A is words 0-2, set B words 3-5."""
    a, b = frozenset(ALL_WORDS[:3]), frozenset(ALL_WORDS[3:6])
    return (a, b) if arm == "A" else (b, a)


@st.composite
def pilot_specs(draw, *, max_learners: int = 4) -> PilotSpec:
    """A pilot's world that satisfies J of OUT-P1 and nothing more, built from the oracle's rules: every lesson's frozen `heldOut` is the
    set that S1 gives at its start, plans and utterances stay outside it, and a lesson that started before the window was closed
    before it opened. Times are distinct seconds, so that nothing ties."""
    arms = tuple("".join(("ABBA", "BAAB", "AABB", "BBAA")))
    count = draw(st.integers(1, max_learners))
    learners = []
    for n in range(1, count + 1):
        enrolled_at = at(days=1, minutes=n)
        arm = arms[n - 1]
        taught, held = arm_words(arm)
        end_kind = draw(st.sampled_from(["active", "active", "completed", "withdrawn"]))
        window = WINDOW_AT + timedelta(minutes=n) if end_kind == "completed" or draw(st.booleans()) else None
        end_at = None
        if end_kind == "completed":
            end_at = window + timedelta(days=8, minutes=n)
        elif end_kind == "withdrawn":
            end_at = (window or at(days=draw(st.integers(2, 25)))) + timedelta(hours=1, minutes=n)
        starts = [at(days=draw(st.sampled_from([2, 5, 8, 12, 14, 19, 20])), hours=draw(st.sampled_from([0, 5])), minutes=n)]
        if window is not None:
            starts += [window + timedelta(hours=draw(st.sampled_from([1, 24, 72])), minutes=n)]
        if end_at is not None:
            starts += [end_at + timedelta(hours=draw(st.sampled_from([1, 24])), minutes=n)]
        lessons = []
        for j, start in enumerate(draw(st.lists(st.sampled_from(starts), max_size=4))):
            start += timedelta(seconds=j + 1)
            free = end_at is not None and start >= end_at
            held_out = frozenset() if free else held | (taught if window is not None and start > window else frozenset())
            allowed = [w for w in ALL_WORDS if w not in held_out]
            planned = tuple(sorted(draw(st.lists(st.sampled_from(allowed), unique=True, max_size=len(allowed)))))
            said = tuple(sorted(draw(st.lists(st.sampled_from(allowed), unique=True, max_size=len(allowed)))))
            if window is not None and start < window and not free:
                closed_at = window - timedelta(seconds=draw(st.integers(1, 3600)))
                closed_at = max(closed_at, start + timedelta(seconds=1))
            else:
                closed_at = draw(st.sampled_from([None, start + timedelta(minutes=10)]))
            lessons.append(LessonSpec(start, closed_at, planned, said, held_out))
        learners.append(LearnerSpec(n, arm, enrolled_at, window, end_kind, end_at, tuple(lessons)))
    times = [t for learner in learners for t in (learner.window_at, learner.end_at, *[x.start for x in learner.lessons]) if t is not None]
    return PilotSpec(tuple(learners), max([at(days=3), *times]) + timedelta(hours=draw(st.integers(1, 30))))


# --- the decision's data -------------------------------------------------------------------------------------------------------


@st.composite
def snapshot_tables(draw, *, children: int | None = None) -> SnapshotTables:
    """Random pilot data for a snapshot: completers with receptive results before and after the delay, lessons, latencies, incidents, reviews,
    surveys and offers. Every row names a participant key, never a child."""
    from arkacademy.outcomes.domain.rows import (
        AssessmentRow,
        CostRow,
        EndKind,
        EnrollmentRow,
        IncidentRow,
        LessonRow,
        OfferRow,
        ReviewRow,
        SurveyRow,
    )

    count = children or draw(st.integers(2, 4))
    keys = [f"participant-{n}" for n in range(1, count + 1)]
    enrollments = tuple(EnrollmentRow(key, "A" if n % 2 else "B", "typical", draw(st.sampled_from(["completed"] * 4 + ["withdrawn"])))
                        for n, key in enumerate(keys, start=1))
    assessments = []
    for key in keys:
        for test, condition in (("pre", "taught"), ("pre", "held_out"), ("delayed", "taught"), ("delayed", "held_out")):
            for item in range(2):
                assessments.append(AssessmentRow(key, test, condition, "receptive", f"w-{item:02d}", item, draw(st.booleans())))
    lessons = tuple(LessonRow(key, date(2027, 1, 18) + timedelta(days=draw(st.integers(0, 13))), draw(st.sampled_from(list(EndKind))),
                              draw(st.booleans()), draw(st.booleans()), draw(st.booleans()), draw(st.integers(0, 2)), 0, draw(st.booleans()),
                              draw(st.sampled_from([True, True, True, False])))
                    for key in keys for _ in range(draw(st.integers(0, 3))))
    return SnapshotTables(
        enrollments=enrollments, lessons=lessons, latencies_ms=tuple(draw(st.lists(st.integers(300, 4000), max_size=12))),
        incidents=tuple(IncidentRow(draw(st.booleans())) for _ in range(draw(st.integers(0, 2)))),
        reviews=tuple(ReviewRow(20, draw(st.integers(10, 20)), draw(st.integers(0, 2)), draw(st.integers(0, 2))) for _ in range(draw(st.integers(0, 2)))),
        assessments=tuple(assessments),
        surveys=tuple(SurveyRow(key, "end", draw(st.integers(1, 5)), draw(st.booleans()), draw(st.integers(0, 10)), None, None) for key in keys),
        offers=tuple(OfferRow(key, "accepted", True) for key in keys if draw(st.booleans())),
        costs=(CostRow("lesson", "model-vendor", "model", draw(st.integers(10_000, 5_000_000)), date(2027, 1, 20)),))


# --- the class pilot (OUT-2026-12-02) ---------------------------------------------------------------------------------------------


def synthetic_class_content(*, size: int = 3, blocks: tuple[str, ...] = ("ABBA", "BAAB") * 2, target: int = 8, seed: int = 11):
    """A complete, lockable class protocol: the draft's design with a ratified admission rule, the synthetic words and a list of classes."""
    from arkacademy.outcomes.domain.draft_class_protocol import draft_admission_rule, draft_class_content

    return dataclasses.replace(
        draft_class_content(), word_sets=synthetic_sets(size), randomization=tuple("".join(blocks)), randomization_seed=seed,
        target_classes=target, admission=dataclasses.replace(draft_admission_rule(), ratified=True))
