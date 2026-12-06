"""LRN-I4: a learner's report states exactly what the evidence at its cut-off shows, and nothing else (specs/002-learner-progress
invariants.md; constitution X: no fabricated progress).

The oracle `oracles.i4_expected` recomputes every field of a report from E<=v and Life<=v by the text of P (a) to (c), and
`oracles.i4_p` also checks (d): the record has no field outside its typed set. `pt-step` starts from states whose stored reports were
built by that oracle, not by `build_report`.
"""

from __future__ import annotations

import dataclasses
from datetime import date

import pytest
from hypothesis import given
from hypothesis import strategies as st
from hypothesis.stateful import RuleBasedStateMachine, invariant, rule

from socratic_ai_tutor.progress.domain.evidence import Evidence, Outcome, SessionFact
from socratic_ai_tutor.progress.domain.progress import ApplyResult, LearnerProgress
from socratic_ai_tutor.progress.domain.report import DatedConcept, ProgressReport, ReportPeriod
from tests.property.progress import oracles
from tests.property.progress.strategies import (
    LEARNER,
    events,
    evidence_records,
    explained,
    independent,
    j1_progresses,
    periods,
    progress_of,
    session_fact,
    session_facts,
    supported,
    unverified,
)

JAN18, JAN19, JAN20 = date(2027, 1, 18), date(2027, 1, 19), date(2027, 1, 20)


@st.composite
def j4_progresses(draw) -> LearnerProgress:
    """A state satisfying J of LRN-I4: an F-state with reports stored at earlier cut-offs, built by the oracle."""
    state = draw(j1_progresses())
    cut_offs = draw(st.lists(st.integers(0, state.version), max_size=3, unique=True))
    reports = tuple(ProgressReport(**oracles.i4_expected(state, cut_off, draw(periods()))) for cut_off in cut_offs)
    return dataclasses.replace(state, reports=reports)


@st.composite
def commands(draw):
    kind = draw(st.sampled_from(["evidence", "evidence", "event", "session", "render", "render_as_of"]))
    if kind == "evidence":
        return ("evidence", draw(evidence_records()))
    if kind == "event":
        return ("event", draw(events()))
    if kind == "session":
        return ("session", draw(session_facts()))
    period = draw(periods())
    return ("render", period, None) if kind == "render" else ("render", period, draw(st.integers(0, 10)))


def run_command(state: LearnerProgress, command: tuple):
    name = command[0]
    if name == "evidence":
        return state.apply_evidence(command[1])
    if name == "event":  # the records of one resolved question: the aggregate applies them one after the other
        results = []
        for record in command[1]:
            state, result = state.apply_evidence(record)
            results.append(result)
        return state, results
    if name == "session":
        return state.apply_session(command[1])
    _, period, as_of = command
    return state.render_report(period, None if as_of is None else min(as_of, state.version))


def check_command(old: LearnerProgress, command: tuple, new: LearnerProgress, outcome) -> None:
    if command[0] == "render":
        report = outcome
        cut_off = command[2] if command[2] is None else min(command[2], old.version)
        expected = oracles.i4_expected(old, old.version if cut_off is None else cut_off, command[1])
        assert vars(report) == expected, "the report is not what E<=v and Life<=v show"
        assert report in new.reports and set(old.reports) <= set(new.reports)
        assert new.reports[: len(old.reports)] == old.reports, "rendering changed a report that was stored"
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
    assert oracles.i4_p(state, report) and (report.met, report.articulated, report.understood) == ((), (), ())
    assert (report.sessions_completed, report.active_minutes, report.cut_off) == (0, 0, 0)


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
def test_an_articulation_that_is_not_independent_is_never_listed_as_put_into_words_on_its_own(state: LearnerProgress) -> None:
    _, report = state.render_report()
    independent_concepts = {a.evidence.concept_id for a in state.evidence.values() if a.evidence.outcome is Outcome.INDEPENDENT}
    assert {d.concept_id for d in report.articulated} == independent_concepts
    assert {d.concept_id for d in report.articulated} <= {d.concept_id for d in report.met}
    assert set(report.understood) <= {d.concept_id for d in report.articulated}
    assert {d.concept_id for d in report.met} == {a.evidence.concept_id for a in state.evidence.values()}


@pytest.mark.invariant("LRN-I4", "pt-step")
@given(j1_progresses(), periods(), periods())
def test_the_period_bounds_the_session_counts_only_the_concept_lists_are_cumulative(state: LearnerProgress, first, second) -> None:
    _, a = state.render_report(first)
    _, b = state.render_report(second)
    assert (a.cut_off, a.met, a.articulated, a.understood) == (b.cut_off, b.met, b.articulated, b.understood)
    whole = state.render_report(None)[1]
    assert a.sessions_completed <= whole.sessions_completed and a.active_minutes <= whole.active_minutes


@pytest.mark.invariant("LRN-I4", "pt-step")
@given(j1_progresses(), st.data())
def test_the_concepts_met_and_put_into_words_only_grow_with_the_cut_off(state: LearnerProgress, data: st.DataObject) -> None:
    earlier = data.draw(st.integers(0, state.version))
    later = data.draw(st.integers(earlier, state.version))
    _, before = state.render_report(None, earlier)
    _, after = state.render_report(None, later)
    assert {d.concept_id for d in before.met} <= {d.concept_id for d in after.met}
    assert {d.concept_id for d in before.articulated} <= {d.concept_id for d in after.articulated}
    assert before.sessions_completed <= after.sessions_completed and before.active_minutes <= after.active_minutes


@pytest.mark.invariant("LRN-I4", "pt-step")
@given(j1_progresses(), periods())
def test_rendering_the_same_cut_off_and_period_again_stores_nothing_new(state: LearnerProgress, period) -> None:
    once, first = state.render_report(period)
    twice, second = once.render_report(period)
    assert second == first and twice == once and twice.reports.count(first) == 1


# --- pt-trace --------------------------------------------------------------------------------------------------------------


class ReportTrace(RuleBasedStateMachine):
    """Out-of-order, duplicated evidence and session facts interleaved with RenderReport. `rendered` is the ghost copy of every report
    returned, kept outside the aggregate; the nightly audit (SC-LRN-4) re-renders each from the stored E<=v."""

    def __init__(self) -> None:
        super().__init__()
        self.progress = LearnerProgress(LEARNER)
        self.rendered: list[ProgressReport] = []
        self.stored: tuple[ProgressReport, ...] = ()

    @rule(record=evidence_records())
    def evidence_arrives(self, record: Evidence) -> None:
        self.progress, _ = self.progress.apply_evidence(record)

    @rule(records=events())
    def one_resolved_question_arrives_with_several_concepts(self, records: tuple[Evidence, ...]) -> None:
        for record in records:
            self.progress, _ = self.progress.apply_evidence(record)

    @rule(record=evidence_records())
    def the_same_evidence_arrives_twice(self, record: Evidence) -> None:
        self.progress, first = self.progress.apply_evidence(record)
        before = self.progress
        self.progress, second = self.progress.apply_evidence(record)
        assert second is (ApplyResult.DUPLICATE if first is not ApplyResult.CONFLICT else ApplyResult.CONFLICT)
        assert self.progress == before

    @rule(fact=session_facts())
    def a_session_closes(self, fact: SessionFact) -> None:
        self.progress, _ = self.progress.apply_session(fact)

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
    def the_stored_reports_only_ever_grow_by_appending(self) -> None:
        assert self.progress.reports[: len(self.stored)] == self.stored
        self.stored = self.progress.reports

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
    assert vars(report) == dict(learner_id=LEARNER, cut_off=0, period=None, met=(), articulated=(), understood=(),
                                sessions_completed=0, active_minutes=0)


@pytest.mark.invariant("LRN-I4", "unit")
def test_a_concept_with_only_unverified_supported_or_explained_articulations_is_met_not_put_into_words() -> None:
    state = progress_of(unverified("e1", 0, concept="c-fallacy"), supported("e2", 1, concept="c-valid-argument"),
                        explained("e3", 2, concept="c-sound-argument"), independent("e4", 3, concept="c-modus-ponens"))
    _, report = state.render_report()
    assert [d.concept_id for d in report.met] == ["c-fallacy", "c-modus-ponens", "c-sound-argument", "c-valid-argument"]
    assert report.articulated == (DatedConcept("c-modus-ponens", JAN18),) and report.understood == ()


@pytest.mark.invariant("LRN-I4", "unit")
def test_a_concept_put_into_words_is_listed_with_the_day_of_its_first_independent_articulation_not_of_its_first_meeting() -> None:
    _, report = progress_of(supported("e1", 0), independent("e2", 30), independent("e3", 54, session="sess-2")).render_report()
    assert report.met == (DatedConcept("c-modus-ponens", JAN18),)
    assert report.articulated == (DatedConcept("c-modus-ponens", JAN19),)
    assert report.understood == ("c-modus-ponens",)


@pytest.mark.invariant("LRN-I4", "unit")
def test_a_concept_met_late_but_arriving_first_is_dated_from_the_earliest_evidence_in_canonical_order() -> None:
    _, report = progress_of(independent("e2", 30), supported("e1", 0)).render_report()  # the earlier record arrived second
    assert report.met == (DatedConcept("c-modus-ponens", JAN18),) and report.articulated == (DatedConcept("c-modus-ponens", JAN19),)


@pytest.mark.invariant("LRN-I4", "unit")
def test_the_session_counts_of_the_report_are_those_of_the_session_facts_applied_up_to_the_cut_off() -> None:
    state = progress_of(session_fact("life-1", seconds=600), independent("e1"), session_fact("life-2", hours=1, seconds=1200))
    assert state.render_report(None, 2)[1].active_minutes == 10 and state.render_report()[1].active_minutes == 30
    assert state.render_report(None, 2)[1].sessions_completed == 1 and state.render_report()[1].sessions_completed == 2


@pytest.mark.invariant("LRN-I4", "unit")
def test_the_period_counts_the_sessions_of_its_days_and_a_session_left_open_adds_minutes_but_no_completed_session() -> None:
    state = progress_of(session_fact("life-1", hours=1, seconds=600), session_fact("life-2", hours=25, seconds=120, completed=False),
                        session_fact("life-3", hours=49, seconds=300))
    monday = state.render_report(ReportPeriod(JAN18, JAN18))[1]
    tuesday = state.render_report(ReportPeriod(JAN19, JAN19))[1]
    assert (monday.sessions_completed, monday.active_minutes) == (1, 10)
    assert (tuesday.sessions_completed, tuesday.active_minutes) == (0, 2)
    assert (state.render_report(ReportPeriod(JAN18, JAN20))[1].sessions_completed,
            state.render_report(ReportPeriod(JAN18, JAN20))[1].active_minutes) == (2, 17)


@pytest.mark.invariant("LRN-I4", "unit")
def test_the_minutes_are_the_whole_minutes_of_the_total_active_time_not_the_sum_of_whole_minutes() -> None:
    state = progress_of(session_fact("life-1", seconds=90), session_fact("life-2", hours=1, seconds=90), session_fact("life-3", hours=2, seconds=59))
    assert state.render_report()[1].active_minutes == 3  # 239 seconds: 3 whole minutes, where 1 + 1 + 0 would give 2


@pytest.mark.invariant("LRN-I4", "unit")
def test_a_report_cannot_name_a_feeling_because_it_has_no_field_for_one() -> None:
    names = {f.name for f in dataclasses.fields(ProgressReport)}
    assert names == oracles.ALLOWED_FIELDS
    assert not any(word in name for name in names for word in ("feel", "mood", "attention", "effort", "frus", "score", "rank", "text", "streak"))
    _, report = progress_of(independent("e1")).render_report()
    with pytest.raises(dataclasses.FrozenInstanceError):
        report.cut_off = 0  # type: ignore[misc]
