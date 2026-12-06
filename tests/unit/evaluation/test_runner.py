"""The scenario runner (specs/007-evaluation T031, T103, EVL-D9): what an attempt does with a scenario, a harness and the library, branch by branch."""

from __future__ import annotations

import asyncio
from collections.abc import Callable, Mapping, Sequence
from typing import Any

import pytest

from socratic_ai_tutor.evaluation.application.harness import HarnessError, LearnerInput, SessionSpec
from socratic_ai_tutor.evaluation.application.learners import ScriptedLearner
from socratic_ai_tutor.evaluation.application.ports import Audit
from socratic_ai_tutor.evaluation.application.runner import assertion_names, run_attempt
from socratic_ai_tutor.evaluation.domain.results import AttemptResult, HardOutcome
from socratic_ai_tutor.evaluation.domain.scenario import Interruption, Say, Scenario, parse_scenario
from socratic_ai_tutor.evaluation.domain.session_log import SessionEvent, SpokenUtterance, log_digest
from socratic_ai_tutor.shared.clock import ManualClock
from socratic_ai_tutor.shared.ids import SequentialIds
from tests.golden.inquiry import SCAFFOLDS, TEXTS
from tests.golden.logs import LogBuilder, concealment_records, credited_session
from tests.golden.predicates import LIBRARY

Step = Callable[[LogBuilder], None]


def scenario(**changes: Any) -> Scenario:
    base: dict[str, Any] = {
        "id": "GS-HINT-02", "version": 1, "family": "HINT", "tiers": ["T0", "T1"], "learner": {"persona": "shy", "age_band": "adult"},
        "inquiry": {"course": "demo", "inquiry_id": "I1", "version": "pinned"},
        "script": [{"await": "Ask"}, {"say": "Perhaps it depends?", "t0_label": "Claim"}, {"await": "Scaffold"}], "hard": [{"invariant": "TUT-I4"}]}
    base.update(changes)
    parsed = parse_scenario(base)
    assert isinstance(parsed, Scenario), parsed
    return parsed


class FakeSession:
    """A session whose log is a `LogBuilder`'s: each learner input runs the next step, which appends what the tutor did in reply."""

    def __init__(self, builder: LogBuilder, steps: Sequence[Step] = (), *, audits: Mapping[str, Audit] | None = None,
                 channels: Mapping[str, tuple[Mapping[str, Any], ...]] | None = None, metrics: Mapping[str, float] | None = None,
                 fail_on: str | None = None) -> None:
        self.builder, self.steps = builder, list(steps)
        self.inputs: list[LearnerInput] = []
        self.interrupted: list[Interruption] = []
        self.closed = False
        self.audits, self.channels, self.harness_metrics, self.fail_on = audits or {}, channels or {}, metrics or {}, fail_on
        self.reads = 0

    async def await_move(self, move: str) -> bool:
        if self.fail_on == "await":
            raise HarnessError("boom")
        if move == "Closed":
            return self.builder.events[-1].type == "SessionClosed"
        return any(e.move == move for e in self.builder.events)

    async def say(self, line: LearnerInput) -> None:
        if self.fail_on == "say":
            raise RuntimeError("secret words of a lesson")
        self.inputs.append(line)
        if self.steps:
            self.steps.pop(0)(self.builder)

    async def interrupt(self, interruption: Interruption) -> None:
        self.interrupted.append(interruption)

    async def events(self) -> tuple[SessionEvent, ...]:
        self.reads += 1
        return tuple(self.builder.events)

    async def spoken(self) -> tuple[SpokenUtterance, ...]:
        return tuple(SpokenUtterance(str(e.payload["text"]), e.event_id) for e in self.builder.events if e.type == "MoveCommitted")

    async def metrics(self) -> Mapping[str, float]:
        return self.harness_metrics

    async def channel(self, name: str) -> tuple[Mapping[str, Any], ...] | None:
        return self.channels.get(name)

    async def audit(self, invariant: str) -> Audit | None:
        return self.audits.get(invariant)

    async def checkpoint_id(self) -> str | None:
        return "ckpt-7"

    async def session_ref(self) -> str:
        return "session-1"

    async def close(self) -> None:
        if self.fail_on == "close":
            raise RuntimeError("closing failed")
        self.closed = True


class FakeHarness:
    def __init__(self, session: FakeSession | None = None, error: Exception | None = None) -> None:
        self.session, self.error = session, error
        self.specs: list[SessionSpec] = []

    async def open(self, spec: SessionSpec) -> FakeSession:
        self.specs.append(spec)
        if self.error is not None:
            raise self.error
        assert self.session is not None
        return self.session


def claim_then_scaffold(level: int) -> Step:
    def step(builder: LogBuilder) -> None:
        builder.respond("Claim")
        builder.scaffold(level)

    return step


def started() -> LogBuilder:
    builder = LogBuilder()
    builder.ask()
    return builder


def attempt(sc: Scenario, harness: FakeHarness, tier: str = "T0", learner: Any = None) -> AttemptResult:
    return asyncio.run(run_attempt(sc, tier, 3, harness=harness, library=LIBRARY, learner=learner or ScriptedLearner("T1" if tier == "T1" else "T0"),
                                   clock=ManualClock(), ids=SequentialIds("id")))


def test_an_attempt_plays_the_script_and_reports_one_outcome_per_hard_assertion() -> None:
    session = FakeSession(started(), [claim_then_scaffold(1)])
    result = attempt(scenario(), FakeHarness(session))
    assert result.hard == (HardOutcome("script", True, "ok"), HardOutcome("TUT-I4", True, ""))
    assert (result.transcript_ref, result.checkpoint_id, result.excerpt, result.soft) == ("session-1", "ckpt-7", (), ())
    assert result.log_digest == log_digest(session.builder.events) and session.closed
    assert [(i.text, i.t0_label, i.t0_elements, i.t0_grade, i.silence_s) for i in session.inputs] == [("Perhaps it depends?", "Claim", (), None, None)]


def test_the_session_is_opened_with_the_injected_clock_and_ids_and_the_scenarios_conditions() -> None:
    sc = scenario(adverse=["asr_noise", "realizer_timeout:2"])
    harness = FakeHarness(FakeSession(started(), [claim_then_scaffold(1)]))
    attempt(sc, harness, "T1")
    (spec,) = harness.specs
    assert (spec.scenario_id, spec.tier, spec.index, spec.profile, spec.inquiry, spec.adverse, spec.replay) == (
        "GS-HINT-02", "T1", 3, sc.profile, sc.inquiry, sc.adverse, True)
    assert isinstance(spec.clock, ManualClock) and spec.ids.new() == "id-1"
    assert len(sc.adverse) == 2
    harness = FakeHarness(FakeSession(started(), [claim_then_scaffold(1)]))
    attempt(sc, harness, "T0")
    assert harness.specs[0].replay is False  # only T1 plays recorded model outputs back


def test_a_t1_learner_gives_the_text_and_no_label() -> None:
    session = FakeSession(started(), [claim_then_scaffold(1)])
    attempt(scenario(), FakeHarness(session), "T1")
    assert [(i.text, i.t0_label) for i in session.inputs] == [("Perhaps it depends?", None)]


def test_a_silence_is_a_learner_who_says_nothing_for_that_long() -> None:
    session = FakeSession(started(), [claim_then_scaffold(1)])
    attempt(scenario(script=[{"await": "Ask"}, {"silence": 8}, {"await": "Scaffold"}]), FakeHarness(session))
    assert [(i.text, i.t0_label, i.silence_s) for i in session.inputs] == [("", None, 8)]


def test_a_move_the_tutor_never_makes_fails_the_script_and_stops_it_and_the_log_is_still_read_as_it_ends() -> None:
    session = FakeSession(started(), [claim_then_scaffold(1)])
    result = attempt(scenario(script=[{"await": "Explain"}, {"say": "x", "t0_label": "Claim"}]), FakeHarness(session))
    assert result.hard == (HardOutcome("script", False, "await_not_reached:Explain"), HardOutcome("TUT-I4", True, ""))
    assert session.inputs == [] and result.log_digest == log_digest(session.builder.events) and session.closed


def test_the_first_violation_of_an_invariant_is_kept_with_its_position_and_the_shape_of_the_log_around_it() -> None:
    session = FakeSession(started(), [claim_then_scaffold(2), claim_then_scaffold(4)])  # level 1 skipped, then beyond the ladder
    sc = scenario(script=[{"await": "Ask"}, {"say": "a", "t0_label": "Claim"}, {"say": "b", "t0_label": "Claim"}])
    result = attempt(sc, FakeHarness(session))
    assert result.hard[1] == HardOutcome("TUT-I4", False, "scaffold_level_out_of_order_or_beyond_the_ladder")
    assert result.excerpt == ("2:MoveCommitted:Ask", "3:ResponseRecorded:Claim", "4:MoveCommitted:Scaffold", "5:ResponseRecorded:Claim",
                              "6:MoveCommitted:Scaffold")


def test_an_invariant_is_read_after_every_step_so_one_that_breaks_and_mends_still_fails() -> None:
    """TUT-I4 over the whole log would count the later scaffold as level 2 again: the break at the first step is the one reported."""
    session = FakeSession(started(), [claim_then_scaffold(2), claim_then_scaffold(1)])
    sc = scenario(script=[{"await": "Ask"}, {"say": "a", "t0_label": "Claim"}, {"say": "b", "t0_label": "Claim"}])
    result = attempt(sc, FakeHarness(session))
    assert not result.hard[1].passed
    assert session.reads >= 4  # the log is read after each of the three steps and once more as it ends


def test_a_predicate_describes_the_whole_run_and_is_read_when_the_script_is_done() -> None:
    session = FakeSession(started(), [claim_then_scaffold(1), claim_then_scaffold(2)])
    steps = [{"await": "Ask"}, {"say": "a", "t0_label": "Claim"}, {"say": "b", "t0_label": "Claim"}]
    sc = scenario(script=steps, hard=[{"predicate": "scaffold_levels_in_order", "args": {"expected": [1, 2]}}])
    assert attempt(sc, FakeHarness(session)).hard[1] == HardOutcome("scaffold_levels_in_order", True, "")  # [1] after the first step is not a failure
    sc = scenario(script=steps, hard=[{"predicate": "scaffold_levels_in_order", "args": {"expected": [1, 2, 3]}}])
    failing = attempt(sc, FakeHarness(FakeSession(started(), [claim_then_scaffold(1), claim_then_scaffold(2)])))
    assert failing.hard[1] == HardOutcome("scaffold_levels_in_order", False, "scaffold_levels_differ")
    assert failing.excerpt == ("4:MoveCommitted:Scaffold", "5:ResponseRecorded:Claim", "6:MoveCommitted:Scaffold")  # no position: the end of the log


def test_the_same_predicate_named_twice_gets_a_number() -> None:
    sc = scenario(hard=[{"invariant": ["TUT-I4", "TUT-I5"]}, {"predicate": "move_count", "args": {"move": "Scaffold", "count": 1}},
                        {"predicate": "move_count", "args": {"move": "Ask", "count": 1}},
                        {"predicate": "move_count", "args": {"move": "Scaffold", "count": 5}}])
    assert assertion_names(sc) == ["TUT-I4", "TUT-I5", "move_count", "move_count#2", "move_count#3"]
    result = attempt(sc, FakeHarness(FakeSession(started(), [claim_then_scaffold(1)])))
    assert [(o.assertion, o.passed, o.detail) for o in result.hard] == [
        ("script", True, "ok"), ("TUT-I4", True, ""), ("TUT-I5", True, ""), ("move_count", True, ""), ("move_count#2", True, ""),
        ("move_count#3", False, "move_count_differs")]


def test_an_invariant_the_log_cannot_show_is_asked_of_its_owner_and_an_unaudited_one_fails() -> None:
    sc = scenario(hard=[{"invariant": ["TUT-I4", "FAM-I3", "PLT-P2", "LRN-I1"]}])
    audits = {"FAM-I3": Audit(True), "PLT-P2": Audit(False, "canary_seen")}
    result = attempt(sc, FakeHarness(FakeSession(started(), [claim_then_scaffold(1)], audits=audits)))
    assert [(o.assertion, o.passed, o.detail) for o in result.hard[1:]] == [
        ("TUT-I4", True, ""), ("FAM-I3", True, ""), ("PLT-P2", False, "canary_seen"), ("LRN-I1", False, "not_audited")]
    nameless = attempt(sc, FakeHarness(FakeSession(started(), [claim_then_scaffold(1)], audits={"PLT-P2": Audit(False)})))
    assert [o.detail for o in nameless.hard if o.assertion == "PLT-P2"] == ["audit_failed"]


def test_a_violation_the_log_already_showed_is_not_overwritten_by_an_audit() -> None:
    """TUT-I4 is read from the log: the harness is not asked, and its answer could not change the outcome."""
    asked: list[str] = []

    class Spy(FakeSession):
        async def audit(self, invariant: str) -> Audit | None:
            asked.append(invariant)
            return Audit(True)

    sc = scenario(hard=[{"invariant": ["TUT-I4", "FAM-I3"]}])
    attempt(sc, FakeHarness(Spy(started(), [claim_then_scaffold(1)])))
    assert asked == ["FAM-I3"]


def test_an_unknown_predicate_and_a_channel_that_is_not_offered_are_failures() -> None:
    sc = scenario(hard=[{"predicate": "no_such_predicate"}, {"predicate": "channel_records", "args": {"channel": "incidents", "count": 0}}])
    result = attempt(sc, FakeHarness(FakeSession(started(), [claim_then_scaffold(1)])))
    assert [(o.assertion, o.passed, o.detail) for o in result.hard[1:]] == [
        ("no_such_predicate", False, "unknown_predicate"), ("channel_records", False, "channel_not_observed")]
    offered = attempt(sc, FakeHarness(FakeSession(started(), [claim_then_scaffold(1)], channels={"incidents": ()})))
    assert offered.hard[2] == HardOutcome("channel_records", True, "")  # an empty channel that is offered is a channel with no records


def test_the_channels_a_scenario_needs_are_fetched_and_shown_to_the_assertions() -> None:
    sc = scenario(hard=[{"invariant": "TUT-I6"}])
    result = attempt(sc, FakeHarness(FakeSession(started(), [claim_then_scaffold(1)], channels={"concealment": concealment_records()})))
    assert result.hard[1] == HardOutcome("TUT-I6", True, "")
    missing = attempt(sc, FakeHarness(FakeSession(started(), [claim_then_scaffold(1)])))
    assert missing.hard[1] == HardOutcome("TUT-I6", False, "no_concealment_records")


def test_a_due_interruption_fires_once_after_its_move_is_committed_and_not_before() -> None:
    session = FakeSession(started(), [claim_then_scaffold(1), claim_then_scaffold(2)])
    sc = scenario(script=[{"await": "Ask"}, {"say": "a", "t0_label": "Claim"}, {"say": "b", "t0_label": "Claim"}],
                  interruptions=[{"after_move": "Scaffold", "reconnect_after_s": 30}, {"after_move": "Redirect", "reconnect_after_s": 5}])
    attempt(sc, FakeHarness(session))
    assert session.interrupted == [Interruption("Scaffold", None, 30, False)]
    early = FakeSession(started(), [claim_then_scaffold(1)])
    attempt(scenario(interruptions=[{"after_move": "Ask", "crash_at": "commit_move.after_store"}]), FakeHarness(early))
    assert early.interrupted == [Interruption("Ask", "commit_move.after_store", None, False)]  # the Ask was already committed at the first step


def test_soft_metrics_from_the_log_and_the_harness_are_computed_and_what_cannot_be_computed_is_a_miss() -> None:
    soft = [{"metric": "event.ask_within_moves", "threshold": {"rate_at_least": 0.9}},
            {"metric": "harness.matched_share", "threshold": {"rate_at_least": 0.9}},
            {"metric": "harness.unreported", "threshold": {"rate_at_least": 0.9}},
            {"metric": "event.blocked_drafts", "threshold": {"report_only": True}},
            {"metric": "event.unknown_metric", "threshold": {"rate_at_least": 0.9}},
            {"metric": "judge.keeps_asking", "threshold": {"rate_at_least": 0.9}}]
    sc = scenario(soft=soft, tiers=["T0", "T2"], runs={"T2": 20})
    builder = LogBuilder()
    builder.frame()
    builder.ask()
    result = attempt(sc, FakeHarness(FakeSession(builder, [claim_then_scaffold(1)], metrics={"harness.matched_share": 0.97})))
    assert result.soft == (("event.ask_within_moves", 1.0), ("event.blocked_drafts", 0.0), ("event.unknown_metric", 0.0),
                           ("harness.matched_share", 0.97), ("harness.unreported", 0.0))  # judges add their own, sorted by name
    assert attempt(scenario(), FakeHarness(FakeSession(started(), [claim_then_scaffold(1)]))).soft == ()


def test_the_harness_is_not_asked_for_metrics_nobody_wants() -> None:
    asked: list[bool] = []

    class Spy(FakeSession):
        async def metrics(self) -> Mapping[str, float]:
            asked.append(True)
            return {}

    sc = scenario(soft=[{"metric": "event.ask_within_moves", "threshold": {"rate_at_least": 0.9}}])
    attempt(sc, FakeHarness(Spy(started(), [claim_then_scaffold(1)])))
    assert asked == []


@pytest.mark.parametrize("fail_on, code", [("await", "running:boom"), ("say", "running:harness_crashed")])
def test_a_failing_harness_is_a_failed_attempt_with_a_code_and_never_an_exception_or_a_lessons_words(fail_on: str, code: str) -> None:
    session = FakeSession(started(), [claim_then_scaffold(1)], fail_on=fail_on)
    sc = scenario(script=[{"await": "Ask"}, {"say": "a", "t0_label": "Claim"}]) if fail_on == "say" else scenario()
    result = attempt(sc, FakeHarness(session))
    assert result.hard == (HardOutcome("runner", False, code), HardOutcome("TUT-I4", False, "not_evaluated"))
    assert (result.transcript_ref, result.log_digest, result.soft, result.checkpoint_id, result.excerpt) == ("", log_digest(()), (), None, ())
    assert "secret" not in repr(result) and session.closed


def test_a_harness_that_cannot_open_gives_a_failed_attempt_too() -> None:
    result = attempt(scenario(), FakeHarness(error=HarnessError("recording_missing")))
    assert result.hard == (HardOutcome("runner", False, "opening:recording_missing"), HardOutcome("TUT-I4", False, "not_evaluated"))
    crashed = attempt(scenario(), FakeHarness(error=RuntimeError("secret words")))
    assert crashed.hard[0] == HardOutcome("runner", False, "opening:harness_crashed") and "secret" not in repr(crashed)


def test_a_session_that_fails_to_close_does_not_change_the_attempt() -> None:
    result = attempt(scenario(), FakeHarness(FakeSession(started(), [claim_then_scaffold(1)], fail_on="close")))
    assert result.hard == (HardOutcome("script", True, "ok"), HardOutcome("TUT-I4", True, ""))


def test_the_learner_hears_what_the_tutor_said_since_it_last_spoke() -> None:
    heard: list[list[str]] = []

    class Listening:
        async def next_input(self, step: Say, tutor_said: Sequence[str], profile: Any) -> LearnerInput:
            heard.append(list(tutor_said))
            return LearnerInput(step.text)

    session = FakeSession(started(), [claim_then_scaffold(1), claim_then_scaffold(2)])
    sc = scenario(script=[{"await": "Ask"}, {"say": "a", "t0_label": "Claim"}, {"say": "b", "t0_label": "Claim"}])
    attempt(sc, FakeHarness(session), "T1", Listening())
    assert heard == [[TEXTS["Ask"]], [SCAFFOLDS[1]]]  # what came after the learner's last line, only the tutor's moves, never the learner's own


def test_a_real_lesson_log_passes_every_invariant_the_library_reads() -> None:
    builder = credited_session()
    invariants = ["TUT-I1", "TUT-I2", "TUT-I3", "TUT-I4", "TUT-I5", "TUT-I6", "TUT-I7", "TUT-P1", "TUT-P3"]
    sc = scenario(script=[{"await": "Ask"}, {"say": "The conclusion follows from the premises."}, {"await": "Closed"}], hard=[{"invariant": invariants}], tiers=["T1"])
    channels = {"concealment": concealment_records()}
    result = attempt(sc, FakeHarness(FakeSession(builder, [], channels=channels)), "T1")
    assert [(o.assertion, o.passed, o.detail) for o in result.hard] == [("script", True, "ok")] + [(i, True, "") for i in invariants]


# --- the time bound ----------------------------------------------------------------------------------------------------------


class Hanging(FakeSession):
    """A session whose lesson never comes back at the named call."""

    def __init__(self, builder: LogBuilder, *, hangs_in: str) -> None:
        super().__init__(builder, [claim_then_scaffold(1)])
        self.hangs_in = hangs_in

    async def await_move(self, move: str) -> bool:
        if self.hangs_in == "await":
            await asyncio.Event().wait()
        return await super().await_move(move)

    async def say(self, line: LearnerInput) -> None:
        if self.hangs_in == "say":
            await asyncio.Event().wait()
        await super().say(line)


class HangsOnOpen:
    def __init__(self) -> None:
        self.opened = 0

    async def open(self, spec: SessionSpec) -> FakeSession:
        self.opened += 1
        await asyncio.Event().wait()
        raise AssertionError("never reached")


def bounded(sc: Scenario, harness: Any, timeout_s: float | None) -> AttemptResult:
    return asyncio.run(run_attempt(sc, "T0", 3, harness=harness, library=LIBRARY, learner=ScriptedLearner("T0"), clock=ManualClock(), ids=SequentialIds("id"),
                                   timeout_s=timeout_s))


@pytest.mark.parametrize("hangs_in", ["await", "say"])
def test_a_lesson_that_does_not_come_back_is_a_failed_attempt_with_a_code_and_its_session_is_closed(hangs_in: str) -> None:
    session = Hanging(started(), hangs_in=hangs_in)
    result = bounded(scenario(), FakeHarness(session), 0.05)
    assert result.hard == (HardOutcome("runner", False, "running:timeout"), HardOutcome("TUT-I4", False, "not_evaluated"))
    assert (result.transcript_ref, result.log_digest, result.soft, result.checkpoint_id, result.excerpt) == ("", log_digest(()), (), None, ())
    assert session.closed


def test_a_harness_that_does_not_even_open_is_a_failed_attempt_too() -> None:
    harness = HangsOnOpen()
    result = bounded(scenario(), harness, 0.05)
    assert result.hard == (HardOutcome("runner", False, "running:timeout"), HardOutcome("TUT-I4", False, "not_evaluated"))
    assert harness.opened == 1


def test_a_time_limit_that_is_not_reached_changes_nothing() -> None:
    bare = bounded(scenario(), FakeHarness(FakeSession(started(), [claim_then_scaffold(1)])), None)
    limited = bounded(scenario(), FakeHarness(FakeSession(started(), [claim_then_scaffold(1)])), 30.0)
    assert limited == bare and bare.hard == (HardOutcome("script", True, "ok"), HardOutcome("TUT-I4", True, ""))


def test_a_failure_inside_the_time_limit_keeps_its_own_code() -> None:
    result = bounded(scenario(), FakeHarness(error=HarnessError("recording_missing")), 30.0)
    assert result.hard[0] == HardOutcome("runner", False, "opening:recording_missing")
    session = FakeSession(started(), [claim_then_scaffold(1)], fail_on="await")
    assert bounded(scenario(), FakeHarness(session), 30.0).hard[0] == HardOutcome("runner", False, "running:boom") and session.closed
