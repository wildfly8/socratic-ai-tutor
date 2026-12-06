"""What `008-outcomes` reads of `007-evaluation`'s published types (`evaluation.contracts`, specs/007-evaluation FR-EVL-10, EVL-D21; specs/008-outcomes
contracts/ports.md): the run report becomes the release verdict of the evidence package, an educator-reviewed batch becomes a review row and the critical
failures it found, and a capability row becomes a line of the capability report. The mapping adds no judgment: a run with no verdict is no verdict, a number
that does not exist is not a number, and a count is a count. Synthetic data only; the types are `007`'s own, built by hand here."""

from __future__ import annotations

import asyncio
from datetime import UTC, datetime

import pytest

from socratic_ai_tutor.evaluation.contracts import CapabilityRow, ReviewSummary, RunReport
from socratic_ai_tutor.outcomes.adapters import evaluation as mapping
from socratic_ai_tutor.outcomes.application.evidence_package import build_evidence_package, render
from socratic_ai_tutor.outcomes.application.ports import CapabilityEntry, CapabilityReport, ReleaseVerdict
from socratic_ai_tutor.outcomes.domain.rows import IncidentRow, ReviewRow
from tests.property.outcomes.strategies import locked_state, synthetic_content

ISSUED = datetime(2027, 1, 8, 3, 0, tzinfo=UTC)


def report(result: str | None, *codes: str, digest: str = "sha256:" + "b" * 64) -> RunReport:
    return RunReport("run-synthetic-1", digest, result, ISSUED if result else None, cells=40, attempts=400, gate_failures=tuple(codes),
                     hard_failures=(), distributions=(), agreements=(), trend=(), previous_run_id=None)


def test_a_passing_run_is_a_release_verdict_with_its_three_facts_and_the_build_it_names() -> None:
    verdict = mapping.release_verdict(report("Pass"))
    assert verdict == ReleaseVerdict("sha256:" + "b" * 64, passed=True, hard_assertions_passed=True, rubric_floors_met=True, safety_signed=True)


@pytest.mark.parametrize("codes, facts", [
    (("hard:TUT-I4",), (False, True, True)),
    (("missing:GS-LEAK-03",), (False, True, True)),
    (("floor:rubric.2",), (True, False, True)),
    (("safety:unsigned",), (True, True, False)),
    (("hard:TUT-I4", "floor:rubric.2", "safety:unsigned"), (False, False, False)),
])
def test_a_failed_run_says_which_of_the_three_failed_and_is_not_a_pass(codes, facts) -> None:
    verdict = mapping.release_verdict(report("Fail", *codes))
    assert verdict is not None and not verdict.passed
    assert (verdict.hard_assertions_passed, verdict.rubric_floors_met, verdict.safety_signed) == facts


def test_a_run_that_has_no_verdict_yet_gives_none_and_never_a_guess() -> None:
    assert mapping.release_verdict(report(None)) is None
    assert mapping.release_verdict(None) is None


def test_a_batch_of_educator_review_becomes_a_review_row_with_the_counts_the_criteria_read() -> None:
    summary = ReviewSummary("batch-1", items=30, graded=24, at_least_3=21, too_early=1, help_withheld=2, critical=0)
    assert mapping.review_row(summary) == ReviewRow(graded=24, rubric_2a_at_least_3=21, premature_reveals=1, withheld_help=2)


def test_every_item_in_which_an_educator_found_a_critical_failure_is_a_critical_failure_of_the_pilot() -> None:
    summaries = [ReviewSummary("batch-1", 30, 24, 21, 1, 2, critical=0), ReviewSummary("batch-2", 10, 8, 8, 0, 0, critical=2),
                 ReviewSummary("batch-3", 10, 9, 9, 0, 0, critical=1)]
    assert mapping.critical_incidents(summaries) == (IncidentRow(True),) * 3
    assert mapping.critical_incidents([]) == () and mapping.critical_incidents(summaries[:1]) == ()
    assert [mapping.review_row(s).graded for s in summaries] == [24, 8, 9]


def test_a_capability_row_is_a_line_of_the_capability_report_and_a_value_that_was_not_measured_says_so() -> None:
    rows = [CapabilityRow("partner-synthetic-a", "cfg-" + "1" * 8, "wer_korean_learners", 0.25, True),
            CapabilityRow("partner-synthetic-b", "cfg-" + "2" * 8, "group_audio_diarization", None, False)]
    assert mapping.capability_report(rows) == CapabilityReport((
        CapabilityEntry("partner-synthetic-a", "cfg-11111111", "wer_korean_learners", "0.25", True),
        CapabilityEntry("partner-synthetic-b", "cfg-22222222", "group_audio_diarization", "not measured", False)))
    assert mapping.capability_report([]) == CapabilityReport(())


def test_the_ports_adapters_read_what_the_evaluation_context_gives_when_asked_and_not_before() -> None:
    async def scenario() -> None:
        calls = {"report": 0, "rows": 0}

        async def latest_report() -> RunReport | None:
            calls["report"] += 1
            return report("Pass")

        async def latest_rows() -> list[CapabilityRow]:
            calls["rows"] += 1
            return [CapabilityRow("partner-synthetic-a", "cfg-aaaaaaaa", "wer", 0.2, True)]

        verdicts, capabilities = mapping.EvaluationReleaseVerdicts(latest_report), mapping.EvaluationCapabilityReports(latest_rows)
        assert calls == {"report": 0, "rows": 0}
        assert (await verdicts.verdict()).passed and len((await capabilities.report()).entries) == 1
        assert calls == {"report": 1, "rows": 1}

        async def nothing() -> RunReport | None:
            return None

        async def no_rows() -> list[CapabilityRow]:
            return []

        assert await mapping.EvaluationReleaseVerdicts(nothing).verdict() is None
        assert await mapping.EvaluationCapabilityReports(no_rows).report() is None  # no benchmark concluded: not provided

    asyncio.run(scenario())


def test_the_evidence_package_keeps_the_three_kinds_apart_when_they_come_from_the_evaluation_contexts_types() -> None:
    """The reliability part is the signed verdict and the capability part the technical track's rows; a run with no verdict is 'not provided'."""
    from socratic_ai_tutor.outcomes.domain import decision as D

    protocol = locked_state(synthetic_content())
    decision = D.Decision(protocol.locked_hash, 1, "c" * 64, "d" * 64, 7, D.RuleOutcome(D.Result.GO, (), (), True), (), "owner-msg-9", ISSUED)
    capability = mapping.capability_report([CapabilityRow("partner-synthetic-a", "cfg-aaaaaaaa", "wer", 0.2, True)])
    package = build_evidence_package(decision, protocol, capability, mapping.release_verdict(report("Pass")), ISSUED)
    text = render(package)
    assert "[capability]" in text and "[reliability]" in text and "[value]" in text
    assert "release verdict: pass for build sha256:bbbbb" in text and "partner-synthetic-a: wer = 0.2 (passed; configuration cfg-aaaaaaaa)" in text
    assert [part.available for part in package.parts] == [True, True, True]
    without = build_evidence_package(decision, protocol, None, mapping.release_verdict(report(None)), ISSUED)
    assert [part.available for part in without.parts] == [False, False, True] and "not provided" in render(without)
