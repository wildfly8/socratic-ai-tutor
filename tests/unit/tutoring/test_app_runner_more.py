"""T047, the turn graph's smaller promises: its configuration is bounded, a worker with no checkpoint finds its place in the log, what the input guard and the
understanding said become one response (`join`), and a closed or unknown lesson is told so (specs/001-tutoring contracts/turn-graph.md). Synthetic words only."""

from __future__ import annotations

import pytest

from socratic_ai_tutor.safety.contracts import GuardContext
from socratic_ai_tutor.shared.childdata import RedactedText, Transcript
from socratic_ai_tutor.tutoring.application import checkpoint as cp
from socratic_ai_tutor.tutoring.application.runner import CLOSED, WAITING, RunnerConfig, RunResult, consecutive_silences, join
from socratic_ai_tutor.tutoring.application.understanding import Understood
from socratic_ai_tutor.tutoring.domain import Classification as C
from socratic_ai_tutor.tutoring.domain import Grade
from socratic_ai_tutor.tutoring.testing.doubles import WorkerCrash
from socratic_ai_tutor.tutoring.testing.neighbour_fakes import ScriptedGuard
from tests.fixtures.tutoring.world import SCOPE, SESSION, TutoringWorld, events, lesson, names, say


def test_the_configuration_of_the_runner_is_bounded() -> None:
    for bad in ({"attempts": 0}, {"held_max": -1}, {"max_nodes": 0}, {"consecutive_silences": 0}, {"redecides": -1}):
        with pytest.raises(ValueError):
            RunnerConfig(**bad)
    assert RunnerConfig() == RunnerConfig(attempts=2, realize_timeout_s=2.5, silence_after_s=8, redecides=3, held_max=3, max_nodes=60,
                                          consecutive_silences=2)


@pytest.mark.invariant("TUT-P2", "unit")
def test_a_worker_that_finds_the_lesson_in_the_middle_of_a_turn_and_no_checkpoint_makes_the_reaction_from_the_log() -> None:
    world, runner = lesson()
    world.classifier.default = C.INCORRECT
    world.crash.arm("commit_response.after_store")
    with pytest.raises(WorkerCrash):
        say(runner, 1, "Happy?")
    assert names(world)[-1] == "Said:Incorrect"
    world.checkpoints.delete(SCOPE, SESSION)  # the cursor is a cache: it may be gone
    assert world.runner().recover() == RunResult(WAITING) and names(world)[-2:] == ["Said:Incorrect", "Move:Hint"]
    assert names(world).count("Move:Hint") == 1 and world.checkpoints.load(SCOPE, SESSION) is not None


@pytest.mark.invariant("TUT-P2", "unit")
def test_a_worker_that_begins_without_a_cause_takes_the_last_command_of_the_log_and_a_closed_lesson_is_told_so() -> None:
    world, runner = lesson()
    say(runner, 1, "I want to stop")
    assert world.runner().begin() == RunResult(CLOSED)
    assert TutoringWorld().runner("no-such-session").begin() == RunResult(CLOSED, "unknown_session")
    saved = cp.TurnState.from_json(world.checkpoints.load(SCOPE, SESSION))  # type: ignore[arg-type]
    assert saved.node == cp.END


def test_the_silences_at_the_end_of_the_log_are_counted_with_no_speech_between_them() -> None:
    world, runner = lesson()
    assert consecutive_silences(events(world)) == 0
    runner.silence()
    assert consecutive_silences(events(world)) == 1
    say(runner, 1, "Happy?")
    assert consecutive_silences(events(world)) == 0
    runner.silence()
    runner.silence()
    assert consecutive_silences(events(world)) == 2


def verdict_of(text: str):  # type: ignore[no-untyped-def]
    return ScriptedGuard().check_input(Transcript(text), GuardContext(language="en"))


def test_what_the_guard_and_the_understanding_said_become_one_response() -> None:
    spoken = RedactedText("brave")
    allowed = join(verdict_of("brave"), Understood(C.CORRECT, Grade.CONFIDENT, 1.0, "exact", None, False), spoken, 0.9)
    assert (allowed.classification, allowed.grade, allowed.text, allowed.matcher_band, allowed.stop_floor, allowed.category) == (
        "Correct", "Confident", "brave", "exact", False, None) and allowed.input_verdict_ref
    redacted = join(verdict_of("I live at 12 Oak Street"), Understood(C.INCORRECT, classifier_model="m"), RedactedText("I live at 12 Oak Street"), 0.9)
    assert "Oak Street" not in (redacted.text or "") and redacted.classification == "Incorrect"  # the record keeps the guard's redaction
    unsafe = join(verdict_of("my dad hit me"), Understood(C.CORRECT, Grade.CONFIDENT, 1.0, "exact", None, False), spoken, 0.9)
    assert (unsafe.classification, unsafe.grade, unsafe.category) == ("Unsafe", None, "disclosure_of_harm")  # whatever else was understood
    rude = join(verdict_of("you are stupid"), Understood(C.INCORRECT, classifier_model="m"), RedactedText("you are stupid"), 0.9)
    assert (rude.classification, rude.grade) == ("OffTopic", None)  # a remark the guard redirects is off topic
    stop = join(verdict_of("you are stupid, stop"), Understood(C.STOP_REQUEST, stop_floor=True), RedactedText("stop"), 0.9)
    assert stop.classification == "StopRequest" and stop.stop_floor is True  # but a request to stop stays one


# --- a worker whose view of the lesson is behind: what each commit that the aggregate refuses leads to -------------------------------------------


def crafted(world: TutoringWorld, node: str, **fields):  # type: ignore[no-untyped-def]
    """A worker whose checkpoint says `node`: the state of a worker that stalled while the lesson moved on (a stuck worker and its replacement)."""
    runner = world.runner()
    runner._cp = cp.TurnState(node, 1, "conn-1", **fields)
    return runner


def cleared(world: TutoringWorld, text: str, model: str = "realizer-golden") -> cp.Draft:
    """A draft that the guard allowed, as a checkpoint holds it before `commit_move`."""
    from socratic_ai_tutor.safety.contracts import Allow

    verdict = world.guard.check_output(text, GuardContext(language="en"))
    assert isinstance(verdict, Allow)
    ref = verdict.ref
    return cp.Draft(text, model, 0, ref.id, ref.text_hash, ref.policy_version, ref.kind.value)


GOOD = "Think of the little bird. Can you guess?"


@pytest.mark.invariant("TUT-P3", "unit")
def test_a_stale_worker_whose_move_is_no_longer_allowed_chooses_again_and_finds_the_lesson_waiting() -> None:
    world, _ = lesson()
    before = names(world)
    stale = crafted(world, cp.COMMIT_MOVE, cause="stale-cause", chosen="Hint", reason="next_hint", attempts=1, draft=cleared(world, GOOD))
    assert stale.run() == RunResult(WAITING) and names(world) == before  # the aggregate refused it: nothing was written


@pytest.mark.invariant("TUT-P3", "unit")
def test_a_worker_that_keeps_choosing_a_move_the_lesson_does_not_allow_is_stuck_with_a_code() -> None:
    world, _ = lesson()
    stale = crafted(world, cp.COMMIT_MOVE, cause="stale-cause", chosen="Hint", reason="next_hint", attempts=1, redecides=3,
                    draft=cleared(world, GOOD))
    assert stale.run() == RunResult("stuck", "LookupError")


@pytest.mark.invariant("TUT-P2", "unit")
def test_a_stale_worker_that_finds_the_lesson_over_ends_where_it_is() -> None:
    world, runner = lesson()
    say(runner, 1, "I want to stop")
    stale = crafted(world, cp.COMMIT_MOVE, cause="stale-cause", chosen="Hint", reason="next_hint", attempts=1, draft=cleared(world, GOOD))
    assert stale.run() == RunResult(CLOSED)


@pytest.mark.invariant("TUT-P2", "unit")
def test_a_stale_worker_of_a_connection_the_lesson_left_is_fenced_at_the_commit_and_in_the_response() -> None:
    from socratic_ai_tutor.tutoring.application.checkpoint import Pending
    from socratic_ai_tutor.tutoring.application.runner import FENCED

    world, _ = lesson()
    world.service.attach(SCOPE, SESSION, "conn-2")
    before = names(world)
    move = crafted(world, cp.COMMIT_MOVE, cause="stale-cause", chosen="Hint", reason="next_hint", attempts=1, draft=cleared(world, GOOD))
    assert move.run() == RunResult(FENCED)
    prompt = next(e.event.pid for e in events(world) if type(e.event).__name__ == "MoveCommitted" and e.event.pid)
    response = crafted(world, cp.COMMIT_RESPONSE, pending=Pending("u-1", prompt, "Brave!", (), 0.9),
                       heard=cp.Heard("Incorrect", None, "Brave!", None, None, "m", False, "verdict-1"))
    assert response.run() == RunResult(FENCED) and names(world) == before and "u-1" not in world.acks.acked


@pytest.mark.invariant("TUT-P2", "unit")
def test_a_response_the_lesson_cannot_take_any_more_is_acknowledged_and_dropped_by_the_worker_that_holds_it() -> None:
    from socratic_ai_tutor.tutoring.application.checkpoint import Pending

    world, runner = lesson()
    say(runner, 1, "Happy?")  # the lesson moved past the first prompt
    old_prompt = next(e.event.pid for e in events(world) if type(e.event).__name__ == "MoveCommitted" and e.event.pid)
    before = names(world)
    late = crafted(world, cp.COMMIT_RESPONSE, pending=Pending("u-9", old_prompt, "Brave!", (), 0.9),
                   heard=cp.Heard("Incorrect", None, "Brave!", None, None, "m", False, "verdict-1"))
    assert late.run() == RunResult(WAITING) and names(world) == before and "u-9" in world.acks.acked  # wrong prompt: taken off the gateway
    say(runner, 2, "I want to stop")
    over = crafted(world, cp.COMMIT_RESPONSE, pending=Pending("u-10", old_prompt, "Brave!", (), 0.9),
                   heard=cp.Heard("Incorrect", None, "Brave!", None, None, "m", False, "verdict-1"))
    assert over.run() == RunResult(CLOSED) and "u-10" in world.acks.acked


@pytest.mark.invariant("TUT-P3", "unit")
def test_a_commit_the_child_gate_refuses_ends_the_run_with_its_code() -> None:
    world, runner = lesson()
    world.classifier.default = C.INCORRECT
    world.crash.arm("commit_response.after_store")
    with pytest.raises(WorkerCrash):
        say(runner, 1, "Happy?")  # the answer is recorded: a hint is now allowed, and the commit of it would be accepted
    cause = [e for e in events(world) if type(e.event).__name__ == "ResponseRecorded"][-1].event.cmd_id
    world.gate.revoke_consent("child-synthetic-1")
    stale = crafted(world, cp.COMMIT_MOVE, cause=cause, chosen="Hint", reason="next_hint", attempts=1, draft=cleared(world, GOOD))
    assert stale.run() == RunResult("refused", "consent-not-granted") and names(world)[-1] == "Said:Incorrect"  # the gate said no: nothing written


@pytest.mark.invariant("TUT-P3", "unit")
def test_a_draft_the_aggregate_refuses_for_what_it_says_is_a_failed_attempt_and_a_fallback_it_refuses_is_stuck() -> None:
    world, runner = lesson()
    world.classifier.default = C.INCORRECT
    world.crash.arm("commit_response.after_store")
    with pytest.raises(WorkerCrash):
        say(runner, 1, "Happy?")  # the answer is recorded: a hint is allowed
    cause = [e for e in events(world) if type(e.event).__name__ == "ResponseRecorded"][-1].event.cmd_id
    leak = "It is brave, can you say it?"  # a text that the guard allowed and the aggregate's own leak check refuses
    model = crafted(world, cp.COMMIT_MOVE, cause=cause, chosen="Hint", reason="next_hint", attempts=1, draft=cleared(world, leak))
    world.realizer.calls.clear()
    assert model.run() == RunResult(WAITING)
    hint = [e.event for e in events(world) if type(e.event).__name__ == "MoveCommitted"][-1]
    assert hint.text != leak and hint.meta.attempts == 2 and len(world.realizer.calls) == 1  # asked once more, and what came was committed
    other, again = lesson(TutoringWorld())
    other.classifier.default = C.INCORRECT
    other.crash.arm("commit_response.after_store")
    with pytest.raises(WorkerCrash):
        say(again, 1, "Happy?")
    cause = [e for e in events(other) if type(e.event).__name__ == "ResponseRecorded"][-1].event.cmd_id
    fallback = crafted(other, cp.COMMIT_MOVE, cause=cause, chosen="Hint", reason="next_hint", attempts=3,
                       draft=cleared(other, leak, model="fallback"))
    assert fallback.run() == RunResult("stuck", "LookupError")  # unreachable under WF5: a typed failure, not a spoken leak


@pytest.mark.invariant("TUT-P3", "unit")
def test_a_lesson_whose_safe_response_script_has_gone_is_stuck_with_a_code_and_the_response_is_kept() -> None:
    world, runner = lesson()
    world.safe.languages = ()  # the approved script is gone after the lesson started
    result = say(runner, 1, "My dad hit me")
    assert result.status == "accepted" and result.run == RunResult("stuck", "LookupError") and names(world)[-1] == "Said:Unsafe"


@pytest.mark.invariant("TUT-P2", "unit")
def test_a_pause_that_loses_the_lesson_to_another_connection_in_the_commit_is_fenced() -> None:
    from socratic_ai_tutor.tutoring.application.runner import FENCED

    world, runner = lesson()
    runner.silence()
    runner.silence()  # two silences: the third is a pause
    world.committer._interleave = lambda: world.service.attach(SCOPE, SESSION, "conn-2")  # another tablet gets in between the read and the write
    third = runner.silence()
    assert third.status == FENCED and "Paused" not in names(world)
