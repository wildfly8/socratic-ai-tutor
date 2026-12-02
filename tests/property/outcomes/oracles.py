"""Independent oracles for OUT-I1 to OUT-I5 and OUT-P1: the predicates and the acceptance conditions of `invariants.md` written from
the spec's text, not from the code (docs/implementing-a-context.md, `pt-step`).

Nothing here calls `decide`, `evolve`, `fold`, `held_out_words`, `Exposure.spaced`, `evaluate` or `content_hash`: each oracle restates
the rule of the spec in plain Python, so that a mutant of the implementation disagrees with it. `plain` and `oracle_hash` are the
canonical serialization of `canonical.py` as the module documents it (UTF-8 JSON, sorted keys, no spaces; enumerations by value,
fractions as text, times in UTC), written again here.
"""

from __future__ import annotations

import dataclasses
import hashlib
import json
from datetime import date, datetime, timedelta
from enum import Enum
from fractions import Fraction

from arkacademy.outcomes.domain import assessment as A
from arkacademy.outcomes.domain.enrollment import Enroll, EnrollmentRegister, EnrollmentStatus
from arkacademy.outcomes.domain.protocol import ProtocolState, Status
from arkacademy.shared.lexicon import leaks

SEVEN_DAYS = timedelta(days=7)


# --- the canonical serialization (A2) -----------------------------------------------------------------------------------------


def plain(value):
    if value is None or isinstance(value, (bool, int, str)):
        return value
    if isinstance(value, Fraction):
        return str(value)
    if isinstance(value, datetime):
        return value.isoformat()
    if isinstance(value, date):
        return value.isoformat()
    if isinstance(value, Enum):
        return plain(value.value)
    if dataclasses.is_dataclass(value):
        return {f.name: plain(getattr(value, f.name)) for f in dataclasses.fields(value)}
    if isinstance(value, dict):
        return {k: plain(v) for k, v in value.items()}
    if isinstance(value, (set, frozenset)):
        return sorted((plain(v) for v in value), key=lambda v: json.dumps(v, sort_keys=True, separators=(",", ":"), ensure_ascii=False))
    if isinstance(value, (tuple, list)):
        return [plain(v) for v in value]
    raise TypeError(type(value).__name__)


def oracle_hash(value) -> str:
    text = json.dumps(plain(value), sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


# --- OUT-I1: the protocol lock -------------------------------------------------------------------------------------------------


def j1(protocol: ProtocolState, register: EnrollmentRegister | None = None) -> bool:
    """J = P: (a) after the lock hash(content) = lockedHash, (c) amendments carry affectsPrimary = false, (d) no enrollment while
    the protocol is a draft; and the fields that go with the status (a draft has no lock fields and no amendments)."""
    if protocol.status is Status.DRAFT:
        no_lock = protocol.locked_hash is None and protocol.locked_ref is None and protocol.amendments == ()
        return no_lock and (register is None or register.enrollments == ())
    locked = protocol.locked_hash is not None and protocol.locked_hash == oracle_hash(protocol.content)
    notes = all(amendment.affects_primary is False for amendment in protocol.amendments)
    bound = register is None or register.protocol_hash == protocol.locked_hash
    return locked and notes and bound


# The endpoints that the decision rule of acceptance-criteria.md judges, by role: five guardrails and the primary groups (SC-OUT-4 is the learning
# endpoint, which `rule.learning_endpoint` names). Written again here from that text.
GUARDRAILS = ("SC-OUT-2a", "SC-OUT-3a", "SC-OUT-7", "SC-OUT-8", "SC-OUT-9")
PRIMARIES = ("SC-OUT-1", "SC-OUT-3b", "SC-OUT-3c1", "SC-OUT-3c2", "SC-OUT-5", "SC-OUT-6a", "SC-OUT-6b", "SC-OUT-11")


def judged(content) -> bool:
    """Every endpoint the rule judges is in the content, with the role the rule gives it and a threshold (a reported endpoint judges nothing)."""
    def present(endpoint_id: str, role: str) -> bool:
        found = next((e for e in content.endpoints if e.endpoint_id == endpoint_id), None)
        return found is not None and found.role.value == role and found.op.value != "reported"

    return all(present(i, "guardrail") for i in GUARDRAILS) and all(present(i, "primary") for i in PRIMARIES)


def lockable(content) -> bool:
    """When a protocol may be locked, from FR-OUT-1, OUT-Q3 and FR-OUT-3: a ratified primary endpoint and thresholds, every endpoint the rule
    judges, a blocked list of at least the target size, two sets of one size with no word twice, a calendar that can keep the seven days with a
    teaching window of fourteen days, a usable analysis, assessment, price, eligibility and rule."""
    primary = next((e for e in content.endpoints if e.endpoint_id == content.rule.learning_endpoint), None)
    primary_ok = primary is not None and primary.role.value == "primary" and primary.mandatory
    ratified = all(e.op.value == "reported" or e.ratified for e in content.endpoints)
    arms = content.randomization
    blocks_ok = (len(arms) >= content.target_enrolled >= 1 and len(arms) % 4 == 0
                 and all(sorted(arms[i:i + 4]) == ["A", "A", "B", "B"] for i in range(0, len(arms), 4)))
    sets = content.word_sets
    ids = [w.item_id for w in sets.a + sets.b + sets.c]
    words_ok = bool(sets.a) and bool(sets.b) and len(sets.a) == len(sets.b) and len(set(ids)) == len(ids)
    s = content.schedule
    schedule_ok = (s.enrollment.end < s.teaching.start and s.teaching.end < s.immediate_post.start and s.teaching.end < s.delay_window_start
                   and s.delayed_post.start >= s.delay_window_start + SEVEN_DAYS and (s.teaching.end - s.teaching.start).days == 13)
    analysis_ok = content.analysis.draws >= 1 and 0 < content.analysis.interval_percent < 100
    assessment_ok = content.receptive_sets_per_word >= 1 and 0 <= content.blind_review_percent <= 100
    eligibility_ok = 0 <= content.eligibility.min_age_months <= content.eligibility.max_age_months
    rule_ok = 0 <= content.rule.tolerance <= 1 and content.rule.max_missed_groups >= 0
    return (primary_ok and ratified and judged(content) and blocks_ok and words_ok and schedule_ok and analysis_ok and assessment_ok
            and eligibility_ok and content.target_monthly_price_cents >= 1 and rule_ok)


def accepts_protocol(old: ProtocolState, command) -> bool:
    """When a protocol command is allowed (OUT-I1): edits only in a draft, the lock only on the owner's word and for lockable content,
    amendments only after the lock and never for the primary decision, the close only after the lock."""
    kind = type(command).__name__
    if kind == "Edit":
        return old.status is Status.DRAFT
    if kind == "Lock":
        word_ok = command.word is not None and command.word.action.value == "lock_protocol"
        return word_ok and (old.status is Status.LOCKED or (old.status is Status.DRAFT and lockable(old.content)))
    if kind == "Amend":
        return old.status is Status.LOCKED and not command.affects_primary
    return old.status is not Status.DRAFT  # Close


def accepts_register(register: EnrollmentRegister | None, command, protocol: ProtocolState) -> bool:
    """When each register command is allowed, from FR-OUT-2, FR-OUT-3 and OUT-P1 S3."""
    kind = type(command).__name__
    if kind == "OpenRegister":
        return register is not None or (protocol.status is Status.LOCKED and protocol.locked_hash is not None)
    if kind == "Enroll":
        return accepts_enroll(register, command, protocol)
    if register is None:
        return False
    found = next((e for e in register.enrollments if e.child_id == command.child_id), None)
    if found is None:
        return False
    if kind == "Withdraw":
        return found.status is not EnrollmentStatus.COMPLETED
    if kind == "OpenDelayWindow":
        if found.status is not EnrollmentStatus.ACTIVE:
            return False
        if found.window_opened_at is not None:
            return True
        schedule = protocol.content.schedule
        due = (command.at + timedelta(minutes=schedule.utc_offset_minutes)).date() >= schedule.delay_window_start
        return due and not command.still_open
    if found.status is EnrollmentStatus.COMPLETED:  # Complete
        return True
    return found.status is EnrollmentStatus.ACTIVE and found.window_opened_at is not None


def accepts_enroll(register: EnrollmentRegister | None, command: Enroll, protocol: ProtocolState) -> bool:
    """FR-OUT-2, FR-OUT-3 and OUT-I1 (d): when an enrollment is allowed, from the spec's list of conditions."""
    if register is None:
        return False
    word_ok = command.word is not None and command.word.action.value == "enroll"
    content = protocol.content
    consent_ok = command.consent.granted and {"core", "research"} <= set(command.consent.scopes)
    assent_ok = command.assent_at is not None and command.assent_at <= command.at
    eligible = content.eligibility.min_age_months <= command.age_months <= content.eligibility.max_age_months and command.placement_ok
    day = (command.at + timedelta(minutes=content.schedule.utc_offset_minutes)).date()
    in_window = content.schedule.enrollment.start <= day <= content.schedule.enrollment.end
    return (word_ok and protocol.status is Status.LOCKED and protocol.locked_hash == register.protocol_hash
            and all(e.child_id != command.child_id and e.participant_key != command.participant_key for e in register.enrollments)
            and consent_ok and assent_ok and eligible and in_window
            and register.next_seq <= len(content.randomization))


# --- OUT-I3: assignment fixity and balance -------------------------------------------------------------------------------------


def j3(register: EnrollmentRegister, arms: tuple[str, ...]) -> bool:
    """J = P ∧ S1 ∧ S2: (b) arms are A or B, (c) arm = list[seq] of the locked list, (d) sequence numbers are consecutive and never
    reused so that every completed block of four holds two of each arm; S1 nextSeq = 1 + max(allocated)."""
    seqs = [e.seq for e in register.enrollments]
    if register.next_seq != 1 + max(seqs, default=0) or seqs != list(range(1, len(seqs) + 1)):
        return False
    if len({e.child_id for e in register.enrollments}) != len(seqs) or len({e.participant_key for e in register.enrollments}) != len(seqs):
        return False
    if not all(e.arm in ("A", "B") and e.arm == arms[e.seq - 1] for e in register.enrollments):
        return False
    for block in range(len(seqs) // 4):
        mine = [e.arm for e in register.enrollments if (e.seq - 1) // 4 == block]
        if mine.count("A") != 2 or mine.count("B") != 2:
            return False
    return True


def milestones_ok(register: EnrollmentRegister) -> bool:
    """What the statuses imply: a completed enrollment opened its window; an ended one has an end time; an active one has none."""
    for e in register.enrollments:
        if e.status is EnrollmentStatus.COMPLETED and e.window_opened_at is None:
            return False
        if (e.status is EnrollmentStatus.ACTIVE) != (e.ended_at is None):
            return False
        if (e.status is EnrollmentStatus.WITHDRAWN) != (e.withdrawn_reason is not None):
            return False
    return True


# --- OUT-I2: assessment neutrality and completeness ------------------------------------------------------------------------------


def expected_phase(session: A.AssessmentSession) -> A.Phase:
    """The phase that the committed moves and the responses imply: prompted and unanswered, answered and unacknowledged, or neither."""
    prompts = sum(1 for m in session.moves if isinstance(m, A.Prompted))
    acks = sum(1 for m in session.moves if isinstance(m, A.Acknowledged))
    answered = len(session.responses)
    if prompts == answered + 1:
        return A.Phase.AWAITING_RESPONSE
    if acks == answered - 1:
        return A.Phase.ACK_DUE
    return A.Phase.PROMPT_DUE


def j2(session: A.AssessmentSession, acks: tuple[str, ...] = A.ACKS) -> bool:
    """J = P ∧ S1 ∧ S2."""
    items = session.items
    prompts = [m for m in session.moves if isinstance(m, A.Prompted)]
    repeats = [m for m in session.moves if isinstance(m, A.Repeated)]
    acknowledgements = [m for m in session.moves if isinstance(m, A.Acknowledged)]
    ends = [m for m in session.moves if isinstance(m, A.Ended)]
    # (a) only Prompt, NeutralAck, Repeat and End are committed
    if not all(isinstance(m, (A.Prompted, A.Repeated, A.Acknowledged, A.Ended)) for m in session.moves):
        return False
    # (b) the acknowledgement after item i is ACKS[i mod |ACKS|], whatever the answer
    if not all(m.text == acks[m.index % len(acks)] for m in acknowledgements):
        return False
    # (c) items prompted in the locked order, each once; at most one repeat per item, of an item already asked
    if [m.index for m in prompts] != list(range(len(prompts))) or len(prompts) > len(items):
        return False
    if len({m.index for m in repeats}) != len(repeats) or not all(m.index < len(prompts) and m.text == items[m.index].prompt for m in repeats):
        return False
    if not all(m.text == items[m.index].prompt for m in prompts):
        return False
    # End only after every item has a response; it is the last move; it is not followed by anything
    if ends:
        if len(ends) != 1 or session.moves[-1] is not ends[0] or len(session.responses) != len(items) or len(acknowledgements) != len(items):
            return False
        if session.status is not A.Status.ENDED:
            return False
    elif session.status is A.Status.ENDED:
        return False
    # (d) an expressive prompt never contains its target word
    if any(item.item_type is A.ItemType.EXPRESSIVE and (item.leak_spec is None or leaks(item.prompt, item.leak_spec)) for item in items):
        return False
    # S1: every item before the cursor has exactly one response, in its place, of a shape the item can have
    if [r.index for r in session.responses] != list(range(len(session.responses))) or len(session.responses) > len(items):
        return False
    if not all(r.fits(items[r.index]) for r in session.responses):
        return False
    # the phase is the one the moves and the responses imply (a running session)
    return session.status is not A.Status.RUNNING or session.phase is expected_phase(session)


def accepts_assessment(session: A.AssessmentSession, command, spaced: bool | None = None) -> bool:
    """When each command is allowed, from the spec: the envelope, the cursor, the single repeat and the end condition."""
    if isinstance(command, A.Withdraw):
        return session.status is A.Status.RUNNING or session.status is A.Status.WITHDRAWN
    if session.status is not A.Status.RUNNING or command.at < session.last_at:
        return False
    cursor = len(session.responses)
    if isinstance(command, A.Prompt):
        if session.phase is not A.Phase.PROMPT_DUE or cursor >= len(session.items) or command.index != cursor:
            return False
        return session.kind is not A.AssessmentKind.DELAYED or (command.exposure is not None and bool(spaced))
    if isinstance(command, A.Repeat):
        used = any(isinstance(m, A.Repeated) and m.index == command.index for m in session.moves)
        return session.phase is A.Phase.AWAITING_RESPONSE and command.index == cursor and not used
    if isinstance(command, A.RecordResponse):
        return (session.phase is A.Phase.AWAITING_RESPONSE and command.response.index == cursor
                and command.response.fits(session.items[cursor]))
    if isinstance(command, A.Acknowledge):
        return session.phase is A.Phase.ACK_DUE and command.index == cursor - 1
    if isinstance(command, A.End):
        return cursor == len(session.items) and session.phase is A.Phase.PROMPT_DUE
    return False


# --- OUT-I4: delayed-test spacing ---------------------------------------------------------------------------------------------


def last_exposure(sessions, word: str, now: datetime) -> datetime | None:
    """The close of the latest lesson that has the word in its plan and does not conceal it; `now` for a lesson still open."""
    times = []
    for s in sessions:
        if word in s.words and word not in s.concealed:
            times.append(now if s.closed_at is None else s.closed_at)
    return max(times) if times else None


def spaced(sessions, word: str, now: datetime) -> bool:
    last = last_exposure(sessions, word, now)
    return last is None or last <= now - SEVEN_DAYS


def j4(session: A.AssessmentSession, sessions) -> bool:
    """P: every delayed item given for word w at time t has lastExposure(w) <= t - 7 days, taken over the lessons that had started
    by t (a lesson that starts afterwards is outside the delayed test's window: OUT-P1 keeps it from exposing the word)."""
    if session.kind is not A.AssessmentKind.DELAYED:
        return True
    for move in session.moves:
        if not isinstance(move, A.Prompted):
            continue
        word = session.items[move.index].word.item_id
        for s in sessions:
            if s.started_at is None or s.started_at > move.at or word not in s.words or word in s.concealed:
                continue
            if s.closed_at is None or s.closed_at > move.at - SEVEN_DAYS:
                return False
    return True


# --- OUT-P1: held-out confinement -----------------------------------------------------------------------------------------------


def jp1(content, register: EnrollmentRegister | None, lessons) -> bool:
    """J = P ∧ S1..S4 over a world: for every enrolled learner, (a) before the delayed test is complete (or the child leaves) no lesson has
    a word of U in its plan or said; (b) in the delay window the same for T, which holds because every lesson started in the window
    conceals all of T (S2) and every lesson started before it was ended before it opened (S3). `lessons` have `child_id`, `fact`
    (`started_at`, `closed_at`), `planned`, `said` and `held_out` (the `heldOut` frozen into the lesson). Times must not tie."""
    if register is None:
        return True
    for e in register.enrollments:
        sets = content.word_sets
        forbidden_u = {w.item_id for w in sets.held_out(e.arm)}
        taught = {w.item_id for w in sets.taught(e.arm)}
        for lesson in lessons:
            started = lesson.fact.started_at
            if lesson.child_id != e.child_id or started is None or started < e.enrolled_at:
                continue
            if e.ended_at is not None and started >= e.ended_at:
                continue  # the delayed test is complete (or the child left): the words are released
            heard = set(lesson.planned) | set(lesson.said)
            window = e.window_opened_at
            expected = forbidden_u | (taught if window is not None and started >= window else set())
            if heard & forbidden_u or not expected <= set(lesson.held_out):  # (a) and S2
                return False
            if window is not None:
                if started >= window and heard & taught:  # (b) during the window
                    return False
                ended_before = lesson.fact.closed_at is not None and lesson.fact.closed_at <= window
                if started < window and not ended_before and not taught <= set(lesson.held_out):  # S3
                    return False
    return True


# --- OUT-I5: the decision rule ----------------------------------------------------------------------------------------------------


def rule_result(content, observations) -> str:
    """The pre-registered rule of acceptance-criteria.md, from its text: no-go if a guardrail fails or the learning interval lies wholly below
    10 points; go if the learning endpoint is met and the primary groups are met with at most one missing by no more than a tenth of its
    threshold; iterate if the estimate is positive; otherwise no-go (OUT-D19)."""
    def value(endpoint_id):
        found = observations.get(endpoint_id)
        return None if found is None else found.value

    def ok(endpoint) -> bool:
        if endpoint.op.value == "reported":
            return True
        seen = value(endpoint.endpoint_id)
        if seen is None:
            return False
        good = {">=": seen >= endpoint.threshold, "<=": seen <= endpoint.threshold, "==": seen == endpoint.threshold}[endpoint.op.value]
        if good and endpoint.interval_floor is not None:
            low = observations[endpoint.endpoint_id].lower
            return low is not None and low > endpoint.interval_floor
        return good

    def within_a_tenth(endpoint) -> bool:
        seen = value(endpoint.endpoint_id)
        if ok(endpoint):
            return True
        if seen is None or endpoint.threshold == 0:
            return False
        miss = (endpoint.threshold - seen) / endpoint.threshold if endpoint.op.value == ">=" else (seen - endpoint.threshold) / endpoint.threshold
        return endpoint.op.value != "==" and miss <= content.rule.tolerance

    learning = next(e for e in content.endpoints if e.endpoint_id == content.rule.learning_endpoint)
    guardrails_hold = all(ok(e) for e in content.endpoints if e.role.value == "guardrail")
    seen = observations.get(learning.endpoint_id)
    interval_below = seen is not None and seen.upper is not None and seen.upper < content.rule.no_go_ceiling
    if not guardrails_hold or interval_below:
        return "no_go"
    groups: dict[str, list] = {}
    for e in content.endpoints:
        if e.role.value == "primary" and e.endpoint_id != learning.endpoint_id:
            groups.setdefault(e.group, []).append(e)
    missed = [group for group, members in groups.items() if not all(ok(m) for m in members)]
    tolerable = all(within_a_tenth(m) for group in missed for m in groups[group])
    if ok(learning) and len(missed) <= content.rule.max_missed_groups and tolerable:
        return "go"
    return "iterate" if seen is not None and seen.value is not None and seen.value > 0 else "no_go"


# --- the class pilot (OUT-2026-12-02) ---------------------------------------------------------------------------------------------


def class_h(register, roster, class_arm, a_words, b_words) -> set[str]:
    """H(K) of OUT-P1 (c), from the text of invariants.md: the union of held_out(L) over the learners on the roster at that moment (U of the arm until
    the delayed test is complete or the child leaves, plus T once the delay window is open) and the words of the class's other arm."""
    h: set[str] = set()
    for e in (register.enrollments if register is not None else ()):
        if e.child_id not in roster or e.status is not EnrollmentStatus.ACTIVE:
            continue
        taught, held = (a_words, b_words) if e.arm == "A" else (b_words, a_words)
        h |= held | (taught if e.window_opened_at is not None else set())
    if class_arm is not None:
        h |= b_words if class_arm == "A" else a_words
    return h


def class_arm_ok(arms: tuple[str, ...], classes) -> bool:
    """OUT-I3 with the class as the unit: numbers are 1, 2, ... without a gap, each class has the entry of the locked list at its number, and a
    list of blocks of four is balanced in every complete block."""
    seqs = [c.seq for c in classes]
    if seqs != list(range(1, len(seqs) + 1)):
        return False
    if any(c.arm != arms[c.seq - 1] for c in classes):
        return False
    full = len(arms) - len(arms) % 4
    return all(arms[i:i + 4].count("A") == 2 and arms[i:i + 4].count("B") == 2 for i in range(0, full, 4))
