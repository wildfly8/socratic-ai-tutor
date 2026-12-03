"""The evidence package for the fundraising review: three labelled parts that stand in for none of the others, the channel's caveat, and what is not
evidence (specs/008-outcomes FR-OUT-14, OUT-D14, OUT-D12; constitution VI and X). Synthetic data only."""

from __future__ import annotations

import dataclasses
from fractions import Fraction as F

from socratic_ai_tutor.outcomes.application import evidence_package as EP
from socratic_ai_tutor.outcomes.application.ports import CapabilityEntry, CapabilityReport, ReleaseVerdict
from socratic_ai_tutor.outcomes.domain import decision as D
from socratic_ai_tutor.outcomes.domain.rows import EnrollmentRow, SnapshotTables
from socratic_ai_tutor.outcomes.domain.snapshot import Snapshot
from socratic_ai_tutor.shared.result import Rejection
from tests.property.outcomes.strategies import at, locked_state, owner, synthetic_content
from tests.unit.outcomes.test_decision import baseline

CONTENT = synthetic_content()
PROTOCOL = locked_state(CONTENT)
Obs = D.Observation


def decision(**changes) -> D.Decision:
    snapshot = Snapshot.build(PROTOCOL.locked_hash, at(days=30), SnapshotTables(enrollments=(EnrollmentRow("p-1", "A", "typical", "completed"),)))
    numbers = {**baseline(), **changes}
    command = D.Issue(PROTOCOL, snapshot, lambda request: D.AnalysisOutput("analysis-digest-0123456789", numbers),
                      owner(__import__("socratic_ai_tutor.outcomes.domain.owner", fromlist=["OwnerAction"]).OwnerAction.ISSUE_DECISION), at(days=31))
    outcome = D.decide(D.AcceptanceDecisions(), command)
    assert not isinstance(outcome, Rejection)
    return outcome[0].decision


CAPABILITY = CapabilityReport((CapabilityEntry("speech-vendor-a", "c" * 64, "word error rate on Korean children's English", "0.21", True),
                               CapabilityEntry("vision-partner", "d" * 64, "attention-cue precision", "0.55", False)))
RELEASE = ReleaseVerdict("b" * 64, True, True, True, True)


def test_the_package_has_three_labelled_parts_each_saying_what_it_shows() -> None:
    package = EP.build_evidence_package(decision(), PROTOCOL, CAPABILITY, RELEASE, at(days=32))
    assert [(part.kind, part.available) for part in package.parts] == [("capability", True), ("reliability", True), ("value", True)]
    assert [part.shows for part in package.parts] == [EP.SHOWS["capability"], EP.SHOWS["reliability"], EP.SHOWS["value"]]
    assert "says nothing about children" in package.parts[0].shows and "measured in the pilot on the AI product itself" in package.parts[2].shows
    assert package.decision == "go" and package.generated_at == at(days=32)
    d = decision()
    assert (package.protocol_hash, package.snapshot_hash, package.analysis_digest) == (d.protocol_hash, d.snapshot_hash, d.analysis_digest)


def test_the_capability_part_is_the_technical_tracks_benchmarks_and_nothing_of_the_pilot() -> None:
    capability = EP.build_evidence_package(decision(), PROTOCOL, CAPABILITY, RELEASE, at()).parts[0]
    assert capability.lines == ("speech-vendor-a: word error rate on Korean children's English = 0.21 (passed; configuration cccccccccccc)",
                                "vision-partner: attention-cue precision = 0.55 (not passed; configuration dddddddddddd)")
    reliability = EP.build_evidence_package(decision(), PROTOCOL, CAPABILITY, RELEASE, at()).parts[1]
    assert reliability.lines == ("release verdict: pass for build bbbbbbbbbbbb", "every hard assertion passed: True", "rubric floors met: True",
                                 "safety review signed: True")
    failed = dataclasses.replace(RELEASE, passed=False, safety_signed=False)
    assert EP.build_evidence_package(decision(), PROTOCOL, None, failed, at()).parts[1].lines[0] == "release verdict: not a pass for build bbbbbbbbbbbb"


def test_a_part_that_was_not_provided_is_marked_unavailable_never_filled_from_another() -> None:
    package = EP.build_evidence_package(decision(), PROTOCOL, None, None, at())
    assert [(part.kind, part.available, part.lines) for part in package.parts[:2]] == [("capability", False, ()), ("reliability", False, ())]
    assert package.parts[2].available and all("speech-vendor" not in line for line in package.parts[2].lines)


def test_the_value_part_is_the_decisions_numbers_against_the_protocols_thresholds() -> None:
    package = EP.build_evidence_package(decision(), PROTOCOL, None, None, at())
    lines = package.parts[2].lines
    assert lines[0] == "decision rule: go"
    by_id = {line.split(" ")[0]: line for line in lines[1:]}
    assert by_id["SC-OUT-4"] == "SC-OUT-4 (primary): 25, interval 5 to 45; threshold >= 20; met"
    assert by_id["SC-OUT-1"] == "SC-OUT-1 (primary): 0.7 (7/10); threshold >= 0.7 (7/10); met"
    assert by_id["SC-OUT-7"] == "SC-OUT-7 (guardrail): 0; threshold == 0; met"
    assert by_id["SC-OUT-4c"] == "SC-OUT-4c (secondary): no value; threshold reported; reported"
    missed = EP.build_evidence_package(decision(**{"SC-OUT-1": Obs(F(63, 100)), "SC-OUT-2a": Obs(F(99, 100))}), PROTOCOL, None, None, at())
    assert missed.decision == "no_go" and missed.parts[2].lines[1] == "failed guardrail: SC-OUT-2a" and "primary group not met: SC-OUT-1" in missed.parts[2].lines
    assert any(line.startswith("SC-OUT-1 (primary): 0.63") and line.endswith("not met") for line in missed.parts[2].lines)


def test_the_channels_pull_is_stated_and_revenue_and_demonstrations_are_not_evidence() -> None:
    package = EP.build_evidence_package(decision(), PROTOCOL, CAPABILITY, RELEASE, at())
    assert package.caveats == (EP.CHANNEL_CAVEAT,) and "volunteers" in EP.CHANNEL_CAVEAT and "upper-side estimate" in EP.CHANNEL_CAVEAT
    assert len(package.not_evidence) == 2 and "other revenue" in package.not_evidence[0] and "demonstration" in package.not_evidence[1]
    everything = " ".join(line for part in package.parts for line in part.lines).lower()
    assert "revenue" not in everything and "$" not in everything  # no figure of the existing business anywhere in the evidence itself


def test_the_package_is_deterministic_data_with_a_hash_and_a_plain_text_form() -> None:
    one = EP.build_evidence_package(decision(), PROTOCOL, CAPABILITY, RELEASE, at())
    two = EP.build_evidence_package(decision(), PROTOCOL, CAPABILITY, RELEASE, at())
    assert one == two and one.hash == two.hash and len(one.hash) == 64
    assert EP.build_evidence_package(decision(), PROTOCOL, None, RELEASE, at()).hash != one.hash
    text = EP.render(one)
    assert text == EP.render(two) and text.startswith("Evidence package for the fundraising review (go)\n")
    assert text.index("[capability]") < text.index("[reliability]") < text.index("[value]") < text.index("Caveats") < text.index("Not used as evidence")
    assert "  not provided" not in text and "  not provided" in EP.render(EP.build_evidence_package(decision(), PROTOCOL, None, None, at()))
    assert text.endswith("\n") and "protocol " in text and one.protocol_hash[:12] in text


def test_a_value_formats_as_an_integer_or_a_decimal_with_its_fraction() -> None:
    assert EP._fraction(None) == "no value" and EP._fraction(F(5)) == "5" and EP._fraction(F(7, 10)) == "0.7 (7/10)" and EP._fraction(F(1, 3)) == "0.3333 (1/3)"


def test_the_plain_text_form_is_exactly_the_labelled_parts_the_caveats_and_what_is_not_evidence_each_after_a_blank_line() -> None:
    package = EP.EvidencePackage(
        "p" * 64, "s" * 64, "a" * 64, "go", at(),
        (EP.Part("capability", "what C shows", False, ()), EP.Part("reliability", "what R shows", True, ("line r1", "line r2")),
         EP.Part("value", "what V shows", True, ("line v1",))),
        ("a caveat",), ("not this", "nor this"))
    assert EP.render(package) == (
        "Evidence package for the fundraising review (go)\n"
        "protocol pppppppppppp, snapshot ssssssssssss, analysis aaaaaaaaaaaa\n"
        "\n"
        "[capability] shows what C shows\n"
        "  not provided\n"
        "\n"
        "[reliability] shows what R shows\n"
        "  line r1\n"
        "  line r2\n"
        "\n"
        "[value] shows what V shows\n"
        "  line v1\n"
        "\n"
        "Caveats\n"
        "  a caveat\n"
        "\n"
        "Not used as evidence\n"
        "  not this\n"
        "  nor this\n")
