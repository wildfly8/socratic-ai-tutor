"""TUT-P1 (guarded speech), TUT-P2 (crash-consistent resume) and TUT-P3 (turn totality) over the real turn graph, the real committer and
the in-memory repository (specs/001-tutoring invariants.md; contracts/turn-graph.md; T030, T031, T032). The worker dies at every point
of its nodes and starts again on the checkpoint and the store; the gateway delivers again what it was not told was taken; a second
connection takes the lesson over; a model that fails in every way it can. What must hold is what the log and the speech show, never
what one run happened to do. Synthetic words only."""

from __future__ import annotations

from dataclasses import replace

import pytest

from socratic_ai_tutor.safety.contracts import Allow, GuardContext
from socratic_ai_tutor.tutoring.application import checkpoint as cp
from socratic_ai_tutor.tutoring.application.checkpoint import Draft, TurnState
from socratic_ai_tutor.tutoring.application.realization import Draft as ModelDraft
from socratic_ai_tutor.tutoring.application.realization import RealizationFailure
from socratic_ai_tutor.tutoring.application.runner import FENCED, WAITING, Submission
from socratic_ai_tutor.tutoring.domain import (
    Classification as C,
)
from socratic_ai_tutor.tutoring.domain import (
    MoveCommitted,
    ResponseRecorded,
    SessionResumed,
    Status,
    rehydrate,
)
from socratic_ai_tutor.tutoring.testing.doubles import CrashInjector, WorkerCrash
from socratic_ai_tutor.tutoring.testing.world import SESSION, TutoringWorld
from socratic_ai_tutor.voice.domain.speech import SpeakMessage, UnverifiedSpeech, VerifiedSpeech
from tests.fixtures.tutoring.crashing import CrashingLesson
from tests.fixtures.tutoring.gateway import RecordingSynthesizer, to_speak_message
from tests.fixtures.tutoring.world import SCOPE, events, lesson, moves, names, responses, say

WORDS = ("Happy?", "Brave!", "The bird flies", "Brave!")  # a hint, a confirmation and an open question, a check, the wrap-up
LABELS = {"The bird flies": C.PARTIAL}


def play(world: TutoringWorld | None = None, *, arm: tuple[str, int] | None = None, matrix: bool = False) -> CrashingLesson:
    """The canonical lesson, a response at a time; `arm` is a crash point and the number of the response it is armed before; `matrix`
    makes the worker die the first time it reaches each point, from the first response on."""
    driven = CrashingLesson(world)
    driven.world.crash.matrix = matrix
    driven.world.classifier.labels = LABELS
    for number, text in enumerate(WORDS, start=1):
        if arm is not None and arm[1] == number:
            driven.world.crash.arm(arm[0])
        driven.say(text)
    return driven


def crash_points() -> list[str]:
    """Every point of the turn graph that a canonical lesson reaches: `<node>.<before|started|after_store|after_checkpoint>`."""
    world = TutoringWorld()
    play(world)
    return sorted({f"{node}.{point}" for node, point in world.crash.reached})


POINTS = crash_points()
BASELINE = play().log()
SHAPE = play().shape()


# --- TUT-P2: exactly once, durability, fidelity and legality, at every crash point ---------------------------------------------------


@pytest.mark.invariant("TUT-P2", "integration")
def test_the_canonical_lesson_reaches_every_node_of_the_graph() -> None:
    nodes = {point.split(".")[0] for point in POINTS}
    assert nodes == {"understand", "commit_response", "decide_move", "realize", "guard_out", "commit_move", "speak", "route"}
    assert {point.split(".")[1] for point in POINTS} == {"before", "started", "after_store", "after_checkpoint"}


@pytest.mark.invariant("TUT-P2", "integration")
@pytest.mark.parametrize("response", [1, 2, 3, 4])
@pytest.mark.parametrize("point", POINTS)
def test_a_worker_that_dies_at_any_point_of_any_turn_leaves_the_log_it_would_have_left_alive(point: str, response: int) -> None:
    driven = play(arm=(point, response))
    assert driven.world.crash.fired, "the point was reached: the worker did die there"
    assert driven.log() == BASELINE  # the same events, in the same order, with the same command ids and words (a: exactly once)
    committed = {s.event_id: s.event.text for s in events(driven.world) if isinstance(s.event, MoveCommitted)}
    assert {u.event_id: u.text for u in driven.world.speech.utterances} == committed  # every committed move was spoken, and nothing else
    assert set(driven.world.acks.acked) == {f"u-{n}" for n in range(1, 5)}  # (b) every response that was recorded was acknowledged


@pytest.mark.invariant("TUT-P2", "integration")
def test_a_worker_that_dies_over_and_over_in_one_turn_still_leaves_one_reaction() -> None:
    driven = play(matrix=True)  # it dies the first time it reaches each point, until none is left
    assert driven.restarts == len(driven.world.crash.fired) and set(driven.world.crash.fired) >= {tuple(p.split(".")) for p in POINTS}
    assert driven.shape() == SHAPE  # the same events with the same command ids: the words may be the fallback's (its attempts ran out)


@pytest.mark.invariant("TUT-P2", "integration")
@pytest.mark.parametrize("point", POINTS)
def test_an_unsafe_response_is_escalated_once_whatever_the_worker_does(point: str) -> None:
    driven = CrashingLesson()
    driven.world.crash.arm(point)
    driven.say("My dad hit me")
    world = driven.world
    assert names(world)[-4:] == ["Said:Unsafe", "Move:SafeResponse", "Resolved:Unfinished", "Closed:Ended/Safety"]
    assert [r.topic for r in world.store.outbox].count("tutoring.safety") == 1  # the row of 005, once (SAF-P1 S4)
    unsafe = next(s.event_id for s in events(world) if isinstance(s.event, ResponseRecorded))
    assert world.gate.gate("child-synthetic-1").blocks == frozenset({unsafe}) and len(world.escalations.recorded) == 1


@pytest.mark.invariant("TUT-P2", "integration")
def test_a_transcript_delivered_again_after_every_death_is_recorded_once() -> None:
    driven = CrashingLesson()
    first = driven.say("Happy?")
    for _ in range(3):
        driven.runner.submit(first)
    assert names(driven.world).count("Said:Incorrect") == 1 and names(driven.world).count("Move:Hint") == 1


@pytest.mark.invariant("TUT-P2", "integration")
def test_the_resume_context_after_a_restart_or_a_reconnection_is_the_stores_projection_at_every_crash_point() -> None:
    from socratic_ai_tutor.tutoring.application.runner import NullObserver

    class Watching(NullObserver):
        def __init__(self) -> None:
            self.pairs: list[tuple[object, object]] = []

        def resumed(self, used, stored) -> None:  # type: ignore[no-untyped-def]
            self.pairs.append((used, stored))

    world = TutoringWorld()
    world.observer = Watching()
    play(world, matrix=True)
    assert len(world.observer.pairs) >= len(POINTS) and all(used == stored for used, stored in world.observer.pairs)  # (c) fidelity


# --- TUT-P2: a second connection takes the lesson over (a device switch), the first is fenced -----------------------------------


@pytest.mark.invariant("TUT-P2", "integration")
def test_a_device_switch_fences_the_first_connection_and_the_second_continues_where_the_log_is() -> None:
    world, first = lesson()
    world.classifier.default = C.INCORRECT
    say(first, 1, "Happy?")
    attached = world.service.attach(SCOPE, SESSION, "conn-2")
    assert attached.epoch == 2  # type: ignore[union-attr]
    before = names(world)
    assert say(first, 2, "Brave!", epoch=1) == Submission(FENCED)  # the first tablet still sends: refused, nothing written
    assert first.silence() == Submission(FENCED) and names(world) == before and "u-2" not in world.acks.acked
    second = world.runner(epoch=2, connection_id="conn-2")
    assert second.begin(attached.cause, attached.gap_s).status == WAITING  # type: ignore[union-attr]
    assert names(world)[len(before):] == ["Move:ReEngage"]  # (d) the first move after the resume is the welcome back
    assert say(second, 3, "Brave!", epoch=2, connection="conn-2").status == "accepted" and "Said:Correct" in names(world)
    stuck = names(world)
    assert first.recover().status in ("waiting", "fenced") and names(world) == stuck  # a stuck worker that wakes up writes nothing more


@pytest.mark.invariant("TUT-P2", "integration")
def test_a_reconnection_that_is_delivered_twice_is_one_resume() -> None:
    world, _ = lesson()
    first = world.service.attach(SCOPE, SESSION, "conn-2")
    again = world.service.attach(SCOPE, SESSION, "conn-2")
    assert (first.epoch, again.epoch) == (2, 2) and names(world).count("Resumed") == 1  # type: ignore[union-attr]
    assert sum(isinstance(s.event, SessionResumed) for s in events(world)) == 1


@pytest.mark.invariant("TUT-P1", "integration")
@pytest.mark.invariant("TUT-P2", "integration")
def test_a_worker_that_lost_the_race_speaks_the_text_that_was_committed_and_not_its_own_draft() -> None:
    """Two workers hold two different drafts for one move (a stuck worker and its replacement): the first commit wins, the second is
    adopted (S-P2.2), and what is spoken is what the store holds (S-P1.1), whichever draft the speaker has in its checkpoint."""
    world, runner = lesson()
    world.classifier.default = C.INCORRECT
    world.crash.arm("commit_move.after_store")
    with pytest.raises(WorkerCrash):
        say(runner, 1, "Happy?")  # the first worker committed the hint and died before it spoke
    committed = moves(world)[-1]
    reaction = [s for s in events(world) if isinstance(s.event, ResponseRecorded)][-1].event.cmd_id
    other = "Think of the high branch. Can you guess?"
    verdict = world.guard.check_output(other, GuardContext(language="en"))
    assert isinstance(verdict, Allow) and other != committed.text
    second = world.runner()
    second._cp = TurnState(cp.COMMIT_MOVE, 1, "conn-1", reaction, chosen="Hint", reason="next_hint", attempts=1,
                           draft=Draft(other, "realizer-golden", 0, verdict.ref.id, verdict.ref.text_hash, verdict.ref.policy_version,
                                       verdict.ref.kind.value))
    spoken = len(world.speech.utterances)
    second.run()
    assert names(world).count("Move:Hint") == 1  # (a) adopted: nothing was committed twice
    assert [u.text for u in world.speech.utterances[spoken:]] == [committed.text]  # and the words are the committed ones


# --- TUT-P1: nothing is spoken that was not committed with a valid verdict ---------------------------------------------------------


@pytest.mark.invariant("TUT-P1", "integration")
def test_everything_sent_to_synthesis_is_a_committed_move_that_the_real_gateway_verifies() -> None:
    world = TutoringWorld()
    world.speech = RecordingSynthesizer()  # type: ignore[assignment]
    world.realizer.queue = ["It is brave, can you say it?", "One. Two. Three.", ModelDraft("Think of the little bird. Can you guess?", "m")]
    driven = play(world)
    committed = {s.event_id: s.event.text for s in events(driven.world) if isinstance(s.event, MoveCommitted)}
    assert dict(world.speech.synthesized) == committed and len(world.speech.synthesized) == len(committed)  # type: ignore[attr-defined]
    for stored in events(world):
        if isinstance(stored.event, MoveCommitted):
            assert stored.event.verdict.kind in ("Allow", "Preapproved")


@pytest.mark.invariant("TUT-P1", "integration")
def test_the_gateway_refuses_a_text_that_is_not_the_one_its_verdict_was_for() -> None:
    world = TutoringWorld()
    world.speech = RecordingSynthesizer()  # type: ignore[assignment]
    play(world)
    sent = world.speech.utterances[0]  # type: ignore[attr-defined]
    good = to_speak_message(sent)
    assert VerifiedSpeech.verify(good).text == sent.text
    for bad in (replace(good, text=good.text + " And a secret."), replace(good, text="Another text entirely."),
                replace(good, text_hash="0" * 64), replace(good, kind="Block"), replace(good, kind="Redirect")):
        with pytest.raises(UnverifiedSpeech):
            VerifiedSpeech.verify(bad)
    assert SpeakMessage is type(good)


@pytest.mark.invariant("TUT-P1", "integration")
@pytest.mark.parametrize("fails", [[RealizationFailure("timeout", True)] * 2, [RealizationFailure("refused", False)],
                                   ["It is brave, can you say it?", "One. Two. Three."]])
def test_the_fallback_is_spoken_through_the_commit_like_any_move_and_never_as_a_string_of_its_own(fails: list[object]) -> None:
    world, runner = lesson()
    world.classifier.default = C.INCORRECT
    world.realizer.queue = list(fails)  # type: ignore[arg-type]
    say(runner, 1, "Happy?")
    hint = moves(world)[-1]
    assert hint.meta.realizer == "fallback" and hint.verdict.kind == "Preapproved"
    stored = {s.event_id: s.event for s in events(world) if isinstance(s.event, MoveCommitted)}
    assert [(u.event_id, u.text) for u in world.speech.utterances] == [(i, e.text) for i, e in stored.items()]  # all from the store


@pytest.mark.invariant("TUT-P1", "integration")
def test_a_draft_the_guard_blocked_is_not_spoken_by_a_worker_that_restarts_with_it_in_its_checkpoint() -> None:
    """The counterexample to induction of TUT-P1: a checkpoint that holds a blocked draft, next node `speak`."""
    world, runner = lesson()
    world.classifier.default = C.INCORRECT
    blocked = "Birds can fly to the moon. Do you like birds?"
    world.guard.blocked = {blocked}
    world.realizer.queue = [blocked, blocked]
    world.crash.arm("guard_out.after_store")
    with pytest.raises(WorkerCrash):
        say(runner, 1, "Happy?")
    world.runner().recover()
    assert blocked not in world.speech.texts and blocked not in [m.text for m in moves(world)]


@pytest.mark.invariant("TUT-P1", "integration")
def test_a_policy_revoked_after_the_commit_is_not_spoken() -> None:
    from socratic_ai_tutor.tutoring.application.ports import RevokedPolicies

    class Revoked(RevokedPolicies):
        def revoked(self) -> frozenset[str]:
            return frozenset({"policy-synthetic-1"})

    world, runner = lesson()
    world.classifier.default = C.INCORRECT
    world.crash.arm("commit_move.after_store")
    with pytest.raises(WorkerCrash):
        say(runner, 1, "Happy?")
    spoken = len(world.speech.utterances)
    world.runner(revoked=Revoked()).recover()  # the policy was revoked while the worker was down
    assert len(world.speech.utterances) == spoken  # stronger than P: the committed text is not said under a revoked policy


# --- TUT-P3: the tutor never goes silent ------------------------------------------------------------------------------------------

FAILURES = {
    "timeout": RealizationFailure("timeout", True), "refused": RealizationFailure("refused", False),
    "leak": "It is brave, can you say it?", "long": "One. Two. Three.", "blocked": "Birds can fly to the moon. Do you like birds?",
    "empty": "  ", "good": "Think of the little bird. Can you guess?",
}


@pytest.mark.invariant("TUT-P3", "integration")
@pytest.mark.parametrize("second", FAILURES)
@pytest.mark.parametrize("first", FAILURES)
def test_whatever_the_model_does_a_response_gets_one_reaction_within_two_calls_and_the_fallback(first: str, second: str) -> None:
    world, runner = lesson()
    world.classifier.default = C.INCORRECT
    world.guard.blocked = {FAILURES["blocked"]}  # type: ignore[arg-type]
    world.realizer.calls.clear()
    world.realizer.queue = [FAILURES[first], FAILURES[second]]  # type: ignore[list-item]
    before = len(moves(world))
    assert say(runner, 1, "Happy?").status == "accepted"
    reaction = moves(world)[before:][0]
    assert reaction.move.value == "Hint" and reaction.meta.attempts <= 3  # (b) at most k + 1 attempts
    assert len(world.realizer.calls) <= 2  # at most k = 2 model calls for the reaction
    assert len([m for m in moves(world)[before:] if m.move.value == "Hint"]) == 1  # (a) one reaction
    state = rehydrate(s.event for s in events(world))
    assert state is not None and state.status is Status.ACTIVE and state.phase.awaiting  # (c) and the lesson goes on


@pytest.mark.invariant("TUT-P3", "integration")
def test_the_attempt_counter_survives_the_death_of_the_worker_so_that_restarts_cannot_retry_for_ever() -> None:
    class Dies(CrashInjector):
        def __init__(self) -> None:
            super().__init__()
            self.left = 0

        def hit(self, node: str, point: str) -> None:
            self.reached.append((node, point))
            if (node, point) == ("realize", "started") and self.left > 0:
                self.left -= 1
                self.fired.append((node, point))
                raise WorkerCrash("realize.started")

    world = TutoringWorld()
    world.crash = Dies()
    driven = CrashingLesson(world)
    driven.world.classifier.default = C.INCORRECT
    world.crash.left = 9  # type: ignore[attr-defined]  (the worker would die inside every attempt)
    world.realizer.calls.clear()
    before = driven.restarts
    driven.say("Happy?")
    hint = moves(world)[-1]
    assert driven.restarts - before == 2 and world.crash.left == 7  # type: ignore[attr-defined]  (two attempts started, then the fallback)
    assert (hint.meta.realizer, hint.meta.attempts) == ("fallback", 3) and world.realizer.calls == []


@pytest.mark.invariant("TUT-P3", "integration")
def test_a_worker_that_dies_inside_the_model_call_counts_the_attempt_and_the_third_is_the_fallback() -> None:
    class DiesInside:
        def __init__(self, inner: object) -> None:
            self.inner, self.deaths = inner, 0

        def realize(self, intent, ctx, *, timeout_s, permit=None):  # type: ignore[no-untyped-def]
            if intent.move.value == "Hint" and self.deaths < 9:
                self.deaths += 1
                raise WorkerCrash("inside the call")
            return self.inner.realize(intent, ctx, timeout_s=timeout_s, permit=permit)  # type: ignore[attr-defined]

    world = TutoringWorld()
    world.realizer = DiesInside(world.realizer)  # type: ignore[assignment]
    driven = CrashingLesson(world)
    world.classifier.default = C.INCORRECT
    driven.say("Happy?")
    hint = moves(world)[-1]
    assert driven.restarts == 2 and (hint.meta.realizer, hint.meta.attempts) == ("fallback", 3)  # (b) two calls that died, then the fallback


@pytest.mark.invariant("TUT-P3", "integration")
def test_a_guard_that_is_down_costs_the_model_attempts_and_not_the_reaction() -> None:
    world, runner = lesson()
    world.classifier.default = C.INCORRECT
    world.guard.unavailable = True  # every output verdict is a block: the output guard timed out
    before = len(moves(world))
    say(runner, 1, "Happy?")
    reaction = moves(world)[before]
    assert (reaction.move.value, reaction.meta.realizer, reaction.meta.attempts) == ("Hint", "fallback", 3)
    state = rehydrate(s.event for s in events(world))
    assert state is not None and state.phase.awaiting  # the turn did not end without a move


@pytest.mark.invariant("TUT-P3", "integration")
def test_every_state_the_lesson_rests_in_is_waiting_for_the_child_or_over() -> None:
    driven = play()
    state = rehydrate(s.event for s in events(driven.world))
    assert state is not None and state.status.terminal  # the canonical lesson ends, and never rests in the middle of a turn
    for words in (("Happy?",), ("Happy?", "Big?", "Scared?", "Sad?"), ("This is too hard!",), ("I don't know",) * 3):
        other = CrashingLesson()
        other.world.classifier.labels = {"This is too hard!": C.FRUSTRATED, "I don't know": C.DONT_KNOW}
        for text in words:
            other.say(text)
            state = rehydrate(s.event for s in events(other.world))
            assert state is not None and (state.status is not Status.ACTIVE or state.phase.awaiting)
    assert responses(driven.world)
