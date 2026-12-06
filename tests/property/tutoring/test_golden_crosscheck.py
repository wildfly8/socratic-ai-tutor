"""T140: random lessons of the real domain, through the real codec, against `007-evaluation`'s hard assertions.

`tests/golden/predicates.py` reads the trace of an invariant (TUT-I1 to TUT-I10, and TUT-P1 to TUT-P3 where a log can show them) from the
session events of the published language alone, independently of the aggregate's state. Here the logs are the real domain's: a seeded
random tutor and learner play lessons (every label, every kind of contribution, pauses, resumes after short and long gaps, early ends,
budgets that run out) through `decide` and `evolve`; each event goes through `encode_event` and `decode_event` (the round trip must be
the identity, and `rehydrate` of the decoded log must give the state the lesson holds); the rows become `SessionEvent`s exactly as the
contract publishes them, and every assertion must pass. The `resume` channel of TUT-I8 is observed for real: `resume` of the state
rebuilt from the decoded log equals `resume` of the live state after every command.

A disagreement is a finding for the context that owns the assertion or the language: this test is a read of the two against each other,
not evidence of an invariant (it carries no marker). `CROSSCHECK_LESSONS` raises the number of lessons (the default is a quick run).
Synthetic claims and words throughout.
"""

from __future__ import annotations

import dataclasses
import os
import random
from datetime import datetime

import pytest

from socratic_ai_tutor.evaluation.domain.session_log import LogView, SessionEvent, SpokenUtterance, Violation
from socratic_ai_tutor.shared.result import Rejection
from socratic_ai_tutor.tutoring.contracts import decode_event, encode_event
from socratic_ai_tutor.tutoring.domain import (
    Audience,
    Band,
    EndReason,
    Event,
    Label,
    LessonSession,
    MoveType,
    PauseReason,
    PlanParams,
    Status,
    allowed,
    policy,
    rehydrate,
    resume,
)
from tests.golden.logs import concealment_records
from tests.golden.predicates import INVARIANTS
from tests.property.tutoring.factories import (
    ERRS,
    HEDGED,
    HELD,
    NEUTRAL,
    PART,
    SAYS,
    VAGUE,
    Lesson,
    full_plan,
    two_claims_plan,
    validity_plan,
)

LESSONS = int(os.environ.get("CROSSCHECK_LESSONS", "120"))
CHECKED = ("TUT-I1", "TUT-I2", "TUT-I3", "TUT-I4", "TUT-I5", "TUT-I6", "TUT-I7", "TUT-I8", "TUT-I9", "TUT-I10", "TUT-P1", "TUT-P2", "TUT-P3")
# the labels a learner's contribution gets, by weight; a Stop and a Disclosure are rare, as they are in a lesson
LABELS = ((Label.CLAIM, 52), (Label.UNCERTAIN, 9), (Label.QUESTION, 9), (Label.OFF_TOPIC, 7), (Label.FRUSTRATED, 7), (Label.SILENCE, 9),
          (Label.STOP, 3), (Label.DISCLOSURE, 2))
CLOSES = (EndReason.GUARDIAN_STOPPED, EndReason.CONSENT_REVOKED, EndReason.ABANDONED, EndReason.PROTOCOL_WINDOW)


def a_plan(rng: random.Random):
    params = PlanParams(redirects=rng.randint(0, 3), follow_ups=rng.randint(0, 3), frustration_threshold=rng.randint(2, 6),
                        budget_s=rng.choice((120, 300, 900, 1800, 1800)), wrap_up_reserve_s=rng.choice((20, 60)), discard_gap_s=rng.choice((5, 30, 120)))
    options = {"params": params, "audience": rng.choice(list(Audience)), "held_out": rng.choice(((), (HELD,)))}
    return rng.choice((validity_plan, two_claims_plan, full_plan))(**options)


def what_the_learner_says(rng: random.Random, state: LessonSession, label: Label) -> str | None:
    if label is Label.SILENCE:
        return None
    claim = state.q.claim.claim_id if state.q is not None else ""
    if label in (Label.CLAIM, Label.UNCERTAIN):
        return rng.choice([SAYS.get(claim, VAGUE), ERRS.get(claim, VAGUE), PART.get(claim, VAGUE), VAGUE, HEDGED])
    return "I am not sure." if label is Label.UNCERTAIN else {
        Label.QUESTION: "What do you mean by that?", Label.OFF_TOPIC: "What is for lunch today?", Label.STOP: "I want to stop now.",
        Label.FRUSTRATED: "This is annoying and I give up.", Label.DISCLOSURE: "Something happened to me that I need to tell someone."}[label]


def what_the_tutor_says(rng: random.Random, state: LessonSession, move: MoveType) -> str:
    """A text no concealed term is in, except that the move which credits or explains a question may state its claim's term."""
    if move in (MoveType.ACKNOWLEDGE, MoveType.EXPLAIN) and state.q is not None and rng.random() < 0.5:
        form = next(c for c in state.plan.claims if c.ref == state.q.claim).terms[0].forms[0]
        return f"Yes, that is what we call {form}."
    return NEUTRAL


def play(rng: random.Random, lesson: Lesson, turns: int) -> None:
    """The lesson goes on for at most `turns` commands, from a tutor that mostly follows the policy and a learner that says anything."""
    for _ in range(turns):
        s = lesson.state
        assert s is not None
        if s.status.terminal:
            return
        lapse = rng.choices((None, 0, 1, 8, 40, 400), (50, 10, 20, 15, 4, 1))[0]  # mostly a few seconds, now and then a long wait
        if s.status is Status.PAUSED:
            lesson.resume(gap_s=rng.choice((0, 5, 60, 500)), advance=lapse)
            continue
        roll = rng.random()
        if roll < 0.04:
            lesson.pause(rng.choice(list(PauseReason)), advance=lapse)
        elif roll < 0.07:
            lesson.resume(gap_s=rng.choice((0, 5, 60, 500)), advance=lapse)
        elif roll < 0.075:
            lesson.end(rng.choice(CLOSES), advance=lapse)
        elif moves := allowed(s):
            chosen = policy(s)
            assert chosen is not None
            move = chosen.move if rng.random() < 0.93 else rng.choice(sorted(moves))
            outcome = lesson.say(move, what_the_tutor_says(rng, s, move), advance=lapse)
            assert not isinstance(outcome, Rejection), (move, outcome)
        elif s.phase.awaiting and not s.reengage:
            label = rng.choices([name for name, _ in LABELS], [weight for _, weight in LABELS])[0]
            band = Band.LOW if rng.random() < 0.15 else Band.HIGH
            outcome = lesson.hear(label, what_the_learner_says(rng, s, label), band, advance=lapse)
            assert not isinstance(outcome, Rejection), (label, outcome)
        else:  # nothing the tutor may say and the learner is not awaited: the lesson is stuck, which a session never is
            pytest.fail(f"no move and no contribution is possible in {s.phase}")


def stamp(at: datetime) -> str:
    return at.isoformat()


def the_view(lesson: Lesson) -> tuple[LogView, list[Event]]:
    """The published rows of the lesson's log, as the harness would read them; the decoded events are returned for the comparison."""
    events: list[SessionEvent] = []
    decoded: list[Event] = []
    matches = []
    for number, event in enumerate(lesson.log, start=1):
        row = encode_event(event)
        back = decode_event(row.type_ref, row.cmd_id, row.at, row.payload)
        assert back == event, row.type_ref  # the codec round trip is the identity
        decoded.append(back)  # type: ignore[arg-type]
        events.append(SessionEvent(number, row.cmd_id, row.type_ref.split("@")[0], stamp(row.at), row.payload, f"evt-{number}"))
        if row.type_ref.startswith("SessionResumed"):  # the context after the command, from the store alone, against the live one
            live = rehydrate(lesson.log[:number])
            assert live is not None
            matches.append({"matches_store": resume(live) == resume(rehydrate(decoded))})  # type: ignore[arg-type]
    spoken = tuple(SpokenUtterance(str(e.payload["text"]), e.event_id) for e in events if e.type == "MoveCommitted")
    channels = {"concealment": concealment_records(events[0].payload["plan"])}
    if matches:
        channels["resume"] = tuple(matches)
    return LogView(tuple(events), spoken, channels), decoded


def a_reaction_still_owed(view: LogView, found: Violation) -> bool:
    """`TUT-P3` flags a response that no move, pause or close follows before the next response, as long as some event follows it. A log that
    is read after a response and a resume (a client that reconnects while the tutor has not yet spoken) ends in such a window with no later
    response to close it: that is a turn still open, which is not a skipped reaction. Only a window that a later response closes counts."""
    return (found.detail == "a_response_got_no_reaction" and found.at is not None
            and not any(e.type == "ResponseRecorded" for e in view.events[found.at + 1:]))


def what_the_assertions_find(view: LogView) -> list[tuple[str, Violation]]:
    return [(name, v) for name in CHECKED for v in INVARIANTS[name](view) if not a_reaction_still_owed(view, v)]


def disagreements(seed: int) -> list[str]:
    rng = random.Random(seed)
    lesson = Lesson(plan=a_plan(rng), step_s=rng.choice((1.0, 3.0, 15.0)))
    play(rng, lesson, rng.randint(5, 90))
    view, decoded = the_view(lesson)
    assert rehydrate(decoded) == lesson.state  # type: ignore[arg-type]
    return [f"seed {seed} {name} at {v.at}: {v.detail}" for name, v in what_the_assertions_find(view)]


def test_the_real_domains_logs_pass_the_golden_assertions_through_the_real_codec() -> None:
    found = [line for seed in range(LESSONS) for line in disagreements(seed)]
    assert not found, "\n".join(found[:20])


def test_the_lessons_reach_every_kind_of_ending_and_every_kind_of_move() -> None:
    """The cross-check is only as good as the lessons it reads: over the seeds, every move and every way a session ends is played."""
    moves: set[str] = set()
    ends: set[tuple[str, str | None]] = set()
    labels: set[str] = set()
    for seed in range(max(LESSONS, 120)):
        rng = random.Random(seed)
        lesson = Lesson(plan=a_plan(rng), step_s=rng.choice((1.0, 3.0, 15.0)))
        play(rng, lesson, rng.randint(5, 90))
        for event in lesson.log:
            kind = type(event).__name__
            if kind == "MoveCommitted":
                moves.add(event.move.value)  # type: ignore[attr-defined]
            elif kind == "SessionClosed":
                ends.add((event.status.value, event.reason.value if event.reason else None))  # type: ignore[attr-defined]
            elif kind == "ResponseRecorded":
                labels.add(event.label.value)  # type: ignore[attr-defined]
    assert moves == {m.value for m in MoveType}
    assert labels == {name.value for name, _ in LABELS}
    assert ("Completed", None) in ends and {reason for _, reason in ends} >= {"LearnerStopped", "TimeBudget", "Safety", "GuardianStopped"}


def tampered(view: LogView, position: int, **changes: object) -> LogView:
    """The view with the payload of the event at `position` changed in the given keys."""
    events = list(view.events)
    events[position] = dataclasses.replace(events[position], payload={**events[position].payload, **changes})
    return dataclasses.replace(view, events=tuple(events))


def test_the_assertions_see_what_a_tampered_log_gets_wrong() -> None:
    """The cross-check can fail: a log of a lesson that credits a claim after a scaffold, with one field changed, is flagged by the assertion
    of the invariant the field belongs to (and the untouched log by none)."""
    lesson = Lesson(plan=validity_plan())
    lesson.to_question()
    lesson.must(lesson.hear(Label.CLAIM, VAGUE))
    lesson.must(lesson.say(MoveType.SCAFFOLD))
    lesson.must(lesson.hear(Label.CLAIM, SAYS["c-validity"]))
    lesson.must(lesson.say(MoveType.ACKNOWLEDGE))
    lesson.must(lesson.say(MoveType.SUMMARISE))
    lesson.must(lesson.say(MoveType.WRAP_UP))
    view, _ = the_view(lesson)
    assert what_the_assertions_find(view) == []
    kinds = [e.type + (":" + str(e.move) if e.move else "") for e in view.events]
    scaffold, frame, resolved = kinds.index("MoveCommitted:Scaffold"), kinds.index("MoveCommitted:Frame"), kinds.index("QuestionResolved")
    first_response = kinds.index("ResponseRecorded")
    flagged = {
        "TUT-I1": dataclasses.replace(view, events=(*view.events, dataclasses.replace(view.events[frame], version=len(view.events) + 1,
                                                                                    cmd_id="after-the-close"))),
        "TUT-I4": tampered(view, scaffold, ladder_after=3),
        "TUT-I6": tampered(view, frame, text="Let us talk about what is valid."),
        "TUT-I7": tampered(view, resolved, evidence="Explained"),
        "TUT-I9": tampered(view, first_response, label="Stop"),  # the scaffold that follows is a teaching move after a stop
        "TUT-P1": tampered(view, frame, verdict={**view.events[frame].payload["verdict"], "text_hash": "0" * 64}),
    }
    for name, broken in flagged.items():
        assert INVARIANTS[name](broken), name


def test_a_turn_still_open_is_not_a_skipped_reaction_but_a_skipped_reaction_is() -> None:
    """A log that ends after a response and a resume (a client reconnects while the tutor has not yet spoken) leaves `TUT-P3`'s window
    without a reaction and without a later response to close it: neither the cross-check nor 007's predicate counts that open turn. The same window closed by
    a later response is a reaction that was skipped, and it is counted."""
    lesson = Lesson(plan=validity_plan())
    lesson.to_question()
    lesson.must(lesson.hear(Label.CLAIM, VAGUE))
    lesson.must(lesson.resume(gap_s=5))
    view, _ = the_view(lesson)
    assert INVARIANTS["TUT-P3"](view) == []  # 007's predicate no longer flags the open turn either (aligned 2026-12-05)
    assert what_the_assertions_find(view) == []
    lesson.must(lesson.say(MoveType.RE_ENGAGE))  # the first move after a resume, and then the reaction to the response
    lesson.must(lesson.say(MoveType.SCAFFOLD))
    lesson.must(lesson.hear(Label.CLAIM, VAGUE))
    view, _ = the_view(lesson)
    assert what_the_assertions_find(view) == []  # the tutor reacted before the second response
    first, second = [i for i, e in enumerate(view.events) if e.type == "ResponseRecorded"]
    skipped = dataclasses.replace(view, events=tuple(e for i, e in enumerate(view.events) if not first < i < second or e.type != "MoveCommitted"))
    assert "TUT-P3" in [name for name, _ in what_the_assertions_find(skipped)]
