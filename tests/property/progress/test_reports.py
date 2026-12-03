"""LRN-I4: a guardian report states exactly what the evidence at its cut-off shows, and nothing else (specs/002-learner-progress
invariants.md; constitution X: no fabricated progress).

The oracle `oracles.i4_expected` recomputes every field of a report from E<=v and Life<=v by the text of P (a) to (c), and
`oracles.i4_p` also checks (d): the record has no field outside its typed set. `pt-step` starts from states whose stored
reports were built by that oracle, not by `build_report`.
"""

from __future__ import annotations

import dataclasses

import pytest
from hypothesis import given
from hypothesis import strategies as st
from hypothesis.stateful import RuleBasedStateMachine, invariant, rule

from socratic_ai_tutor.progress.domain.evidence import Evidence, LessonFact, Outcome
from socratic_ai_tutor.progress.domain.progress import ApplyResult, LearnerProgress
from socratic_ai_tutor.progress.domain.report import DatedItem, GuardianReport, ReportPeriod
from tests.property.progress import oracles
from tests.property.progress.strategies import (
    LEARNER,
    evidence_records,
    j1_progresses,
    lesson,
    lesson_facts,
    periods,
    progress_of,
    recall,
    intro,
)

I, U, S, F = Outcome.INDEPENDENT, Outcome.UNVERIFIED, Outcome.SUPPORTED, Outcome.FAILED


@st.composite
def j4_progresses(draw) -> LearnerProgress:
    """A state satisfying J of LRN-I4: an F-state with reports stored at earlier cut-offs, built by the oracle."""
    state = draw(j1_progresses())
    cut_offs = draw(st.lists(st.integers(0, state.version), max_size=3, unique=True))
    reports = tuple(GuardianReport(**oracles.i4_expected(state, cut_off, period))
                    for cut_off in cut_offs for period in [draw(periods())])
    return dataclasses.replace(state, reports=reports)


@st.composite
def commands(draw, state: LearnerProgress | None = None):
    kind = draw(st.sampled_from(["evidence", "evidence", "lesson", "render", "render_as_of"]))
    if kind == "evidence":
        return ("evidence", draw(evidence_records()))
    if kind == "lesson":
        return ("lesson", draw(lesson_facts()))
    period = draw(periods())
    return ("render", period, None) if kind == "render" else ("render", period, draw(st.integers(0, 10)))


def run_command(state: LearnerProgress, command: tuple):
    name = command[0]
    if name == "evidence":
        return state.apply_evidence(command[1])
    if name == "lesson":
        return state.apply_lesson(command[1])
    _, period, as_of = command
    return state.render_report(period, None if as_of is None else min(as_of, state.version))


def check_command(old: LearnerProgress, command: tuple, new: LearnerProgress, outcome) -> None:
    if command[0] == "render":
        report = outcome
        cut_off = command[2] if command[2] is None else min(command[2], old.version)
        expected = oracles.i4_expected(old, old.version if cut_off is None else cut_off, command[1])
        assert vars(report) == expected, "the report is not what E<=v and Life<=v show"
        assert report in new.reports and set(old.reports) <= set(new.reports)
        assert len(new.reports) == len(old.reports) + (0 if report in old.reports else 1)
        assert dataclasses.replace(new, reports=old.reports) == old, "rendering changed more than the reports"
    else:
        assert new.reports == old.reports, "an application changed a stored report"


# --- pt-init ---------------------------------------------------------------------------------------------------------------


@pytest.mark.invariant("LRN-I4", "pt-init")
@given(st.text(alphabet="abcdef0123456789-", min_size=1, max_size=12))
def test_the_initial_state_has_no_report_and_an_empty_report_states_nothing(learner_id: str) -> None:
    state = LearnerProgress(learner_id)
    assert oracles.j4(state) and state.reports == ()
    _, report = state.render_report()
    assert oracles.i4_p(state, report) and (report.met, report.recalled, report.mastered) == ((), (), ())
    assert (report.lessons_completed, report.active_minutes, report.cut_off) == (0, 0, 0)


# --- pt-step ---------------------------------------------------------------------------------------------------------------


@pytest.mark.invariant("LRN-I4", "pt-step")
@given(j4_progresses(), commands())
def test_every_command_preserves_j4(state: LearnerProgress, command: tuple) -> None:
    assert oracles.j4(state)  # the generator draws only J states
    new, outcome = run_command(state, command)
    assert oracles.j4(new), (state, command, new)
    check_command(state, command, new, outcome)


@pytest.mark.invariant("LRN-I4", "pt-step")
@given(j4_progresses(), st.lists(commands(), min_size=1, max_size=6))
def test_a_burst_of_commands_preserves_j4(state: LearnerProgress, burst: list) -> None:
    for command in burst:
        old = state
        state, outcome = run_command(state, command)
        assert oracles.j4(state)
        check_command(old, command, state, outcome)


@pytest.mark.invariant("LRN-I4", "pt-step")
@given(j1_progresses(), periods(), st.data())
def test_every_report_field_equals_its_recomputation_at_the_cut_off(state: LearnerProgress, period, data: st.DataObject) -> None:
    cut_off = data.draw(st.integers(0, state.version))
    _, report = state.render_report(period, cut_off)
    assert report.cut_off == cut_off and oracles.i4_p(state, report)


@pytest.mark.invariant("LRN-I4", "pt-step")
@given(j1_progresses(min_records=1), evidence_records())
def test_a_late_record_does_not_change_the_report_of_the_cut_off_before_it(state: LearnerProgress, record: Evidence) -> None:
    """The version, not the evidence key, names the cut-off: a record that arrives late (a smaller key) is not in the old report."""
    _, report = state.render_report()
    later, result = state.apply_evidence(record)
    assert state.render_report(None, report.cut_off)[1] == report
    if result is ApplyResult.APPLIED:
        assert later.render_report(None, report.cut_off)[1] == report  # re-rendered from the stored E<=v: identical (SC-LRN-4)


@pytest.mark.invariant("LRN-I4", "pt-step")
@given(j1_progresses())
def test_an_unverified_or_supported_recall_is_never_listed_as_recalled_on_its_own(state: LearnerProgress) -> None:
    _, report = state.render_report()
    independent_items = {a.evidence.item_id for a in state.evidence.values() if a.evidence.outcome is I}
    assert {d.item_id for d in report.recalled} == independent_items
    assert {d.item_id for d in report.recalled} <= {d.item_id for d in report.met}
    assert set(report.mastered) <= {d.item_id for d in report.recalled}


# --- pt-trace --------------------------------------------------------------------------------------------------------------


class ReportTrace(RuleBasedStateMachine):
    """Out-of-order, duplicated evidence and lesson facts interleaved with RenderReport. `rendered` is the ghost copy of every
    report returned, kept outside the aggregate; the nightly audit (SC-LRN-4) re-renders each from the stored E<=v."""

    def __init__(self) -> None:
        super().__init__()
        self.progress = LearnerProgress(LEARNER)
        self.rendered: list[GuardianReport] = []

    @rule(record=evidence_records())
    def evidence_arrives(self, record: Evidence) -> None:
        self.progress, _ = self.progress.apply_evidence(record)

    @rule(record=evidence_records())
    def the_same_evidence_arrives_twice(self, record: Evidence) -> None:
        self.progress, first = self.progress.apply_evidence(record)
        before = self.progress
        self.progress, second = self.progress.apply_evidence(record)
        assert second is (ApplyResult.DUPLICATE if first is not ApplyResult.CONFLICT else ApplyResult.CONFLICT)
        assert self.progress == before

    @rule(fact=lesson_facts())
    def a_lesson_closes(self, fact: LessonFact) -> None:
        self.progress, _ = self.progress.apply_lesson(fact)

    @rule(period=periods())
    def the_weekly_report_is_rendered(self, period: ReportPeriod | None) -> None:
        self.progress, report = self.progress.render_report(period)
        self.rendered.append(report)

    @rule(period=periods(), data=st.data())
    def an_older_cut_off_is_rendered(self, period: ReportPeriod | None, data: st.DataObject) -> None:
        self.progress, report = self.progress.render_report(period, data.draw(st.integers(0, self.progress.version)))
        self.rendered.append(report)

    @invariant()
    def j4_holds(self) -> None:
        assert oracles.j4(self.progress)

    @invariant()
    def every_report_ever_returned_is_still_stored_and_unchanged(self) -> None:
        assert all(report in self.progress.reports for report in self.rendered)

    @invariant()
    def the_nightly_audit_re_renders_every_stored_report_identically(self) -> None:
        for report in self.progress.reports:
            assert self.progress.render_report(report.period, report.cut_off)[1] == report


TestReportTrace = ReportTrace.TestCase
TestReportTrace.pytestmark = [pytest.mark.invariant("LRN-I4", "pt-trace")]


# --- unit ------------------------------------------------------------------------------------------------------------------


@pytest.mark.invariant("LRN-I4", "unit")
def test_a_report_with_no_evidence() -> None:
    _, report = LearnerProgress(LEARNER).render_report()
    assert vars(report) == dict(learner_id=LEARNER, cut_off=0, period=None, met=(), recalled=(), mastered=(),
                                lessons_completed=0, active_minutes=0)


@pytest.mark.invariant("LRN-I4", "unit")
def test_a_word_with_only_unverified_recalls_appears_as_met_not_as_recalled() -> None:
    _, report = progress_of(intro("e1", 0), recall("e2", U, 1), recall("e3", U, 25, session="sess-2")).render_report()
    assert [d.item_id for d in report.met] == ["item-brave"] and report.recalled == () and report.mastered == ()


@pytest.mark.invariant("LRN-I4", "unit")
def test_a_word_recalled_alone_is_listed_with_the_day_of_its_first_independent_recall() -> None:
    _, report = progress_of(intro("e1", 0), recall("e2", S, 1), recall("e3", I, 30)).render_report()
    assert report.recalled == (DatedItem("item-brave", report.met[0].day.replace(day=19)),)


@pytest.mark.invariant("LRN-I4", "unit")
def test_the_lesson_counts_of_the_report_are_those_of_the_lesson_facts_applied_up_to_the_cut_off() -> None:
    state = progress_of(lesson("life-1", seconds=600), intro("e1"), lesson("life-2", hours=1, seconds=1200))
    assert state.render_report(None, 2)[1].active_minutes == 10 and state.render_report()[1].active_minutes == 30
    assert state.render_report(None, 2)[1].lessons_completed == 1 and state.render_report()[1].lessons_completed == 2


@pytest.mark.invariant("LRN-I4", "unit")
def test_a_report_cannot_name_a_feeling_because_it_has_no_field_for_one() -> None:
    names = {f.name for f in dataclasses.fields(GuardianReport)}
    assert names == oracles.ALLOWED_FIELDS
    assert not any(word in name for name in names for word in ("feel", "mood", "attention", "effort", "frus", "score", "rank", "text"))
