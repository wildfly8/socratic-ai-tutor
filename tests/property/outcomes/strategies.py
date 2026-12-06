"""Factories and generators for the outcomes context (specs/008-outcomes T010, T101): protocols, cohorts, schedules and sessions.

Everything is synthetic: invented inquiries and claims (`inq-a1/c1`, `inq-b2/c1`, ...), learners (`learner-synthetic-1`) and times.
Times are counted from `BASE`, 10:00 UTC on Monday 2027-01-11, the first day of the synthetic protocol's enrollment window; the
schedule's fixed offset is zero, so the learners' calendar day is the UTC day, and every other day of the schedule is counted from the
learner's own enrollment day.

The `*_states` strategies draw states that satisfy the strengthened invariant J of an invariant and nothing else (every other field
arbitrary, reachable or not); they are built from the oracles' text (`oracles.py`), never by running `decide`, so that `pt-step`
starts from every J-state and not only from the ones the commands reach (docs/implementing-a-context.md).
"""

from __future__ import annotations

import dataclasses
import hashlib
from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta
from fractions import Fraction

from hypothesis import strategies as st

from socratic_ai_tutor.outcomes.domain import assessment as A
from socratic_ai_tutor.outcomes.domain import enrollment as E
from socratic_ai_tutor.outcomes.domain.claims import AssessedClaim, ClaimKey, ClaimPin, InquiryPin, ItemSets
from socratic_ai_tutor.outcomes.domain.draft_protocol import draft_content, draft_endpoints, draft_schedule
from socratic_ai_tutor.outcomes.domain.enrollment import (
    ConsentFacts,
    Enroll,
    Enrollment,
    EnrollmentRegister,
    EnrollmentStatus,
)
from socratic_ai_tutor.outcomes.domain.exposure import SessionFact
from socratic_ai_tutor.outcomes.domain.owner import OwnerAction, OwnerWord
from socratic_ai_tutor.outcomes.domain.protocol import (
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
from socratic_ai_tutor.outcomes.domain.rows import SnapshotTables
from socratic_ai_tutor.outcomes.domain.schedule import CalendarWindow, DayWindow
from socratic_ai_tutor.shared.childdata import RedactedText
from socratic_ai_tutor.shared.lexicon import TermSpec
from tests.property.outcomes import oracles

UTC = UTC
BASE = datetime(2027, 1, 11, 10, 0, tzinfo=UTC)  # a Monday, 10:00 UTC
BLOCKS = ("AABB", "ABAB", "ABBA", "BAAB", "BABA", "BBAA")
LEARNER = "learner-synthetic-1"
CHILD = LEARNER  # the code still says child_id where the learner's id is meant


def at(days: float = 0, hours: float = 0, minutes: float = 0) -> datetime:
    return BASE + timedelta(days=days, hours=hours, minutes=minutes)


def owner(action: OwnerAction, reference: str = "owner-msg-1") -> OwnerWord:
    """The owner's word, as a test (and only a test) constructs it."""
    return OwnerWord(action, reference, at(-1))


# --- claims, inquiries and the item sets ---------------------------------------------------------------------------------------------

# (inquiry id, claim id, the concealed term): four claims of each set, two to an inquiry; the inquiries of C are taught and never assessed
A_ROWS = (("inq-a1", "c1", "validity"), ("inq-a1", "c2", "soundness"), ("inq-a2", "c1", "inference"), ("inq-a2", "c2", "entailment"))
B_ROWS = (("inq-b1", "c1", "premise"), ("inq-b1", "c2", "syllogism"), ("inq-b2", "c1", "fallacy"), ("inq-b2", "c2", "contradiction"))
C_INQUIRIES = ("inq-c1", "inq-c2")


def inquiry_pin(inquiry_id: str, version: int = 1) -> InquiryPin:
    """An inquiry pinned as `003`'s synthetic inquiries are: the content hash is the SHA-256 of `<inquiry id>@<version>`."""
    return InquiryPin(inquiry_id, version, "sha256:" + hashlib.sha256(f"{inquiry_id}@{version}".encode()).hexdigest())


def claim_pin(inquiry_id: str, claim_id: str, version: int = 1) -> ClaimPin:
    return ClaimPin(inquiry_pin(inquiry_id, version), claim_id)


def assessed_claim(row: tuple[str, str, str], version: int = 1) -> AssessedClaim:
    return AssessedClaim(claim_pin(row[0], row[1], version), (TermSpec((row[2],)),))


def synthetic_sets(size: int = 3) -> ItemSets:
    return ItemSets(tuple(assessed_claim(r) for r in A_ROWS[:size]), tuple(assessed_claim(r) for r in B_ROWS[:size]),
                    tuple(inquiry_pin(i) for i in C_INQUIRIES))


ALL_CLAIMS = (*(ClaimKey(r[0], r[1]) for r in A_ROWS[:3]), *(ClaimKey(r[0], r[1]) for r in B_ROWS[:3]),
              *(ClaimKey(i, "c1") for i in C_INQUIRIES))  # A: 0-2, B: 3-5, C: 6-7 of `synthetic_sets(3)`


def synthetic_schedule():
    """The draft's relative calendar with an enrollment window of five days (the owner's dates are the only dates, OUT-Q5)."""
    return dataclasses.replace(draft_schedule(), enrollment=CalendarWindow(date(2027, 1, 11), date(2027, 1, 15)))


def ratified_endpoints(tweak: int = 0):
    """The draft's endpoints, every threshold ratified; `tweak` moves the completion threshold so that two contents differ."""
    return tuple(dataclasses.replace(e, ratified=True, threshold=Fraction(70 + tweak, 100) if e.endpoint_id == "SC-OUT-1" else e.threshold)
                 for e in draft_endpoints())


def synthetic_content(*, size: int = 3, blocks: tuple[str, ...] = ("AABB",) * 6, target: int = 20, version: int = 1, seed: int = 7,
                      tweak: int = 0) -> ProtocolContent:
    """A complete, lockable protocol: the draft's calendar and rule with ratified thresholds, an enrollment window, synthetic claims, a
    list and the owner's placeholder price."""
    return dataclasses.replace(
        draft_content(), version=version, schedule=synthetic_schedule(), item_sets=synthetic_sets(size),
        randomization=tuple("".join(blocks)), randomization_seed=seed, endpoints=ratified_endpoints(tweak), target_enrolled=target,
        target_monthly_price_cents=1000)


def draft_state(content: ProtocolContent, protocol_id: str = "pilot-synthetic") -> ProtocolState:
    return ProtocolState(protocol_id, Status.DRAFT, content)


def locked_state(content: ProtocolContent, protocol_id: str = "pilot-synthetic", reference: str = "owner-msg-1",
                 amendments: tuple[Amendment, ...] = (), status: Status = Status.LOCKED) -> ProtocolState:
    return ProtocolState(protocol_id, status, content, oracles.oracle_hash(content), reference, amendments)


# --- protocols -------------------------------------------------------------------------------------------------------------------


@st.composite
def randomization_lists(draw, *, min_blocks: int = 1, max_blocks: int = 8) -> tuple[str, ...]:
    return tuple("".join(draw(st.lists(st.sampled_from(BLOCKS), min_size=min_blocks, max_size=max_blocks))))


def _flawed_sets(kind: str, size: int) -> ItemSets:
    sets = synthetic_sets(size)
    if kind == "empty":
        return ItemSets()
    if kind == "unequal":
        return dataclasses.replace(sets, b=sets.b[:-1])
    if kind == "overlap":
        return dataclasses.replace(sets, b=(sets.a[0], *sets.b[1:]))
    if kind == "inquiry_in_both":
        return dataclasses.replace(sets, b=(assessed_claim(("inq-a1", "c9", "premise")), *sets.b[1:]))
    if kind == "c_assessed":
        return dataclasses.replace(sets, c=(inquiry_pin("inq-a1"), *sets.c))
    if kind == "no_concealed":
        return dataclasses.replace(sets, a=(AssessedClaim(sets.a[0].ref, ()), *sets.a[1:]))
    return dataclasses.replace(sets, a=(sets.a[0], assessed_claim(("inq-a1", "c2", "soundness"), version=2), *sets.a[2:]))  # pinned twice


@st.composite
def contents(draw, *, lockable: bool = True) -> ProtocolContent:
    """Protocol contents that differ in their thresholds, claims, list, seed and version. Lockable ones are complete; the others
    leave out one of the things `lock_problems` asks for."""
    blocks = draw(st.lists(st.sampled_from(BLOCKS), min_size=1, max_size=8))
    size = draw(st.integers(2, 4))
    content = synthetic_content(size=size, blocks=tuple(blocks), target=draw(st.integers(1, 4 * len(blocks))),
                                version=draw(st.integers(1, 3)), seed=draw(st.integers(0, 50)), tweak=draw(st.integers(0, 3)))
    if lockable:
        return content
    flaw = draw(st.sampled_from(["unratified", "list", "claims", "primary", "schedule", "analysis", "unjudged", "reported_guardrail",
                                 "assessment", "price", "eligibility", "rule", "teaching_window"]))
    if flaw == "unjudged":  # an endpoint that the decision rule judges is left out
        gone = draw(st.sampled_from(oracles.GUARDRAILS + oracles.PRIMARIES))
        return dataclasses.replace(content, endpoints=tuple(e for e in content.endpoints if e.endpoint_id != gone))
    if flaw == "reported_guardrail":  # a guardrail that is only reported judges nothing
        gone = draw(st.sampled_from(oracles.GUARDRAILS + oracles.PRIMARIES))
        return dataclasses.replace(content, endpoints=tuple(
            dataclasses.replace(e, op=Op.REPORTED, threshold=None) if e.endpoint_id == gone else e for e in content.endpoints))
    if flaw == "assessment":
        asked = dataclasses.replace(content.questions_per_claim, choice=0)
        return dataclasses.replace(content, **draw(st.sampled_from([{"questions_per_claim": asked}, {"blind_review_percent": 101},
                                                                    {"blind_review_percent": -1}])))
    if flaw == "price":
        return dataclasses.replace(content, target_monthly_price_cents=draw(st.sampled_from([None, 0, -1, -3])))
    if flaw == "eligibility":
        return dataclasses.replace(content, eligibility=Eligibility(bands=draw(st.sampled_from([(), ("adult", "adult"), ("child",)]))))
    if flaw == "rule":
        return dataclasses.replace(content, rule=dataclasses.replace(content.rule, **draw(st.sampled_from([
            {"tolerance": Fraction(-1, 10)}, {"tolerance": Fraction(11, 10)}, {"max_missed_groups": -1}]))))
    if flaw == "teaching_window":
        teaching = DayWindow(1, draw(st.sampled_from([10, 13, 15])))
        return dataclasses.replace(content, schedule=dataclasses.replace(content.schedule, teaching=teaching))
    if flaw == "unratified":
        return dataclasses.replace(content, endpoints=draft_endpoints())
    if flaw == "list":
        return dataclasses.replace(content, randomization=content.randomization[:-1])
    if flaw == "claims":
        return dataclasses.replace(content, item_sets=_flawed_sets(draw(st.sampled_from(
            ["empty", "unequal", "overlap", "inquiry_in_both", "c_assessed", "no_concealed", "pinned_twice"])), size))
    if flaw == "primary":
        return dataclasses.replace(content, rule=dataclasses.replace(content.rule, learning_endpoint="SC-OUT-404"))
    if flaw == "analysis":
        return dataclasses.replace(content, analysis=dataclasses.replace(content.analysis, draws=0))
    changes = draw(st.sampled_from([{"enrollment": None}, {"delay_window_start": 3}, {"delayed_post": DayWindow(18)}]))
    return dataclasses.replace(content, schedule=dataclasses.replace(content.schedule, **changes))


@st.composite
def amendments(draw) -> tuple[Amendment, ...]:
    notes = draw(st.lists(st.sampled_from(["a holiday moved a day", "a question was reworded", "a form was reprinted"]), max_size=3))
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
    """A cohort that satisfies J of OUT-I3: sequence numbers 1..n, each learner's arm the list's entry, any statuses (withdrawn
    learners keep their number)."""
    size = draw(st.integers(0, min(max_size, len(arms))))
    cohort = []
    for seq in range(1, size + 1):
        status = draw(st.sampled_from(list(EnrollmentStatus)))
        opened = at(days=21 + seq) if status is EnrollmentStatus.COMPLETED or draw(st.booleans()) else None
        cohort.append(Enrollment(
            seq, f"learner-synthetic-{seq}", f"participant-{seq}", arms[seq - 1],
            draw(st.sampled_from(["typical", "speech_language_difference"])), draw(st.integers(1, 3)), None, at(seq / 10), status, opened,
            None if status is EnrollmentStatus.ACTIVE else at(days=30 + seq),
            "owner_decision" if status is EnrollmentStatus.WITHDRAWN else None))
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
def enroll_commands(draw, learners: tuple[str, ...] = ()):
    """An enrollment that may fail any one of its conditions: no word, no or partial consent, a band the protocol does not admit (or none
    known), a minor without assent, a placement that does not qualify, a day outside the enrollment window, a learner already in the
    register. Each condition holds most of the time."""
    owner_word = draw(st.sampled_from([owner(OwnerAction.ENROLL)] * 5 + [None, owner(OwnerAction.RECORD_OFFER)]))
    scopes = draw(st.sampled_from([frozenset({"core", "research"})] * 4 + [frozenset({"core", "research", "audio"}), frozenset({"core"}),
                                                                           frozenset({"research"}), frozenset()]))
    when = at(days=draw(st.sampled_from([-3, 0, 1, 2, 3, 4, 5, 9])), hours=draw(st.sampled_from([0, 3, 14])))
    assent = draw(st.sampled_from(["none"] * 4 + ["before", "after"]))
    band = draw(st.sampled_from(["adult"] * 5 + ["minor", ""]))
    return Enroll(
        draw(st.sampled_from([*learners, "learner-synthetic-new", "learner-synthetic-other"])),
        draw(st.sampled_from(["part-new-1", "part-new-2"])),
        ConsentFacts(draw(st.sampled_from([True] * 5 + [False])), scopes, draw(st.integers(1, 3)), band),
        {"before": when - timedelta(hours=1), "none": None, "after": when + timedelta(hours=1)}[assent],
        draw(st.sampled_from([True] * 5 + [False])), draw(st.sampled_from(["typical", "speech_language_difference"])), owner_word, when)


@st.composite
def valid_enroll_commands(draw, register: EnrollmentRegister | None = None):
    """An enrollment that meets every condition (a new learner and a new participant key, an adult, inside the enrollment window)."""
    taken = 0 if register is None else len(register.enrollments)
    number = taken + 1 + draw(st.integers(0, 5))
    when = at(days=draw(st.integers(0, 4)), hours=draw(st.sampled_from([0, 3, 12])))
    return Enroll(f"learner-new-{number}", f"participant-new-{number}",
                  ConsentFacts(True, frozenset({"core", "research"}), draw(st.integers(1, 3)), "adult"), None, True,
                  draw(st.sampled_from(["typical", "speech_language_difference"])), owner(OwnerAction.ENROLL), when)


@st.composite
def register_commands(draw, register: EnrollmentRegister | None):
    """Any command on a register: valid and invalid enrollments, withdrawals, delay windows (before and after their day, with and
    without open sessions) and completions, for learners in the register and for strangers."""
    learners = () if register is None else tuple(e.child_id for e in register.enrollments)
    who = draw(st.sampled_from([*learners, "learner-synthetic-stranger"]))
    kind = draw(st.sampled_from(["enroll", "enroll", "valid", "valid", "valid", "withdraw", "window", "complete", "open"]))
    if kind == "enroll":
        return draw(enroll_commands(learners))
    if kind == "valid":
        return draw(valid_enroll_commands(register))
    if kind == "withdraw":
        return E.Withdraw(who, draw(st.sampled_from(["learner_stopped", "consent_revoked", "owner_decision"])), at(days=draw(st.integers(0, 30))))
    if kind == "window":
        still = draw(st.sampled_from([(), (), ("session-open-1",)]))
        return E.OpenDelayWindow(who, still, at(days=draw(st.sampled_from([5, 14, 15, 16, 19, 20, 30])), hours=draw(st.sampled_from([0, 14]))))
    if kind == "complete":
        return E.Complete(who, at(days=draw(st.integers(25, 32))))
    return E.OpenRegister("register-synthetic")


# --- assessment sessions -----------------------------------------------------------------------------------------------------

ASSESSED = (*A_ROWS[:3], *B_ROWS[:3])  # the claims of the questions below: item n is about claim n mod 6
RUBRIC = (A.Element("e1", (TermSpec(("first element",)),)), A.Element("e2", (TermSpec(("second element",)),)))


def choice_item(n: int, k: int = 0) -> A.Item:
    """A `choice` question about claim `n`: three options, one of which holds; the options state the claim's term, the stem does not."""
    row = ASSESSED[n % len(ASSESSED)]
    options = tuple(A.Option(f"o{j}", f"Option {j}: a statement of {row[2]}", j == (n + k) % 3) for j in range(3))
    return A.Item(f"q-{n}-c{k}", claim_pin(row[0], row[1]), A.Format.CHOICE, f"Which statement about claim {n} holds? ({k})",
                  options=options, concealed=(TermSpec((row[2],)),))


def explain_item(n: int) -> A.Item:
    row = ASSESSED[n % len(ASSESSED)]
    return A.Item(f"q-{n}-e", claim_pin(row[0], row[1]), A.Format.EXPLAIN, f"In your own words, what is the idea of claim {n}?",
                  rubric=RUBRIC, concealed=(TermSpec((row[2],)),))


ANSWER_KINDS = ("answered", "wrong", "partial", "doubtful", "refused", "none")


def answer_for(item: A.Item, index: int, *, kind: str = "answered") -> A.Response:
    """A response of the given kind that fits the item: `answered` (right), `wrong`, `partial` (some of the rubric), `doubtful` (an
    `explain` answer heard with doubt that finds nothing), `refused` or `none`. A `choice` question has no partial or doubtful answer."""
    if kind == "refused":
        return A.Response(index, A.Outcome.REFUSED)
    if kind == "none":
        return A.Response(index, A.Outcome.NO_RESPONSE)
    if item.format is A.Format.CHOICE:
        picked = next(o for o in item.options if o.correct == (kind in ("answered", "partial")))
        return A.Response(index, A.Outcome.ANSWERED, choice_id=picked.option_id, score=Fraction(1 if picked.correct else 0))
    found = {"answered": ("e1", "e2"), "partial": ("e1",)}.get(kind, ())
    grade = A.Grade.DOUBTFUL if kind == "doubtful" else A.Grade.CONFIDENT
    return A.Response(index, A.Outcome.ANSWERED, transcript=RedactedText("synthetic answer"), found=found,
                      score=Fraction(len(found), len(item.rubric)), grade=grade)


@st.composite
def item_lists(draw, *, min_size: int = 1, max_size: int = 6) -> tuple[A.Item, ...]:
    kinds = draw(st.lists(st.sampled_from(["choice", "choice", "explain"]), min_size=min_size, max_size=max_size))
    return tuple(choice_item(i, i % 2) if kind == "choice" else explain_item(i) for i, kind in enumerate(kinds))


RESPONSE_KINDS = ANSWER_KINDS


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
    shape (another format, an option that does not exist, a score that its content does not give), the end before and after the last
    item, the learner's stop. `exposure` is what a delayed prompt carries."""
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
        return A.Withdraw("learner_stopped", when)
    if index >= n:
        return A.RecordResponse(A.Response(index, A.Outcome.REFUSED), when)
    item = session.items[index]
    shape = draw(st.sampled_from(["fits", "fits", "fits", "other-format", "stranger", "forged"]))
    if shape == "fits":
        return A.RecordResponse(answer_for(item, index, kind=draw(st.sampled_from(RESPONSE_KINDS))), when)
    if shape == "other-format":
        other = explain_item(index) if item.format is A.Format.CHOICE else choice_item(index)
        return A.RecordResponse(answer_for(other, index, kind="answered"), when)
    if shape == "stranger":
        return A.RecordResponse(A.Response(index, A.Outcome.ANSWERED, choice_id="o-stranger"), when)
    if item.format is A.Format.CHOICE:  # the wrong option, scored as if it held
        wrong = next(o for o in item.options if not o.correct)
        return A.RecordResponse(A.Response(index, A.Outcome.ANSWERED, choice_id=wrong.option_id, score=Fraction(1)), when)
    return A.RecordResponse(A.Response(index, A.Outcome.ANSWERED, transcript=RedactedText("synthetic answer"), found=("e1",),
                                       score=Fraction(1), grade=A.Grade.CONFIDENT), when)  # half of the rubric, scored in full


def wrong_when_right(item: A.Item, response: A.Response) -> A.Response:
    """The response with the opposite correctness (an unanswered item becomes a right answer): the shadow of a response."""
    if response.outcome is not A.Outcome.ANSWERED:
        return answer_for(item, response.index, kind="answered")
    return answer_for(item, response.index, kind="wrong" if response.score == 1 else "answered")


# --- exposure and the delayed test ---------------------------------------------------------------------------------------------


SEVEN_DAYS = timedelta(days=7)


@st.composite
def exposure_sessions(draw, claims: list[ClaimKey], *, latest_start_day: int = 35, max_sessions: int = 5) -> tuple[SessionFact, ...]:
    """The sessions of one learner as the authoritative index holds them: closed after minutes, closed long after (a session paused for
    days), still open, with and without the claims concealed (`heldOut` frozen into the session)."""
    sessions = []
    for n in range(draw(st.integers(0, max_sessions))):
        started = at(days=draw(st.integers(0, latest_start_day)), hours=draw(st.sampled_from([0, 6, 12])))
        shape = draw(st.sampled_from(["closed", "closed", "open", "paused"]))
        closed = None if shape == "open" else started + timedelta(minutes=draw(st.sampled_from([5, 20])) if shape == "closed"
                                                                  else draw(st.sampled_from([60 * 24 * 3, 60 * 24 * 6])))
        plan = frozenset(draw(st.lists(st.sampled_from(claims), min_size=1, max_size=3)))
        concealed = frozenset(draw(st.lists(st.sampled_from(sorted(plan)), max_size=len(plan)))) if draw(st.booleans()) else frozenset()
        sessions.append(SessionFact(f"session-{n}", plan, concealed, started, closed))
    return tuple(sessions)


def delayed_items(count: int) -> tuple[A.Item, ...]:
    return tuple(choice_item(i, i % 2) if i % 2 == 0 else explain_item(i) for i in range(count))


@st.composite
def delayed_worlds(draw) -> tuple[A.AssessmentSession, tuple[SessionFact, ...]]:
    """A delayed session and the learner's sessions that satisfy J of OUT-I4 together: every item already given was given at a time
    when the claim's last exposure (over the sessions that had started) was seven days old; a session that started later may be
    exposing (it started after the item) or open. Built from the text of OUT-I4, not by running `decide`."""
    items = delayed_items(draw(st.integers(1, 5)))
    ledger = list(draw(exposure_sessions([ClaimKey.of(i.claim) for i in items], latest_start_day=45)))
    clock = at(days=40)
    moves: list = []
    responses = []
    for index, item in enumerate(items):
        claim = ClaimKey.of(item.claim)
        blocked = any(s.started_at is not None and s.started_at <= clock and s.exposes(claim)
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
    """A time for the next prompt: not before the session's last move or any session's start (time is monotone), and often exactly at,
    or one second either side of, the seven days after some session's close, which is where the rule turns."""
    floor = max([session.last_at, *[s.started_at for s in ledger if s.started_at is not None]])
    edges = [s.closed_at + SEVEN_DAYS + timedelta(seconds=d) for s in ledger if s.closed_at is not None for d in (-1, 0, 1)]
    candidates = [t for t in edges if t >= floor]
    if candidates and draw(st.booleans()):
        return draw(st.sampled_from(candidates))
    return floor + timedelta(hours=draw(st.sampled_from([0, 1, 24, 24 * 6, 24 * 8])))


# --- held-out confinement: a pilot's world ------------------------------------------------------------------------------------


WINDOW_AT = at(days=21, hours=2)  # the day the delay window starts in these worlds (day 21 after the first enrollments)


@dataclass(frozen=True)
class LessonSpec:
    start: datetime
    closed_at: datetime | None
    planned: tuple[ClaimKey, ...]
    said: tuple[ClaimKey, ...]
    held_out: frozenset[ClaimKey]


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
    people: tuple[LearnerSpec, ...]
    now: datetime


def arm_claims(arm: str) -> tuple[frozenset[ClaimKey], frozenset[ClaimKey]]:
    """(T, U) of an arm, by the spec's text: set A is claims 0-2, set B claims 3-5."""
    a, b = frozenset(ALL_CLAIMS[:3]), frozenset(ALL_CLAIMS[3:6])
    return (a, b) if arm == "A" else (b, a)


@st.composite
def pilot_specs(draw, *, max_people: int = 4) -> PilotSpec:
    """A pilot's world that satisfies J of OUT-P1 and nothing more, built from the oracle's rules: every session's frozen `heldOut` is the
    set that S1 gives at its start, plans and utterances stay outside it, and a session that started before the window was closed
    before it opened. Times are distinct seconds, so that nothing ties."""
    arms = tuple("".join(("ABBA", "BAAB", "AABB", "BBAA")))
    count = draw(st.integers(1, max_people))
    people = []
    for n in range(1, count + 1):
        enrolled_at = at(days=1, minutes=n)
        arm = arms[n - 1]
        taught, held = arm_claims(arm)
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
            allowed = [c for c in ALL_CLAIMS if c not in held_out]
            planned = tuple(sorted(draw(st.lists(st.sampled_from(allowed), unique=True, max_size=len(allowed)))))
            said = tuple(sorted(draw(st.lists(st.sampled_from(allowed), unique=True, max_size=len(allowed)))))
            if window is not None and start < window and not free:
                closed_at = window - timedelta(seconds=draw(st.integers(1, 3600)))
                closed_at = max(closed_at, start + timedelta(seconds=1))
            else:
                closed_at = draw(st.sampled_from([None, start + timedelta(minutes=10)]))
            lessons.append(LessonSpec(start, closed_at, planned, said, held_out))
        people.append(LearnerSpec(n, arm, enrolled_at, window, end_kind, end_at, tuple(lessons)))
    times = [t for person in people for t in (person.window_at, person.end_at, *[x.start for x in person.lessons]) if t is not None]
    return PilotSpec(tuple(people), max([at(days=3), *times]) + timedelta(hours=draw(st.integers(1, 30))))


# --- the decision's data -------------------------------------------------------------------------------------------------------


@st.composite
def snapshot_tables(draw, *, people: int | None = None) -> SnapshotTables:
    """Random pilot data for a snapshot: completers with `choice` and `explain` scores before and after the delay, sessions, latencies,
    incidents, reviews, surveys and offers. Every row names a participant key, never a learner."""
    from socratic_ai_tutor.outcomes.domain.rows import (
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

    count = people or draw(st.integers(2, 4))
    keys = [f"participant-{n}" for n in range(1, count + 1)]
    enrollments = tuple(EnrollmentRow(key, "A" if n % 2 else "B", "typical", draw(st.sampled_from(["completed"] * 4 + ["withdrawn"])))
                        for n, key in enumerate(keys, start=1))
    assessments = []
    for key in keys:
        for test, condition in (("pre", "taught"), ("pre", "held_out"), ("delayed", "taught"), ("delayed", "held_out")):
            for item in range(2):
                assessments.append(AssessmentRow(key, test, condition, "choice", f"inq-a1/c{item + 1}", item, Fraction(draw(st.integers(0, 1)))))
            assessments.append(AssessmentRow(key, test, condition, "explain", "inq-a1/c1", 2, Fraction(draw(st.integers(0, 2)), 2)))
    lessons = tuple(LessonRow(key, draw(st.integers(1, 14)), draw(st.sampled_from(list(EndKind))), draw(st.booleans()), draw(st.booleans()),
                              draw(st.integers(0, 2)), 0, draw(st.integers(0, 3)), draw(st.integers(0, 2)), draw(st.integers(0, 2)),
                              draw(st.integers(0, 2)), draw(st.sampled_from([True, True, True, False])))
                    for key in keys for _ in range(draw(st.integers(0, 3))))
    return SnapshotTables(
        enrollments=enrollments, lessons=lessons, latencies_ms=tuple(draw(st.lists(st.integers(300, 4000), max_size=12))),
        incidents=tuple(IncidentRow(draw(st.booleans())) for _ in range(draw(st.integers(0, 2)))),
        reviews=tuple(ReviewRow(20, draw(st.integers(10, 20)), draw(st.integers(0, 2)), draw(st.integers(0, 2))) for _ in range(draw(st.integers(0, 2)))),
        assessments=tuple(assessments),
        surveys=tuple(SurveyRow(key, "end", draw(st.integers(1, 5)), draw(st.booleans()), draw(st.integers(0, 10)), None) for key in keys),
        offers=tuple(OfferRow(key, "accepted", True) for key in keys if draw(st.booleans())),
        costs=(CostRow("session", "model-vendor", "model", draw(st.integers(10_000, 5_000_000)), date(2027, 1, 20)),))
